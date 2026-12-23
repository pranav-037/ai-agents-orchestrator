import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.database.models import AgentRun, User
from app.database.session import get_db_session
from app.graph.runner import execute_workflow
from app.schemas.workflows import WorkflowRunRequest, WorkflowRunResponse
from app.security.dependencies import require_permission
from app.security.rbac import Permission

router = APIRouter(prefix="/workflows", tags=["workflows"])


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
