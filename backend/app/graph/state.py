import operator
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, TypedDict

from pydantic import BaseModel, Field


class UserContextState(BaseModel):
    """Sanitized authenticated user context stored in workflow state (no secrets)."""

    user_id: str
    role: str
    permissions: list[str] = Field(default_factory=list)
    correlation_id: str | None = None


class TaskPlan(BaseModel):
    """Structured execution plan produced by the Supervisor Agent."""

    classification: Literal[
        "direct_answer",
        "research_only",
        "database_only",
        "research_and_database",
        "report_generation",
        "report_and_action",
    ]
    goal: str
    needs_research: bool = False
    needs_database: bool = False
    needs_report: bool = False
    needs_action: bool = False
    research_queries: list[str] = Field(default_factory=list)
    database_tasks: list[str] = Field(default_factory=list)
    top_customers_limit: int = Field(default=5, ge=1, le=20)
    action_intent: str | None = None
    rationale: str = ""


class ResearchResult(BaseModel):
    """Structured output from the Research Agent."""

    summary: str
    queries_executed: list[str] = Field(default_factory=list)
    citations: list[dict[str, Any]] = Field(default_factory=list)
    insufficient_evidence: bool = False
    evidence_gaps: list[str] = Field(default_factory=list)


class DatabaseResult(BaseModel):
    """Structured output from the Database Agent."""

    summary: str
    overdue_invoices: list[dict[str, Any]] = Field(default_factory=list)
    top_customers: list[dict[str, Any]] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)


class ReportData(BaseModel):
    """Validated structured report from the Report Agent."""

    title: str
    executive_summary: str
    sections: list[dict[str, Any]] = Field(default_factory=list)
    key_metrics: dict[str, Any] = Field(default_factory=dict)
    citations: list[dict[str, Any]] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class ProposedAction(BaseModel):
    """Prepared business operation awaiting human approval."""

    action_id: str
    tool_name: str
    action_summary: str
    parameters: dict[str, Any]
    impact_level: Literal["low", "medium", "high"] = "medium"
    idempotency_key: str
    requires_approval: bool = True


class AgentError(BaseModel):
    """Structured error recorded during workflow execution."""

    agent: str
    code: str
    message: str
    recoverable: bool = True
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


def _keep_latest(_left: str | None, right: str | None) -> str | None:
    return right


class AgentState(TypedDict):
    """Typed shared state for LangGraph multi-agent orchestration."""

    user_context: UserContextState
    session_id: str
    task_id: str
    user_request: str

    task_plan: TaskPlan | None
    current_stage: str
    selected_agent: Annotated[str | None, _keep_latest]

    iteration_count: int
    max_iterations: int
    tool_call_count: Annotated[int, operator.add]
    max_tool_calls: int

    research_results: ResearchResult | None
    database_results: DatabaseResult | None
    report_data: ReportData | None
    proposed_actions: Annotated[list[ProposedAction], operator.add]
    approval_status: Literal["not_required", "pending", "approved", "rejected"]
    execution_results: dict[str, Any] | None

    errors: Annotated[list[AgentError], operator.add]
    execution_trace: Annotated[list[str], operator.add]
    final_response: str | None
