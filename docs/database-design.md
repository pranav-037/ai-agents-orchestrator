# Nexus Agents — PostgreSQL Database Design

## 1. Entity-Relationship Diagram

```mermaid
erDiagram
    USERS ||--o{ WORKFLOW_RUNS : initiates
    USERS ||--o{ APPROVAL_REQUESTS : decides
    CUSTOMERS ||--o{ INVOICES : owns
    CUSTOMERS ||--o{ TRANSACTIONS : has
    INVOICES ||--o{ TRANSACTIONS : settles
    INVOICES ||--o{ INVOICE_FOLLOW_UPS : tracks
    WORKFLOW_RUNS ||--o{ APPROVAL_REQUESTS : pauses_for
    WORKFLOW_RUNS ||--o{ AUDIT_LOGS : emits
    APPROVAL_REQUESTS ||--o| IDEMPOTENCY_RECORDS : guards

    USERS {
        uuid id PK
        string email UK
        string full_name
        string role
        string hashed_password
        boolean is_active
        timestamptz created_at
    }

    CUSTOMERS {
        uuid id PK
        string customer_code UK
        string name
        string contact_email
        string tier
        string status
        timestamptz created_at
        timestamptz updated_at
    }

    INVOICES {
        uuid id PK
        uuid customer_id FK
        string invoice_number UK
        numeric amount
        string currency
        string status
        date issued_date
        date due_date
        timestamptz created_at
        timestamptz updated_at
    }

    TRANSACTIONS {
        uuid id PK
        uuid customer_id FK
        uuid invoice_id FK
        string transaction_ref UK
        string type
        numeric amount
        string currency
        string status
        timestamptz occurred_at
    }

    INVOICE_FOLLOW_UPS {
        uuid id PK
        uuid invoice_id FK
        uuid created_by_run_id FK
        text note
        date follow_up_date
        timestamptz created_at
    }

    WORKFLOW_RUNS {
        uuid id PK
        uuid user_id FK
        text user_request
        string status
        jsonb execution_plan
        jsonb final_report
        text final_response
        text error_message
        string correlation_id
        timestamptz created_at
        timestamptz updated_at
        timestamptz completed_at
    }

    APPROVAL_REQUESTS {
        uuid id PK
        uuid run_id FK
        string tool_name
        jsonb proposed_parameters
        text action_summary
        string impact_level
        string idempotency_key UK
        string status
        uuid decided_by FK
        text decision_reason
        timestamptz expires_at
        timestamptz created_at
        timestamptz decided_at
    }

    IDEMPOTENCY_RECORDS {
        uuid id PK
        string idempotency_key UK
        string operation_name
        string status
        jsonb response_payload
        timestamptz created_at
        timestamptz updated_at
    }

    AUDIT_LOGS {
        uuid id PK
        uuid run_id FK
        uuid actor_user_id FK
        string actor_type
        string event_type
        string resource_type
        string resource_id
        jsonb details
        string correlation_id
        timestamptz created_at
    }
```

---

## 2. Table Specifications

### 2.1 Business Domain Tables

1. **`customers`**
   - `id` (`UUID`, PK), `customer_code` (`VARCHAR(32)`, unique, indexed), `name` (`VARCHAR(255)`), `contact_email` (`VARCHAR(255)`), `tier` (`VARCHAR(32)`: `standard`, `enterprise`, `strategic`), `status` (`VARCHAR(32)`: `active`, `suspended`, `inactive`), `created_at`, `updated_at`.
2. **`invoices`**
   - `id` (`UUID`, PK), `customer_id` (`UUID`, FK -> `customers.id`), `invoice_number` (`VARCHAR(64)`, unique, indexed), `amount` (`NUMERIC(14, 2)`), `currency` (`CHAR(3)` default `'USD'`), `status` (`VARCHAR(32)`: `draft`, `open`, `overdue`, `in_collection`, `disputed`, `paid`, `void`), `issued_date` (`DATE`), `due_date` (`DATE`, indexed), `created_at`, `updated_at`.
   - Composite index on `(customer_id, status, due_date)` for fast overdue queries.
3. **`transactions`**
   - `id` (`UUID`, PK), `customer_id` (`UUID`, FK -> `customers.id`), `invoice_id` (`UUID`, FK -> `invoices.id`, nullable), `transaction_ref` (`VARCHAR(64)`, unique), `type` (`VARCHAR(32)`: `payment`, `refund`, `credit_memo`), `amount` (`NUMERIC(14, 2)`), `currency` (`CHAR(3)`), `status` (`VARCHAR(32)`: `pending`, `settled`, `failed`), `occurred_at` (`TIMESTAMPTZ`, indexed).
4. **`invoice_follow_ups`**
   - `id` (`UUID`, PK), `invoice_id` (`UUID`, FK -> `invoices.id`), `created_by_run_id` (`UUID`, FK -> `workflow_runs.id`), `note` (`TEXT`), `follow_up_date` (`DATE`), `created_at` (`TIMESTAMPTZ`).

### 2.2 Orchestration, Governance & Audit Tables

5. **`users`**
   - `id` (`UUID`, PK), `email` (`VARCHAR(255)`, unique), `full_name` (`VARCHAR(255)`), `role` (`VARCHAR(32)`: `viewer`, `analyst`, `operator`, `approver`, `admin`), `hashed_password` (`VARCHAR(255)`), `is_active` (`BOOLEAN`), `created_at` (`TIMESTAMPTZ`).
6. **`workflow_runs`**
   - `id` (`UUID`, PK — also used as LangGraph `thread_id`), `user_id` (`UUID`, FK -> `users.id`), `user_request` (`TEXT`), `status` (`VARCHAR(32)`: `queued`, `running`, `awaiting_approval`, `completed`, `rejected`, `failed`), `execution_plan` (`JSONB`), `final_report` (`JSONB`), `final_response` (`TEXT`), `error_message` (`TEXT`), `correlation_id` (`VARCHAR(64)`, indexed), `created_at`, `updated_at`, `completed_at`.
7. **`approval_requests`**
   - `id` (`UUID`, PK), `run_id` (`UUID`, FK -> `workflow_runs.id`, indexed), `tool_name` (`VARCHAR(128)`), `proposed_parameters` (`JSONB` — immutable snapshot of exact parameters to execute), `action_summary` (`TEXT`), `impact_level` (`VARCHAR(16)`), `idempotency_key` (`VARCHAR(128)`, unique), `status` (`VARCHAR(32)`: `pending`, `approved`, `rejected`, `expired`), `decided_by` (`UUID`, FK -> `users.id`, nullable), `decision_reason` (`TEXT`, nullable), `expires_at` (`TIMESTAMPTZ`), `created_at`, `decided_at`.
8. **`idempotency_records`**
   - `id` (`UUID`, PK), `idempotency_key` (`VARCHAR(128)`, unique), `operation_name` (`VARCHAR(128)`), `status` (`VARCHAR(32)`: `in_progress`, `completed`, `failed`), `response_payload` (`JSONB`), `created_at`, `updated_at`.
9. **`audit_logs`**
   - Append-only governance log: `id` (`UUID`, PK), `run_id` (`UUID`, nullable, indexed), `actor_user_id` (`UUID`, nullable), `actor_type` (`VARCHAR(32)`: `user`, `agent`, `system`), `event_type` (`VARCHAR(64)`, indexed), `resource_type` (`VARCHAR(64)`), `resource_id` (`VARCHAR(128)`), `details` (`JSONB`), `correlation_id` (`VARCHAR(64)`), `created_at` (`TIMESTAMPTZ`, indexed).

### 2.3 LangGraph Checkpoint Tables
Managed by `langgraph-checkpoint-postgres` (`AsyncPostgresSaver.setup()`), stored in the same PostgreSQL database (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations`). This guarantees atomic persistence of workflow state alongside `workflow_runs` and `approval_requests`.

---

## 3. Migration & Precision Rules
- **Currency**: Always `NUMERIC(14, 2)` in PostgreSQL and `Decimal` in Python — never `float`.
- **Timestamps**: Always `TIMESTAMPTZ` in UTC.
- **Migrations**: Managed exclusively via **Alembic** (`backend/alembic/`). No `Base.metadata.create_all()` in production.
- **Testing**: Unit/API tests can run against async SQLite (`aiosqlite`) for fast local feedback, while PostgreSQL-specific features (`JSONB`, `PostgresSaver`, migrations) are verified against PostgreSQL in CI/Docker.
