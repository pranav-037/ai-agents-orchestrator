# Nexus Agents — System Architecture

## 1. Overview

**Nexus Agents** is the multi-agent orchestration layer of the **NexusAI** platform. It accepts complex natural-language enterprise requests, decomposes them into structured execution plans, coordinates five specialized AI agents via **LangGraph**, retrieves enterprise knowledge from **Nexus Knowledge** via REST API, queries structured business data in **PostgreSQL** through controlled tools, generates evidence-backed reports, and executes authorized state-changing operations only after **human-in-the-loop (HITL)** approval.

### Design Principles
- **Separation of Concerns**: API routes handle HTTP/auth/validation; orchestration services manage LangGraph execution; agents encapsulate reasoning and tool calls; tools enforce schema, RBAC, and idempotency.
- **No Unrestricted Execution**: No raw SQL generation or arbitrary shell/code execution. All data access and side effects go through typed, permissioned tools.
- **Evidence & Citation Integrity**: Every factual claim in reports must trace back to either a Nexus Knowledge citation or a Database tool result. Insufficient evidence is explicitly surfaced rather than fabricated.
- **Provider Independence**: An internal `LLMGateway` abstracts Ollama (local) and OpenAI-compatible hosted APIs behind a unified interface with bounded retries, timeouts, and structured output validation.
- **Resumable & Auditable**: LangGraph checkpoints persist workflow state in PostgreSQL, enabling pause/resume for HITL approvals and full auditability.

---

## 2. High-Level System Architecture

```mermaid
flowchart TB
    User["Enterprise User / Operator"] --> FE["Next.js Frontend (TypeScript, Tailwind, shadcn/ui, React Query)"]
    FE -->|"HTTPS / REST + SSE"| API["FastAPI Backend (API Layer)"]

    subgraph Core["Nexus Agents Backend"]
        API --> Auth["Auth & RBAC Middleware"]
        Auth --> Orch["Workflow Orchestrator Service"]
        Orch --> LG["LangGraph Runtime (Supervisor, Research, Database, Report, Action)"]
        LG --> Gateway["Provider-Independent LLM Gateway"]
        LG --> Tools["Controlled Tool Registry (RBAC + Idempotency + Validation)"]
        Orch --> Audit["Structured Audit Logger"]
    end

    subgraph Data["Persistence & State"]
        PG[("PostgreSQL (Business Data, Audit, Approvals, LangGraph Checkpoints)")]
        Redis[("Redis (Optional: Rate Limiting, Short-Lived Cache, Idempotency Lock)")]
    end

    subgraph External["External & AI Services"]
        NK["Nexus Knowledge (REST API — Enterprise RAG)"]
        Ollama["Ollama (Local LLM Inference)"]
        OpenAI["OpenAI-Compatible Hosted APIs"]
        Langfuse["Langfuse (LLM Tracing & Observability)"]
    end

    LG --> PG
    Tools --> PG
    Audit --> PG
    API --> Redis
    Tools -->|"REST + Bearer/Service Token"| NK
    Gateway --> Ollama
    Gateway --> OpenAI
    Gateway -->|"Async Trace Spans"| Langfuse
```

---

## 3. Component Responsibilities

| Component | Technology | Responsibility |
| :--- | :--- | :--- |
| **Frontend UI** | Next.js, TypeScript, Tailwind CSS, shadcn/ui, React Query | Request submission, live execution/plan status, citation & report viewer, HITL approval queue, audit & data explorer. |
| **API Layer** | FastAPI, Pydantic v2 | Request validation, JWT/session authentication, RBAC enforcement, SSE/polling status endpoints, approval endpoints. |
| **Workflow Orchestrator** | Python service layer | Creates `workflow_runs`, initializes `AgentState`, invokes LangGraph `ainvoke`/`astream`, handles `interrupt` pauses and `Command(resume=...)`. |
| **LangGraph Runtime** | LangGraph + `PostgresSaver` | Stateful directed graph execution, conditional routing, parallel fan-out (`research` + `database` when independent), checkpoint persistence. |
| **LLM Gateway** | Custom adapter over LangChain/HTTP | Provider-independent chat & structured-output calls for Ollama and OpenAI-compatible endpoints; enforces timeouts, bounded retries, and token/latency telemetry. |
| **Controlled Tool Registry** | Python + Pydantic | Central registry of typed tools with input/output validation, RBAC permission checks, approval flags, and idempotency enforcement. |
| **PostgreSQL** | PostgreSQL 16 + SQLAlchemy 2.0 + Alembic | Stores business domain tables (`customers`, `invoices`, `transactions`), governance tables (`workflow_runs`, `approval_requests`, `audit_logs`, `idempotency_records`), and LangGraph checkpoints. |
| **Redis (Justified Use)** | Redis 7 | Optional distributed idempotency locks (preventing concurrent duplicate action execution) and API rate limiting. System degrades gracefully to DB-backed locks if Redis is disabled. |
| **Nexus Knowledge** | External REST service | Enterprise document search and RAG retrieval. Nexus Agents consumes it strictly over HTTP with timeouts, retries, and citation preservation. |
| **Observability** | Langfuse + `structlog` | Correlated JSON application logs (`request_id`, `run_id`, `user_id`) and LLM/agent trace spans in Langfuse (optional when unconfigured). |

---

## 4. Provider-Independent LLM Gateway

The `LLMGateway` decouples agent logic from specific model vendors:

- **Supported Providers**:
  - `ollama`: Local inference via `OLLAMA_BASE_URL` (e.g., `http://localhost:11434`).
  - `openai_compatible`: Any OpenAI-spec endpoint via `LLM_BASE_URL` and `LLM_API_KEY` (OpenAI, Azure OpenAI, vLLM, Groq, Together, etc.).
- **Capabilities**:
  - `generate_structured(messages, schema, role_tier)` — enforces Pydantic schema output with bounded repair/retry.
  - `generate_text(messages, role_tier)` — standard completion for synthesis/drafting.
  - **Role Tiers**: Allows mapping `supervisor`/`report` to a stronger reasoning model and `research`/`database`/`action` to a faster or local model via configuration.
  - **Resilience**: Per-call timeout (`LLM_TIMEOUT_SECONDS`), bounded exponential backoff (`LLM_MAX_RETRIES`), and circuit-breaker error classification (`LLMProviderError`, `LLMTimeoutError`, `LLMOutputValidationError`).

---

## 5. Nexus Knowledge Integration Contract

Nexus Agents does **not** embed, chunk, or vector-index documents. It delegates all RAG operations to **Nexus Knowledge** via a typed `NexusKnowledgeClient`.

### Expected REST Contract
- **Endpoint**: `POST {NEXUS_KNOWLEDGE_BASE_URL}/api/v1/query` (configurable path)
- **Authentication**: `Authorization: Bearer {NEXUS_KNOWLEDGE_API_KEY}` (service-to-service) + `X-Correlation-ID` + `X-User-Role` (for document ACL filtering if supported).
- **Request Payload**:
  ```json
  {
    "query": "string",
    "top_k": 5,
    "filters": {
      "department": "finance",
      "document_type": "policy"
    },
    "include_metadata": true
  }
  ```
- **Response Payload**:
  ```json
  {
    "answer": "string | null",
    "chunks": [
      {
        "chunk_id": "string",
        "document_id": "string",
        "document_title": "string",
        "source_uri": "string",
        "content": "string",
        "score": 0.89,
        "metadata": {
          "page": 4,
          "section": "Refund Policy",
          "updated_at": "2026-10-01T00:00:00Z"
        }
      }
    ],
    "total_matches": 5
  }
  ```
- **Contract Safeguards**:
  - If `chunks` is empty or max `score < KNOWLEDGE_MIN_RELEVANCE_SCORE`, the Research Agent must flag `insufficient_evidence = true` rather than guessing.
  - Timeout (`NEXUS_KNOWLEDGE_TIMEOUT_SECONDS`, default 15s) and bounded retries (max 2 retries on `502`/`503`/`504`/network errors).
  - If Nexus Knowledge is unreachable, return a structured `KnowledgeServiceUnavailableError` so the Supervisor can either report partial results or fail gracefully.

---

## 6. Deployment & Runtime Topology

- **Local Development**: FastAPI (`uvicorn`) + Next.js (`npm run dev`) + local Ollama + PostgreSQL (or Docker Compose).
- **Containerized (Docker Compose)**: `frontend`, `backend`, `postgres`, `redis`, and optional `ollama` / `langfuse` profiles.
- **CI/CD (GitHub Actions)**: Lint (`ruff`), typecheck (`mypy`), backend tests (`pytest`), frontend lint/typecheck/build (`npm run build`).
