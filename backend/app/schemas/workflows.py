import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class WorkflowRunRequest(BaseModel):
    """Request payload to start a multi-agent workflow run."""

    request: str = Field(min_length=3, max_length=4000)
    session_id: str | None = Field(default=None, max_length=128)


class WorkflowRunSummary(BaseModel):
    """Summary row for workflow execution history and dashboard."""

    run_id: uuid.UUID
    user_id: uuid.UUID
    user_request: str
    status: str
    approval_status: str
    error_message: str | None = None
    created_at: datetime
    completed_at: datetime | None = None
    duration_ms: int | None = None


class WorkflowAnalyticsResponse(BaseModel):
    """Aggregated workflow, approval, and tool usage metrics."""

    total_runs: int
    completed_runs: int
    failed_runs: int
    awaiting_approval_runs: int
    rejected_runs: int
    cancelled_runs: int
    pending_approvals: int
    completion_rate: float
    error_rate: float
    avg_duration_ms: int | None = None
    tool_usage: dict[str, int] = Field(default_factory=dict)
    agent_usage: dict[str, int] = Field(default_factory=dict)
    recent_runs: list[WorkflowRunSummary] = Field(default_factory=list)


class WorkflowRunResponse(BaseModel):
    """Structured workflow execution response."""

    run_id: uuid.UUID
    status: str
    task_plan: dict[str, Any] | None = None
    research_results: dict[str, Any] | None = None
    database_results: dict[str, Any] | None = None
    report_data: dict[str, Any] | None = None
    proposed_actions: list[dict[str, Any]] = Field(default_factory=list)
    approval_status: str
    errors: list[dict[str, Any]] = Field(default_factory=list)
    execution_trace: list[str] = Field(default_factory=list)
    final_response: str | None = None
    created_at: datetime
