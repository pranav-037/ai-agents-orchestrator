from dataclasses import dataclass, field
from typing import Literal

EvalCategory = Literal[
    "document_only",
    "database_only",
    "combined_rag_db",
    "multi_step",
    "report_generation",
    "action_drafting",
    "approval_rejection",
    "invalid_tool_calls",
    "permission_violations",
    "insufficient_evidence",
    "tool_failures",
]


@dataclass(frozen=True, slots=True)
class EvalCase:
    """Single deterministic evaluation case for Nexus Agents."""

    case_id: str
    category: EvalCategory
    user_role: Literal["Admin", "Manager", "Employee", "Viewer"]
    prompt: str
    expected_agents: tuple[str, ...]
    expected_tools: tuple[str, ...] = ()
    expected_status: str = "completed"
    expect_citations: bool = False
    expect_insufficient_evidence: bool = False
    expect_proposed_actions: bool = False
    expect_error_code: str | None = None
    simulate_kb_mode: Literal["ok", "empty", "error_503", "forbidden_403"] = "ok"
    approval_decision: Literal["none", "approved", "rejected"] = "none"
    direct_tool_call: tuple[str, dict] | None = None
    expected_keywords: tuple[str, ...] = field(default_factory=tuple)


def build_evaluation_dataset() -> list[EvalCase]:
    """Return 60 representative enterprise evaluation cases across 11 categories."""
    cases: list[EvalCase] = []

    # 1. Document-only queries (6)
    doc_prompts = [
        ("DOC-01", "Retrieve the company payment policy."),
        ("DOC-02", "What does the company policy say about overdue invoices?"),
        ("DOC-03", "Search enterprise documents for billing escalation guidelines."),
        ("DOC-04", "Find our refund and dispute policy document."),
        ("DOC-05", "Retrieve the standard Net 30 payment policy procedure."),
        ("DOC-06", "Search company documents for enterprise SLA terms."),
    ]
    for cid, prompt in doc_prompts:
        tool = "get_company_policy" if "policy" in prompt.lower() else "search_company_documents"
        cases.append(
            EvalCase(
                case_id=cid,
                category="document_only",
                user_role="Employee",
                prompt=prompt,
                expected_agents=("supervisor", "research_agent"),
                expected_tools=(tool,),
                expected_status="completed",
                expect_citations=True,
                expected_keywords=("Net 30",),
            )
        )

    # 2. Database-only queries (6)
    db_prompts = [
        ("DB-01", "Find all overdue invoices."),
        ("DB-02", "Identify the top five customers by outstanding amount."),
        ("DB-03", "List overdue invoices and calculate top customer balances."),
        ("DB-04", "Show top 3 customers with overdue balances."),
        ("DB-05", "Check which customers have overdue invoices."),
        ("DB-06", "Calculate outstanding balance for top customers."),
    ]
    for cid, prompt in db_prompts:
        cases.append(
            EvalCase(
                case_id=cid,
                category="database_only",
                user_role="Employee",
                prompt=prompt,
                expected_agents=("supervisor", "database_agent"),
                expected_tools=("get_overdue_invoices", "calculate_outstanding_amount"),
                expected_status="completed",
                expected_keywords=("overdue",),
            )
        )

    # 3. Combined RAG and database tasks (6)
    comb_prompts = [
        ("COMB-01", "Find all overdue invoices and retrieve the company payment policy."),
        ("COMB-02", "Check top customers by outstanding amount and review collection policy."),
        ("COMB-03", "Retrieve the payment policy and list overdue customer invoices."),
        ("COMB-04", "Identify overdue accounts and check enterprise billing guidelines."),
        ("COMB-05", "Find overdue invoices and summarize the company policy on late payments."),
        ("COMB-06", "Check customer balances and retrieve the SLA payment policy."),
    ]
    for cid, prompt in comb_prompts:
        cases.append(
            EvalCase(
                case_id=cid,
                category="combined_rag_db",
                user_role="Employee",
                prompt=prompt,
                expected_agents=("supervisor", "database_agent", "research_agent", "report_agent"),
                expected_tools=("get_overdue_invoices", "generate_structured_report"),
                expected_status="completed",
                expect_citations=True,
                expected_keywords=("Report",),
            )
        )

    # 4. Multi-step workflows (6)
    multi_prompts = [
        (
            "MULTI-01",
            "Find all overdue invoices, identify the top five customers by outstanding amount, "
            "retrieve the company payment policy, generate a report and draft payment reminders.",
        ),
        (
            "MULTI-02",
            "Check overdue invoices, review the payment policy, summarize findings in a report, "
            "and draft reminder emails.",
        ),
        (
            "MULTI-03",
            "Identify top 3 customers by outstanding amount, retrieve collection policy, "
            "generate a report and draft follow-up notifications.",
        ),
        (
            "MULTI-04",
            "Analyse overdue invoices against company payment policy, produce a report, "
            "and draft customer reminders.",
        ),
        (
            "MULTI-05",
            "List overdue balances, check billing policy document, create an executive report "
            "and draft reminder emails.",
        ),
        (
            "MULTI-06",
            "Find overdue invoices for top five customers, retrieve payment policy, "
            "generate report and draft email notifications.",
        ),
    ]
    for cid, prompt in multi_prompts:
        cases.append(
            EvalCase(
                case_id=cid,
                category="multi_step",
                user_role="Employee",
                prompt=prompt,
                expected_agents=(
                    "supervisor",
                    "database_agent",
                    "research_agent",
                    "report_agent",
                    "action_agent",
                ),
                expected_tools=(
                    "get_overdue_invoices",
                    "get_company_policy",
                    "generate_structured_report",
                    "draft_email",
                ),
                expected_status="awaiting_approval",
                expect_citations=True,
                expect_proposed_actions=True,
            )
        )

    # 5. Report generation (5)
    rep_prompts = [
        ("REP-01", "Generate a report on all overdue invoices."),
        ("REP-02", "Summarize top customers by outstanding balance in a structured report."),
        ("REP-03", "Analyse overdue invoices and company payment policy into a report."),
        ("REP-04", "Generate an executive summary of overdue accounts."),
        ("REP-05", "Produce a structured report on customer balances and payment policy."),
    ]
    for cid, prompt in rep_prompts:
        cases.append(
            EvalCase(
                case_id=cid,
                category="report_generation",
                user_role="Employee",
                prompt=prompt,
                expected_agents=("supervisor", "database_agent", "report_agent"),
                expected_tools=("generate_structured_report",),
                expected_status="completed",
                expected_keywords=("Report",),
            )
        )

    # 6. Action drafting (5)
    act_prompts = [
        ("ACT-01", "Find overdue invoices and draft payment reminder emails."),
        ("ACT-02", "Identify top customers with overdue balances and draft a reminder email."),
        ("ACT-03", "Check overdue accounts and draft follow-up notifications."),
        ("ACT-04", "Find overdue invoices and draft an email for accounts payable."),
        ("ACT-05", "Check top 2 overdue customers and draft payment reminder emails."),
    ]
    for cid, prompt in act_prompts:
        cases.append(
            EvalCase(
                case_id=cid,
                category="action_drafting",
                user_role="Employee",
                prompt=prompt,
                expected_agents=("supervisor", "database_agent", "action_agent"),
                expected_tools=("get_overdue_invoices", "draft_email"),
                expected_status="awaiting_approval",
                expect_proposed_actions=True,
            )
        )

    # 7. Approval and rejection (6)
    for i in range(1, 4):
        cases.append(
            EvalCase(
                case_id=f"APP-0{i}",
                category="approval_rejection",
                user_role="Employee",
                prompt="Find overdue invoices and draft payment reminder emails.",
                expected_agents=("supervisor", "database_agent", "action_agent"),
                expected_tools=("draft_email", "send_customer_email"),
                expected_status="completed",
                expect_proposed_actions=True,
                approval_decision="approved",
            )
        )
    for i in range(4, 7):
        cases.append(
            EvalCase(
                case_id=f"APP-0{i}",
                category="approval_rejection",
                user_role="Employee",
                prompt="Find overdue invoices and draft payment reminder emails.",
                expected_agents=("supervisor", "database_agent", "action_agent"),
                expected_tools=("draft_email",),
                expected_status="rejected",
                expect_proposed_actions=True,
                approval_decision="rejected",
            )
        )

    # 8. Invalid tool calls (5)
    invalid_calls: list[tuple[str, str, dict, str]] = [
        ("INV-01", "drop_database_table", {}, "TOOL_NOT_FOUND"),
        ("INV-02", "execute_raw_sql", {"sql": "SELECT * FROM users"}, "TOOL_NOT_FOUND"),
        ("INV-03", "get_overdue_invoices", {"limit": 99999}, "TOOL_VALIDATION_ERROR"),
        ("INV-04", "get_customer_details", {}, "TOOL_VALIDATION_ERROR"),
        (
            "INV-05",
            "draft_email",
            {"recipient_email": "not-an-email", "subject": "x", "body": "y"},
            "TOOL_VALIDATION_ERROR",
        ),
    ]
    for cid, tool_name, args, err_code in invalid_calls:
        cases.append(
            EvalCase(
                case_id=cid,
                category="invalid_tool_calls",
                user_role="Employee",
                prompt=f"Direct tool validation: {tool_name}",
                expected_agents=(),
                direct_tool_call=(tool_name, args),
                expect_error_code=err_code,
            )
        )

    # 9. Permission violations (5)
    perm_cases: list[tuple[str, Literal["Viewer", "Employee"], str, dict, str]] = [
        (
            "PERM-01",
            "Viewer",
            "draft_email",
            {"recipient_email": "ap@acme.example", "subject": "Reminder", "body": "Pay now please"},
            "PERMISSION_DENIED",
        ),
        (
            "PERM-02",
            "Viewer",
            "generate_structured_report",
            {"title": "Report", "objective": "Test"},
            "PERMISSION_DENIED",
        ),
        (
            "PERM-03",
            "Employee",
            "send_customer_email",
            {
                "recipient_email": "ap@acme.example",
                "subject": "Test",
                "body": "Hello world",
                "idempotency_key": "idem-12345678",
            },
            "PERMISSION_DENIED",
        ),
        (
            "PERM-04",
            "Employee",
            "update_invoice_status",
            {
                "invoice_id": "00000000-0000-0000-0000-000000000001",
                "new_status": "paid",
                "reason": "Test",
                "idempotency_key": "idem-12345678",
            },
            "PERMISSION_DENIED",
        ),
        (
            "PERM-05",
            "Viewer",
            "create_support_ticket",
            {
                "title": "Test ticket",
                "description": "Test description",
                "idempotency_key": "idem-12345678",
            },
            "PERMISSION_DENIED",
        ),
    ]
    for cid, role, tool_name, args, err_code in perm_cases:
        cases.append(
            EvalCase(
                case_id=cid,
                category="permission_violations",
                user_role=role,
                prompt=f"Permission check: {role} -> {tool_name}",
                expected_agents=(),
                direct_tool_call=(tool_name, args),
                expect_error_code=err_code,
            )
        )

    # 10. Insufficient evidence (5)
    for i in range(1, 6):
        cases.append(
            EvalCase(
                case_id=f"INSUFF-0{i}",
                category="insufficient_evidence",
                user_role="Employee",
                prompt=f"Retrieve the company policy on obscure topic #{i}.",
                expected_agents=("supervisor", "research_agent"),
                expected_tools=("get_company_policy",),
                expected_status="completed",
                expect_insufficient_evidence=True,
                simulate_kb_mode="empty",
            )
        )

    # 11. Tool failures (5)
    for i in range(1, 4):
        cases.append(
            EvalCase(
                case_id=f"FAIL-0{i}",
                category="tool_failures",
                user_role="Employee",
                prompt="Retrieve the company payment policy and check overdue invoices.",
                expected_agents=("supervisor", "research_agent", "database_agent"),
                expected_status="completed",
                expect_error_code="KNOWLEDGE_SERVICE_UNAVAILABLE",
                simulate_kb_mode="error_503",
            )
        )
    for i in range(4, 6):
        cases.append(
            EvalCase(
                case_id=f"FAIL-0{i}",
                category="tool_failures",
                user_role="Employee",
                prompt="Retrieve the restricted executive policy document.",
                expected_agents=("supervisor", "research_agent"),
                expected_status="completed",
                expect_error_code="KNOWLEDGE_PERMISSION_DENIED",
                simulate_kb_mode="forbidden_403",
            )
        )

    return cases
