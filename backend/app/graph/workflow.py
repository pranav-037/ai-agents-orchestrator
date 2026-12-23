import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from app.agents.action import ActionAgent
from app.agents.database import DatabaseAgent
from app.agents.report import ReportAgent
from app.agents.research import ResearchAgent
from app.agents.runtime import AgentRuntime
from app.agents.supervisor import SupervisorAgent
from app.graph.state import AgentError, AgentState


def _wrap_with_timeout(
    agent_name: str,
    fn: Callable[[AgentState, AgentRuntime], Awaitable[dict[str, Any]]],
    runtime: AgentRuntime,
) -> Any:
    """Wrap an agent node with bounded execution timeout and error capture."""

    async def _node(state: AgentState) -> dict[str, Any]:
        try:
            return await asyncio.wait_for(
                fn(state, runtime), timeout=runtime.node_timeout_seconds
            )
        except TimeoutError:
            return {
                "current_stage": "error",
                "errors": [
                    AgentError(
                        agent=agent_name,
                        code="NODE_TIMEOUT",
                        message=(
                            f"Agent '{agent_name}' exceeded "
                            f"{runtime.node_timeout_seconds}s timeout."
                        ),
                        recoverable=False,
                    )
                ],
                "execution_trace": [f"{agent_name}:timeout"],
            }

    return _node


def route_after_plan(state: AgentState) -> str | list[str]:
    """Conditional router after Supervisor planning (supports parallel fan-out)."""
    if state.get("current_stage") == "error":
        return "error_handler"

    plan = state.get("task_plan")
    if plan is None:
        return "error_handler"

    if plan.needs_research and plan.needs_database:
        return ["research_agent", "database_agent"]
    if plan.needs_research:
        return "research_agent"
    if plan.needs_database:
        return "database_agent"
    if plan.needs_report:
        return "report_agent"
    if plan.needs_action:
        return "action_agent"
    return "supervisor_finalize"


def route_after_inspect(state: AgentState) -> str:
    """Conditional router after Supervisor inspects specialist outputs."""
    if state.get("current_stage") == "error":
        return "error_handler"

    plan = state.get("task_plan")
    if plan is None:
        return "error_handler"

    if plan.needs_report and state.get("report_data") is None:
        return "report_agent"
    if plan.needs_action and not state.get("proposed_actions"):
        return "action_agent"
    return "supervisor_finalize"


def route_after_report(state: AgentState) -> str:
    """Conditional router after Report Agent."""
    if state.get("current_stage") == "error":
        return "error_handler"
    plan = state.get("task_plan")
    if plan and plan.needs_action:
        return "action_agent"
    return "supervisor_finalize"


async def error_handler_node(state: AgentState) -> dict[str, Any]:
    """Normalize fatal errors before Supervisor finalization."""
    return {
        "current_stage": "error_handled",
        "execution_trace": ["error_handler:handled"],
    }


def build_workflow_graph(
    runtime: AgentRuntime,
    checkpointer: BaseCheckpointSaver | None = None,
):
    """Compile the LangGraph multi-agent orchestration StateGraph."""
    supervisor = SupervisorAgent()
    research = ResearchAgent()
    database = DatabaseAgent()
    report = ReportAgent()
    action = ActionAgent()

    graph = StateGraph(AgentState)

    graph.add_node("supervisor_plan", _wrap_with_timeout("supervisor", supervisor.plan, runtime))
    graph.add_node("research_agent", _wrap_with_timeout("research_agent", research.run, runtime))
    graph.add_node("database_agent", _wrap_with_timeout("database_agent", database.run, runtime))
    graph.add_node(
        "supervisor_inspect", _wrap_with_timeout("supervisor", supervisor.inspect, runtime)
    )
    graph.add_node("report_agent", _wrap_with_timeout("report_agent", report.run, runtime))
    graph.add_node("action_agent", _wrap_with_timeout("action_agent", action.run, runtime))
    graph.add_node("error_handler", error_handler_node)
    graph.add_node(
        "supervisor_finalize", _wrap_with_timeout("supervisor", supervisor.finalize, runtime)
    )

    graph.add_edge(START, "supervisor_plan")
    graph.add_conditional_edges(
        "supervisor_plan",
        route_after_plan,
        {
            "research_agent": "research_agent",
            "database_agent": "database_agent",
            "report_agent": "report_agent",
            "action_agent": "action_agent",
            "supervisor_finalize": "supervisor_finalize",
            "error_handler": "error_handler",
        },
    )

    graph.add_edge("research_agent", "supervisor_inspect")
    graph.add_edge("database_agent", "supervisor_inspect")

    graph.add_conditional_edges(
        "supervisor_inspect",
        route_after_inspect,
        {
            "report_agent": "report_agent",
            "action_agent": "action_agent",
            "supervisor_finalize": "supervisor_finalize",
            "error_handler": "error_handler",
        },
    )

    graph.add_conditional_edges(
        "report_agent",
        route_after_report,
        {
            "action_agent": "action_agent",
            "supervisor_finalize": "supervisor_finalize",
            "error_handler": "error_handler",
        },
    )

    graph.add_edge("action_agent", "supervisor_finalize")
    graph.add_edge("error_handler", "supervisor_finalize")
    graph.add_edge("supervisor_finalize", END)

    saver = checkpointer if checkpointer is not None else MemorySaver()
    return graph.compile(checkpointer=saver)
