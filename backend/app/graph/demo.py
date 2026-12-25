import asyncio
import json

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.approvals.service import ApprovalService
from app.core.config import Settings
from app.database.models import Approval, Base, User
from app.database.seed import seed_database
from app.graph.runner import execute_workflow, resume_workflow
from app.integrations.actions import ConfigurableEmailProvider
from app.integrations.nexus_knowledge import NexusKnowledgeClient
from app.observability.tracing import TraceContext
from app.tools.catalog import build_default_registry

DEMO_PROMPT = (
    "Find overdue invoices, identify the five customers with the highest outstanding balances, "
    "retrieve the payment follow-up policy, generate a report and draft reminder emails."
)


async def run_demo() -> None:
    """Run the full 10-step end-to-end Nexus Agents portfolio demonstration."""
    settings = Settings(
        app_env="development",
        database_url="sqlite+aiosqlite:///:memory:",
        nexus_knowledge_base_url="http://knowledge.demo",
        email_provider="webhook",
        email_webhook_url="https://email.demo/send",
    )
    engine = create_async_engine(settings.database_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    def _knowledge_transport(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/api/v1/generate"):
            return httpx.Response(
                200,
                json={
                    "query": "Company policy regarding: payment follow-up policy",
                    "sufficient_evidence": True,
                    "direct_answer": (
                        "Standard payment terms are Net 30. Send polite payment follow-up "
                        "reminders at 15+ days overdue and escalate at 30+ days."
                    ),
                    "step_by_step_instructions": [
                        "Send payment reminder at 15 days overdue.",
                        "Escalate to collections at 30 days overdue.",
                    ],
                    "citations": [
                        {
                            "citation_id": 1,
                            "doc_id": "doc-payment-policy",
                            "filename": "enterprise-payment-policy.pdf",
                            "section_title": "Overdue Follow-Up",
                            "section_path": ["Finance", "Overdue Follow-Up"],
                            "page_start": 3,
                            "page_end": 3,
                            "excerpt": (
                                "Invoices are Net 30. Send polite payment reminders "
                                "at 15 days overdue."
                            ),
                        }
                    ],
                    "warnings": [],
                    "supporting_documents": [
                        {
                            "doc_id": "doc-payment-policy",
                            "filename": "enterprise-payment-policy.pdf",
                            "file_type": "pdf",
                            "sections": ["Overdue Follow-Up"],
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
                "query": "payment follow-up policy",
                "mode": "hybrid",
                "reranked": True,
                "total_results": 1,
                "results": [
                    {
                        "chunk_id": "pol-pay-01",
                        "doc_id": "doc-payment-policy",
                        "filename": "enterprise-payment-policy.pdf",
                        "file_type": "pdf",
                        "text": (
                            "Invoices are Net 30. Send polite payment reminders at 15 days overdue."
                        ),
                        "score": 0.94,
                        "section_title": "Overdue Follow-Up",
                        "page_start": 3,
                        "page_end": 3,
                    }
                ],
            },
        )

    def _email_transport(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"delivery_id": "demo-email-001"})

    async with (
        session_factory() as session,
        httpx.AsyncClient(transport=httpx.MockTransport(_knowledge_transport)) as kb_http,
        httpx.AsyncClient(transport=httpx.MockTransport(_email_transport)) as email_http,
    ):
        await seed_database(session)
        employee = await session.scalar(
            select(User).where(User.email == "employee@nexus-demo.example")
        )
        manager = await session.scalar(
            select(User).where(User.email == "manager@nexus-demo.example")
        )
        assert employee is not None and manager is not None

        nk_client = NexusKnowledgeClient(settings=settings, http_client=kb_http)
        with TraceContext(trace_id="portfolio-demo", name="nexus_agents_demo") as trace:
            # Steps 1-6: Plan, route, DB + Research in parallel, Report, Action draft + interrupt
            run_record, paused_state = await execute_workflow(
                user_request=DEMO_PROMPT,
                user=employee,
                session=session,
                settings=settings,
                knowledge_client=nk_client,
            )

            # Steps 7-9: Human approval -> Controlled execution -> Resume final response
            approvals = (
                await session.execute(select(Approval).where(Approval.run_id == run_record.id))
            ).scalars().all()
            approval_service = ApprovalService()
            executed_logs = []
            for item in approvals:
                approved = await approval_service.decide_approval(
                    approval_id=item.id,
                    decision="approved",
                    reason="Verified overdue balance and Net 30 follow-up policy.",
                    approver=manager,
                    session=session,
                    settings=settings,
                )
                log = await approval_service.execute_approved_action(
                    approval=approved,
                    executor=manager,
                    session=session,
                    tool_registry=build_default_registry(),
                    email_provider=ConfigurableEmailProvider(settings, http_client=email_http),
                )
                executed_logs.append(
                    {
                        "action_log_id": str(log.id),
                        "tool_name": log.tool_name,
                        "status": log.status,
                        "result_payload": log.result_payload,
                    }
                )

            resumed_run, resumed_state = await resume_workflow(
                run_id=run_record.id,
                decision="approved",
                user=manager,
                session=session,
                execution_results={"executed_count": len(executed_logs), "actions": executed_logs},
            )

        db_res = paused_state.get("database_results")
        res_res = paused_state.get("research_results")
        rep_res = paused_state.get("report_data")
        plan = paused_state.get("task_plan")

        output = {
            "1_task_decomposition": plan.model_dump(mode="json") if plan else None,
            "2_3_4_paused_trace": paused_state.get("execution_trace"),
            "3_database_top_customers": db_res.top_customers if db_res is not None else [],
            "4_research_citations_count": len(res_res.citations) if res_res is not None else 0,
            "5_report_title": rep_res.title if rep_res is not None else None,
            "6_proposed_actions_count": len(paused_state.get("proposed_actions") or []),
            "7_8_controlled_execution_logs": executed_logs,
            "9_final_workflow_status": resumed_run.status,
            "9_final_response": resumed_run.final_response,
            "10_resumed_trace": resumed_state.get("execution_trace") if resumed_state else [],
            "10_observability_spans_count": len(trace.spans),
            "10_total_duration_ms": trace.total_duration_ms,
        }
        print(json.dumps(output, indent=2, default=str))

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(run_demo())
