# Nexus Agents — Implementation Roadmap

## Phase 1: System Architecture and Technical Design (Current Phase)
- **Deliverables**: `docs/architecture.md`, `docs/agent-design.md`, `docs/database-design.md`, `docs/api-specification.md`, `docs/security-design.md`, `docs/workflow-diagrams.md`, `docs/implementation-roadmap.md`.
- **Exit Criteria**: Architecture reviewed for complexity, security, and dependencies; user approval obtained.

## Phase 2: Backend Foundation, Config, Database & Auth
- **Prerequisites**: Phase 1 approved.
- **Scope**:
  - Monorepo scaffolding (`backend/`, `.gitignore`, `.env.example`, `README.md`).
  - `pydantic-settings` config, `structlog` structured logging, FastAPI app factory, `/health` & `/ready`.
  - SQLAlchemy 2.0 async models + Alembic initial migration + idempotent seed script (`customers`, `invoices`, `transactions`, `users`, governance tables).
  - JWT auth & RBAC dependencies + baseline `pytest` suite.
  - `backend/Dockerfile`, `infra/docker-compose.yml`, `.github/workflows/ci.yml`.

## Phase 3: Provider-Independent LLM Gateway & Observability
- **Prerequisites**: Phase 2 complete and tests passing.
- **Scope**:
  - `LLMGateway` supporting `ollama` and `openai_compatible` providers, role-based model routing, timeouts, bounded retries, and Pydantic structured output validation.
  - Langfuse tracing integration (gracefully no-op when unconfigured).
  - Unit & integration tests with deterministic fake LLM provider + optional live Ollama smoke test.

## Phase 4: Controlled Tools & Nexus Knowledge Integration
- **Prerequisites**: Phase 3 complete.
- **Scope**:
  - `ToolRegistry` enforcing RBAC, Pydantic input/output validation, approval flags, idempotency locks, and audit logging.
  - `NexusKnowledgeClient` (async REST client with retries, timeouts, citation mapping, insufficient-evidence detection).
  - Parameterized Database tools (`get_customer_by_id`, `search_customers`, `list_customer_invoices`, `get_overdue_invoices`, `list_transactions`, `calculate_account_metrics`).
  - Action tools (`draft_customer_notification`, `send_customer_email`, `create_invoice_follow_up`, `update_invoice_status`).

## Phase 5: LangGraph Multi-Agent Orchestration & HITL
- **Prerequisites**: Phase 4 complete.
- **Scope**:
  - `AgentState` and LangGraph state graph with conditional routing, parallel `research` + `database` fan-out, and `PostgresSaver` checkpointing.
  - Implementations of Supervisor, Research, Database, Report, and Action agents.
  - Workflow & Approval API routes (`/api/v1/workflows/runs`, `/api/v1/approvals/{id}/decision`, SSE events, `/api/v1/audit-logs`).
  - Agent workflow evaluation tests (routing, citation preservation, insufficient evidence, RBAC, HITL pause/resume, idempotency).

## Phase 6: Frontend Application (Next.js + shadcn/ui)
- **Prerequisites**: Phase 5 API stable.
- **Scope**:
  - Next.js + TypeScript + Tailwind CSS + shadcn/ui + React Query setup in `frontend/`.
  - Auth login, Assistant Console (plan, live trace, citations, report), HITL Approval Queue, Audit Log & Data Explorer.
  - Frontend typecheck, lint, and build verification.

## Phase 7: End-to-End Verification, Hardening & Documentation
- **Prerequisites**: Phase 6 complete.
- **Scope**:
  - Full Docker Compose verification, CI pipeline validation, expanded agent evaluation suite, and final operational runbooks.
