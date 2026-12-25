from typing import Any

from app.agents.runtime import AgentRuntime
from app.graph.state import AgentError, AgentState, ReportData
from app.tools.base import ToolError


class ReportAgent:
    """Combines database and research results into a validated multi-source report."""

    name = "report_agent"

    async def run(self, state: AgentState, runtime: AgentRuntime) -> dict[str, Any]:
        db_res = state.get("database_results")
        res_res = state.get("research_results")
        plan = state.get("task_plan")

        database_facts: list[str] = []
        document_evidence: list[str] = []
        metrics: dict[str, Any] = {}
        citations: list[dict[str, Any]] = []
        evidence_gaps: list[str] = []

        if db_res is not None:
            database_facts.append(db_res.summary)
            metrics.update(db_res.metrics)
            for cust in db_res.top_customers:
                database_facts.append(
                    f"Customer {cust.get('customer_name')}: "
                    f"outstanding=${cust.get('outstanding_amount')}, "
                    f"overdue_invoices={cust.get('overdue_invoice_count')}"
                )

        if res_res is not None:
            document_evidence.append(res_res.summary)
            citations.extend(res_res.citations)
            if res_res.insufficient_evidence:
                evidence_gaps.extend(
                    res_res.evidence_gaps
                    or ["Insufficient enterprise policy evidence retrieved."]
                )

        current_calls = state.get("tool_call_count", 0)
        max_calls = state.get("max_tool_calls", 15)

        try:
            report_out = await runtime.call_tool(
                "generate_structured_report",
                {
                    "title": "Accounts Receivable & Policy Compliance Report",
                    "objective": plan.goal if plan else state["user_request"][:300],
                    "database_facts": database_facts,
                    "document_evidence": document_evidence,
                    "findings": database_facts + document_evidence,
                    "metrics": metrics,
                    "citations": citations,
                    "evidence_gaps": evidence_gaps,
                },
                current_calls,
                max_calls,
            )
            data = report_out.model_dump()
            return {
                "selected_agent": self.name,
                "current_stage": "reported",
                "tool_call_count": 1,
                "report_data": ReportData.model_validate(data),
                "execution_trace": ["report_agent:generated"],
            }
        except ToolError as exc:
            return {
                "selected_agent": self.name,
                "errors": [
                    AgentError(
                        agent=self.name,
                        code=exc.code,
                        message=exc.message,
                        recoverable=True,
                    )
                ],
                "execution_trace": [f"report_agent:error:{exc.code}"],
            }
