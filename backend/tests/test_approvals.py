import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.approvals.service import (
    ApprovalError,
    ApprovalExpiredError,
    ApprovalInvalidatedError,
    ApprovalService,
    DuplicateActionError,
)
from app.core.config import Settings
from app.database.models import ActionLog, AgentRun, Approval, Invoice, User
from app.database.seed import DEFAULT_DEMO_PASSWORD, seed_database
from app.graph.demo import DEMO_PROMPT
from app.graph.runner import execute_workflow, resume_workflow
from app.integrations.actions import ConfigurableEmailProvider, ConfigurableTicketProvider
from app.integrations.nexus_knowledge import NexusKnowledgeClient
from app.tools.catalog import build_default_registry


async def _login(client: AsyncClient, email: str) -> str:
    res = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": DEFAULT_DEMO_PASSWORD},
    )
    assert res.status_code == 200
    return str(res.json()["access_token"])


async def _start_interrupted_run(
    db_session: AsyncSession, requester: User
) -> tuple[AgentRun, list[Approval]]:
    def _kb_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "query": "payment policy",
                "sufficient_evidence": True,
                "direct_answer": "Net 30 terms.",
                "citations": [],
                "retrieval_mode": "hybrid",
                "retrieved_chunks_count": 1,
            },
        )

    settings = Settings(nexus_knowledge_base_url="http://kb.test")
    async with httpx.AsyncClient(transport=httpx.MockTransport(_kb_handler)) as http_client:
        nk_client = NexusKnowledgeClient(settings=settings, http_client=http_client)
        run_record, final_state = await execute_workflow(
            user_request=DEMO_PROMPT,
            user=requester,
            session=db_session,
            settings=settings,
            knowledge_client=nk_client,
        )
    assert "__interrupt__" in final_state
    approvals = (
        await db_session.execute(select(Approval).where(Approval.run_id == run_record.id))
    ).scalars().all()
    assert len(approvals) >= 1
    return run_record, list(approvals)


async def test_approval_execution_resumption_and_duplicate_prevention(
    db_session: AsyncSession,
) -> None:
    """Approving executes action via email webhook, resumes workflow, and blocks duplicates."""
    await seed_database(db_session)
    employee = await db_session.scalar(
        select(User).where(User.email == "employee@nexus-demo.example")
    )
    manager = await db_session.scalar(
        select(User).where(User.email == "manager@nexus-demo.example")
    )
    assert employee is not None and manager is not None

    run_record, approvals = await _start_interrupted_run(db_session, employee)
    target = approvals[0]

    service = ApprovalService()
    settings = Settings(
        require_separation_of_duties=True,
        email_provider="webhook",
        email_webhook_url="https://email.test/send",
    )

    # Self-approval blocked by separation of duties
    with pytest.raises(ApprovalError) as sod_exc:
        await service.decide_approval(
            target.id, "approved", "Self-approve", employee, db_session, settings
        )
    assert sod_exc.value.code == "PERMISSION_DENIED"

    # Manager approves
    approved = await service.decide_approval(
        target.id, "approved", "Verified overdue balance", manager, db_session, settings
    )
    assert approved.status == "approved"
    assert approved.decided_by_user_id == manager.id

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(200, json={"delivery_id": "deliv-123"})
        )
    ) as http_client:
        email_provider = ConfigurableEmailProvider(settings, http_client=http_client)
        action_log = await service.execute_approved_action(
            approval=approved,
            executor=manager,
            session=db_session,
            tool_registry=build_default_registry(),
            email_provider=email_provider,
        )
        assert action_log.status == "completed"
        assert action_log.result_payload is not None
        assert action_log.result_payload["delivery_id"] == "deliv-123"

        # Duplicate execution prevented by idempotency key
        with pytest.raises(DuplicateActionError):
            await service.execute_approved_action(
                approval=approved,
                executor=manager,
                session=db_session,
                tool_registry=build_default_registry(),
                email_provider=email_provider,
            )

    resumed_run, resumed_state = await resume_workflow(
        run_id=run_record.id,
        decision="approved",
        user=manager,
        session=db_session,
        execution_results={"delivery_id": "deliv-123"},
    )
    assert resumed_run.status == "completed"
    assert resumed_state is not None
    assert "human_approval:approved" in resumed_state["execution_trace"]
    assert "supervisor_finalize:completed" in resumed_state["execution_trace"]


async def test_failed_external_provider_does_not_claim_success(
    db_session: AsyncSession,
) -> None:
    """When email provider is disabled/failing, ActionLog records status='failed'."""
    await seed_database(db_session)
    employee = await db_session.scalar(
        select(User).where(User.email == "employee@nexus-demo.example")
    )
    manager = await db_session.scalar(
        select(User).where(User.email == "manager@nexus-demo.example")
    )
    assert employee is not None and manager is not None

    _, approvals = await _start_interrupted_run(db_session, employee)
    target = approvals[0]

    service = ApprovalService()
    settings = Settings(email_provider="disabled")
    approved = await service.decide_approval(
        target.id, "approved", "Proceed", manager, db_session, settings
    )
    action_log = await service.execute_approved_action(
        approval=approved,
        executor=manager,
        session=db_session,
        tool_registry=build_default_registry(),
        email_provider=ConfigurableEmailProvider(settings),
    )
    assert action_log.status == "failed"
    assert action_log.error_message is not None
    assert (
        "EMAIL_PROVIDER_NOT_CONFIGURED" in action_log.error_message
        or "disabled" in action_log.error_message
    )


async def test_payload_mutation_invalidates_approval_and_expired_rejected(
    db_session: AsyncSession,
) -> None:
    """Mutated payload invalidates approval; expired approvals raise ApprovalExpiredError."""
    await seed_database(db_session)
    employee = await db_session.scalar(
        select(User).where(User.email == "employee@nexus-demo.example")
    )
    manager = await db_session.scalar(
        select(User).where(User.email == "manager@nexus-demo.example")
    )
    assert employee is not None and manager is not None

    _, approvals = await _start_interrupted_run(db_session, employee)
    first, second = approvals[0], approvals[1]

    service = ApprovalService()
    settings = Settings()

    approved = await service.decide_approval(
        first.id, "approved", "OK", manager, db_session, settings
    )
    tampered = {**approved.proposed_parameters, "recipient_email": "attacker@evil.example"}
    with pytest.raises(ApprovalInvalidatedError):
        await service.execute_approved_action(
            approval=approved,
            executor=manager,
            session=db_session,
            tool_registry=build_default_registry(),
            payload_override=tampered,
        )
    await db_session.refresh(approved)
    assert approved.status == "invalidated"

    # Expired approval
    second.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    await db_session.commit()
    with pytest.raises(ApprovalExpiredError):
        await service.decide_approval(
            second.id, "approved", "Too late", manager, db_session, settings
        )
    await db_session.refresh(second)
    assert second.status == "expired"


async def test_ticket_and_invoice_update_approved_actions(db_session: AsyncSession) -> None:
    """Approved create_support_ticket and update_invoice_status execute cleanly."""
    await seed_database(db_session)
    employee = await db_session.scalar(
        select(User).where(User.email == "employee@nexus-demo.example")
    )
    manager = await db_session.scalar(
        select(User).where(User.email == "manager@nexus-demo.example")
    )
    invoice = await db_session.scalar(
        select(Invoice).where(Invoice.invoice_number == "INV-2026-001")
    )
    assert employee is not None and manager is not None and invoice is not None

    run_record = AgentRun(
        id=uuid.uuid4(),
        user_id=employee.id,
        user_request="Create ticket and move invoice to collection",
        status="awaiting_approval",
        correlation_id="corr-tkt",
    )
    db_session.add(run_record)
    await db_session.flush()

    tkt_approval = Approval(
        run_id=run_record.id,
        requested_by_user_id=employee.id,
        tool_name="create_support_ticket",
        proposed_parameters={
            "title": "Overdue INV-2026-001 escalation",
            "description": "Invoice is 15 days overdue.",
            "priority": "high",
        },
        action_summary="Create escalation ticket",
        impact_level="medium",
        idempotency_key=f"idem-tkt-{uuid.uuid4()}",
        status="pending",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    inv_approval = Approval(
        run_id=run_record.id,
        requested_by_user_id=employee.id,
        tool_name="update_invoice_status",
        proposed_parameters={
            "invoice_id": str(invoice.id),
            "new_status": "in_collection",
            "reason": "Escalated after 15 days overdue",
        },
        action_summary="Move INV-2026-001 to in_collection",
        impact_level="high",
        idempotency_key=f"idem-inv-{uuid.uuid4()}",
        status="pending",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    db_session.add_all([tkt_approval, inv_approval])
    await db_session.commit()

    service = ApprovalService()
    settings = Settings(ticket_provider="webhook", ticket_webhook_url="https://tickets.test/api")

    tkt_approved = await service.decide_approval(
        tkt_approval.id, "approved", "OK", manager, db_session, settings
    )
    inv_approved = await service.decide_approval(
        inv_approval.id, "approved", "OK", manager, db_session, settings
    )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(201, json={"ticket_id": "TKT-9001"})
        )
    ) as http_client:
        tkt_log = await service.execute_approved_action(
            tkt_approved,
            manager,
            db_session,
            build_default_registry(),
            ticket_provider=ConfigurableTicketProvider(settings, http_client=http_client),
        )
        assert tkt_log.status == "completed"
        assert tkt_log.result_payload is not None
        assert tkt_log.result_payload["ticket_id"] == "TKT-9001"

    inv_log = await service.execute_approved_action(
        inv_approved, manager, db_session, build_default_registry()
    )
    assert inv_log.status == "completed"
    await db_session.refresh(invoice)
    assert invoice.status == "in_collection"


async def test_approval_api_reject_cancel_and_permission_denial(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """API enforces RBAC on decisions, supports rejection/resumption and cancellation."""
    await seed_database(db_session)
    employee = await db_session.scalar(
        select(User).where(User.email == "employee@nexus-demo.example")
    )
    assert employee is not None

    run_record, approvals = await _start_interrupted_run(db_session, employee)
    first, second = approvals[0], approvals[1]

    emp_token = await _login(client, "employee@nexus-demo.example")
    mgr_token = await _login(client, "manager@nexus-demo.example")

    # Employee cannot approve or reject (403)
    denied = await client.post(
        f"/api/v1/approvals/{first.id}/decision",
        headers={"Authorization": f"Bearer {emp_token}"},
        json={"decision": "approved", "reason": "Unauthorized"},
    )
    assert denied.status_code == 403

    # Manager rejects first approval -> resumes workflow as rejected
    rej_res = await client.post(
        f"/api/v1/approvals/{first.id}/decision",
        headers={"Authorization": f"Bearer {mgr_token}"},
        json={"decision": "rejected", "reason": "Customer already paid"},
    )
    assert rej_res.status_code == 200
    assert rej_res.json()["approval"]["status"] == "rejected"
    assert rej_res.json()["workflow_status"] == "rejected"

    # Employee cancels second pending approval
    cancel_res = await client.post(
        f"/api/v1/approvals/{second.id}/cancel",
        headers={"Authorization": f"Bearer {emp_token}"},
        json={"reason": "No longer needed"},
    )
    assert cancel_res.status_code == 200
    assert cancel_res.json()["approval"]["status"] == "cancelled"
    assert cancel_res.json()["workflow_status"] == "cancelled"

    # No ActionLog created for rejected/cancelled approvals
    logs = (await db_session.execute(select(ActionLog))).scalars().all()
    assert len(logs) == 0
