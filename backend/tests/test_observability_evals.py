import httpx

from app.core.config import Settings
from app.integrations.llm_gateway import ChatMessage, LLMGateway
from app.observability.tracing import (
    TraceContext,
    export_trace_to_langfuse,
    record_span,
    sanitize_trace_data,
)
from evals.dataset import build_evaluation_dataset


def test_sanitize_trace_data_redacts_secrets_and_pii() -> None:
    """Sensitive keys like passwords, API keys, and emails are redacted."""
    payload = {
        "api_key": "secret-123",
        "password": "my-password",
        "recipient_email": "customer@example.com",
        "nested": {"authorization": "Bearer abc", "safe": "ok"},
    }
    clean = sanitize_trace_data(payload)
    assert clean["api_key"] == "[REDACTED]"
    assert clean["password"] == "[REDACTED]"
    assert clean["recipient_email"] == "[REDACTED]"
    assert clean["nested"]["authorization"] == "[REDACTED]"
    assert clean["nested"]["safe"] == "ok"


async def test_trace_context_captures_llm_spans_and_exports_to_langfuse() -> None:
    """TraceContext records LLM token usage/latency and posts batch events to Langfuse."""
    captured_batches: list[dict] = []

    def _llm_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "llama3.1:8b",
                "message": {"role": "assistant", "content": "ok"},
                "prompt_eval_count": 15,
                "eval_count": 7,
            },
        )

    def _lf_handler(req: httpx.Request) -> httpx.Response:
        import json

        captured_batches.append(json.loads(req.content.decode()))
        return httpx.Response(207, json={"successes": [], "errors": []})

    settings = Settings(
        llm_provider="ollama",
        llm_max_retries=0,
        langfuse_enabled=True,
        langfuse_public_key="pk-test",
        langfuse_secret_key="sk-test",
        langfuse_host="https://langfuse.test",
    )

    with TraceContext(trace_id="trace-1", name="test_run", user_id="u-1", session_id="s-1") as tr:
        async with httpx.AsyncClient(transport=httpx.MockTransport(_llm_handler)) as llm_http:
            gw = LLMGateway(settings=settings, http_client=llm_http)
            await gw.generate_text([ChatMessage(role="user", content="hello")])
        record_span(span_type="tool", name="get_overdue_invoices", duration_ms=12)

    assert tr.token_summary() == {"prompt_tokens": 15, "completion_tokens": 7, "total_tokens": 22}
    assert len(tr.spans) == 2

    async with httpx.AsyncClient(transport=httpx.MockTransport(_lf_handler)) as lf_http:
        ok = await export_trace_to_langfuse(tr, settings=settings, http_client=lf_http)
    assert ok is True
    assert len(captured_batches) == 1
    assert len(captured_batches[0]["batch"]) == 3


def test_evaluation_dataset_size_and_categories() -> None:
    """Evaluation dataset contains 50-100 cases covering all 11 required categories."""
    cases = build_evaluation_dataset()
    assert 50 <= len(cases) <= 100
    categories = {c.category for c in cases}
    assert categories == {
        "document_only",
        "database_only",
        "combined_rag_db",
        "multi_step",
        "report_generation",
        "action_drafting",
        "approval_rejection",
        "invalid_tool_calls",
        "permission_violations",
        "insufficient_evidence",
        "tool_failures",
    }
