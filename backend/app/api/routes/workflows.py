import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.database.models import AgentRun, Approval, AuditLog, User
from app.database.session import get_db_session
from app.graph.runner import execute_workflow
from app.schemas.workflows import (
    WorkflowAnalyticsResponse,
    WorkflowRunRequest,
    WorkflowRunResponse,
    WorkflowRunSummary,
)
from app.security.dependencies import get_current_user, require_permission
from app.security.rbac import Permission
from app.tools.catalog import build_default_registry

router = APIRouter(prefix="/workflows", tags=["workflows"])


def _run_to_summary(run_record: AgentRun) -> WorkflowRunSummary:
    duration_ms: int | None = None
    if run_record.completed_at and run_record.created_at:
        created = run_record.created_at
        completed = run_record.completed_at
        if created.tzinfo is not None and completed.tzinfo is None:
            completed = completed.replace(tzinfo=created.tzinfo)
        duration_ms = max(int((completed - created).total_seconds() * 1000), 0)
    return WorkflowRunSummary(
        run_id=run_record.id,
        user_id=run_record.user_id,
        user_request=run_record.user_request,
        status=run_record.status,
        approval_status="pending" if run_record.status == "awaiting_approval" else "not_required",
        error_message=run_record.error_message,
        created_at=run_record.created_at,
        completed_at=run_record.completed_at,
        duration_ms=duration_ms,
    )


@router.get("", response_model=list[WorkflowRunSummary], summary="List workflow runs")
async def list_workflow_runs(
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[WorkflowRunSummary]:
    """List workflow runs (Admin/Manager see all; others see own runs)."""
    stmt = select(AgentRun).order_by(AgentRun.created_at.desc())
    role_name = current_user.role.name if current_user.role else ""
    if role_name not in {"Admin", "Manager"}:
        stmt = stmt.where(AgentRun.user_id == current_user.id)
    if status_filter:
        stmt = stmt.where(AgentRun.status == status_filter)
    rows = (await session.execute(stmt.offset(offset).limit(limit))).scalars().all()
    return [_run_to_summary(r) for r in rows]


@router.get(
    "/analytics/summary",
    response_model=WorkflowAnalyticsResponse,
    summary="Get workflow and tool analytics",
)
async def get_workflow_analytics(
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> WorkflowAnalyticsResponse:
    """Compute real execution, approval, and tool usage metrics."""
    role_name = current_user.role.name if current_user.role else ""
    stmt = select(AgentRun).order_by(AgentRun.created_at.desc())
    if role_name not in {"Admin", "Manager"}:
        stmt = stmt.where(AgentRun.user_id == current_user.id)
    runs = (await session.execute(stmt.limit(200))).scalars().all()

    total = len(runs)
    completed = sum(1 for r in runs if r.status == "completed")
    failed = sum(1 for r in runs if r.status == "failed")
    awaiting = sum(1 for r in runs if r.status == "awaiting_approval")
    rejected = sum(1 for r in runs if r.status == "rejected")
    cancelled = sum(1 for r in runs if r.status == "cancelled")

    durations = [
        s.duration_ms
        for s in (_run_to_summary(r) for r in runs)
        if s.duration_ms is not None
    ]
    avg_duration = int(sum(durations) / len(durations)) if durations else None

    pending_approvals = (
        await session.scalar(select(func.count(Approval.id)).where(Approval.status == "pending"))
        or 0
    )

    tool_logs = (
        await session.execute(
            select(AuditLog).where(AuditLog.event_type.in_(["tool_executed", "workflow_executed"]))
        )
    ).scalars().all()
    tool_usage: dict[str, int] = {}
    agent_usage: dict[str, int] = {}
    for entry in tool_logs:
        if entry.event_type == "tool_executed" and entry.resource_id:
            tool_usage[entry.resource_id] = tool_usage.get(entry.resource_id, 0) + 1
        elif entry.event_type == "workflow_executed":
            for step in entry.details.get("trace", []) or []:
                agent_name = str(step).split(":")[0]
                if agent_name:
                    agent_usage[agent_name] = agent_usage.get(agent_name, 0) + 1

    return WorkflowAnalyticsResponse(
        total_runs=total,
        completed_runs=completed,
        failed_runs=failed,
        awaiting_approval_runs=awaiting,
        rejected_runs=rejected,
        cancelled_runs=cancelled,
        pending_approvals=int(pending_approvals),
        completion_rate=round((completed / total) * 100, 1) if total else 0.0,
        error_rate=round((failed / total) * 100, 1) if total else 0.0,
        avg_duration_ms=avg_duration,
        tool_usage=tool_usage,
        agent_usage=agent_usage,
        recent_runs=[_run_to_summary(r) for r in runs[:10]],
    )


@router.get("/system/overview", summary="Get non-sensitive system config and permitted tools")
async def get_system_overview(
    current_user: Annotated[User, Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Return non-sensitive model config status and tools permitted for current user."""
    registry = build_default_registry()
    permitted_specs = registry.to_openai_tool_specs(current_user)
    permitted_names = {spec["function"]["name"] for spec in permitted_specs}

    tools_list = [
        {
            "name": t.name,
            "description": t.description,
            "category": t.category,
            "requires_approval": t.requires_approval,
            "timeout_seconds": t.timeout_seconds,
            "permitted": t.name in permitted_names,
            "required_permissions": [p.value for p in t.required_permissions],
        }
        for t in registry.list_tools()
    ]

    return {
        "app_name": settings.app_name,
        "environment": settings.app_env,
        "llm": {
            "provider": settings.llm_provider,
            "reasoning_model": (
                settings.ollama_model_reasoning
                if settings.llm_provider == "ollama"
                else settings.llm_model_reasoning
            ),
            "fast_model": (
                settings.ollama_model_fast
                if settings.llm_provider == "ollama"
                else settings.llm_model_fast
            ),
            "timeout_seconds": settings.llm_timeout_seconds,
        },
        "integrations": {
            "nexus_knowledge_url": settings.nexus_knowledge_base_url,
            "nexus_knowledge_configured": bool(settings.nexus_knowledge_api_key),
            "email_provider": settings.email_provider,
            "ticket_provider": settings.ticket_provider,
            "redis_enabled": settings.redis_enabled,
            "langfuse_enabled": settings.langfuse_enabled,
        },
        "tools": tools_list,
    }


@router.post("/run", response_model=WorkflowRunResponse, summary="Execute multi-agent workflow")
async def run_workflow(
    payload: WorkflowRunRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.WORKFLOWS_RUN))],
    settings: Annotated[Settings, Depends(get_settings)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> WorkflowRunResponse:
    """Run the LangGraph multi-agent orchestration workflow for an authenticated user."""
    run_record, final_state = await execute_workflow(
        user_request=payload.request,
        user=current_user,
        session=session,
        settings=settings,
        session_id=payload.session_id,
    )

    plan = final_state.get("task_plan")
    research = final_state.get("research_results")
    database = final_state.get("database_results")
    report = final_state.get("report_data")
    actions = final_state.get("proposed_actions") or []
    errors = final_state.get("errors") or []

    return WorkflowRunResponse(
        run_id=run_record.id,
        status=run_record.status,
        task_plan=plan.model_dump(mode="json") if plan else None,
        research_results=research.model_dump(mode="json") if research else None,
        database_results=database.model_dump(mode="json") if database else None,
        report_data=report.model_dump(mode="json") if report else None,
        proposed_actions=[a.model_dump(mode="json") for a in actions],
        approval_status=final_state.get("approval_status", "not_required"),
        errors=[e.model_dump(mode="json") for e in errors],
        execution_trace=final_state.get("execution_trace", []),
        final_response=run_record.final_response,
        created_at=run_record.created_at,
    )


@router.get("/{run_id}", response_model=WorkflowRunResponse, summary="Get workflow run details")
async def get_workflow_run(
    run_id: uuid.UUID,
    current_user: Annotated[User, Depends(require_permission(Permission.WORKFLOWS_RUN))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> WorkflowRunResponse:
    """Retrieve a persisted workflow run by ID."""
    run_record = await session.scalar(select(AgentRun).where(AgentRun.id == run_id))
    if run_record is None:
        raise AppError(
            code="WORKFLOW_RUN_NOT_FOUND",
            message=f"Workflow run '{run_id}' was not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    role_name = current_user.role.name if current_user.role else ""
    if role_name not in {"Admin", "Manager"} and run_record.user_id != current_user.id:
        raise AppError(
            code="PERMISSION_DENIED",
            message="You can only view your own workflow runs.",
            status_code=status.HTTP_403_FORBIDDEN,
        )

    return WorkflowRunResponse(
        run_id=run_record.id,
        status=run_record.status,
        task_plan=run_record.execution_plan,
        report_data=run_record.final_report,
        approval_status="pending" if run_record.status == "awaiting_approval" else "not_required",
        final_response=run_record.final_response,
        created_at=run_record.created_at,
    )
