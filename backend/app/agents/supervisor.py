import re
from typing import Any

from app.agents.runtime import AgentRuntime
from app.graph.state import AgentError, AgentState, TaskPlan
from app.integrations.llm_gateway import ChatMessage, LLMGatewayError
from app.observability.logging import get_logger

logger = get_logger(__name__)


def _heuristic_plan(user_request: str, permissions: list[str]) -> TaskPlan:
    """Deterministic task decomposition fallback when LLMGateway is absent or unavailable."""
    lower = user_request.lower()

    needs_research = any(
        kw in lower
        for kw in ("policy", "policies", "guideline", "procedure", "document", "contract", "sla")
    )
    needs_database = any(
        kw in lower
        for kw in (
            "invoice",
            "overdue",
            "customer",
            "outstanding",
            "balance",
            "top ",
        )
    ) or ("payment" in lower and "payment policy" not in lower)
    needs_report = any(
        kw in lower for kw in ("report", "summary", "summarize", "analyse", "analyze")
    ) or (needs_research and needs_database)
    needs_action = any(
        kw in lower
        for kw in ("draft", "email", "reminder", "notify", "notification", "follow-up", "send")
    )

    if needs_action and "workflows:run" not in permissions:
        needs_action = False

    top_match = re.search(r"top\s+(\d+|five|three|ten)", lower)
    word_to_int = {"three": 3, "five": 5, "ten": 10}
    top_limit = 5
    if top_match:
        raw_num = top_match.group(1)
        top_limit = word_to_int.get(raw_num, int(raw_num) if raw_num.isdigit() else 5)
        top_limit = max(1, min(top_limit, 20))

    research_queries: list[str] = []
    if needs_research:
        if "payment policy" in lower:
            research_queries.append("company payment policy")
        else:
            research_queries.append(user_request[:200])

    database_tasks: list[str] = []
    if needs_database:
        if "overdue" in lower:
            database_tasks.append("get_overdue_invoices")
        if "top" in lower or "outstanding" in lower or "customer" in lower:
            database_tasks.append("calculate_top_customers_outstanding")
        if not database_tasks:
            database_tasks.append("get_overdue_invoices")

    if needs_report and needs_action:
        classification = "report_and_action"
    elif needs_report:
        classification = "report_generation"
    elif needs_research and needs_database:
        classification = "research_and_database"
    elif needs_research:
        classification = "research_only"
    elif needs_database:
        classification = "database_only"
    else:
        classification = "direct_answer"

    return TaskPlan(
        classification=classification,  # type: ignore[arg-type]
        goal=user_request[:300],
        needs_research=needs_research,
        needs_database=needs_database,
        needs_report=needs_report,
        needs_action=needs_action,
        research_queries=research_queries,
        database_tasks=database_tasks,
        top_customers_limit=top_limit,
        action_intent="draft_payment_reminders" if needs_action else None,
        rationale="Decomposed user request into specialist agent subtasks.",
    )


class SupervisorAgent:
    """Orchestrates task decomposition, specialist routing, inspection, and final response."""

    name = "supervisor"

    async def plan(self, state: AgentState, runtime: AgentRuntime) -> dict[str, Any]:
        """Interpret request, classify task, and produce a structured TaskPlan."""
        user_request = state["user_request"]
        permissions = state["user_context"].permissions
        iteration = state.get("iteration_count", 0) + 1

        if iteration > state.get("max_iterations", 10):
            return {
                "current_stage": "error",
                "iteration_count": iteration,
                "errors": [
                    AgentError(
                        agent=self.name,
                        code="MAX_ITERATIONS_EXCEEDED",
                        message="Maximum agent iteration limit reached during planning.",
                        recoverable=False,
                    )
                ],
                "execution_trace": ["supervisor_plan:max_iterations_exceeded"],
            }

        plan: TaskPlan | None = None
        if runtime.llm_gateway is not None:
            try:
                messages = [
                    ChatMessage(
                        role="system",
                        content=(
                            "You are the Supervisor Agent for Nexus Agents. "
                            "Classify the request and produce a TaskPlan JSON. "
                            f"User permissions: {permissions}."
                        ),
                    ),
                    ChatMessage(role="user", content=user_request),
                ]
                plan = await runtime.llm_gateway.generate_structured(
                    messages=messages,
                    output_schema=TaskPlan,
                    tier="reasoning",
                )
            except LLMGatewayError as exc:
                logger.warning("supervisor_llm_plan_fallback", error=exc.message)

        if plan is None:
            plan = _heuristic_plan(user_request, permissions)

        if plan.needs_action and "workflows:run" not in permissions:
            plan.needs_action = False

        return {
            "task_plan": plan,
            "current_stage": "planned",
            "selected_agent": self.name,
            "iteration_count": iteration,
            "execution_trace": [f"supervisor_plan:{plan.classification}"],
        }

    async def inspect(self, state: AgentState, _runtime: AgentRuntime) -> dict[str, Any]:
        """Inspect specialist results and determine the next execution stage."""
        iteration = state.get("iteration_count", 0) + 1
        if iteration > state.get("max_iterations", 10):
            return {
                "current_stage": "error",
                "iteration_count": iteration,
                "errors": [
                    AgentError(
                        agent=self.name,
                        code="MAX_ITERATIONS_EXCEEDED",
                        message="Maximum agent iteration limit reached during inspection.",
                        recoverable=False,
                    )
                ],
                "execution_trace": ["supervisor_inspect:max_iterations_exceeded"],
            }

        return {
            "current_stage": "inspected",
            "selected_agent": self.name,
            "iteration_count": iteration,
            "execution_trace": ["supervisor_inspect:ok"],
        }

    async def finalize(self, state: AgentState, _runtime: AgentRuntime) -> dict[str, Any]:
        """Synthesize the final user-facing response from state without fabricating data."""
        parts: list[str] = []
        plan = state.get("task_plan")
        db_res = state.get("database_results")
        res_res = state.get("research_results")
        report = state.get("report_data")
        actions = state.get("proposed_actions") or []
        errors = state.get("errors") or []

        if report is not None:
            parts.append(f"Report '{report.title}': {report.executive_summary}")
        else:
            if db_res is not None:
                parts.append(db_res.summary)
            if res_res is not None:
                parts.append(res_res.summary)

        if res_res is not None and res_res.insufficient_evidence:
            parts.append(
                "Note: Enterprise knowledge search reported insufficient evidence "
                "for parts of the request."
            )

        if actions:
            approval_status = state.get("approval_status", "pending")
            exec_res = state.get("execution_results")
            if approval_status == "approved" and exec_res is not None:
                parts.append(
                    f"Executed {len(actions)} approved action(s): {exec_res}."
                )
            elif approval_status == "rejected":
                parts.append(
                    f"Proposed action(s) ({len(actions)}) were not executed "
                    f"(stage: {state.get('current_stage', 'rejected')})."
                )
            else:
                parts.append(
                    f"Prepared {len(actions)} proposed action(s) awaiting human approval "
                    f"(status: {approval_status})."
                )

        if errors:
            err_msgs = "; ".join(f"[{e.agent}:{e.code}] {e.message}" for e in errors)
            parts.append(f"Warnings/Errors encountered: {err_msgs}")

        if not parts:
            if plan and plan.classification == "direct_answer":
                parts.append(
                    "Request understood. No database, knowledge, or action tools were required."
                )
            else:
                parts.append("Workflow completed.")

        return {
            "current_stage": "completed",
            "selected_agent": self.name,
            "final_response": " ".join(parts),
            "execution_trace": ["supervisor_finalize:completed"],
        }
