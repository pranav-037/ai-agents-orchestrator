# Nexus Agents — API Specification & Frontend Integration

All API endpoints are served under `/api/v1` (except `/health` and `/ready`), use JSON request/response bodies, and return structured error envelopes:

```json
{
  "error": {
    "code": "PERMISSION_DENIED",
    "message": "Role 'analyst' is not authorized to propose actions.",
    "correlation_id": "req_01J..."
  }
}
```

---

## 1. Endpoints

### 1.1 Health & Readiness
- `GET /health` — Liveness probe (`200 OK`, `{"status": "ok"}`).
- `GET /ready` — Readiness probe; verifies PostgreSQL connectivity (`200 OK` or `503 Service Unavailable`).

### 1.2 Authentication
- `POST /api/v1/auth/login`
  - Request: `{"email": "operator@nexus.local", "password": "..."}`
  - Response: `{"access_token": "...", "token_type": "bearer", "user": {"id": "...", "email": "...", "role": "operator"}}`
- `GET /api/v1/auth/me`
  - Response: Current authenticated user profile and permissions.

### 1.3 Workflow Orchestration
- `POST /api/v1/workflows/runs`
  - Auth: `analyst`, `operator`, `approver`, `admin`
  - Request: `{"request": "Check Acme Corp overdue invoices, refund policy, and draft a reminder"}`
  - Response (`202 Accepted` or `200 OK` when fast):
    ```json
    {
      "run_id": "uuid",
      "status": "running",
      "correlation_id": "uuid",
      "created_at": "2026-12-13T13:00:00Z"
    }
    ```
- `GET /api/v1/workflows/runs`
  - Query params: `status`, `limit` (default 20, max 100), `offset`.
  - Response: Paginated list of `WorkflowRunSummary`.
- `GET /api/v1/workflows/runs/{run_id}`
  - Response: Full `WorkflowRunDetail` including `execution_plan`, `research_result` (with `citations`), `database_result`, `final_report`, `pending_approval` (if `awaiting_approval`), `final_response`, and `errors`.
- `GET /api/v1/workflows/runs/{run_id}/events`
  - Server-Sent Events (SSE) stream emitting node transitions (`supervisor_planned`, `research_completed`, `database_completed`, `report_generated`, `awaiting_approval`, `completed`, `failed`).

### 1.4 Human-in-the-Loop Approvals
- `GET /api/v1/approvals`
  - Auth: `approver`, `admin` (or `operator` viewing own runs)
  - Query params: `status` (`pending`, `approved`, `rejected`, `expired`), `limit`, `offset`.
- `POST /api/v1/approvals/{approval_id}/decision`
  - Auth: `approver`, `admin` (`approval:decide`)
  - Request:
    ```json
    {
      "decision": "approved",
      "reason": "Verified overdue balance and policy compliance."
    }
    ```
  - Behavior: Atomically updates `ApprovalRequest`, writes `AuditLog`, and resumes the paused LangGraph workflow from its PostgreSQL checkpoint.
  - Response: Updated `ApprovalRequest` + resulting `WorkflowRunDetail` status.

### 1.5 Enterprise Data Explorer (Read-Only UI Support)
- `GET /api/v1/customers` — Paginated customer list.
- `GET /api/v1/invoices` — Paginated invoice list with `status` filter (`overdue`, `open`, etc.).

### 1.6 Audit Logs
- `GET /api/v1/audit-logs`
  - Auth: `approver`, `admin` (all logs), `analyst`/`operator` (scoped to own `run_id`s).
  - Query params: `run_id`, `event_type`, `limit`, `offset`.

---

## 2. Frontend Integration Architecture (Next.js + React Query)

- **API Client (`src/lib/api.ts`)**: Typed fetch wrapper injecting `Authorization: Bearer <token>` and parsing structured error envelopes.
- **Data Fetching (TanStack React Query)**:
  - `useWorkflowRuns()` / `useWorkflowRun(runId)` with conditional `refetchInterval: 2000` while `status === "running"` (augmented or replaced by SSE `/events` stream).
  - `useCreateWorkflowRun()` mutation invalidates `["workflowRuns"]` on success.
  - `usePendingApprovals()` polls or refreshes on workflow state change.
  - `useApprovalDecision()` mutation submits approve/reject and invalidates both `["approvals"]` and `["workflowRun", runId]`.
- **UI Views**:
  1. **Assistant Console**: Natural-language prompt input, live execution plan & agent step timeline, final response, and expandable `StructuredReport` + `Citation` cards.
  2. **Approval Queue**: Pending `ApprovalRequest` cards showing `tool_name`, `impact_level`, exact `proposed_parameters`, and Approve/Reject actions with mandatory reason on rejection.
  3. **Audit & Data Explorer**: Filterable `audit_logs` table and customer/invoice overview.
