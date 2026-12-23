from decimal import Decimal
from typing import Any

from app.agents.runtime import AgentRuntime
from app.graph.state import AgentError, AgentState, DatabaseResult
from app.tools.base import ToolError


class DatabaseAgent:
    """Retrieves structured business records and metrics via controlled DB tools."""

    name = "database_agent"

    async def run(self, state: AgentState, runtime: AgentRuntime) -> dict[str, Any]:
        plan = state.get("task_plan")
        top_limit = plan.top_customers_limit if plan else 5

        tool_calls_used = 0
        current_total_calls = state.get("tool_call_count", 0)
        max_calls = state.get("max_tool_calls", 15)

        try:
            overdue_out = await runtime.call_tool(
                "get_overdue_invoices",
                {"min_days_overdue": 0, "limit": 100},
                current_total_calls + tool_calls_used,
                max_calls,
            )
            tool_calls_used += 1
            overdue_data = overdue_out.model_dump()
            overdue_invoices: list[dict[str, Any]] = overdue_data.get("invoices") or []

            seen_customer_ids: list[str] = []
            for inv in overdue_invoices:
                cid = str(inv["customer_id"])
                if cid not in seen_customer_ids:
                    seen_customer_ids.append(cid)

            customer_metrics: list[dict[str, Any]] = []
            for cid in seen_customer_ids[: max(top_limit, 5)]:
                if current_total_calls + tool_calls_used + 2 > max_calls:
                    break
                calc_out = await runtime.call_tool(
                    "calculate_outstanding_amount",
                    {"customer_id": cid},
                    current_total_calls + tool_calls_used,
                    max_calls,
                )
                tool_calls_used += 1
                calc_data = calc_out.model_dump()

                details_out = await runtime.call_tool(
                    "get_customer_details",
                    {"customer_id": cid},
                    current_total_calls + tool_calls_used,
                    max_calls,
                )
                tool_calls_used += 1
                details_data = details_out.model_dump()
                cust_profile = details_data.get("customer") or {}

                customer_metrics.append(
                    {
                        "customer_id": cid,
                        "customer_name": calc_data.get("customer_name"),
                        "contact_email": cust_profile.get("contact_email"),
                        "tier": cust_profile.get("tier"),
                        "total_billed": str(calc_data.get("total_billed", "0.00")),
                        "total_paid": str(calc_data.get("total_paid", "0.00")),
                        "outstanding_amount": str(calc_data.get("outstanding_amount", "0.00")),
                        "overdue_invoice_count": calc_data.get("overdue_invoice_count", 0),
                    }
                )

            customer_metrics.sort(
                key=lambda c: Decimal(str(c.get("outstanding_amount", "0.00"))),
                reverse=True,
            )
            top_customers = customer_metrics[:top_limit]

            total_overdue = str(overdue_data.get("total_overdue_amount", "0.00"))
            summary = (
                f"Found {len(overdue_invoices)} overdue invoice(s) totaling ${total_overdue}, "
                f"across {len(top_customers)} top customer(s) by outstanding amount."
            )
            return {
                "selected_agent": self.name,
                "tool_call_count": tool_calls_used,
                "database_results": DatabaseResult(
                    summary=summary,
                    overdue_invoices=[
                        {k: str(v) for k, v in inv.items()} for inv in overdue_invoices
                    ],
                    top_customers=top_customers,
                    metrics={
                        "overdue_invoice_count": len(overdue_invoices),
                        "total_overdue_amount": total_overdue,
                        "top_customers_count": len(top_customers),
                    },
                ),
                "execution_trace": [f"database_agent:overdue={len(overdue_invoices)}"],
            }
        except ToolError as exc:
            return {
                "selected_agent": self.name,
                "tool_call_count": tool_calls_used,
                "errors": [
                    AgentError(
                        agent=self.name,
                        code=exc.code,
                        message=exc.message,
                        recoverable=True,
                    )
                ],
                "execution_trace": [f"database_agent:error:{exc.code}"],
            }
