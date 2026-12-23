import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class WorkflowRunRequest(BaseModel):
    """Request payload to start a multi-agent workflow run."""

    request: str = Field(min_length=3, max_length=4000)
    session_id: str | None = Field(default=None, max_length=128)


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
