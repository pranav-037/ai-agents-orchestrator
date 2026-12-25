import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.database.models import User
from app.database.seed import seed_database
from app.graph.runner import execute_workflow
from app.integrations.nexus_knowledge import (
    GenerationRequest,
    KnowledgeAuthenticationError,
    KnowledgePermissionError,
    KnowledgeServiceUnavailableError,
    MetadataFilter,
    NexusKnowledgeClient,
    RetrievalQuery,
)


async def test_nexus_knowledge_retrieve_and_generate_contract() -> None:
    """Client sends X-API-Key, Bearer token, and parses real /retrieve and /generate payloads."""

    def _handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-API-Key"] == "nk-secret-key"
        assert request.headers["Authorization"] == "Bearer user-scoped-jwt"
        assert request.headers["X-User-Role"] == "Employee"

        if request.url.path == "/api/v1/retrieve":
            return httpx.Response(
                200,
                json={
                    "query": "payment terms",
                    "mode": "hybrid",
                    "reranked": True,
                    "total_results": 1,
                    "results": [
                        {
                            "chunk_id": "c-10",
                            "doc_id": "doc-fin-01",
                            "filename": "finance-handbook.pdf",
                            "file_type": "pdf",
                            "text": "Invoices are due Net 30.",
                            "score": 0.88,
                            "rerank_score": 0.93,
                            "section_title": "Billing Terms",
                            "section_path": ["Finance", "Billing Terms"],
                            "page_start": 4,
                            "page_end": 4,
                            "ocr_used": False,
                        }
                    ],
                },
            )
        return httpx.Response(
            200,
            json={
                "query": "payment terms",
                "sufficient_evidence": True,
                "direct_answer": "Standard payment terms are Net 30.",
                "citations": [
                    {
                        "citation_id": 1,
                        "doc_id": "doc-fin-01",
                        "filename": "finance-handbook.pdf",
                        "section_title": "Billing Terms",
                        "page_start": 4,
                        "excerpt": "Invoices are due Net 30.",
                    }
                ],
                "supporting_documents": [
                    {
                        "doc_id": "doc-fin-01",
                        "filename": "finance-handbook.pdf",
                        "file_type": "pdf",
                        "sections": ["Billing Terms"],
                        "pages": [4],
                    }
                ],
                "retrieval_mode": "hybrid",
                "retrieved_chunks_count": 1,
            },
        )

    settings = Settings(
        nexus_knowledge_base_url="https://nk.test",
        nexus_knowledge_api_key="nk-secret-key",
        knowledge_min_relevance_score=0.35,
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as http_client:
        client = NexusKnowledgeClient(settings=settings, http_client=http_client)

        ret = await client.retrieve(
            RetrievalQuery(query="payment terms", filters=MetadataFilter(file_types=["pdf"])),
            bearer_token="user-scoped-jwt",
            user_role="Employee",
        )
        assert ret.insufficient_evidence is False
        assert ret.results[0].doc_id == "doc-fin-01"
        assert ret.results[0].page_start == 4

        gen = await client.generate(
            GenerationRequest(query="payment terms"),
            bearer_token="user-scoped-jwt",
            user_role="Employee",
        )
        assert gen.sufficient_evidence is True
        assert gen.citations[0].filename == "finance-handbook.pdf"


async def test_nexus_knowledge_auth_permission_and_missing_docs() -> None:
    """Client maps 401 -> AuthError, 403 -> PermissionError, 503 -> Unavailable, empty -> gap."""
    settings = Settings(nexus_knowledge_base_url="https://nk.test", nexus_knowledge_api_key="bad")

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _r: httpx.Response(401, json={"detail": "bad key"}))
    ) as http_client:
        client = NexusKnowledgeClient(settings=settings, http_client=http_client, max_retries=0)
        with pytest.raises(KnowledgeAuthenticationError):
            await client.retrieve(RetrievalQuery(query="test"))

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _r: httpx.Response(403, json={"detail": "denied"}))
    ) as http_client:
        client = NexusKnowledgeClient(settings=settings, http_client=http_client, max_retries=0)
        with pytest.raises(KnowledgePermissionError):
            await client.generate(GenerationRequest(query="restricted"))

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _r: httpx.Response(503, json={"detail": "down"}))
    ) as http_client:
        client = NexusKnowledgeClient(settings=settings, http_client=http_client, max_retries=1)
        with pytest.raises(KnowledgeServiceUnavailableError):
            await client.retrieve(RetrievalQuery(query="test"))

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(
                200,
                json={
                    "query": "missing doc",
                    "mode": "hybrid",
                    "reranked": True,
                    "total_results": 0,
                    "results": [],
                },
            )
        )
    ) as http_client:
        client = NexusKnowledgeClient(settings=settings, http_client=http_client)
        res = await client.retrieve(RetrievalQuery(query="missing doc"))
        assert res.insufficient_evidence is True
        assert res.total_results == 0


async def test_combined_database_and_rag_insufficient_evidence_report(
    db_session: AsyncSession,
) -> None:
    """Combined DB + RAG workflow distinguishes verified DB facts from insufficient doc evidence."""
    await seed_database(db_session)
    employee = await db_session.scalar(
        select(User).where(User.email == "employee@nexus-demo.example")
    )
    assert employee is not None

    def _insufficient_kb(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "query": "Company policy regarding: payment policy",
                "sufficient_evidence": False,
                "direct_answer": "No matching policy document was found.",
                "citations": [],
                "warnings": ["No documents matched the user's ACL scope."],
                "supporting_documents": [],
                "retrieval_mode": "hybrid",
                "retrieved_chunks_count": 0,
            },
        )

    settings = Settings(nexus_knowledge_base_url="https://nk.test")
    async with httpx.AsyncClient(transport=httpx.MockTransport(_insufficient_kb)) as http_client:
        nk_client = NexusKnowledgeClient(settings=settings, http_client=http_client)
        run_record, final_state = await execute_workflow(
            user_request=(
                "Find all overdue invoices, retrieve the company payment policy, "
                "and generate a report"
            ),
            user=employee,
            session=db_session,
            settings=settings,
            knowledge_client=nk_client,
        )

    assert run_record.status == "completed"
    report = final_state["report_data"]
    assert report is not None
    headings = [s["heading"] for s in report.sections]
    assert "Verified Database Facts (PostgreSQL)" in headings
    assert "Document-Derived Evidence (Nexus Knowledge)" in headings
    assert len(report.limitations) >= 1
    assert any("ACL" in lim or "Insufficient" in lim for lim in report.limitations)
