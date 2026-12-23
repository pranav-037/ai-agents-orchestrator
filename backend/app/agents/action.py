import hashlib
import json
import uuid
from typing import Any

from app.agents.runtime import AgentRuntime
from app.graph.state import AgentError, AgentState, ProposedAction
from app.tools.base import ToolError


def _make_idempotency_key(task_id: str, tool_name: str, params: dict[str, Any]) -> str:
    canonical = json.dumps(params, sort_keys=True, default=str)
    digest = hashlib.sha256(f"{task_id}:{tool_name}:{canonical}".encode()).hexdigest()
    return f"idem-{digest[:32]}"


class ActionAgent:
    """Prepares proposed operations and drafts reminders; never bypasses approval."""

    name = "action_agent"

    async def run(self, state: AgentState, runtime: AgentRuntime) -> dict[str, Any]:
        db_res = state.get("database_results")
        top_customers = db_res.top_customers if db_res else []
        task_id = state["task_id"]

        current_calls = state.get("tool_call_count", 0)
        max_calls = state.get("max_tool_calls", 15)
        tool_calls_used = 0
        proposed: list[ProposedAction] = []

        targets = [c for c in top_customers if c.get("contact_email")]
        if not targets:
            return {
                "selected_agent": self.name,
                "current_stage": "action_skipped",
                "approval_status": "not_required",
                "execution_trace": ["action_agent:no_targets"],
            }

        for cust in targets[:5]:
            recipient = str(cust["contact_email"])
            cust_name = str(cust.get("customer_name") or "Customer")
            outstanding = str(cust.get("outstanding_amount") or "0.00")
            subject = f"Payment Reminder: Outstanding Balance (${outstanding})"
            body = (
                f"Dear {cust_name} Accounts Payable Team,\n\n"
                f"Our records indicate an outstanding balance of ${outstanding} USD "
                f"with {cust.get('overdue_invoice_count', 0)} overdue invoice(s).\n"
                "Please remit payment per our company payment policy or contact "
                "billing support.\n\n"
                "Regards,\nNexusAI Operations"
            )
            try:
                draft_out = await runtime.call_tool(
                    "draft_email",
                    {
                        "recipient_email": recipient,
                        "subject": subject,
                        "body": body,
                        "customer_name": cust_name,
                    },
                    current_calls + tool_calls_used,
                    max_calls,
                )
                tool_calls_used += 1
                draft_data = draft_out.model_dump()
                send_params = {
                    "customer_id": str(cust.get("customer_id", "")),
                    "recipient_email": str(draft_data["recipient_email"]),
                    "subject": str(draft_data["subject"]),
                    "body": str(draft_data["body"]),
                    "draft_id": str(draft_data["draft_id"]),
                }
                proposed.append(
                    ProposedAction(
                        action_id=str(uuid.uuid4()),
                        tool_name="send_customer_email",
                        action_summary=(
                            f"Send payment reminder email to {cust_name} ({recipient}) "
                            f"for ${outstanding} outstanding"
                        ),
                        parameters=send_params,
                        impact_level="medium",
                        idempotency_key=_make_idempotency_key(
                            task_id, "send_customer_email", send_params
                        ),
                        requires_approval=True,
                    )
                )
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
                    "execution_trace": [f"action_agent:error:{exc.code}"],
                }

        return {
            "selected_agent": self.name,
            "current_stage": "awaiting_approval",
            "tool_call_count": tool_calls_used,
            "proposed_actions": proposed,
            "approval_status": "pending",
            "execution_trace": [f"action_agent:proposed={len(proposed)}"],
        }
