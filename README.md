# Nexus Agents

Enterprise-grade AI Agent Orchestration Platform for **NexusAI**.

## Architecture & Design Docs

- [System Architecture](docs/architecture.md)
- [Agent & Tool Design](docs/agent-design.md)
- [Database Design](docs/database-design.md)
- [API Specification](docs/api-specification.md)
- [Security Design](docs/security-design.md)
- [Workflow Diagrams](docs/workflow-diagrams.md)
- [Implementation Roadmap](docs/implementation-roadmap.md)

## Repository Structure

```text
nexus-agents/
├── backend/
│   ├── app/
│   │   ├── api/            # FastAPI routes
│   │   ├── agents/         # Specialist agent modules (Phase 5)
│   │   ├── graph/          # LangGraph orchestration (Phase 5)
│   │   ├── tools/          # Controlled tool registry (Phase 4)
│   │   ├── integrations/   # LLM Gateway & Nexus Knowledge client (Phases 3-4)
│   │   ├── database/       # Async SQLAlchemy engine, models & migrations
│   │   ├── security/       # Auth & RBAC
│   │   ├── approvals/      # Human-in-the-loop approval service
│   │   ├── observability/  # Structured logging & Langfuse tracing
│   │   ├── schemas/        # Pydantic request/response schemas
│   │   ├── core/           # Settings & error handling
│   │   └── main.py         # FastAPI application entrypoint
│   ├── tests/              # Pytest suite
│   ├── Dockerfile
│   └── pyproject.toml
├── frontend/
│   ├── app/                # Next.js App Router pages & layouts
│   ├── components/         # Shared UI & provider components (shadcn/ui)
│   ├── features/           # Feature modules
│   ├── hooks/              # React Query hooks
│   ├── lib/                # Utilities
│   ├── services/           # Typed API client & services
│   ├── types/              # TypeScript domain types
│   └── Dockerfile
├── docs/                   # Phase 1 architecture documentation
├── .github/workflows/      # CI workflow
├── .env.example            # Environment variable template
└── docker-compose.yml      # PostgreSQL, Redis, Backend, Frontend stack
```

## Prerequisites

- Python 3.12+ (`uv` or `pip`)
- Node.js 20+ (`npm`)
- PostgreSQL 16+ (or Docker Desktop / Docker Compose)

## Configuration

Copy `.env.example` to `.env` and update values for your environment:

```bash
cp .env.example .env
```

Never commit `.env` or real credentials.

## Local Development

### 1. Backend (FastAPI)

```bash
cd backend
uv venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
uv pip install --python .venv/Scripts/python.exe -e ".[dev]"

uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

- Liveness check: `http://localhost:8000/health`
- Readiness & DB check: `http://localhost:8000/ready`
- Swagger UI: `http://localhost:8000/docs`
- Auth & RBAC endpoints: `POST /api/v1/auth/login`, `POST /api/v1/auth/register`, `GET /api/v1/auth/me`, `GET/POST /api/v1/users`, `GET /api/v1/customers`, `GET /api/v1/invoices`, `GET /api/v1/audit-logs`

Run backend migrations and seed demo data:

```bash
cd backend
alembic upgrade head
python -m app.database.seed
```

Run backend checks:

```bash
cd backend
pytest -v
ruff check app tests
mypy app
```

### 2. Frontend (Next.js)

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000`.

Run frontend checks:

```bash
cd frontend
npm run typecheck
npm run lint
npm run build
```

## Docker Compose

Start PostgreSQL, Redis, Backend, and Frontend together:

```bash
docker compose up --build
```
