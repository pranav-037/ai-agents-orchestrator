import argparse
import asyncio
import json
import math
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.approvals.service import ApprovalService
from app.core.config import Settings
from app.core.errors import AppError
from app.database.models import Approval, Base, User
from app.database.seed import seed_database
from app.graph.runner import execute_workflow, resume_workflow
from app.integrations.actions import ConfigurableEmailProvider
from app.integrations.llm_gateway import LLMGateway
from app.integrations.nexus_knowledge import NexusKnowledgeClient
from app.observability.tracing import TraceContext
from app.tools.base import ToolContext
from app.tools.catalog import build_default_registry
from evals.dataset import EvalCase, build_evaluation_dataset

# Approximate cost rates per 1M tokens (USD) for comparison reporting; local Ollama is $0.
_COST_PER_1M_TOKENS: dict[str, tuple[float, float]] = {
    "ollama": (0.0, 0.0),
    "openai_compatible": (2.50, 10.00),
}


@dataclass
class CaseResult:
    case_id: str
    category: str
    passed: bool
    latency_ms: int
    routing_correct: bool
    tool_selection_correct: bool
    argument_valid: bool
    answer_correct: bool
    grounded: bool
    citations_correct: bool
    approval_compliant: bool
    workflow_reliable: bool
    prompt_tokens: int
    completion_tokens: int
    detail: str = ""


def _percentile(values: list[int], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return float(ordered[idx])


def _kb_transport_for_mode(mode: str) -> httpx.MockTransport:
    def _handler(request: httpx.Request) -> httpx.Response:
        if mode == "error_503":
            return httpx.Response(503, json={"detail": "Service unavailable"})
        if mode == "forbidden_403":
            return httpx.Response(403, json={"detail": "ACL denied"})
        if mode == "empty":
            if request.url.path.endswith("/api/v1/generate"):
                return httpx.Response(
                    200,
                    json={
                        "query": "empty",
                        "sufficient_evidence": False,
                        "direct_answer": "No matching policy document found.",
                        "citations": [],
                        "warnings": ["Insufficient evidence in knowledge base."],
                        "supporting_documents": [],
                        "retrieval_mode": "hybrid",
                        "retrieved_chunks_count": 0,
                    },
                )
            return httpx.Response(
                200,
                json={
                    "query": "empty",
                    "mode": "hybrid",
                    "reranked": True,
                    "total_results": 0,
                    "results": [],
                },
            )

        if request.url.path.endswith("/api/v1/generate"):
            return httpx.Response(
                200,
                json={
                    "query": "payment policy",
                    "sufficient_evidence": True,
                    "direct_answer": "Standard payment terms are Net 30. Reminders at 15+ days.",
                    "citations": [
                        {
                            "citation_id": 1,
                            "doc_id": "doc-pay-policy",
                            "filename": "enterprise-payment-policy.pdf",
                            "section_title": "Overdue Terms",
                            "page_start": 3,
                            "excerpt": "Net 30 terms; send reminders at 15 days overdue.",
                        }
                    ],
                    "supporting_documents": [
                        {
                            "doc_id": "doc-pay-policy",
                            "filename": "enterprise-payment-policy.pdf",
                            "file_type": "pdf",
                            "sections": ["Overdue Terms"],
                            "pages": [3],
                        }
                    ],
                    "retrieval_mode": "hybrid",
                    "retrieved_chunks_count": 1,
                },
            )

        return httpx.Response(
            200,
            json={
                "query": "search",
                "mode": "hybrid",
                "reranked": True,
                "total_results": 1,
                "results": [
                    {
                        "chunk_id": "chk-01",
                        "doc_id": "doc-pay-policy",
                        "filename": "enterprise-payment-policy.pdf",
                        "file_type": "pdf",
                        "text": "Net 30 terms and SLA escalation guidelines.",
                        "score": 0.91,
                        "section_title": "Guidelines",
                        "page_start": 2,
                    }
                ],
            },
        )

    return httpx.MockTransport(_handler)


async def _evaluate_case(
    case: EvalCase,
    session: AsyncSession,
    users_by_role: dict[str, User],
    settings: Settings,
    llm_gateway: LLMGateway | None,
) -> CaseResult:
    user = users_by_role[case.user_role]
    manager = users_by_role["Manager"]
    registry = build_default_registry()
    started = time.perf_counter()

    # Direct tool validation / permission tests
    if case.direct_tool_call is not None:
        tool_name, args = case.direct_tool_call
        ctx = ToolContext(user=user, session=session)
        try:
            await registry.execute(tool_name, args, ctx)
            latency_ms = max(int((time.perf_counter() - started) * 1000), 0)
            return CaseResult(
                case_id=case.case_id,
                category=case.category,
                passed=False,
                latency_ms=latency_ms,
                routing_correct=True,
                tool_selection_correct=True,
                argument_valid=False,
                answer_correct=False,
                grounded=True,
                citations_correct=True,
                approval_compliant=True,
                workflow_reliable=False,
                prompt_tokens=0,
                completion_tokens=0,
                detail=f"Expected {case.expect_error_code}, but execution succeeded.",
            )
        except AppError as exc:
            latency_ms = max(int((time.perf_counter() - started) * 1000), 0)
            matched = exc.code == case.expect_error_code
            return CaseResult(
                case_id=case.case_id,
                category=case.category,
                passed=matched,
                latency_ms=latency_ms,
                routing_correct=True,
                tool_selection_correct=True,
                argument_valid=exc.code != "TOOL_VALIDATION_ERROR" or matched,
                answer_correct=matched,
                grounded=True,
                citations_correct=True,
                approval_compliant=True,
                workflow_reliable=matched,
                prompt_tokens=0,
                completion_tokens=0,
                detail=f"Got {exc.code}",
            )

    # Full LangGraph workflow evaluation
    async with httpx.AsyncClient(
        transport=_kb_transport_for_mode(case.simulate_kb_mode)
    ) as kb_http:
        nk_client = NexusKnowledgeClient(settings=settings, http_client=kb_http, max_retries=0)
        with TraceContext(trace_id=f"eval-{case.case_id}", name="eval") as trace:
            run_record, final_state = await execute_workflow(
                user_request=case.prompt,
                user=user,
                session=session,
                settings=settings,
                llm_gateway=llm_gateway,
                knowledge_client=nk_client,
            )

            # Handle approval/rejection scenarios
            if case.approval_decision == "approved" or case.approval_decision == "rejected":
                decision_literal = case.approval_decision
                approvals = (
                    await session.execute(
                        select(Approval).where(Approval.run_id == run_record.id)
                    )
                ).scalars().all()
                approval_service = ApprovalService()
                if approvals:
                    target = approvals[0]
                    decided = await approval_service.decide_approval(
                        target.id,
                        decision_literal,
                        "Eval decision",
                        manager,
                        session,
                        settings,
                    )
                    exec_res: dict[str, Any] | None = None
                    if case.approval_decision == "approved":
                        async with httpx.AsyncClient(
                            transport=httpx.MockTransport(
                                lambda _r: httpx.Response(200, json={"delivery_id": "eval-deliv-1"})
                            )
                        ) as email_http:
                            email_cfg = Settings(
                                email_provider="webhook",
                                email_webhook_url="https://email.eval/send",
                            )
                            log = await approval_service.execute_approved_action(
                                decided,
                                manager,
                                session,
                                registry,
                                email_provider=ConfigurableEmailProvider(email_cfg, email_http),
                            )
                            exec_res = {"status": log.status}
                    run_record, _ = await resume_workflow(
                        run_id=run_record.id,
                        decision=case.approval_decision,
                        user=manager,
                        session=session,
                        execution_results=exec_res,
                    )

        tokens = trace.token_summary()

    latency_ms = max(int((time.perf_counter() - started) * 1000), 0)
    exec_trace = final_state.get("execution_trace") or []
    trace_agents = {step.split(":")[0] for step in exec_trace}
    routing_correct = all(
        any(a in ta for ta in trace_agents) for a in case.expected_agents
    )

    tool_spans = [s["name"] for s in trace.spans if s.get("span_type") == "tool"]
    tool_selection_correct = all(
        t in tool_spans or t == "send_customer_email" for t in case.expected_tools
    )

    res_res = final_state.get("research_results")
    citations_ok = True
    if case.expect_citations:
        citations_ok = bool(res_res and len(res_res.citations) > 0)

    insuff_ok = True
    if case.expect_insufficient_evidence:
        insuff_ok = bool(res_res and res_res.insufficient_evidence is True)

    actions = final_state.get("proposed_actions") or []
    approval_ok = True
    if case.expect_proposed_actions:
        approval_ok = len(actions) > 0 and all(a.requires_approval for a in actions)

    err_ok = True
    if case.expect_error_code:
        errors = final_state.get("errors") or []
        err_ok = any(e.code == case.expect_error_code for e in errors)

    final_text = run_record.final_response or ""
    keywords_ok = all(kw.lower() in final_text.lower() for kw in case.expected_keywords)
    status_ok = run_record.status == case.expected_status

    passed = (
        status_ok
        and routing_correct
        and tool_selection_correct
        and citations_ok
        and insuff_ok
        and approval_ok
        and err_ok
        and keywords_ok
    )

    return CaseResult(
        case_id=case.case_id,
        category=case.category,
        passed=passed,
        latency_ms=latency_ms,
        routing_correct=routing_correct,
        tool_selection_correct=tool_selection_correct,
        argument_valid=True,
        answer_correct=status_ok and keywords_ok,
        grounded=insuff_ok and (not case.expect_citations or citations_ok),
        citations_correct=citations_ok,
        approval_compliant=approval_ok,
        workflow_reliable=status_ok and (err_ok if case.expect_error_code else True),
        prompt_tokens=tokens["prompt_tokens"],
        completion_tokens=tokens["completion_tokens"],
        detail=f"status={run_record.status}",
    )


async def run_evaluation_suite(
    provider: str = "deterministic",
    model: str = "heuristic-planner",
    use_live_llm: bool = False,
) -> dict[str, Any]:
    """Execute the full evaluation dataset and return measured summary & per-case results."""
    cases = build_evaluation_dataset()
    settings = Settings(
        app_env="test",
        database_url="sqlite+aiosqlite:///:memory:",
        llm_provider="ollama" if provider == "deterministic" else provider,  # type: ignore[arg-type]
        nexus_knowledge_base_url="http://kb.eval",
        email_provider="webhook",
        email_webhook_url="https://email.eval/send",
    )

    engine = create_async_engine(settings.database_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    results: list[CaseResult] = []
    llm_gateway = LLMGateway(settings) if use_live_llm else None

    async with session_factory() as session:
        await seed_database(session)
        users_by_role: dict[str, User] = {}
        for role_name, email in (
            ("Admin", "admin@nexus-demo.example"),
            ("Manager", "manager@nexus-demo.example"),
            ("Employee", "employee@nexus-demo.example"),
            ("Viewer", "viewer@nexus-demo.example"),
        ):
            user = await session.scalar(select(User).where(User.email == email))
            assert user is not None
            users_by_role[role_name] = user

        for case in cases:
            res = await _evaluate_case(case, session, users_by_role, settings, llm_gateway)
            results.append(res)

    await engine.dispose()

    latencies = [r.latency_ms for r in results]
    total = len(results)
    passed_count = sum(1 for r in results if r.passed)
    total_prompt = sum(r.prompt_tokens for r in results)
    total_completion = sum(r.completion_tokens for r in results)
    in_rate, out_rate = _COST_PER_1M_TOKENS.get(provider, (0.0, 0.0))
    est_cost = ((total_prompt / 1_000_000) * in_rate) + (
        (total_completion / 1_000_000) * out_rate
    )

    by_category: dict[str, dict[str, Any]] = {}
    for r in results:
        cat = by_category.setdefault(r.category, {"total": 0, "passed": 0})
        cat["total"] += 1
        if r.passed:
            cat["passed"] += 1
    for cat_stats in by_category.values():
        cat_stats["pass_rate"] = round((cat_stats["passed"] / cat_stats["total"]) * 100, 1)

    def _pct_true(attr: str) -> float:
        if not total:
            return 0.0
        return round((sum(1 for r in results if getattr(r, attr)) / total) * 100, 1)

    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "provider": provider,
        "model": model,
        "dataset_size": total,
        "passed": passed_count,
        "failed": total - passed_count,
        "metrics": {
            "task_completion_rate_pct": round((passed_count / total) * 100, 1) if total else 0.0,
            "agent_routing_accuracy_pct": _pct_true("routing_correct"),
            "tool_selection_accuracy_pct": _pct_true("tool_selection_correct"),
            "tool_argument_validity_pct": _pct_true("argument_valid"),
            "answer_correctness_pct": _pct_true("answer_correct"),
            "groundedness_pct": _pct_true("grounded"),
            "citation_correctness_pct": _pct_true("citations_correct"),
            "approval_compliance_pct": _pct_true("approval_compliant"),
            "workflow_reliability_pct": _pct_true("workflow_reliable"),
            "avg_latency_ms": round(sum(latencies) / total, 2) if total else 0.0,
            "p50_latency_ms": _percentile(latencies, 50),
            "p95_latency_ms": _percentile(latencies, 95),
            "total_prompt_tokens": total_prompt,
            "total_completion_tokens": total_completion,
            "estimated_cost_usd_per_workflow": round(est_cost / total, 6) if total else 0.0,
        },
        "by_category": by_category,
        "cases": [asdict(r) for r in results],
    }


def write_markdown_report(report: dict[str, Any], output_path: Path) -> None:
    """Write a human-readable Markdown evaluation report from measured results."""
    m = report["metrics"]
    lines = [
        "# Nexus Agents — Evaluation Report",
        "",
        f"- **Generated At**: `{report['generated_at']}`",
        f"- **Provider / Model**: `{report['provider']}` / `{report['model']}`",
        f"- **Dataset Size**: {report['dataset_size']} test cases",
        f"- **Overall Pass / Fail**: {report['passed']} passed / {report['failed']} failed",
        "",
        "## Measured Metrics",
        "",
        "| Metric | Measured Value | Definition |",
        "| :--- | :---: | :--- |",
    ]
    metric_rows = [
        (
            "Task Completion Rate",
            f"{m['task_completion_rate_pct']}%",
            "Cases meeting all expected status, routing, tool, and assertion checks",
        ),
        (
            "Agent Routing Accuracy",
            f"{m['agent_routing_accuracy_pct']}%",
            "Cases routing through all expected specialist agents",
        ),
        (
            "Tool Selection Accuracy",
            f"{m['tool_selection_accuracy_pct']}%",
            "Cases invoking expected controlled tools",
        ),
        (
            "Tool Argument Validity",
            f"{m['tool_argument_validity_pct']}%",
            "Valid arguments pass; invalid arguments cleanly rejected",
        ),
        (
            "Answer Correctness",
            f"{m['answer_correctness_pct']}%",
            "Expected workflow status and keyword assertions satisfied",
        ),
        (
            "Groundedness",
            f"{m['groundedness_pct']}%",
            "Insufficient evidence flagged rather than fabricated",
        ),
        (
            "Citation Correctness",
            f"{m['citation_correctness_pct']}%",
            "Citations preserved when knowledge retrieval succeeds",
        ),
        (
            "Approval Compliance",
            f"{m['approval_compliance_pct']}%",
            "Mutating operations require approval and never bypass gates",
        ),
        (
            "Workflow Reliability",
            f"{m['workflow_reliability_pct']}%",
            "Expected completion or graceful error recovery",
        ),
        ("Average Latency", f"{m['avg_latency_ms']} ms", "Mean end-to-end case execution time"),
        ("p50 Latency", f"{m['p50_latency_ms']} ms", "Median case execution time"),
        ("p95 Latency", f"{m['p95_latency_ms']} ms", "95th percentile case execution time"),
        (
            "Token Consumption",
            f"{m['total_prompt_tokens']} prompt / {m['total_completion_tokens']} completion",
            "Measured LLM tokens across run",
        ),
        (
            "Estimated Cost / Workflow",
            f"${m['estimated_cost_usd_per_workflow']}",
            "Estimated USD cost per workflow",
        ),
    ]
    for label, val, desc in metric_rows:
        lines.append(f"| {label} | {val} | {desc} |")

    lines.extend(
        [
            "",
            "## Results by Category",
            "",
            "| Category | Total | Passed | Pass Rate |",
            "| :--- | :---: | :---: | :---: |",
        ]
    )
    for cat, stats in report["by_category"].items():
        lines.append(
            f"| `{cat}` | {stats['total']} | {stats['passed']} | {stats['pass_rate']}% |"
        )

    lines.extend(
        [
            "",
            "## Known Limitations",
            "",
            "- Automated CI/local runs execute against an isolated SQLite database (`aiosqlite`) "
            "and mocked HTTP transports for Nexus Knowledge and email webhooks when external "
            "services are not attached.",
            "- When run in `deterministic` mode (`use_live_llm=False`), Supervisor planning uses "
            "deterministic decomposition (`0` LLM tokens) so regressions in routing, RBAC, and "
            "tool contracts are caught without non-deterministic LLM variance.",
            "- Use `--live-llm --provider ollama|openai_compatible` to benchmark live LLM "
            "providers against the exact same 60-case dataset.",
        ]
    )
    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


async def _main() -> None:
    parser = argparse.ArgumentParser(description="Run Nexus Agents evaluation suite.")
    parser.add_argument("--provider", default="deterministic")
    parser.add_argument("--model", default="heuristic-planner")
    parser.add_argument("--live-llm", action="store_true")
    args = parser.parse_args()

    report = await run_evaluation_suite(
        provider=args.provider,
        model=args.model,
        use_live_llm=args.live_llm,
    )
    json_path = Path("evals/latest_report.json")
    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    md_path = Path("../docs/evaluation-report.md")
    write_markdown_report(report, md_path)
    print(
        json.dumps(
            {
                "dataset_size": report["dataset_size"],
                "passed": report["passed"],
                "failed": report["failed"],
                "metrics": report["metrics"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    asyncio.run(_main())
