import json

import httpx
import pytest
from pydantic import BaseModel

from app.core.config import Settings
from app.integrations.llm_gateway import (
    ChatMessage,
    LLMGateway,
    LLMOutputValidationError,
    LLMProviderError,
    LLMTimeoutError,
)


class _PlanSchema(BaseModel):
    goal: str
    steps: list[str]


async def test_ollama_text_and_structured_output() -> None:
    """LLMGateway formats Ollama /api/chat requests and validates structured output."""
    captured_payloads: list[dict] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        captured_payloads.append(body)
        if "format" in body:
            return httpx.Response(
                200,
                json={
                    "model": "llama3.1:8b",
                    "message": {
                        "role": "assistant",
                        "content": json.dumps({"goal": "Check invoices", "steps": ["query_db"]}),
                    },
                    "prompt_eval_count": 12,
                    "eval_count": 8,
                },
            )
        return httpx.Response(
            200,
            json={
                "model": "llama3.1:8b",
                "message": {"role": "assistant", "content": "Hello from Ollama"},
            },
        )

    settings = Settings(
        llm_provider="ollama",
        ollama_base_url="http://ollama.test:11434",
        llm_max_retries=0,
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        gateway = LLMGateway(settings=settings, http_client=client)
        text_res = await gateway.generate_text([ChatMessage(role="user", content="Hi")])
        assert text_res.content == "Hello from Ollama"
        assert text_res.provider == "ollama"

        plan = await gateway.generate_structured(
            [ChatMessage(role="user", content="Plan")],
            output_schema=_PlanSchema,
        )
        assert plan.goal == "Check invoices"
        assert plan.steps == ["query_db"]
        assert "format" in captured_payloads[1]


async def test_openai_compatible_tool_calling() -> None:
    """LLMGateway formats OpenAI-compatible /chat/completions and normalizes tool calls."""

    def _handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer test-api-key"
        return httpx.Response(
            200,
            json={
                "model": "gpt-4o-mini",
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "get_overdue_invoices",
                                        "arguments": json.dumps({"limit": 10}),
                                    },
                                }
                            ],
                        }
                    }
                ],
                "usage": {"prompt_tokens": 20, "completion_tokens": 5},
            },
        )

    settings = Settings(
        llm_provider="openai_compatible",
        llm_base_url="https://llm.test/v1",
        llm_api_key="test-api-key",
        llm_max_retries=0,
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        gateway = LLMGateway(settings=settings, http_client=client)
        res = await gateway.generate_with_tools(
            [ChatMessage(role="user", content="Get overdue invoices")],
            tools=[{"type": "function", "function": {"name": "get_overdue_invoices"}}],
            tier="fast",
        )
        assert res.provider == "openai_compatible"
        assert len(res.tool_calls) == 1
        assert res.tool_calls[0].name == "get_overdue_invoices"
        assert res.tool_calls[0].arguments == {"limit": 10}


async def test_llm_gateway_timeout_and_invalid_output_errors() -> None:
    """Timeouts map to LLMTimeoutError and invalid JSON maps to LLMOutputValidationError."""

    def _timeout_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    settings = Settings(llm_provider="ollama", llm_max_retries=0, llm_timeout_seconds=1)
    async with httpx.AsyncClient(transport=httpx.MockTransport(_timeout_handler)) as client:
        gateway = LLMGateway(settings=settings, http_client=client)
        with pytest.raises(LLMTimeoutError):
            await gateway.generate_text([ChatMessage(role="user", content="Hi")])

    def _bad_json_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"model": "llama3.1:8b", "message": {"role": "assistant", "content": "not-json"}},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(_bad_json_handler)) as client:
        gateway = LLMGateway(settings=settings, http_client=client)
        with pytest.raises(LLMOutputValidationError):
            await gateway.generate_structured(
                [ChatMessage(role="user", content="Plan")],
                output_schema=_PlanSchema,
            )


async def test_openai_compatible_requires_api_key() -> None:
    """Missing API key raises LLMProviderError."""
    settings = Settings(llm_provider="openai_compatible", llm_api_key="", llm_max_retries=0)
    gateway = LLMGateway(settings=settings)
    with pytest.raises(LLMProviderError):
        await gateway.generate_text([ChatMessage(role="user", content="Hi")])
