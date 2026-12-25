# Nexus Agents

Enterprise-grade AI Agent Orchestration Platform for **NexusAI**.

Nexus Agents accepts complex natural-language operations requests, decomposes them into structured plans via **LangGraph**, coordinates five specialized agents, retrieves enterprise knowledge from **Nexus Knowledge** via REST API, queries structured business data in **PostgreSQL** through controlled tools, generates evidence-backed reports, and executes state-changing operations only after **human-in-the-loop (HITL)** approval.

---

## Features

- **Stateful Multi-Agent Orchestration (LangGraph)**: Conditional routing, parallel execution of independent `Research` + `Database` branches, bounded iterations, tool-call limits, and per-node timeouts.
- **Provider-Independent LLM Gateway**: Supports local **Ollama** inference and **OpenAI-compatible** hosted APIs with structured Pydantic outputs, tool calling, timeouts, and bounded retries.
- **Nexus Knowledge Integration**: Connects to the external Nexus Knowledge RAG engine (`POST /api/v1/retrieve` and `POST /api/v1/generate`) with citation preservation, ACL header forwarding, and insufficient-evidence detection.
- **Controlled Tool Registry**: 11 typed, permissioned tools with Pydantic input/output validation, RBAC enforcement, approval gates, timeouts, and audit logging. No raw SQL or arbitrary code execution.
- **Human-in-the-Loop Approval & Idempotency**: LangGraph `interrupt` / `Command(resume=...)` workflow pausing, SHA-256 payload integrity verification, separation of duties, expiration/cancellation, and `idempotency_key` duplicate prevention.
- **Enterprise SaaS Frontend**: Next.js 15 + TypeScript + Tailwind CSS + shadcn/ui + React Query console with 7 views (Dashboard, AI Workspace, Execution Monitor, Approval Centre, Execution History, Analytics, Settings).
- **Observability & Evaluation**: Langfuse-compatible tracing with PII/credential redaction and a 60-case automated evaluation suite across 11 categories.

---

## Architecture Diagram

```mermaid
flowchart TB
    User["Enterprise User / Approver"] --> FE["Next.js Frontend (7 SaaS Views)"]
    FE -->|"HTTPS / REST + JWT"| API["FastAPI Backend"]

    subgraph Core["Nexus Agents Backend"]
        API --> Auth["JWT Auth & 4-Role RBAC"]
        Auth --> Orch["LangGraph Orchestrator (Supervisor, Research, Database, Report, Action)"]
        Orch --> Gateway["Provider-Independent LLM Gateway"]
        Orch --> Tools["Controlled Tool Registry (RBAC + Approval + Audit)"]
        Orch --> Approvals["ApprovalService (Payload Integrity + Idempotency)"]
        Orch --> Trace["Tracer (PII Redaction + Langfuse Export)"]
    end

    Orch --> PG[("PostgreSQL 16 (Business Data, Approvals, ActionLogs, AuditLogs)")]
    Tools -->|"REST + X-API-Key / Bearer"| NK["Nexus Knowledge (RAG Engine)"]
    Gateway --> Ollama["Ollama (Local)"]
    Gateway --> OpenAI["OpenAI-Compatible APIs"]
    Trace --> Langfuse["Langfuse"]
```

Additional design docs:
- [System Architecture](docs/architecture.md) | [Workflow Diagrams](docs/workflow-diagrams.md)
- [Agent & Tool Design](docs/agent-design.md) | [Controlled Tool Contracts](docs/tool-contracts.md)
- [Database Design](docs/database-design.md) | [Security Design](docs/security-design.md)
- [API Specification](docs/api-specification.md) | [Nexus Knowledge Contract](docs/nexus-knowledge-integration.md)
- [Evaluation Report](docs/evaluation-report.md)

---

## Technology Stack

- **Backend**: Python 3.12+, FastAPI, LangGraph, Pydantic v2, SQLAlchemy 2.0 (Async), Alembic, `structlog`, `httpx`, `pyjwt`, `pwdlib[argon2]`
- **Frontend**: Next.js 15, TypeScript, Tailwind CSS v4, shadcn/ui, TanStack React Query, Lucide Icons
- **Data & Infrastructure**: PostgreSQL 16, Redis 7 (optional), Docker, Docker Compose, GitHub Actions
- **AI & Observability**: Ollama, OpenAI-compatible APIs, Nexus Knowledge REST API, Langfuse

---

## Installation & Environment Configuration

1. **Clone the repository** and copy `.env.example` to `.env`:
   ```bash
   cp .env.example .env
   ```
2. **Configure required variables in `.env`** (never commit `.env` or real credentials):
   - `DATABASE_URL`: PostgreSQL async URL (`postgresql+asyncpg://user:pass@host:5432/nexus_agents`) or `sqlite+aiosqlite:///./nexus_dev.db` for local testing.
   - `JWT_SECRET_KEY`: Strong random secret (32+ chars).
   - `LLM_PROVIDER`: `ollama` (with `OLLAMA_BASE_URL`, `OLLAMA_MODEL_REASONING`, `OLLAMA_MODEL_FAST`) or `openai_compatible` (with `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL_REASONING`, `LLM_MODEL_FAST`).
   - `NEXUS_KNOWLEDGE_BASE_URL` & `NEXUS_KNOWLEDGE_API_KEY`: Connection to Nexus Knowledge.
   - `EMAIL_PROVIDER` / `TICKET_PROVIDER`: `disabled` (safe default), `smtp`, or `webhook`.
   - `LANGFUSE_ENABLED`: `false` or `true` with `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY`.

---

## Local & Docker Startup

### Option A: Local Development

**Backend:**
```bash
cd backend
uv venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
uv pip install -e ".[dev]"

alembic upgrade head
python -m app.database.seed
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

**Frontend:**
```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000` (Frontend) and `http://localhost:8000/docs` (Swagger UI).

### Option B: Docker Compose

```bash
docker compose up --build
```

Run migrations and seed inside the backend container:
```bash
docker compose exec backend alembic upgrade head
docker compose exec backend python -m app.database.seed
```

---

## Core Agents

1. **Supervisor Agent**: Classifies requests, builds `TaskPlan`, routes conditionally (including parallel `Research` + `Database` fan-out), enforces `max_iterations`, inspects outputs, and synthesizes `final_response`.
2. **Research Agent**: Queries Nexus Knowledge (`get_company_policy`, `search_company_documents`), preserves document IDs/sections/pages, and flags `insufficient_evidence`.
3. **Database Agent**: Calls parameterized SQLAlchemy tools (`get_overdue_invoices`, `get_customer_details`, `get_invoice_summary`, `calculate_outstanding_amount`) to compute metrics and rank top customers.
4. **Report Agent**: Combines structured PostgreSQL facts and unstructured Nexus Knowledge evidence into a validated report (`generate_structured_report`) while preserving citations and limitations.
5. **Action Agent**: Drafts reminder emails (`draft_email`), generates deterministic `idempotency_key`s, and triggers LangGraph `interrupt` for human approval before any mutating operation (`send_customer_email`, `create_support_ticket`, `update_invoice_status`).

---

## Security Architecture

- **Authentication**: Argon2 password hashing (`pwdlib`) + signed JWT Bearer tokens (`pyjwt`). User identity is always derived from validated tokens, never unverified request bodies.
- **RBAC**: Four roles (`Admin`, `Manager`, `Employee`, `Viewer`) enforced at API routes and re-checked inside `ToolRegistry.execute`.
- **Approval Integrity**: `ApprovalService` hashes `proposed_parameters` with SHA-256 at approval time (`ApprovalInvalidatedError` if modified), enforces `require_separation_of_duties`, validates `expires_at`, and prevents duplicate execution via `ActionLog.idempotency_key`.
- **Observability Hygiene**: `sanitize_trace_data` redacts passwords, API keys, tokens, and email addresses from trace metadata.

---

## API Documentation

Interactive OpenAPI / Swagger UI is available at `GET /docs` (`/openapi.json`). Key endpoints:
- `GET /health`, `GET /ready` — Liveness & database readiness checks
- `POST /api/v1/auth/login`, `POST /api/v1/auth/register`, `GET /api/v1/auth/me`
- `GET/POST /api/v1/users` — Admin user provisioning
- `GET /api/v1/customers`, `GET /api/v1/invoices`, `GET /api/v1/audit-logs`
- `POST /api/v1/workflows/run`, `GET /api/v1/workflows`, `GET /api/v1/workflows/{run_id}`, `GET /api/v1/workflows/analytics/summary`, `GET /api/v1/workflows/system/overview`
- `GET /api/v1/approvals`, `POST /api/v1/approvals/{id}/decision`, `POST /api/v1/approvals/{id}/cancel`, `GET /api/v1/approvals/actions/logs`

---

## Example Workflow & Portfolio Demonstration

Run the 10-step end-to-end demonstration (task decomposition -> parallel DB + Research -> report -> action draft -> human approval -> controlled execution -> resumed final response -> trace spans):

```bash
cd backend
python -m app.graph.demo
```

Prompt demonstrated:
> *"Find overdue invoices, identify the five customers with the highest outstanding balances, retrieve the payment follow-up policy, generate a report and draft reminder emails."*

---

## Evaluation Methodology

Run the 60-case evaluation suite across 11 categories:

```bash
cd backend
python -m evals.runner
# Optional live LLM comparison:
python -m evals.runner --live-llm --provider ollama --model llama3.1:8b
```

Latest measured results (`deterministic` / `heuristic-planner` baseline) are recorded in [docs/evaluation-report.md](docs/evaluation-report.md): **59/60 passed (98.3%)**, `100.0%` routing accuracy, `100.0%` tool selection accuracy, `100.0%` approval compliance, `46.67 ms` average latency (`53.0 ms` p50, `93.0 ms` p95).

---

## Frontend Views

The Next.js console (`frontend/app/`) provides 7 dark-mode enterprise SaaS pages:
- **Dashboard (`/`)**: KPI strip, execution breakdown, top tools, recent workflows.
- **AI Workspace (`/workspace`)**: Conversational task runner, live trace, report & citation inspector.
- **Execution Monitor (`/monitor`)**: Step-by-step payload accordion, Execution Flow nodes, Summary/JSON/Logs tabs.
- **Approval Centre (`/approvals`)**: Pending action payloads, Approve & Execute / Reject / Cancel controls, action logs.
- **Execution History (`/history`)**: Searchable, filterable workflow audit table.
- **Analytics (`/analytics`)**: Completion rate, latency, error rate, agent & tool usage bars.
- **Settings (`/settings`)**: User profile & permissions, LLM config, integration health, RBAC-filtered tools.

---

## Known Limitations & Future Improvements

- **Checkpointer Persistence**: Currently uses LangGraph's in-process `MemorySaver` (`app/graph/checkpointer.py`); production multi-replica deployments should swap to `AsyncPostgresSaver` (`langgraph-checkpoint-postgres`).
- **Docker Verification**: `docker` and `psql` are not installed in the local authoring environment; Docker Compose configs are provided and validated structurally, and automated tests run against `aiosqlite` with mocked HTTP transports for external services.
- **Future Improvements**: Real-time SSE streaming (`/events`) for long-running workflows, PostgreSQL `AsyncPostgresSaver` checkpointing, and live multi-model LLM evaluation runs in CI.
