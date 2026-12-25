import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from langgraph.types import Command
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.runtime import AgentRuntime
from app.core.config import Settings
from app.database.models import AgentRun, Approval, AuditLog, User
from app.graph.state import AgentState, UserContextState
from app.graph.workflow import build_workflow_graph
from app.integrations.llm_gateway import LLMGateway
from app.integrations.nexus_knowledge import NexusKnowledgeClient
from app.observability.logging import get_correlation_id
from app.observability.tracing import TraceContext, export_trace_to_langfuse, record_span
from app.security.rbac import get_permissions_for_role
from app.tools.base import ToolContext
from app.tools.catalog import build_default_registry


async def execute_workflow(
    user_request: str,
    user: User,
    session: AsyncSession,
    settings: Settings,
    llm_gateway: LLMGateway | None = None,
    knowledge_client: NexusKnowledgeClient | None = None,
    session_id: str | None = None,
    max_iterations: int = 10,
    max_tool_calls: int = 15,
) -> tuple[AgentRun, AgentState]:
    """Execute the LangGraph multi-agent workflow and persist run/approval records."""
    run_id = uuid.uuid4()
    corr_id = get_correlation_id() or str(uuid.uuid4())
    thread_id = session_id or str(run_id)

    role_name = user.role.name if user.role else ""
    stored_perms = user.role.permissions if user.role else []
    effective_perms = sorted(get_permissions_for_role(role_name, stored_perms))

    run_record = AgentRun(
        id=run_id,
        user_id=user.id,
        user_request=user_request,
        status="running",
        correlation_id=corr_id,
    )
    session.add(run_record)
    await session.flush()

    registry = build_default_registry()
    tool_ctx = ToolContext(
        user=user,
        session=session,
        llm_gateway=llm_gateway,
        knowledge_client=knowledge_client,
        run_id=run_id,
        approval_granted=False,
        correlation_id=corr_id,
    )
    runtime = AgentRuntime(
        tool_registry=registry,
        tool_context=tool_ctx,
        llm_gateway=llm_gateway,
    )
    compiled = build_workflow_graph(runtime=runtime)

    initial_state: AgentState = {
        "user_context": UserContextState(
            user_id=str(user.id),
            role=role_name,
            permissions=effective_perms,
            correlation_id=corr_id,
        ),
        "session_id": thread_id,
        "task_id": str(run_id),
        "user_request": user_request,
        "task_plan": None,
        "current_stage": "started",
        "selected_agent": None,
        "iteration_count": 0,
        "max_iterations": max_iterations,
        "tool_call_count": 0,
        "max_tool_calls": max_tool_calls,
        "research_results": None,
        "database_results": None,
        "report_data": None,
        "proposed_actions": [],
        "approval_status": "not_required",
        "execution_results": None,
        "errors": [],
        "execution_trace": [],
        "final_response": None,
    }

    with TraceContext(
        trace_id=str(run_id),
        name="nexus_agents_workflow",
        user_id=str(user.id),
        session_id=thread_id,
        metadata={"role": role_name, "correlation_id": corr_id},
    ) as trace:
        final_state: AgentState = await compiled.ainvoke(
            initial_state,
            config={"configurable": {"thread_id": thread_id}},
        )
        for step in final_state.get("execution_trace") or []:
            record_span(span_type="agent_transition", name=str(step))
        for err in final_state.get("errors") or []:
            record_span(
                span_type="error",
                name=f"{err.agent}:{err.code}",
                status="error",
                metadata={"message": err.message},
            )
    await export_trace_to_langfuse(trace, settings=settings)

    plan = final_state.get("task_plan")
    report = final_state.get("report_data")
    proposed_actions = final_state.get("proposed_actions") or []
    errors = final_state.get("errors") or []

    run_record.execution_plan = plan.model_dump(mode="json") if plan else {}
    if run_record.execution_plan is not None:
        run_record.execution_plan["thread_id"] = thread_id
    run_record.final_report = report.model_dump(mode="json") if report else None
    run_record.final_response = final_state.get("final_response")

    if proposed_actions:
        run_record.status = "awaiting_approval"
        if not run_record.final_response:
            run_record.final_response = (
                f"Workflow paused awaiting human approval for {len(proposed_actions)} "
                "proposed action(s)."
            )
        for action in proposed_actions:
            session.add(
                Approval(
                    run_id=run_id,
                    requested_by_user_id=user.id,
                    tool_name=action.tool_name,
                    proposed_parameters=action.parameters,
                    action_summary=action.action_summary,
                    impact_level=action.impact_level,
                    idempotency_key=action.idempotency_key,
                    status="pending",
                    expires_at=datetime.now(UTC) + timedelta(hours=24),
                )
            )
    elif errors and not final_state.get("final_response"):
        run_record.status = "failed"
        run_record.error_message = "; ".join(e.message for e in errors)
    else:
        run_record.status = "completed"
        run_record.completed_at = datetime.now(UTC)

    session.add(
        AuditLog(
            run_id=run_id,
            actor_user_id=user.id,
            actor_type="user",
            event_type="workflow_executed",
            resource_type="agent_run",
            resource_id=str(run_id),
            details={
                "status": run_record.status,
                "trace": final_state.get("execution_trace", []),
                "proposed_actions_count": len(proposed_actions),
            },
            correlation_id=corr_id,
        )
    )
    await session.commit()
    await session.refresh(run_record)
    return run_record, final_state


async def resume_workflow(
    run_id: uuid.UUID,
    decision: str,
    user: User,
    session: AsyncSession,
    execution_results: dict[str, Any] | None = None,
) -> tuple[AgentRun, AgentState | None]:
    """Resume an interrupted LangGraph workflow from its persisted checkpoint."""
    run_record = await session.scalar(select(AgentRun).where(AgentRun.id == run_id))
    if run_record is None:
        raise ValueError(f"Workflow run '{run_id}' not found.")

    thread_id = str(run_id)
    if isinstance(run_record.execution_plan, dict) and run_record.execution_plan.get("thread_id"):
        thread_id = str(run_record.execution_plan["thread_id"])

    registry = build_default_registry()
    tool_ctx = ToolContext(
        user=user,
        session=session,
        run_id=run_id,
        approval_granted=(decision == "approved"),
        correlation_id=run_record.correlation_id,
    )
    runtime = AgentRuntime(tool_registry=registry, tool_context=tool_ctx)
    compiled = build_workflow_graph(runtime=runtime)

    config = {"configurable": {"thread_id": thread_id}}
    snapshot = await compiled.aget_state(config)
    final_state: AgentState | None = None
    if snapshot and snapshot.next:
        final_state = await compiled.ainvoke(
            Command(
                resume={
                    "decision": decision,
                    "execution_results": execution_results,
                }
            ),
            config=config,
        )
        run_record.final_response = final_state.get("final_response")

    if decision == "approved":
        run_record.status = "completed"
        run_record.completed_at = datetime.now(UTC)
    elif decision == "cancelled":
        run_record.status = "cancelled"
        run_record.completed_at = datetime.now(UTC)
    else:
        run_record.status = "rejected"
        run_record.completed_at = datetime.now(UTC)

    await session.commit()
    await session.refresh(run_record)
    return run_record, final_state
