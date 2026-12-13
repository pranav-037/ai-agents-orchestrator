# Nexus Agents — Security & Governance Design

## 1. Authentication

- **API Authentication**: Stateless JWT Bearer tokens (`Authorization: Bearer <token>`) signed with `JWT_SECRET_KEY` (HS256/RS256 via environment configuration) with short-lived access tokens (`ACCESS_TOKEN_EXPIRE_MINUTES`).
- **Password Hashing**: `argon2` or `bcrypt` via `passlib`/`pwdlib` for local user accounts.
- **Service-to-Service (Nexus Knowledge)**: Outbound requests include a dedicated service credential (`NEXUS_KNOWLEDGE_API_KEY`) plus `X-User-Role` and `X-Correlation-ID` headers.
- **Zero Hardcoded Secrets**: All keys, DB URLs, and JWT secrets are loaded via `pydantic-settings` from environment variables.

---

## 2. Role-Based Access Control (RBAC)

Five enterprise roles with least-privilege permission sets:

| Role | `workflow:create/read` | `knowledge:read` | `db:read` | `report:generate` | `action:propose` | `approval:decide` | `action:execute` | `audit:read` |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`viewer`** | Read own | Yes | No | No | No | No | No | No |
| **`analyst`** | Yes | Yes | Yes | Yes | No | No | No | Own runs |
| **`operator`** | Yes | Yes | Yes | Yes | Yes | No | No | Own runs |
| **`approver`** | Yes | Yes | Yes | Yes | Yes | Yes | Yes (via approval) | All |
| **`admin`** | Yes | Yes | Yes | Yes | Yes | Yes | Yes (via approval) | All |

### Enforcement Points
1. **API Middleware / Dependencies**: Verifies JWT and attaches `CurrentUser(id, role)` to request context.
2. **Supervisor Planning**: Constrains `ExecutionPlan` based on `user_role` (e.g., `analyst` cannot trigger `ActionPrep`).
3. **ToolRegistry**: Re-checks `tool.required_permissions` before every tool invocation (defense-in-depth).
4. **Approval Endpoint**: Enforces `approval:decide` (`approver` or `admin`). Optional `REQUIRE_SEPARATION_OF_DUTIES=true` setting prevents the user who initiated the `workflow_run` from approving their own action.

---

## 3. Human-in-the-Loop (HITL) Security Model

1. **Immutable Proposal Snapshot**: `ApprovalRequest.proposed_parameters` stores the exact JSON parameters validated at `ActionPrep` time. When resumed, `ActionExec` executes **only** the stored `proposed_parameters`—the LLM cannot mutate parameters post-approval.
2. **Expiration**: Approvals have an `expires_at` timestamp (default 24h). Expired approvals cannot be executed.
3. **Explicit Decision Audit**: Every approval or rejection records `decided_by`, `decision_reason`, and `decided_at` in both `approval_requests` and `audit_logs`.

---

## 4. Duplicate Action Prevention (Idempotency)

- Every `ProposedAction` generates a deterministic `idempotency_key` (e.g., SHA-256 of `run_id + tool_name + canonical_json(parameters)`).
- Before executing any mutating tool (`is_mutating=True`):
  1. Acquire a short-lived Redis lock (if Redis is configured) or `INSERT ... ON CONFLICT DO NOTHING` into `idempotency_records` with `status='in_progress'`.
  2. If a record already exists with `status='completed'`, return the cached result or raise `DuplicateOperationError` without re-executing the side effect.
  3. On completion, update `idempotency_records.status = 'completed'` and store `response_payload` in the same DB transaction where applicable.

---

## 5. Injection & Data Exposure Mitigations

- **SQL Injection**: Zero raw SQL string interpolation. The Database Agent can only invoke fixed, parameterized SQLAlchemy repository functions with Pydantic-validated inputs and clamped `limit` values.
- **Prompt Injection**:
  - Untrusted text from Nexus Knowledge documents or customer notes is delimited as data in prompts, never concatenated as system instructions.
  - Even if prompt injection attempts to trigger an action, `ToolRegistry` enforces RBAC, Pydantic schema validation, and mandatory HITL approval for all state-changing tools.
- **PII & Log Hygiene**: Structured logs redact `Authorization` headers, passwords, API keys, and full email bodies; `audit_logs` record metadata and resource IDs.
