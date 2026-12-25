import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.approvals.service import ApprovalNotFoundError, ApprovalService
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.database.models import ActionLog, Approval, User
from app.database.session import get_db_session
from app.graph.runner import resume_workflow
from app.integrations.actions import ConfigurableEmailProvider, ConfigurableTicketProvider
from app.schemas.approvals import (
    ActionLogSummary,
    ApprovalCancelRequest,
    ApprovalDecisionRequest,
    ApprovalDecisionResponse,
    ApprovalSummary,
)
from app.security.dependencies import get_current_user, require_permission
from app.security.rbac import Permission, get_permissions_for_role
from app.tools.catalog import build_default_registry

router = APIRouter(prefix="/approvals", tags=["approvals"])


def get_approval_service() -> ApprovalService:
    return ApprovalService()


@router.get("", response_model=list[ApprovalSummary], summary="List approval requests")
async def list_approvals(
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    run_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[ApprovalSummary]:
    """List approval requests. Approvers see all; Employees see their own requests."""
    role_name = current_user.role.name if current_user.role else ""
    perms = get_permissions_for_role(
        role_name, current_user.role.permissions if current_user.role else []
    )

    stmt = select(Approval).order_by(Approval.created_at.desc())
    if Permission.ACTIONS_APPROVE.value not in perms:
        stmt = stmt.where(Approval.requested_by_user_id == current_user.id)
    if status_filter:
        stmt = stmt.where(Approval.status == status_filter)
    if run_id:
        stmt = stmt.where(Approval.run_id == run_id)

    rows = (await session.execute(stmt.offset(offset).limit(limit))).scalars().all()
    return [ApprovalSummary.model_validate(r) for r in rows]


@router.get(
    "/actions/logs",
    response_model=list[ActionLogSummary],
    summary="List action execution logs",
)
async def list_action_logs(
    _user: Annotated[User, Depends(require_permission(Permission.AUDIT_READ))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    run_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[ActionLogSummary]:
    """List executed action logs. Requires 'audit:read'."""
    stmt = select(ActionLog).order_by(ActionLog.executed_at.desc())
    if run_id:
        stmt = stmt.where(ActionLog.run_id == run_id)
    rows = (await session.execute(stmt.offset(offset).limit(limit))).scalars().all()
    return [ActionLogSummary.model_validate(r) for r in rows]


@router.get("/{approval_id}", response_model=ApprovalSummary, summary="Get approval details")
async def get_approval(
    approval_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ApprovalSummary:
    """Retrieve a single approval request."""
    approval = await session.scalar(select(Approval).where(Approval.id == approval_id))
    if approval is None:
        raise ApprovalNotFoundError(approval_id)

    role_name = current_user.role.name if current_user.role else ""
    perms = get_permissions_for_role(
        role_name, current_user.role.permissions if current_user.role else []
    )
    if (
        Permission.ACTIONS_APPROVE.value not in perms
        and approval.requested_by_user_id != current_user.id
    ):
        raise AppError(
            code="PERMISSION_DENIED",
            message="You are not authorized to view this approval request.",
            status_code=403,
        )
    return ApprovalSummary.model_validate(approval)


@router.post(
    "/{approval_id}/decision",
    response_model=ApprovalDecisionResponse,
    summary="Approve or reject a proposed action and resume workflow",
)
async def decide_approval(
    approval_id: uuid.UUID,
    payload: ApprovalDecisionRequest,
    approver: Annotated[User, Depends(require_permission(Permission.ACTIONS_APPROVE))],
    settings: Annotated[Settings, Depends(get_settings)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    service: Annotated[ApprovalService, Depends(get_approval_service)],
) -> ApprovalDecisionResponse:
    """Approve or reject a pending action, execute if approved, and resume LangGraph."""
    approval = await service.decide_approval(
        approval_id=approval_id,
        decision=payload.decision,
        reason=payload.reason,
        approver=approver,
        session=session,
        settings=settings,
    )

    action_log: ActionLog | None = None
    exec_results: dict | None = None
    if approval.status == "approved":
        registry = build_default_registry()
        action_log = await service.execute_approved_action(
            approval=approval,
            executor=approver,
            session=session,
            tool_registry=registry,
            email_provider=ConfigurableEmailProvider(settings),
            ticket_provider=ConfigurableTicketProvider(settings),
        )
        exec_results = {
            "action_log_id": str(action_log.id),
            "tool_name": action_log.tool_name,
            "status": action_log.status,
            "result_payload": action_log.result_payload,
            "error_message": action_log.error_message,
        }

    run_record, _ = await resume_workflow(
        run_id=approval.run_id,
        decision=approval.status,
        user=approver,
        session=session,
        execution_results=exec_results,
    )

    return ApprovalDecisionResponse(
        approval=ApprovalSummary.model_validate(approval),
        action_log=ActionLogSummary.model_validate(action_log) if action_log else None,
        workflow_status=run_record.status,
        final_response=run_record.final_response,
    )


@router.post(
    "/{approval_id}/cancel",
    response_model=ApprovalDecisionResponse,
    summary="Cancel a pending approval request",
)
async def cancel_approval(
    approval_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    service: Annotated[ApprovalService, Depends(get_approval_service)],
    payload: ApprovalCancelRequest | None = None,
) -> ApprovalDecisionResponse:
    """Cancel a pending approval request and mark the interrupted workflow cancelled."""
    approval = await service.cancel_approval(
        approval_id=approval_id,
        actor=current_user,
        session=session,
        reason=payload.reason if payload else None,
    )
    run_record, _ = await resume_workflow(
        run_id=approval.run_id,
        decision="cancelled",
        user=current_user,
        session=session,
        execution_results=None,
    )
    return ApprovalDecisionResponse(
        approval=ApprovalSummary.model_validate(approval),
        action_log=None,
        workflow_status=run_record.status,
        final_response=run_record.final_response,
    )
