import asyncio
import uuid
from decimal import Decimal

import httpx
import pytest
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.database.models import AuditLog, User
from app.database.seed import seed_database
from app.integrations.nexus_knowledge import NexusKnowledgeClient
from app.security.rbac import Permission
from app.tools.base import (
    ToolApprovalRequiredError,
    ToolContext,
    ToolDefinition,
    ToolExecutionError,
    ToolNotFoundError,
    ToolOutputValidationError,
    ToolPermissionError,
    ToolTimeoutError,
    ToolValidationError,
)
from app.tools.catalog import build_default_registry
from app.tools.registry import ToolRegistry


async def _get_user(db_session: AsyncSession, email: str) -> User:
    user = await db_session.scalar(select(User).where(User.email == email))
    assert user is not None
    return user


async def test_valid_database_reporting_and_draft_tools(db_session: AsyncSession) -> None:
    """Authorized user can execute DB, reporting, and draft_email tools and audit logs record."""
    await seed_database(db_session)
    employee = await _get_user(db_session, "employee@nexus-demo.example")
    registry = build_default_registry()
    ctx = ToolContext(user=employee, session=db_session)

    # 1. get_customer_details
    cust_res = await registry.execute(
        "get_customer_details", {"customer_code": "CUST-1001"}, ctx
    )
    assert cust_res.model_dump()["found"] is True
    customer_id = cust_res.model_dump()["customer"]["id"]

    # 2. get_overdue_invoices
    overdue_res = await registry.execute("get_overdue_invoices", {"limit": 10}, ctx)
    overdue_data = overdue_res.model_dump()
    assert overdue_data["count"] == 2
    assert overdue_data["total_overdue_amount"] == Decimal("33250.50")

    # 3. get_invoice_summary
    inv_res = await registry.execute(
        "get_invoice_summary", {"invoice_number": "INV-2026-001"}, ctx
    )
    inv_data = inv_res.model_dump()
    assert inv_data["found"] is True
    assert inv_data["paid_amount"] == Decimal("5000.00")
    assert inv_data["remaining_amount"] == Decimal("13500.00")

    # 4. calculate_outstanding_amount
    calc_res = await registry.execute(
        "calculate_outstanding_amount", {"customer_id": customer_id}, ctx
    )
    calc_data = calc_res.model_dump()
    assert calc_data["total_billed"] == Decimal("27700.00")
    assert calc_data["total_paid"] == Decimal("5000.00")
    assert calc_data["outstanding_amount"] == Decimal("22700.00")

    # 5. generate_structured_report (deterministic fallback when llm_gateway=None)
    report_res = await registry.execute(
        "generate_structured_report",
        {
            "title": "Overdue Summary",
            "objective": "Summarize Acme overdue balance",
            "findings": ["INV-2026-001 has $13,500.00 remaining."],
            "metrics": {"outstanding": "22700.00"},
        },
        ctx,
    )
    assert report_res.model_dump()["title"] == "Overdue Summary"

    # 6. draft_email
    draft_res = await registry.execute(
        "draft_email",
        {
            "recipient_email": "ap@acme-logistics.example",
            "subject": "Invoice Reminder",
            "body": "Please review overdue invoice INV-2026-001.",
        },
        ctx,
    )
    assert draft_res.model_dump()["status"] == "drafted"

    # Verify audit logs recorded all 6 executions
    logs = (
        await db_session.execute(
            select(AuditLog).where(AuditLog.event_type == "tool_executed")
        )
    ).scalars().all()
    assert len(logs) == 6


async def test_knowledge_tools_preserve_citations_and_flag_gaps(
    db_session: AsyncSession,
) -> None:
    """Knowledge tools query Nexus Knowledge and preserve citations / insufficient_evidence."""
    await seed_database(db_session)
    viewer = await _get_user(db_session, "viewer@nexus-demo.example")
    registry = build_default_registry()

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/api/v1/generate"):
            return httpx.Response(
                200,
                json={
                    "query": "Company policy regarding: collections",
                    "sufficient_evidence": True,
                    "direct_answer": "Collections start at 15 days overdue.",
                    "citations": [
                        {
                            "citation_id": 1,
                            "doc_id": "doc-policy-1",
                            "filename": "ar-collection-policy.pdf",
                            "section_title": "Collections",
                            "page_start": 2,
                            "excerpt": "Send reminder at 15 days overdue.",
                        }
                    ],
                    "supporting_documents": [
                        {
                            "doc_id": "doc-policy-1",
                            "filename": "ar-collection-policy.pdf",
                            "file_type": "pdf",
                            "sections": ["Collections"],
                            "pages": [2],
                        }
                    ],
                    "retrieval_mode": "hybrid",
                    "retrieved_chunks_count": 1,
                },
            )
        return httpx.Response(
            200,
            json={
                "query": "overdue invoice policy",
                "mode": "hybrid",
                "reranked": True,
                "total_results": 1,
                "results": [
                    {
                        "chunk_id": "chk-1",
                        "doc_id": "doc-policy-1",
                        "filename": "ar-collection-policy.pdf",
                        "file_type": "pdf",
                        "text": "Send reminder at 15 days overdue.",
                        "score": 0.91,
                        "section_title": "Collections",
                        "page_start": 2,
                    }
                ],
            },
        )

    settings = Settings(
        nexus_knowledge_base_url="http://knowledge.test",
        knowledge_min_relevance_score=0.35,
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as http_client:
        nk_client = NexusKnowledgeClient(settings=settings, http_client=http_client)
        ctx = ToolContext(user=viewer, session=db_session, knowledge_client=nk_client)

        doc_res = await registry.execute(
            "search_company_documents", {"query": "overdue invoice policy"}, ctx
        )
        doc_data = doc_res.model_dump()
        assert doc_data["insufficient_evidence"] is False
        assert doc_data["results"][0]["doc_id"] == "doc-policy-1"

        policy_res = await registry.execute(
            "get_company_policy", {"policy_topic": "collections"}, ctx
        )
        assert policy_res.model_dump()["citations"][0]["doc_id"] == "doc-policy-1"


async def test_tool_invalid_arguments_and_unknown_tool(db_session: AsyncSession) -> None:
    """Invalid arguments raise ToolValidationError and unknown tools raise ToolNotFoundError."""
    await seed_database(db_session)
    employee = await _get_user(db_session, "employee@nexus-demo.example")
    registry = build_default_registry()
    ctx = ToolContext(user=employee, session=db_session)

    with pytest.raises(ToolNotFoundError):
        await registry.execute("drop_all_tables", {}, ctx)

    with pytest.raises(ToolValidationError):
        await registry.execute("get_overdue_invoices", {"limit": 5000}, ctx)


async def test_tool_missing_permissions_denied_and_audited(db_session: AsyncSession) -> None:
    """Viewer lacks workflows:run and is denied draft_email with an access_denied audit log."""
    await seed_database(db_session)
    viewer = await _get_user(db_session, "viewer@nexus-demo.example")
    registry = build_default_registry()
    ctx = ToolContext(user=viewer, session=db_session)

    with pytest.raises(ToolPermissionError):
        await registry.execute(
            "draft_email",
            {
                "recipient_email": "ap@acme.example",
                "subject": "Test",
                "body": "Hello world",
            },
            ctx,
        )

    denied = (
        await db_session.execute(
            select(AuditLog).where(
                AuditLog.event_type == "access_denied",
                AuditLog.resource_id == "draft_email",
            )
        )
    ).scalars().all()
    assert len(denied) == 1


async def test_tool_timeout_malformed_output_approval_and_db_failure(
    db_session: AsyncSession,
) -> None:
    """Registry enforces timeouts, output schema validation, approval gates, and DB errors."""
    await seed_database(db_session)
    admin = await _get_user(db_session, "admin@nexus-demo.example")
    registry = ToolRegistry()

    class _SimpleIn(BaseModel):
        value: str

    class _StrictOut(BaseModel):
        count: int

    async def _slow_handler(_args: _SimpleIn, _ctx: ToolContext) -> dict:
        await asyncio.sleep(0.2)
        return {"count": 1}

    async def _malformed_handler(_args: _SimpleIn, _ctx: ToolContext) -> dict:
        return {"count": "not-an-integer"}

    async def _db_fail_handler(_args: _SimpleIn, _ctx: ToolContext) -> dict:
        raise SQLAlchemyError("connection lost")

    async def _ok_handler(_args: _SimpleIn, _ctx: ToolContext) -> dict:
        return {"count": 42}

    registry.register(
        ToolDefinition(
            name="slow_tool",
            description="Times out",
            category="test",
            input_schema=_SimpleIn,
            output_schema=_StrictOut,
            required_permissions=(Permission.RECORDS_READ,),
            requires_approval=False,
            timeout_seconds=0.05,
            handler=_slow_handler,
        )
    )
    registry.register(
        ToolDefinition(
            name="malformed_tool",
            description="Returns invalid output",
            category="test",
            input_schema=_SimpleIn,
            output_schema=_StrictOut,
            required_permissions=(Permission.RECORDS_READ,),
            requires_approval=False,
            timeout_seconds=5.0,
            handler=_malformed_handler,
        )
    )
    registry.register(
        ToolDefinition(
            name="db_fail_tool",
            description="Simulates DB failure",
            category="test",
            input_schema=_SimpleIn,
            output_schema=_StrictOut,
            required_permissions=(Permission.RECORDS_READ,),
            requires_approval=False,
            timeout_seconds=5.0,
            handler=_db_fail_handler,
        )
    )
    registry.register(
        ToolDefinition(
            name="gated_tool",
            description="Requires approval",
            category="action",
            input_schema=_SimpleIn,
            output_schema=_StrictOut,
            required_permissions=(Permission.ACTIONS_EXECUTE,),
            requires_approval=True,
            timeout_seconds=5.0,
            handler=_ok_handler,
        )
    )

    ctx = ToolContext(user=admin, session=db_session, approval_granted=False)

    with pytest.raises(ToolTimeoutError):
        await registry.execute("slow_tool", {"value": "x"}, ctx)

    with pytest.raises(ToolOutputValidationError):
        await registry.execute("malformed_tool", {"value": "x"}, ctx)

    with pytest.raises(ToolExecutionError):
        await registry.execute("db_fail_tool", {"value": "x"}, ctx)

    with pytest.raises(ToolApprovalRequiredError):
        await registry.execute("gated_tool", {"value": "x"}, ctx)

    approved_ctx = ToolContext(
        user=admin, session=db_session, approval_granted=True, run_id=uuid.uuid4()
    )
    # Remove run_id FK constraint issue on SQLite when run doesn't exist
    approved_ctx.run_id = None
    ok_res = await registry.execute("gated_tool", {"value": "x"}, approved_ctx)
    assert ok_res.model_dump()["count"] == 42
