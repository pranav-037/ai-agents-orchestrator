import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.database.models import ActionLog, AgentRun, Approval, AuditLog, User
from app.integrations.actions import EmailProvider, TicketProvider
from app.observability.logging import get_correlation_id, get_logger
from app.security.rbac import Permission, get_permissions_for_role
from app.tools.base import ToolContext
from app.tools.registry import ToolRegistry

logger = get_logger(__name__)


class ApprovalError(AppError):
    """Base error for approval and action execution workflows."""


class ApprovalNotFoundError(ApprovalError):
    def __init__(self, approval_id: uuid.UUID) -> None:
        super().__init__(
            code="APPROVAL_NOT_FOUND",
            message=f"Approval '{approval_id}' was not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )


class ApprovalExpiredError(ApprovalError):
    def __init__(self, approval_id: uuid.UUID) -> None:
        super().__init__(
            code="APPROVAL_EXPIRED",
            message=f"Approval '{approval_id}' has expired and cannot be executed.",
            status_code=status.HTTP_410_GONE,
        )


class ApprovalInvalidatedError(ApprovalError):
    def __init__(self, approval_id: uuid.UUID) -> None:
        super().__init__(
            code="APPROVAL_INVALIDATED",
            message=(
                f"Approval '{approval_id}' was invalidated because the action payload "
                "changed after approval. A new approval is required."
            ),
            status_code=status.HTTP_409_CONFLICT,
        )


class DuplicateActionError(ApprovalError):
    def __init__(self, idempotency_key: str) -> None:
        super().__init__(
            code="DUPLICATE_ACTION",
            message=f"Action with idempotency key '{idempotency_key}' was already completed.",
            status_code=status.HTTP_409_CONFLICT,
        )


def compute_payload_hash(parameters: dict[str, Any]) -> str:
    """Return a deterministic SHA-256 hash of an action payload."""
    canonical = json.dumps(parameters, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


class ApprovalService:
    """Manages HITL approval lifecycle, payload integrity, and idempotent action execution."""

    async def decide_approval(
        self,
        approval_id: uuid.UUID,
        decision: Literal["approved", "rejected"],
        reason: str | None,
        approver: User,
        session: AsyncSession,
        settings: Settings,
    ) -> Approval:
        """Record an authorized Approve or Reject decision on a pending approval."""
        role_name = approver.role.name if approver.role else ""
        perms = get_permissions_for_role(
            role_name, approver.role.permissions if approver.role else []
        )
        if Permission.ACTIONS_APPROVE.value not in perms:
            session.add(
                AuditLog(
                    actor_user_id=approver.id,
                    actor_type="user",
                    event_type="access_denied",
                    resource_type="approval",
                    resource_id=str(approval_id),
                    details={"required_permission": Permission.ACTIONS_APPROVE.value},
                    correlation_id=get_correlation_id(),
                )
            )
            await session.commit()
            raise ApprovalError(
                code="PERMISSION_DENIED",
                message=f"Role '{role_name}' lacks permission to approve actions.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        approval = await session.scalar(select(Approval).where(Approval.id == approval_id))
        if approval is None:
            raise ApprovalNotFoundError(approval_id)

        if (
            settings.require_separation_of_duties
            and approval.requested_by_user_id == approver.id
        ):
            raise ApprovalError(
                code="SEPARATION_OF_DUTIES_VIOLATION",
                message="Requesting user cannot approve their own proposed action.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        if approval.status != "pending":
            raise ApprovalError(
                code="APPROVAL_NOT_PENDING",
                message=f"Approval is already in status '{approval.status}'.",
                status_code=status.HTTP_409_CONFLICT,
            )

        now = datetime.now(UTC)
        if _ensure_utc(approval.expires_at) <= now:
            approval.status = "expired"
            approval.decided_at = now
            session.add(
                AuditLog(
                    run_id=approval.run_id,
                    actor_user_id=approver.id,
                    actor_type="system",
                    event_type="approval_expired",
                    resource_type="approval",
                    resource_id=str(approval.id),
                    details={"expires_at": approval.expires_at.isoformat()},
                    correlation_id=get_correlation_id(),
                )
            )
            await session.commit()
            raise ApprovalExpiredError(approval.id)

        approval.status = decision
        approval.decided_by_user_id = approver.id
        approval.decision_reason = reason
        approval.decided_at = now

        payload_hash = compute_payload_hash(approval.proposed_parameters)
        session.add(
            AuditLog(
                run_id=approval.run_id,
                actor_user_id=approver.id,
                actor_type="user",
                event_type=f"approval_{decision}",
                resource_type="approval",
                resource_id=str(approval.id),
                details={
                    "tool_name": approval.tool_name,
                    "payload_hash": payload_hash,
                    "reason": reason,
                },
                correlation_id=get_correlation_id(),
            )
        )
        await session.commit()
        await session.refresh(approval)
        return approval

    async def cancel_approval(
        self,
        approval_id: uuid.UUID,
        actor: User,
        session: AsyncSession,
        reason: str | None = None,
    ) -> Approval:
        """Cancel a pending approval request."""
        approval = await session.scalar(select(Approval).where(Approval.id == approval_id))
        if approval is None:
            raise ApprovalNotFoundError(approval_id)

        role_name = actor.role.name if actor.role else ""
        perms = get_permissions_for_role(role_name, actor.role.permissions if actor.role else [])
        is_approver = Permission.ACTIONS_APPROVE.value in perms
        if approval.requested_by_user_id != actor.id and not is_approver:
            raise ApprovalError(
                code="PERMISSION_DENIED",
                message="You are not authorized to cancel this approval request.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        if approval.status != "pending":
            raise ApprovalError(
                code="APPROVAL_NOT_PENDING",
                message=f"Only pending approvals can be cancelled (current: '{approval.status}').",
                status_code=status.HTTP_409_CONFLICT,
            )

        now = datetime.now(UTC)
        approval.status = "cancelled"
        approval.decided_by_user_id = actor.id
        approval.decision_reason = reason or "Cancelled by user"
        approval.decided_at = now

        run_record = await session.scalar(select(AgentRun).where(AgentRun.id == approval.run_id))
        if run_record is not None and run_record.status == "awaiting_approval":
            run_record.status = "cancelled"

        session.add(
            AuditLog(
                run_id=approval.run_id,
                actor_user_id=actor.id,
                actor_type="user",
                event_type="approval_cancelled",
                resource_type="approval",
                resource_id=str(approval.id),
                details={"reason": approval.decision_reason},
                correlation_id=get_correlation_id(),
            )
        )
        await session.commit()
        await session.refresh(approval)
        return approval

    async def execute_approved_action(
        self,
        approval: Approval,
        executor: User,
        session: AsyncSession,
        tool_registry: ToolRegistry,
        payload_override: dict[str, Any] | None = None,
        email_provider: EmailProvider | None = None,
        ticket_provider: TicketProvider | None = None,
    ) -> ActionLog:
        """Execute an approved action with payload integrity and idempotency guarantees."""
        if approval.status != "approved":
            raise ApprovalError(
                code="APPROVAL_REQUIRED",
                message=f"Approval '{approval.id}' is '{approval.status}', not 'approved'.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        now = datetime.now(UTC)
        if _ensure_utc(approval.expires_at) <= now:
            approval.status = "expired"
            await session.commit()
            raise ApprovalExpiredError(approval.id)

        # Verify payload integrity against approved snapshot and audit-logged approval hash
        approved_hash = compute_payload_hash(approval.proposed_parameters)
        if payload_override is not None and compute_payload_hash(payload_override) != approved_hash:
            approval.status = "invalidated"
            session.add(
                AuditLog(
                    run_id=approval.run_id,
                    actor_user_id=executor.id,
                    actor_type="system",
                    event_type="approval_invalidated",
                    resource_type="approval",
                    resource_id=str(approval.id),
                    details={"reason": "payload_mutated_after_approval"},
                    correlation_id=get_correlation_id(),
                )
            )
            await session.commit()
            raise ApprovalInvalidatedError(approval.id)

        approval_audit = await session.scalar(
            select(AuditLog)
            .where(
                AuditLog.resource_id == str(approval.id),
                AuditLog.event_type == "approval_approved",
            )
            .order_by(AuditLog.created_at.desc())
        )
        if approval_audit is not None:
            expected_hash = approval_audit.details.get("payload_hash")
            if expected_hash and expected_hash != approved_hash:
                approval.status = "invalidated"
                await session.commit()
                raise ApprovalInvalidatedError(approval.id)

        # Idempotency guard
        existing_log = await session.scalar(
            select(ActionLog).where(ActionLog.idempotency_key == approval.idempotency_key)
        )
        if existing_log is not None and existing_log.status == "completed":
            raise DuplicateActionError(approval.idempotency_key)

        exec_params = {
            **approval.proposed_parameters,
            "idempotency_key": approval.idempotency_key,
        }

        if existing_log is None:
            action_log = ActionLog(
                run_id=approval.run_id,
                approval_id=approval.id,
                executed_by_user_id=executor.id,
                tool_name=approval.tool_name,
                idempotency_key=approval.idempotency_key,
                parameters=exec_params,
                status="in_progress",
            )
            session.add(action_log)
            await session.flush()
        else:
            action_log = existing_log
            action_log.status = "in_progress"
            action_log.error_message = None

        ctx = ToolContext(
            user=executor,
            session=session,
            run_id=approval.run_id,
            approval_granted=True,
            correlation_id=get_correlation_id(),
            email_provider=email_provider,
            ticket_provider=ticket_provider,
        )

        try:
            result = await tool_registry.execute(approval.tool_name, exec_params, ctx)
            action_log.status = "completed"
            action_log.result_payload = result.model_dump(mode="json")
            action_log.executed_at = datetime.now(UTC)

            session.add(
                AuditLog(
                    run_id=approval.run_id,
                    actor_user_id=executor.id,
                    actor_type="user",
                    event_type="action_executed",
                    resource_type="action_log",
                    resource_id=str(action_log.id),
                    details={"tool_name": approval.tool_name, "status": "completed"},
                    correlation_id=get_correlation_id(),
                )
            )
            await session.commit()
            await session.refresh(action_log)
            return action_log
        except Exception as exc:
            action_log.status = "failed"
            action_log.error_message = str(exc)
            action_log.executed_at = datetime.now(UTC)
            session.add(
                AuditLog(
                    run_id=approval.run_id,
                    actor_user_id=executor.id,
                    actor_type="user",
                    event_type="action_failed",
                    resource_type="action_log",
                    resource_id=str(action_log.id),
                    details={"tool_name": approval.tool_name, "error": str(exc)},
                    correlation_id=get_correlation_id(),
                )
            )
            await session.commit()
            await session.refresh(action_log)
            return action_log
