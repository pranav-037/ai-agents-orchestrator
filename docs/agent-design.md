# Nexus Agents — Agent & Tool Design

## 1. Shared `AgentState` Schema

All LangGraph nodes operate on a strongly typed shared `AgentState` (`TypedDict` / Pydantic-validated sub-models). Reducers (`Annotated[list[...], operator.add]`) are used for append-only collections so parallel branches (`research` and `database`) merge cleanly without overwriting each other.

```python
class ExecutionPlan(BaseModel):
    goal: str
    needs_research: bool
    needs_database: bool
    needs_report: bool
    needs_action: bool
    research_queries: list[str]
    database_tasks: list[str]
    action_intent: str | None = None
    rationale: str

class Citation(BaseModel):
    chunk_id: str
    document_id: str
    document_title: str
    source_uri: str
    excerpt: str
    score: float
    metadata: dict[str, Any] = {}

class ResearchResult(BaseModel):
    summary: str
    findings: list[str]
    citations: list[Citation]
    insufficient_evidence: bool
    evidence_gaps: list[str] = []

class DatabaseResult(BaseModel):
    summary: str
    records: dict[str, Any]          # Keyed by tool/query label
    calculations: dict[str, Any] = {}
    row_counts: dict[str, int] = {}

class StructuredReport(BaseModel):
    title: str
    executive_summary: str
    sections: list[ReportSection]
    key_metrics: dict[str, Any]
    citations: list[Citation]
    data_sources: list[str]
    limitations: list[str]

class ProposedAction(BaseModel):
    action_id: str
    tool_name: str
    parameters: dict[str, Any]
    summary: str
    impact_level: Literal["low", "medium", "high"]
    idempotency_key: str
    requires_approval: bool = True

class ApprovalDecision(BaseModel):
    approval_id: str
    status: Literal["pending", "approved", "rejected", "expired"]
    decided_by: str | None = None
    reason: str | None = None
    decided_at: datetime | None = None

class AgentError(BaseModel):
    agent: str
    code: str
    message: str
    recoverable: bool
    timestamp: datetime

class AgentState(TypedDict):
    run_id: str
    user_id: str
    user_role: Literal["viewer", "analyst", "operator", "approver", "admin"]
    user_request: str
    correlation_id: str

    # Planning & routing
    plan: ExecutionPlan | None
    current_step: str

    # Specialist outputs
    research_result: ResearchResult | None
    database_result: DatabaseResult | None
    report: StructuredReport | None

    # Action & HITL
    proposed_action: ProposedAction | None
    approval: ApprovalDecision | None
    action_execution_result: dict[str, Any] | None

    # Governance & trace
    errors: Annotated[list[AgentError], operator.add]
    execution_trace: Annotated[list[str], operator.add]
    final_response: str | None
```

---

## 2. Core Agents

### 2.1 Supervisor Agent
- **Responsibilities**:
  - Parse natural-language user requests and validate intent against user role.
  - Decompose requests into an `ExecutionPlan` (`needs_research`, `needs_database`, `needs_report`, `needs_action`).
  - Route work conditionally (single branch, parallel `research` + `database`, or direct response).
  - Synthesize the final user-facing response from specialist outputs, surfacing any errors or evidence gaps honestly.
- **Input Schema**: `run_id`, `user_request`, `user_role`, and (on finalization) `research_result`, `database_result`, `report`, `action_execution_result`, `approval`, `errors`.
- **Output Schema**: `ExecutionPlan` (planning phase) or `final_response: str` (finalization phase), plus `execution_trace`.
- **Available Tools**: None (pure orchestration and reasoning via `LLMGateway`).
- **Permissions**: `workflow:create`, `workflow:read`. Cannot directly mutate business data or call external systems.
- **Failure Conditions**:
  - `LLMProviderError` / `LLMTimeoutError` during planning.
  - `LLMOutputValidationError` if structured `ExecutionPlan` fails Pydantic validation after bounded retries.
  - Unauthorized intent (e.g., `viewer` requesting an action) -> skips `action` and notes permission restriction.
- **Dependencies**: `LLMGateway` (reasoning tier), `AgentState`.

### 2.2 Research Agent
- **Responsibilities**:
  - Formulate targeted queries from `plan.research_queries`.
  - Call Nexus Knowledge REST tools to retrieve enterprise documents.
  - Synthesize findings while strictly preserving `Citation` objects (`chunk_id`, `document_id`, `document_title`, `source_uri`, `score`).
  - Detect and flag `insufficient_evidence = True` when no chunks meet `KNOWLEDGE_MIN_RELEVANCE_SCORE` or results do not answer the query.
- **Input Schema**: `plan.research_queries`, `user_request`, `user_role`, `correlation_id`.
- **Output Schema**: `ResearchResult` (appended to `AgentState.research_result`).
- **Available Tools**: `search_enterprise_knowledge`, `get_knowledge_document_metadata`.
- **Permissions**: `knowledge:read`.
- **Failure Conditions**:
  - `KnowledgeServiceUnavailableError` (Nexus Knowledge HTTP 5xx or timeout after retries).
  - `PermissionDeniedError` if user role lacks `knowledge:read`.
  - Empty/low-relevance results -> not a crash; returns `insufficient_evidence=True`.
- **Dependencies**: `NexusKnowledgeClient`, `LLMGateway`, `ToolRegistry`.

### 2.3 Database Agent
- **Responsibilities**:
  - Translate `plan.database_tasks` into calls to controlled, parameterized PostgreSQL tools.
  - Retrieve customer, invoice, and transaction records.
  - Perform authorized aggregations/calculations (e.g., overdue totals, customer balance).
  - Never generate or execute raw/unrestricted SQL.
- **Input Schema**: `plan.database_tasks`, `user_request`, `user_role`, `correlation_id`.
- **Output Schema**: `DatabaseResult` (appended to `AgentState.database_result`).
- **Available Tools**: `get_customer_by_id`, `search_customers`, `list_customer_invoices`, `get_overdue_invoices`, `list_transactions`, `calculate_account_metrics`.
- **Permissions**: `db:read`.
- **Failure Conditions**:
  - `ToolValidationError` (invalid customer ID, date range, or filter).
  - `DatabaseQueryError` (connection failure or query timeout).
  - `PermissionDeniedError` if user role lacks `db:read`.
- **Dependencies**: `ToolRegistry`, PostgreSQL read repositories, `LLMGateway`.

### 2.4 Report Agent
- **Responsibilities**:
  - Combine structured `database_result` and unstructured `research_result` into a coherent, validated `StructuredReport`.
  - Preserve all `Citation` references and list `data_sources` (tool names / table scopes).
  - Explicitly document `limitations` (e.g., insufficient policy evidence, partial DB results).
- **Input Schema**: `user_request`, `research_result`, `database_result`, `errors`.
- **Output Schema**: `StructuredReport` (`AgentState.report`).
- **Available Tools**: None (pure synthesis via `LLMGateway` structured output).
- **Permissions**: `report:generate`.
- **Failure Conditions**:
  - `LLMOutputValidationError` if output fails `StructuredReport` schema validation.
  - Missing upstream data -> produces a partial report with explicit `limitations`.
- **Dependencies**: `LLMGateway` (reasoning tier).

### 2.5 Action Agent
- **Responsibilities**:
  - **Preparation Phase (`ActionPrep`)**: Inspect `plan.action_intent`, `database_result`, and `report` to construct a `ProposedAction` with validated parameters and a deterministic `idempotency_key`. Persist an `ApprovalRequest` and trigger LangGraph `interrupt`.
  - **Execution Phase (`ActionExec`)**: Only after `approval.status == "approved"`, verify RBAC, check idempotency record, execute the approved tool, and record the outcome in `audit_logs`.
- **Input Schema**: `plan.action_intent`, `report`, `database_result`, `user_role`, `approval`.
- **Output Schema**: `ProposedAction` + `ApprovalDecision` (Prep), `action_execution_result` (Exec).
- **Available Tools**: `draft_customer_notification`, `send_customer_email`, `create_invoice_follow_up`, `update_invoice_status`.
- **Permissions**:
  - `action:propose` (required in `ActionPrep`: `operator`, `approver`, `admin`).
  - `action:execute` + `approval:decide` (verified before `ActionExec`: approver/admin must have approved).
- **Failure Conditions**:
  - `PermissionDeniedError` (user cannot propose actions, or reviewer lacked `approval:decide`).
  - `DuplicateOperationError` (idempotency key already executed).
  - `ToolExecutionError` (downstream email/DB update failure).
  - `ApprovalRejectedError` / `ApprovalExpiredError` -> cleanly skips execution and notifies Supervisor.
- **Dependencies**: `ToolRegistry`, `ApprovalService`, `IdempotencyService`, `AuditService`, `LLMGateway`.

---

## 3. Controlled Tool Registry & Contracts

All tools inherit from a base `BaseTool` contract enforced by `ToolRegistry.execute(tool_name, params, context)`:
1. Validate `context.user_role` against `tool.required_permissions`.
2. Validate `params` against `tool.input_schema` (Pydantic).
3. If `tool.requires_approval` is `True`, forbid direct execution outside an approved `ApprovalRequest`.
4. If `tool.is_mutating` is `True`, require and lock `idempotency_key`.
5. Enforce bounded timeout and structured error mapping.
6. Validate output against `tool.output_schema` and emit an `AuditLog` entry.

### 3.1 Knowledge Tools (Research Agent)

| Tool Name | Purpose | Input Schema | Output Schema | Permissions | Approval Required | Error Handling |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `search_enterprise_knowledge` | Query Nexus Knowledge REST API for relevant document chunks. | `{query: str, top_k: int (1..20), filters: dict \| None}` | `{chunks: list[Citation], total_matches: int, insufficient_evidence: bool}` | `knowledge:read` | No | Timeout (15s), max 2 retries on 5xx; maps HTTP errors to `KnowledgeServiceUnavailableError`. |
| `get_knowledge_document_metadata` | Fetch metadata for a specific document ID from Nexus Knowledge. | `{document_id: str}` | `{document_id: str, title: str, source_uri: str, updated_at: datetime, metadata: dict}` | `knowledge:read` | No | Returns `DocumentNotFoundError` on 404; bounded retry on 5xx. |

### 3.2 Database Tools (Database Agent — Parameterized, No Raw SQL)

| Tool Name | Purpose | Input Schema | Output Schema | Permissions | Approval Required | Error Handling |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `get_customer_by_id` | Fetch single customer profile by UUID or external code. | `{customer_id: UUID \| None, customer_code: str \| None}` | `{customer: CustomerSummary \| None}` | `db:read` | No | Validates at least one identifier; returns `None` if not found; `DatabaseQueryError` on DB failure. |
| `search_customers` | Search customers by name, tier, or status with pagination. | `{query: str \| None, status: str \| None, limit: int (1..50), offset: int}` | `{customers: list[CustomerSummary], total: int}` | `db:read` | No | Clamps `limit <= 50` to prevent unbounded scans; `ToolValidationError` on invalid status. |
| `list_customer_invoices` | List invoices for a customer, optionally filtered by status/date. | `{customer_id: UUID, status: str \| None, date_from: date \| None, date_to: date \| None, limit: int (1..100)}` | `{invoices: list[InvoiceSummary], total: int}` | `db:read` | No | Validates date range (`date_from <= date_to`); parameterized SQLAlchemy query. |
| `get_overdue_invoices` | Retrieve overdue invoices across customers or for one customer. | `{customer_id: UUID \| None, min_days_overdue: int (>=0), limit: int (1..100)}` | `{invoices: list[OverdueInvoiceSummary], total_overdue_amount: Decimal}` | `db:read` | No | Bounded `limit`; Decimal arithmetic for currency precision. |
| `list_transactions` | List payment/credit transactions for an invoice or customer. | `{customer_id: UUID \| None, invoice_id: UUID \| None, limit: int (1..100)}` | `{transactions: list[TransactionSummary], total: int}` | `db:read` | No | Requires `customer_id` or `invoice_id`; parameterized query only. |
| `calculate_account_metrics` | Compute authorized KPIs (total billed, paid, outstanding, overdue ratio). | `{customer_id: UUID, as_of_date: date \| None}` | `{total_billed: Decimal, total_paid: Decimal, outstanding: Decimal, overdue_amount: Decimal, overdue_invoice_count: int}` | `db:read` | No | Uses server-side SQLAlchemy aggregations + Python `Decimal`; raises `NotFoundError` if customer missing. |

### 3.3 Action Tools (Action Agent — State-Changing)

| Tool Name | Purpose | Input Schema | Output Schema | Permissions | Approval Required | Error Handling |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `draft_customer_notification` | Generate a structured email/notification draft (non-mutating preview). | `{customer_id: UUID, subject: str, body: str, channel: Literal["email", "slack"]}` | `{draft_id: str, preview: dict}` | `action:propose` | No (preview only) | Validates customer exists and non-empty subject/body. |
| `send_customer_email` | Send an approved email notification to a customer contact (logged/dispatched). | `{customer_id: UUID, recipient_email: EmailStr, subject: str, body: str, idempotency_key: str}` | `{delivery_id: str, status: Literal["sent", "queued"], sent_at: datetime}` | `action:execute` | **Yes** | Checks `idempotency_key` before dispatch; records `AuditLog`; bounded retry on transient SMTP/provider failure. |
| `create_invoice_follow_up` | Record an authorized follow-up task / reminder note against an invoice. | `{invoice_id: UUID, note: str, follow_up_date: date, idempotency_key: str}` | `{follow_up_id: UUID, invoice_id: UUID, created_at: datetime}` | `action:execute` | **Yes** | Verifies invoice exists; enforces `idempotency_key`; transactional DB write. |
| `update_invoice_status` | Transition an invoice status (e.g., `open` -> `disputed` or `in_collection`). | `{invoice_id: UUID, new_status: Literal["open", "in_collection", "disputed", "paid"], reason: str, idempotency_key: str}` | `{invoice_id: UUID, previous_status: str, new_status: str, updated_at: datetime}` | `action:execute` | **Yes** | Enforces valid state transitions; atomic DB update + `AuditLog` in same transaction. |
