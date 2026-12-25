import asyncio
import json
import time
from typing import Any, Literal, TypeVar

import httpx
from pydantic import BaseModel, Field, ValidationError

from app.core.config import Settings
from app.core.errors import AppError
from app.observability.logging import get_logger
from app.observability.tracing import record_span

logger = get_logger(__name__)

SchemaT = TypeVar("SchemaT", bound=BaseModel)


class LLMGatewayError(AppError):
    """Base error for LLM gateway failures."""

    def __init__(self, code: str, message: str, status_code: int = 502) -> None:
        super().__init__(code=code, message=message, status_code=status_code)


class LLMTimeoutError(LLMGatewayError):
    """Raised when an LLM request exceeds the configured timeout."""

    def __init__(self, message: str = "LLM provider request timed out.") -> None:
        super().__init__(code="LLM_TIMEOUT", message=message, status_code=504)


class LLMProviderError(LLMGatewayError):
    """Raised when the LLM provider returns an HTTP or transport error."""

    def __init__(self, message: str) -> None:
        super().__init__(code="LLM_PROVIDER_ERROR", message=message, status_code=502)


class LLMOutputValidationError(LLMGatewayError):
    """Raised when LLM output does not match the requested schema."""

    def __init__(self, message: str) -> None:
        super().__init__(code="LLM_OUTPUT_INVALID", message=message, status_code=502)


class ChatMessage(BaseModel):
    """Provider-independent chat message."""

    role: Literal["system", "user", "assistant", "tool"]
    content: str
    name: str | None = None
    tool_call_id: str | None = None


class ToolCall(BaseModel):
    """Normalized tool call returned by an LLM."""

    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class LLMResponse(BaseModel):
    """Normalized LLM completion response."""

    content: str
    model: str
    provider: str
    tool_calls: list[ToolCall] = Field(default_factory=list)
    usage: dict[str, int] = Field(default_factory=dict)


class LLMGateway:
    """Provider-independent gateway for Ollama and OpenAI-compatible APIs."""

    def __init__(
        self,
        settings: Settings,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._settings = settings
        self._external_client = http_client

    def resolve_model(
        self,
        tier: Literal["reasoning", "fast"] = "reasoning",
        model_override: str | None = None,
    ) -> str:
        """Select model name based on provider, tier, and optional override."""
        if model_override:
            return model_override
        if self._settings.llm_provider == "ollama":
            return (
                self._settings.ollama_model_reasoning
                if tier == "reasoning"
                else self._settings.ollama_model_fast
            )
        return (
            self._settings.llm_model_reasoning
            if tier == "reasoning"
            else self._settings.llm_model_fast
        )

    async def generate_text(
        self,
        messages: list[ChatMessage],
        tier: Literal["reasoning", "fast"] = "reasoning",
        model_override: str | None = None,
        temperature: float = 0.2,
    ) -> LLMResponse:
        """Generate a plain text completion."""
        model = self.resolve_model(tier=tier, model_override=model_override)
        return await self._dispatch_with_retries(
            messages=messages,
            model=model,
            temperature=temperature,
        )

    async def generate_structured(
        self,
        messages: list[ChatMessage],
        output_schema: type[SchemaT],
        tier: Literal["reasoning", "fast"] = "reasoning",
        model_override: str | None = None,
        temperature: float = 0.0,
    ) -> SchemaT:
        """Generate and validate a Pydantic-structured output."""
        model = self.resolve_model(tier=tier, model_override=model_override)
        json_schema = output_schema.model_json_schema()
        response = await self._dispatch_with_retries(
            messages=messages,
            model=model,
            temperature=temperature,
            json_schema=json_schema,
            schema_name=output_schema.__name__,
        )
        try:
            parsed = json.loads(response.content)
            return output_schema.model_validate(parsed)
        except (json.JSONDecodeError, ValidationError) as exc:
            logger.warning(
                "llm_structured_output_invalid",
                schema=output_schema.__name__,
                provider=self._settings.llm_provider,
                error=str(exc),
            )
            raise LLMOutputValidationError(
                f"LLM output failed validation for {output_schema.__name__}: {exc}"
            ) from exc

    async def generate_with_tools(
        self,
        messages: list[ChatMessage],
        tools: list[dict[str, Any]],
        tier: Literal["reasoning", "fast"] = "reasoning",
        model_override: str | None = None,
        temperature: float = 0.1,
    ) -> LLMResponse:
        """Generate a response that may include normalized tool calls."""
        model = self.resolve_model(tier=tier, model_override=model_override)
        return await self._dispatch_with_retries(
            messages=messages,
            model=model,
            temperature=temperature,
            tools=tools,
        )

    async def _dispatch_with_retries(
        self,
        messages: list[ChatMessage],
        model: str,
        temperature: float,
        json_schema: dict[str, Any] | None = None,
        schema_name: str | None = None,
        tools: list[dict[str, Any]] | None = None,
    ) -> LLMResponse:
        attempts = self._settings.llm_max_retries + 1
        last_error: Exception | None = None
        started = time.perf_counter()

        for attempt in range(1, attempts + 1):
            try:
                if self._settings.llm_provider == "ollama":
                    res = await self._call_ollama(
                        messages=messages,
                        model=model,
                        temperature=temperature,
                        json_schema=json_schema,
                        tools=tools,
                    )
                else:
                    res = await self._call_openai_compatible(
                        messages=messages,
                        model=model,
                        temperature=temperature,
                        json_schema=json_schema,
                        schema_name=schema_name,
                        tools=tools,
                    )
                record_span(
                    span_type="llm",
                    name=f"llm:{self._settings.llm_provider}:{res.model}",
                    duration_ms=max(int((time.perf_counter() - started) * 1000), 0),
                    status="ok",
                    metadata={"provider": res.provider, "model": res.model, "attempt": attempt},
                    usage=res.usage,
                )
                return res
            except (LLMTimeoutError, LLMProviderError) as exc:
                last_error = exc
                if attempt >= attempts:
                    record_span(
                        span_type="llm",
                        name=f"llm:{self._settings.llm_provider}:{model}",
                        duration_ms=max(int((time.perf_counter() - started) * 1000), 0),
                        status="error",
                        metadata={"provider": self._settings.llm_provider, "error": exc.code},
                    )
                    raise
            await asyncio.sleep(min(0.5 * attempt, 2.0))

        raise LLMProviderError(f"LLM request failed after {attempts} attempts: {last_error}")

    async def _post_json(
        self, url: str, headers: dict[str, str], payload: dict[str, Any]
    ) -> dict[str, Any]:
        timeout = httpx.Timeout(float(self._settings.llm_timeout_seconds))
        try:
            if self._external_client is not None:
                response = await self._external_client.post(
                    url, headers=headers, json=payload, timeout=timeout
                )
            else:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    response = await client.post(url, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError(
                f"LLM request timed out after {self._settings.llm_timeout_seconds}s."
            ) from exc
        except httpx.HTTPError as exc:
            raise LLMProviderError(f"LLM transport error: {exc}") from exc

        if response.status_code >= 500:
            raise LLMProviderError(f"LLM provider returned {response.status_code}.")
        if response.status_code >= 400:
            raise LLMProviderError(
                f"LLM provider rejected request ({response.status_code}): {response.text[:300]}"
            )

        try:
            return dict(response.json())
        except ValueError as exc:
            raise LLMOutputValidationError("LLM provider returned non-JSON response.") from exc

    async def _call_ollama(
        self,
        messages: list[ChatMessage],
        model: str,
        temperature: float,
        json_schema: dict[str, Any] | None = None,
        tools: list[dict[str, Any]] | None = None,
    ) -> LLMResponse:
        base_url = self._settings.ollama_base_url.rstrip("/")
        payload: dict[str, Any] = {
            "model": model,
            "messages": [m.model_dump(exclude_none=True) for m in messages],
            "stream": False,
            "options": {"temperature": temperature},
        }
        if json_schema is not None:
            payload["format"] = json_schema
        if tools:
            payload["tools"] = tools

        data = await self._post_json(
            f"{base_url}/api/chat",
            headers={"Content-Type": "application/json"},
            payload=payload,
        )

        msg = data.get("message") or {}
        raw_calls = msg.get("tool_calls") or []
        tool_calls: list[ToolCall] = []
        for idx, tc in enumerate(raw_calls):
            fn = tc.get("function") or {}
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                args = json.loads(args)
            tool_calls.append(
                ToolCall(
                    id=tc.get("id") or f"ollama-tc-{idx}",
                    name=str(fn.get("name", "")),
                    arguments=args if isinstance(args, dict) else {},
                )
            )

        return LLMResponse(
            content=str(msg.get("content") or ""),
            model=str(data.get("model") or model),
            provider="ollama",
            tool_calls=tool_calls,
            usage={
                "prompt_tokens": int(data.get("prompt_eval_count") or 0),
                "completion_tokens": int(data.get("eval_count") or 0),
            },
        )

    async def _call_openai_compatible(
        self,
        messages: list[ChatMessage],
        model: str,
        temperature: float,
        json_schema: dict[str, Any] | None = None,
        schema_name: str | None = None,
        tools: list[dict[str, Any]] | None = None,
    ) -> LLMResponse:
        if not self._settings.llm_api_key:
            raise LLMProviderError("LLM_API_KEY is not configured for openai_compatible provider.")

        base_url = self._settings.llm_base_url.rstrip("/")
        payload: dict[str, Any] = {
            "model": model,
            "messages": [m.model_dump(exclude_none=True) for m in messages],
            "temperature": temperature,
        }
        if json_schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": schema_name or "structured_output",
                    "schema": json_schema,
                    "strict": True,
                },
            }
        if tools:
            payload["tools"] = tools

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self._settings.llm_api_key}",
        }
        data = await self._post_json(
            f"{base_url}/chat/completions", headers=headers, payload=payload
        )

        choices = data.get("choices") or []
        if not choices:
            raise LLMOutputValidationError("OpenAI-compatible response contained no choices.")

        msg = choices[0].get("message") or {}
        raw_calls = msg.get("tool_calls") or []
        tool_calls: list[ToolCall] = []
        for idx, tc in enumerate(raw_calls):
            fn = tc.get("function") or {}
            raw_args = fn.get("arguments") or "{}"
            try:
                parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
            except json.JSONDecodeError as exc:
                raise LLMOutputValidationError(f"Invalid tool call JSON arguments: {exc}") from exc
            tool_calls.append(
                ToolCall(
                    id=str(tc.get("id") or f"openai-tc-{idx}"),
                    name=str(fn.get("name", "")),
                    arguments=parsed_args if isinstance(parsed_args, dict) else {},
                )
            )

        usage_raw = data.get("usage") or {}
        return LLMResponse(
            content=str(msg.get("content") or ""),
            model=str(data.get("model") or model),
            provider="openai_compatible",
            tool_calls=tool_calls,
            usage={
                "prompt_tokens": int(usage_raw.get("prompt_tokens") or 0),
                "completion_tokens": int(usage_raw.get("completion_tokens") or 0),
            },
        )
