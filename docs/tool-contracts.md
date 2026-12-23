# Nexus Agents — Controlled Tool Contracts

All tools are registered in `ToolRegistry` (`backend/app/tools/registry.py`) and executed exclusively via `ToolRegistry.execute(tool_name, raw_arguments, context)`.

## Execution Security Pipeline
1. **Tool Lookup**: Unknown tool names raise `ToolNotFoundError` (`404`).
2. **Input Validation**: Arguments are validated against `input_schema` (`ToolValidationError`, `422`).
3. **Identity Verification**: Requires an active authenticated `User` on `ToolContext`.
4. **RBAC Check**: Verifies all `required_permissions`; denied attempts write an `access_denied` `AuditLog` and raise `ToolPermissionError` (`403`).
5. **Approval Gate**: If `requires_approval=True` and `context.approval_granted=False`, writes `tool_approval_blocked` and raises `ToolApprovalRequiredError` (`403`).
6. **Bounded Execution**: Runs `asyncio.wait_for(..., timeout=tool.timeout_seconds)` (`ToolTimeoutError` on timeout, `ToolExecutionError` on DB/runtime errors).
7. **Output Validation & Audit**: Validates result against `output_schema` (`ToolOutputValidationError` on mismatch) and records `tool_executed` in `AuditLog`.

---

## Registered Tools

### Database Tools (`backend/app/tools/database_tools.py`)
All database tools use parameterized SQLAlchemy queries only — no raw SQL is exposed.

1. **`get_overdue_invoices`**
   - **Permission**: `invoices:read` | **Approval Required**: No | **Timeout**: `10.0s`
   - **Input**: `{customer_id?: UUID, min_days_overdue: int (0..3650, default 0), limit: int (1..100, default 25)}`
   - **Output**: `{invoices: list[OverdueInvoiceItem], total_overdue_amount: Decimal, count: int}`
   - **Errors**: `ToolExecutionError` on SQLAlchemy errors.

2. **`get_customer_details`**
   - **Permission**: `records:read` | **Approval Required**: No | **Timeout**: `10.0s`
   - **Input**: `{customer_id?: UUID, customer_code?: str (2..32)}` (at least one required)
   - **Output**: `{found: bool, customer?: CustomerDetailsRecord}`
   - **Errors**: `ToolValidationError` if neither identifier is provided; `ToolExecutionError` on DB error.

3. **`get_invoice_summary`**
   - **Permission**: `invoices:read` | **Approval Required**: No | **Timeout**: `10.0s`
   - **Input**: `{invoice_id?: UUID, invoice_number?: str (2..64)}` (at least one required)
   - **Output**: `{found: bool, invoice_id?, invoice_number?, customer_id?, customer_name?, amount?, paid_amount?, remaining_amount?, currency?, status?, issued_date?, due_date?}`
   - **Errors**: `ToolValidationError` if neither identifier is provided; `ToolExecutionError` on DB error.

4. **`calculate_outstanding_amount`**
   - **Permission**: `invoices:read` | **Approval Required**: No | **Timeout**: `10.0s`
   - **Input**: `{customer_id: UUID}`
   - **Output**: `{customer_id: UUID, customer_name: str, total_billed: Decimal, total_paid: Decimal, outstanding_amount: Decimal, overdue_invoice_count: int, currency: str}`
   - **Errors**: `ToolExecutionError` if customer is not found or DB query fails.

---

### Knowledge Tools (`backend/app/tools/knowledge_tools.py`)
Delegate retrieval to the external **Nexus Knowledge** REST API (`POST /api/v1/query`).

5. **`search_company_documents`**
   - **Permission**: `records:read` | **Approval Required**: No | **Timeout**: `20.0s`
   - **Input**: `{query: str (2..500), top_k: int (1..20, default 5), filters?: dict}`
   - **Output**: `{query: str, answer?: str, chunks: list[KnowledgeChunk], total_matches: int, insufficient_evidence: bool}`
   - **Errors**: `KnowledgeServiceUnavailableError` (`503`) after bounded retries.

6. **`get_company_policy`**
   - **Permission**: `records:read` | **Approval Required**: No | **Timeout**: `20.0s`
   - **Input**: `{policy_topic: str (2..200), department?: str (<=64), top_k: int (1..10, default 5)}`
   - **Output**: `{policy_topic: str, summary?: str, citations: list[KnowledgeChunk], insufficient_evidence: bool}`
   - **Errors**: `KnowledgeServiceUnavailableError` (`503`) after bounded retries.

---

### Reporting Tools (`backend/app/tools/reporting_tools.py`)

7. **`generate_structured_report`**
   - **Permission**: `workflows:run` | **Approval Required**: No | **Timeout**: `60.0s`
   - **Input**: `{title: str, objective: str, findings: list[str], metrics: dict, citations: list[dict], evidence_gaps: list[str]}`
   - **Output**: `{title: str, executive_summary: str, sections: list[ReportSection], key_metrics: dict, citations: list[dict], limitations: list[str]}`
   - **Behavior**: Uses `LLMGateway.generate_structured` when configured on `ToolContext`, or deterministic structured assembly when `llm_gateway` is omitted.

---

### Action Tools (`backend/app/tools/action_tools.py`)

8. **`draft_email`**
   - **Permission**: `workflows:run` | **Approval Required**: No (non-mutating preview; sending requires approval in Phase 5) | **Timeout**: `10.0s`
   - **Input**: `{recipient_email: EmailStr, subject: str (2..200), body: str (5..10000), customer_name?: str}`
   - **Output**: `{draft_id: str, recipient_email: EmailStr, subject: str, body: str, requires_send_approval: bool, status: str}`
