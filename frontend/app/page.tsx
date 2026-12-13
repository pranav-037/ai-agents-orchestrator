import { SystemStatusPanel } from "@/features/system-status/system-status-panel";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

export default function HomePage() {
  return (
    <main className="mx-auto max-w-6xl space-y-8 px-6 py-10">
      <header className="space-y-2 border-b border-slate-200 pb-6">
        <div className="flex items-center justify-between">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              NexusAI Platform
            </p>
            <h1 className="text-3xl font-bold tracking-tight text-slate-900">Nexus Agents</h1>
          </div>
          <span className="rounded-full bg-slate-900 px-3 py-1 text-xs font-medium text-white">
            Phase 2 · Infrastructure Shell
          </span>
        </div>
        <p className="max-w-2xl text-sm text-slate-600">
          Enterprise AI agent orchestration console. Live connectivity to the FastAPI backend and
          database readiness checks are displayed below.
        </p>
      </header>

      <section className="space-y-4">
        <h2 className="text-lg font-semibold text-slate-900">System Health & Connectivity</h2>
        <SystemStatusPanel />
      </section>

      <section className="grid gap-4 md:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Planned Core Agents</CardTitle>
            <CardDescription>Orchestrated via LangGraph in upcoming phases</CardDescription>
          </CardHeader>
          <CardContent className="text-sm text-slate-600">
            <ul className="list-disc space-y-1 pl-5">
              <li>Supervisor Agent — Decomposition, routing, and final synthesis</li>
              <li>Research Agent — Nexus Knowledge RAG integration with citations</li>
              <li>Database Agent — Controlled PostgreSQL queries and metrics</li>
              <li>Report Agent — Evidence-backed structured reports</li>
              <li>Action Agent — Human-in-the-loop approved operations</li>
            </ul>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">API Documentation</CardTitle>
            <CardDescription>Interactive OpenAPI / Swagger UI</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 text-sm text-slate-600">
            <p>
              Backend Swagger documentation is exposed at{" "}
              <code className="rounded bg-slate-100 px-1.5 py-0.5 text-xs">
                http://localhost:8000/docs
              </code>
              .
            </p>
            <p>
              Health endpoints: <code className="rounded bg-slate-100 px-1.5 py-0.5 text-xs">/health</code>{" "}
              and <code className="rounded bg-slate-100 px-1.5 py-0.5 text-xs">/ready</code>.
            </p>
          </CardContent>
        </Card>
      </section>
    </main>
  );
}
