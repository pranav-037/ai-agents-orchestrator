import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.action import ActionAgent
from app.agents.database import DatabaseAgent
from app.agents.report import ReportAgent
from app.agents.research import ResearchAgent
from app.agents.runtime import AgentRuntime
from app.agents.supervisor import SupervisorAgent
from app.core.config import Settings
from app.database.models import User
from app.database.seed import seed_database
from app.graph.state import (
    AgentState,
    DatabaseResult,
    ResearchResult,
    TaskPlan,
    UserContextState,
)
from app.integrations.nexus_knowledge import NexusKnowledgeClient
from app.tools.base import ToolContext
from app.tools.catalog import build_default_registry


def _base_state(user: User, request: str, permissions: list[str]) -> AgentState:
    return {
        "user_context": UserContextState(
            user_id=str(user.id),
            role=user.role.name,
            permissions=permissions,
        ),
        "session_id": "sess-1",
        "task_id": "task-1",
        "user_request": request,
        "task_plan": None,
        "current_stage": "started",
        "selected_agent": None,
        "iteration_count": 0,
        "max_iterations": 10,
        "tool_call_count": 0,
        "max_tool_calls": 15,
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


async def test_supervisor_agent_plan_and_permission_guard(db_session: AsyncSession) -> None:
    """Supervisor classifies complex request and strips action if user lacks workflows:run."""
    await seed_database(db_session)
    viewer = await db_session.scalar(select(User).where(User.email == "viewer@nexus-demo.example"))
    assert viewer is not None

    runtime = AgentRuntime(
        tool_registry=build_default_registry(),
        tool_context=ToolContext(user=viewer, session=db_session),
    )
    supervisor = SupervisorAgent()
    state = _base_state(
        viewer,
        "Find overdue invoices, payment policy, generate a report and draft reminders",
        ["records:read", "invoices:read"],
    )
    out = await supervisor.plan(state, runtime)
    plan: TaskPlan = out["task_plan"]
    assert plan.needs_database is True
    assert plan.needs_research is True
    assert plan.needs_action is False


async def test_research_agent_preserves_citations(db_session: AsyncSession) -> None:
    """ResearchAgent retrieves policy chunks and preserves citations."""
    await seed_database(db_session)
    employee = await db_session.scalar(
        select(User).where(User.email == "employee@nexus-demo.example")
    )
    assert employee is not None

    def _handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "query": "Company policy regarding: payment policy",
                "sufficient_evidence": True,
                "direct_answer": "Net 30 policy",
                "citations": [
                    {
                        "citation_id": 1,
                        "doc_id": "d-1",
                        "filename": "payment-policy.pdf",
                        "section_title": "Terms",
                        "excerpt": "Net 30",
                    }
                ],
                "retrieval_mode": "hybrid",
                "retrieved_chunks_count": 1,
            },
        )

    settings = Settings(nexus_knowledge_base_url="http://kb.test")
    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as http_client:
        nk_client = NexusKnowledgeClient(settings=settings, http_client=http_client)
        runtime = AgentRuntime(
            tool_registry=build_default_registry(),
            tool_context=ToolContext(user=employee, session=db_session, knowledge_client=nk_client),
        )
        state = _base_state(employee, "payment policy", ["records:read"])
        state["task_plan"] = TaskPlan(
            classification="research_only",
            goal="Retrieve payment policy",
            needs_research=True,
            research_queries=["company payment policy"],
        )
        out = await ResearchAgent().run(state, runtime)
        res = out["research_results"]
        assert res.insufficient_evidence is False
        assert len(res.citations) == 1
        assert res.citations[0]["doc_id"] == "d-1"


async def test_database_report_and_action_agents_independently(
    db_session: AsyncSession,
) -> None:
    """DatabaseAgent, ReportAgent, and ActionAgent produce expected structured state."""
    await seed_database(db_session)
    employee = await db_session.scalar(
        select(User).where(User.email == "employee@nexus-demo.example")
    )
    assert employee is not None

    runtime = AgentRuntime(
        tool_registry=build_default_registry(),
        tool_context=ToolContext(user=employee, session=db_session),
    )
    state = _base_state(
        employee,
        "Find overdue invoices and draft reminders",
        ["records:read", "invoices:read", "workflows:run"],
    )
    state["task_plan"] = TaskPlan(
        classification="report_and_action",
        goal="Overdue analysis and reminders",
        needs_database=True,
        needs_report=True,
        needs_action=True,
        top_customers_limit=5,
    )

    db_out = await DatabaseAgent().run(state, runtime)
    db_res: DatabaseResult = db_out["database_results"]
    assert len(db_res.overdue_invoices) == 2
    assert len(db_res.top_customers) == 2
    assert db_res.top_customers[0]["customer_name"] == "Acme Global Logistics"

    state["database_results"] = db_res
    state["research_results"] = ResearchResult(
        summary="Net 30 terms.",
        citations=[{"document_id": "d-1", "document_title": "Payment Policy"}],
        insufficient_evidence=False,
    )
    rep_out = await ReportAgent().run(state, runtime)
    assert rep_out["report_data"].title == "Accounts Receivable & Policy Compliance Report"
    assert len(rep_out["report_data"].citations) == 1

    state["report_data"] = rep_out["report_data"]
    act_out = await ActionAgent().run(state, runtime)
    assert act_out["approval_status"] == "pending"
    assert len(act_out["proposed_actions"]) == 2
    assert all(a.requires_approval is True for a in act_out["proposed_actions"])
