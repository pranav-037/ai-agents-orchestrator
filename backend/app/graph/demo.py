import asyncio
import json

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.database.models import Base, User
from app.database.seed import seed_database
from app.graph.runner import execute_workflow
from app.integrations.nexus_knowledge import NexusKnowledgeClient

DEMO_PROMPT = (
    "Find all overdue invoices, identify the top five customers by outstanding amount, "
    "retrieve the company payment policy, generate a report and draft payment reminders."
)


async def run_demo() -> None:
    """Run an end-to-end backend demonstration against an isolated SQLite database."""
    settings = Settings(
        app_env="development",
        database_url="sqlite+aiosqlite:///:memory:",
        nexus_knowledge_base_url="http://knowledge.demo",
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
                    "query": "Company policy regarding: payment policy",
                    "sufficient_evidence": True,
                    "direct_answer": (
                        "Standard payment terms are Net 30. Reminders are sent at 15+ days overdue."
                    ),
                    "step_by_step_instructions": ["Send payment reminder at 15 days overdue."],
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
                "query": "payment policy",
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

    async with (
        session_factory() as session,
        httpx.AsyncClient(transport=httpx.MockTransport(_knowledge_transport)) as http_client,
    ):
        await seed_database(session)
        employee = await session.scalar(
            select(User).where(User.email == "employee@nexus-demo.example")
        )
        assert employee is not None

        nk_client = NexusKnowledgeClient(settings=settings, http_client=http_client)
        run_record, final_state = await execute_workflow(
            user_request=DEMO_PROMPT,
            user=employee,
            session=session,
            settings=settings,
            knowledge_client=nk_client,
        )

        db_res = final_state.get("database_results")
        res_res = final_state.get("research_results")
        rep_res = final_state.get("report_data")
        output = {
            "run_id": str(run_record.id),
            "status": run_record.status,
            "approval_status": final_state.get("approval_status"),
            "execution_trace": final_state.get("execution_trace"),
            "top_customers": db_res.top_customers if db_res is not None else [],
            "citations_count": len(res_res.citations) if res_res is not None else 0,
            "report_title": rep_res.title if rep_res is not None else None,
            "proposed_actions_count": len(final_state.get("proposed_actions") or []),
            "final_response": run_record.final_response,
        }
        print(json.dumps(output, indent=2, default=str))

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(run_demo())
