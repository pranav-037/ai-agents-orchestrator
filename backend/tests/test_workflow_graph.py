import asyncio

import httpx
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.runtime import AgentRuntime
from app.core.config import Settings
from app.database.models import AgentRun, Approval, User
from app.database.seed import DEFAULT_DEMO_PASSWORD, seed_database
from app.graph.demo import DEMO_PROMPT
from app.graph.runner import execute_workflow
from app.graph.state import AgentState, UserContextState
from app.graph.workflow import build_workflow_graph
from app.integrations.nexus_knowledge import NexusKnowledgeClient
from app.tools.base import ToolContext
from app.tools.catalog import build_default_registry


async def test_end_to_end_example_workflow_parallel_and_approval_persisted(
    db_session: AsyncSession,
) -> None:
    """Full DEMO_PROMPT runs parallel research+database, report, and drafts awaiting approval."""
    await seed_database(db_session)
    employee = await db_session.scalar(
        select(User).where(User.email == "employee@nexus-demo.example")
    )
    assert employee is not None

    def _kb_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "query": "Company policy regarding: payment policy",
                "sufficient_evidence": True,
                "direct_answer": "Payment terms are Net 30. Send reminders after 15 days.",
                "citations": [
                    {
                        "citation_id": 1,
                        "doc_id": "doc-pay-policy",
                        "filename": "company-payment-policy.pdf",
                        "section_title": "Overdue Policy",
                        "page_start": 1,
                        "excerpt": "Net 30 terms; send reminders at 15+ days overdue.",
                    }
                ],
                "retrieval_mode": "hybrid",
                "retrieved_chunks_count": 1,
            },
        )

    settings = Settings(nexus_knowledge_base_url="http://kb.test")
    async with httpx.AsyncClient(transport=httpx.MockTransport(_kb_handler)) as http_client:
        nk_client = NexusKnowledgeClient(settings=settings, http_client=http_client)
        run_record, final_state = await execute_workflow(
            user_request=DEMO_PROMPT,
            user=employee,
            session=db_session,
            settings=settings,
            knowledge_client=nk_client,
        )

    assert run_record.status == "awaiting_approval"
    assert final_state["approval_status"] == "pending"
    assert final_state["database_results"] is not None
    assert final_state["research_results"] is not None
    assert final_state["report_data"] is not None
    assert len(final_state["proposed_actions"]) == 2

    trace = final_state["execution_trace"]
    assert any(t.startswith("supervisor_plan:") for t in trace)
    assert any(t.startswith("database_agent:") for t in trace)
    assert any(t.startswith("research_agent:") for t in trace)
    assert "report_agent:generated" in trace
    assert any(t.startswith("action_agent:proposed=") for t in trace)
    assert "supervisor_finalize:completed" in trace

    # Verify Approval rows persisted in DB
    approvals = (
        await db_session.execute(select(Approval).where(Approval.run_id == run_record.id))
    ).scalars().all()
    assert len(approvals) == 2
    assert all(a.status == "pending" for a in approvals)


async def test_conditional_routing_direct_answer_and_max_iterations_guard(
    db_session: AsyncSession,
) -> None:
    """Direct requests skip specialist agents; max_iterations=0 triggers error_handler."""
    await seed_database(db_session)
    employee = await db_session.scalar(
        select(User).where(User.email == "employee@nexus-demo.example")
    )
    assert employee is not None

    runtime = AgentRuntime(
        tool_registry=build_default_registry(),
        tool_context=ToolContext(user=employee, session=db_session),
    )
    compiled = build_workflow_graph(runtime=runtime)

    direct_state: AgentState = {
        "user_context": UserContextState(
            user_id=str(employee.id),
            role=employee.role.name,
            permissions=["records:read", "invoices:read", "workflows:run"],
        ),
        "session_id": "sess-direct",
        "task_id": "task-direct",
        "user_request": "Hello, what can you help me with?",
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
    direct_out = await compiled.ainvoke(
        direct_state, config={"configurable": {"thread_id": "sess-direct"}}
    )
    assert direct_out["task_plan"].classification == "direct_answer"
    assert direct_out["database_results"] is None
    assert direct_out["research_results"] is None
    assert "supervisor_finalize:completed" in direct_out["execution_trace"]

    # Max iterations exceeded routes to error_handler -> supervisor_finalize
    bounded_state = dict(direct_state)
    bounded_state["session_id"] = "sess-bounded"
    bounded_state["max_iterations"] = 0
    bounded_out = await compiled.ainvoke(
        bounded_state, config={"configurable": {"thread_id": "sess-bounded"}}  # type: ignore[arg-type]
    )
    assert bounded_out["errors"][0].code == "MAX_ITERATIONS_EXCEEDED"
    assert "error_handler:handled" in bounded_out["execution_trace"]


async def test_node_timeout_and_knowledge_unavailable_recovery(
    db_session: AsyncSession,
) -> None:
    """Unreachable Nexus Knowledge recovers cleanly; node timeout is captured in errors."""
    await seed_database(db_session)
    employee = await db_session.scalar(
        select(User).where(User.email == "employee@nexus-demo.example")
    )
    assert employee is not None

    def _fail_kb(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"detail": "down"})

    settings = Settings(nexus_knowledge_base_url="http://kb.test")
    async with httpx.AsyncClient(transport=httpx.MockTransport(_fail_kb)) as http_client:
        nk_client = NexusKnowledgeClient(settings=settings, http_client=http_client)
        run_record, final_state = await execute_workflow(
            user_request="Retrieve the company payment policy and check overdue invoices",
            user=employee,
            session=db_session,
            settings=settings,
            knowledge_client=nk_client,
        )

    # Database succeeded while Research recovered with structured error
    assert run_record.status == "completed"
    assert final_state["database_results"] is not None
    assert any(e.code == "KNOWLEDGE_SERVICE_UNAVAILABLE" for e in final_state["errors"])

    # Node timeout test
    slow_runtime = AgentRuntime(
        tool_registry=build_default_registry(),
        tool_context=ToolContext(user=employee, session=db_session),
        node_timeout_seconds=0.0001,
    )
    # Monkeypatch SupervisorAgent.plan via slow sleep isn't needed if timeout is tiny,
    # ensure deterministic trigger by testing _wrap_with_timeout directly
    from app.graph.workflow import _wrap_with_timeout

    async def _slow_node(_state: AgentState, _rt: AgentRuntime) -> dict:
        await asyncio.sleep(0.05)
        return {}

    wrapped = _wrap_with_timeout("slow_agent", _slow_node, slow_runtime)
    timeout_out = await wrapped(final_state)
    assert timeout_out["errors"][0].code == "NODE_TIMEOUT"


async def test_workflow_api_endpoint_and_rbac(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Employee can run workflow via API; Viewer is denied with 403."""
    await seed_database(db_session)

    viewer_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "viewer@nexus-demo.example", "password": DEFAULT_DEMO_PASSWORD},
    )
    viewer_token = viewer_login.json()["access_token"]
    denied = await client.post(
        "/api/v1/workflows/run",
        headers={"Authorization": f"Bearer {viewer_token}"},
        json={"request": "Find all overdue invoices"},
    )
    assert denied.status_code == 403

    emp_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "employee@nexus-demo.example", "password": DEFAULT_DEMO_PASSWORD},
    )
    emp_token = emp_login.json()["access_token"]
    run_res = await client.post(
        "/api/v1/workflows/run",
        headers={"Authorization": f"Bearer {emp_token}"},
        json={"request": "Find all overdue invoices and identify top five customers"},
    )
    assert run_res.status_code == 200
    body = run_res.json()
    assert body["status"] == "completed"
    assert body["database_results"]["metrics"]["overdue_invoice_count"] == 2

    run_in_db = await db_session.scalar(select(AgentRun).limit(1))
    assert run_in_db is not None
