import time
import uuid
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.config import Settings, get_settings
from app.observability.logging import get_logger

logger = get_logger(__name__)

_SENSITIVE_KEYS = {
    "password",
    "hashed_password",
    "api_key",
    "secret",
    "token",
    "access_token",
    "authorization",
    "smtp_password",
    "jwt_secret_key",
    "recipient_email",
    "contact_email",
    "email",
}

_active_trace_id: ContextVar[str | None] = ContextVar("active_trace_id", default=None)
_recorded_spans: ContextVar[list[dict[str, Any]] | None] = ContextVar(
    "recorded_spans", default=None
)


def sanitize_trace_data(data: Any) -> Any:
    """Recursively redact sensitive keys and credentials from trace payloads."""
    if isinstance(data, dict):
        sanitized: dict[str, Any] = {}
        for k, v in data.items():
            if str(k).lower() in _SENSITIVE_KEYS:
                sanitized[k] = "[REDACTED]"
            else:
                sanitized[k] = sanitize_trace_data(v)
        return sanitized
    if isinstance(data, list):
        return [sanitize_trace_data(item) for item in data]
    if isinstance(data, str) and len(data) > 500:
        return data[:500] + "...[TRUNCATED]"
    return data


class TraceContext:
    """Lightweight trace session capturing spans and optional Langfuse export."""

    def __init__(
        self,
        trace_id: str,
        name: str,
        user_id: str | None = None,
        session_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self.trace_id = trace_id
        self.name = name
        self.user_id = user_id
        self.session_id = session_id
        self.metadata = sanitize_trace_data(metadata or {})
        self.started_at = datetime.now(UTC)
        self._start_perf = time.perf_counter()
        self.spans: list[dict[str, Any]] = []
        self._token_trace: Any = None
        self._token_spans: Any = None

    def __enter__(self) -> "TraceContext":
        parent_spans = _recorded_spans.get()
        if parent_spans is not None:
            self.spans = parent_spans
            self._token_trace = None
            self._token_spans = None
        else:
            self._token_trace = _active_trace_id.set(self.trace_id)
            self._token_spans = _recorded_spans.set(self.spans)
        return self

    def __exit__(self, *_args: object) -> None:
        if self._token_trace is not None:
            _active_trace_id.reset(self._token_trace)
        if self._token_spans is not None:
            _recorded_spans.reset(self._token_spans)

    @property
    def total_duration_ms(self) -> int:
        return max(int((time.perf_counter() - self._start_perf) * 1000), 0)

    def token_summary(self) -> dict[str, int]:
        prompt_tokens = 0
        completion_tokens = 0
        for span in self.spans:
            if span.get("span_type") == "llm":
                usage = span.get("usage") or {}
                prompt_tokens += int(usage.get("prompt_tokens") or 0)
                completion_tokens += int(usage.get("completion_tokens") or 0)
        return {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        }


def record_span(
    span_type: str,
    name: str,
    duration_ms: int | None = None,
    status: str = "ok",
    metadata: dict[str, Any] | None = None,
    usage: dict[str, int] | None = None,
) -> None:
    """Append a span to the active trace context if present."""
    spans = _recorded_spans.get()
    if spans is None:
        return
    spans.append(
        {
            "span_id": str(uuid.uuid4()),
            "trace_id": _active_trace_id.get(),
            "span_type": span_type,
            "name": name,
            "duration_ms": duration_ms,
            "status": status,
            "usage": usage or {},
            "metadata": sanitize_trace_data(metadata or {}),
            "timestamp": datetime.now(UTC).isoformat(),
        }
    )


async def export_trace_to_langfuse(
    trace: TraceContext,
    settings: Settings | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> bool:
    """Export trace and spans to Langfuse ingestion API when enabled."""
    cfg = settings or get_settings()
    if not cfg.langfuse_enabled or not cfg.langfuse_public_key or not cfg.langfuse_secret_key:
        return False

    batch_events: list[dict[str, Any]] = [
        {
            "id": str(uuid.uuid4()),
            "type": "trace-create",
            "timestamp": trace.started_at.isoformat(),
            "body": {
                "id": trace.trace_id,
                "name": trace.name,
                "userId": trace.user_id,
                "sessionId": trace.session_id,
                "metadata": {
                    **trace.metadata,
                    "total_duration_ms": trace.total_duration_ms,
                    "tokens": trace.token_summary(),
                },
            },
        }
    ]

    for span in trace.spans:
        event_type = "generation-create" if span["span_type"] == "llm" else "span-create"
        batch_events.append(
            {
                "id": str(uuid.uuid4()),
                "type": event_type,
                "timestamp": span["timestamp"],
                "body": {
                    "id": span["span_id"],
                    "traceId": trace.trace_id,
                    "name": span["name"],
                    "metadata": span["metadata"],
                    "level": "ERROR" if span["status"] == "error" else "DEFAULT",
                    **({"usage": span["usage"]} if span["span_type"] == "llm" else {}),
                },
            }
        )

    url = f"{cfg.langfuse_host.rstrip('/')}/api/public/ingestion"
    try:
        if http_client is not None:
            resp = await http_client.post(
                url,
                auth=(cfg.langfuse_public_key, cfg.langfuse_secret_key),
                json={"batch": batch_events},
                timeout=5.0,
            )
        else:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.post(
                    url,
                    auth=(cfg.langfuse_public_key, cfg.langfuse_secret_key),
                    json={"batch": batch_events},
                )
        return resp.status_code < 400
    except Exception as exc:
        logger.warning("langfuse_export_failed", trace_id=trace.trace_id, error=str(exc))
        return False
