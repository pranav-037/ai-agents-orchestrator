import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ApprovalDecisionRequest(BaseModel):
    """Decision payload for approving or rejecting a proposed action."""

    decision: Literal["approved", "rejected"]
    reason: str | None = Field(default=None, max_length=1000)


class ApprovalCancelRequest(BaseModel):
    """Optional reason when cancelling a pending approval."""

    reason: str | None = Field(default=None, max_length=500)


class ApprovalSummary(BaseModel):
    """Persisted approval request representation."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    run_id: uuid.UUID
    requested_by_user_id: uuid.UUID
    tool_name: str
    proposed_parameters: dict[str, Any]
    action_summary: str
    impact_level: str
    idempotency_key: str
    status: str
    decided_by_user_id: uuid.UUID | None = None
    decision_reason: str | None = None
    expires_at: datetime
    created_at: datetime
    decided_at: datetime | None = None


class ActionLogSummary(BaseModel):
    """Persisted action execution record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    run_id: uuid.UUID | None
    approval_id: uuid.UUID | None
    executed_by_user_id: uuid.UUID | None
    tool_name: str
    idempotency_key: str
    parameters: dict[str, Any]
    status: str
    result_payload: dict[str, Any] | None = None
    error_message: str | None = None
    executed_at: datetime


class ApprovalDecisionResponse(BaseModel):
    """Response returned after deciding an approval and resuming workflow."""

    approval: ApprovalSummary
    action_log: ActionLogSummary | None = None
    workflow_status: str
    final_response: str | None = None
