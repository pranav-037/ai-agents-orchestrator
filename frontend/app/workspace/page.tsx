"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  ArrowUpRight,
  CheckCircle2,
  FileText,
  Loader2,
  Plus,
  Send,
  ShieldAlert,
} from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { statusBadgeVariant } from "@/lib/format";
import { runWorkflow } from "@/services/nexus-api";
import type { WorkflowRunDetail } from "@/types/api";

interface WorkspaceTurn {
  id: string;
  prompt: string;
  result?: WorkflowRunDetail;
  error?: string;
}

export default function AIWorkspacePage() {
  const queryClient = useQueryClient();
  const [sessionId, setSessionId] = useState(() => `sess-${Date.now()}`);
  const [prompt, setPrompt] = useState("");
  const [turns, setTurns] = useState<WorkspaceTurn[]>([]);
  const [selectedResult, setSelectedResult] = useState<WorkflowRunDetail | null>(null);

  const runMutation = useMutation({
    mutationFn: ({ req, sess }: { req: string; sess: string }) => runWorkflow(req, sess),
    onSuccess: (data, vars) => {
      setTurns((prev) =>
        prev.map((t) => (t.id === vars.req ? { ...t, result: data } : t))
      );
      setSelectedResult(data);
      queryClient.invalidateQueries({ queryKey: ["workflows"] });
      queryClient.invalidateQueries({ queryKey: ["approvals"] });
    },
    onError: (err, vars) => {
      setTurns((prev) =>
        prev.map((t) =>
          t.id === vars.req
            ? { ...t, error: err instanceof Error ? err.message : "Workflow execution failed." }
            : t
        )
      );
    },
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = prompt.trim();
    if (trimmed.length < 3 || runMutation.isPending) return;
    setTurns((prev) => [...prev, { id: trimmed, prompt: trimmed }]);
    setPrompt("");
    runMutation.mutate({ req: trimmed, sess: sessionId });
  };

  const handleNewSession = () => {
    setSessionId(`sess-${Date.now()}`);
    setTurns([]);
    setSelectedResult(null);
  };

  const report = selectedResult?.report_data as
    | {
        title?: string;
        executive_summary?: string;
        sections?: Array<{ heading: string; source_type?: string; content: string }>;
        citations?: Array<Record<string, unknown>>;
        limitations?: string[];
      }
    | null
    | undefined;

  return (
    <div className="mx-auto grid max-w-7xl gap-5 lg:grid-cols-12">
      {/* Left: Conversation & Task Input */}
      <div className="flex flex-col space-y-4 lg:col-span-7">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-xl font-semibold text-slate-100">AI Workspace</h1>
            <p className="text-xs text-slate-400">
              Session <span className="font-mono text-slate-300">{sessionId}</span>
            </p>
          </div>
          <Button variant="outline" size="sm" onClick={handleNewSession}>
            <Plus className="h-3.5 w-3.5" />
            New Session
          </Button>
        </div>

        <Card className="flex min-h-[420px] flex-1 flex-col">
          <CardContent className="flex flex-1 flex-col justify-between p-4">
            <div className="space-y-4 overflow-y-auto pr-1">
              {turns.length === 0 ? (
                <div className="rounded-xl border border-dashed border-[#232d3f] p-8 text-center">
                  <p className="text-sm font-medium text-slate-200">
                    Submit an enterprise operations task
                  </p>
                  <p className="mt-1 text-xs text-slate-400">
                    The Supervisor decomposes your request, routes to Research, Database, Report,
                    and Action agents, and pauses for approval before any state-changing operation.
                  </p>
                </div>
              ) : (
                turns.map((turn, idx) => (
                  <div key={`${turn.id}-${idx}`} className="space-y-3">
                    <div className="ml-auto max-w-[85%] rounded-xl border border-sky-500/30 bg-sky-500/10 p-3 text-sm text-slate-100">
                      {turn.prompt}
                    </div>

                    {!turn.result && !turn.error && (
                      <div className="flex items-center gap-2 rounded-xl border border-[#232d3f] bg-[#0f141e] p-3 text-xs text-slate-300">
                        <Loader2 className="h-4 w-4 animate-spin text-sky-400" />
                        Orchestrating agents and executing tools...
                      </div>
                    )}

                    {turn.error && (
                      <div className="flex items-center gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-300">
                        <AlertCircle className="h-4 w-4 shrink-0" />
                        {turn.error}
                      </div>
                    )}

                    {turn.result && (
                      <div
                        onClick={() => setSelectedResult(turn.result ?? null)}
                        className="cursor-pointer space-y-2 rounded-xl border border-[#232d3f] bg-[#0f141e] p-4 transition-colors hover:border-sky-500/40"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <Badge variant={statusBadgeVariant(turn.result.status)}>
                            {turn.result.status}
                          </Badge>
                          <Link
                            href={`/monitor?runId=${turn.result.run_id}`}
                            className="flex items-center gap-1 text-xs text-sky-400 hover:underline"
                          >
                            Open Monitor
                            <ArrowUpRight className="h-3 w-3" />
                          </Link>
                        </div>
                        <p className="text-sm leading-relaxed text-slate-200">
                          {turn.result.final_response ?? "Workflow paused awaiting approval."}
                        </p>
                        {turn.result.proposed_actions.length > 0 && (
                          <div className="flex items-center justify-between rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-200">
                            <span className="flex items-center gap-1.5">
                              <ShieldAlert className="h-3.5 w-3.5" />
                              {turn.result.proposed_actions.length} proposed action(s) require human
                              approval
                            </span>
                            <Link href="/approvals" className="font-medium underline">
                              Review →
                            </Link>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                ))
              )}
            </div>

            <form onSubmit={handleSubmit} className="mt-4 flex gap-2 border-t border-[#1e2636] pt-3">
              <input
                type="text"
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                placeholder="e.g. Find all overdue invoices, retrieve payment policy, generate a report and draft reminders..."
                className="flex-1 rounded-lg border border-[#232d3f] bg-[#0b0f17] px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
                minLength={3}
                required
              />
              <Button type="submit" disabled={runMutation.isPending || prompt.trim().length < 3}>
                <Send className="h-4 w-4" />
                Run
              </Button>
            </form>
          </CardContent>
        </Card>
      </div>

      {/* Right: Task Progress, Report & Citations Inspector */}
      <div className="space-y-4 lg:col-span-5">
        <Card>
          <CardHeader>
            <CardTitle>Execution Trace</CardTitle>
            <CardDescription>Agent routing & step progression</CardDescription>
          </CardHeader>
          <CardContent>
            {!selectedResult ? (
              <p className="text-xs text-slate-500">Run a workflow to inspect agent steps.</p>
            ) : (
              <div className="space-y-2">
                {selectedResult.execution_trace.map((step, i) => (
                  <div
                    key={`${step}-${i}`}
                    className="flex items-center justify-between rounded-lg border border-[#1e2636] bg-[#0b0f17] px-3 py-2 text-xs"
                  >
                    <span className="flex items-center gap-2 font-mono text-slate-200">
                      <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
                      {step}
                    </span>
                    <span className="text-slate-500">#{i + 1}</span>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <FileText className="h-4 w-4 text-sky-400" />
              Generated Report & Evidence
            </CardTitle>
            <CardDescription>
              Verified database facts separated from Nexus Knowledge citations
            </CardDescription>
          </CardHeader>
          <CardContent>
            {!report ? (
              <p className="text-xs text-slate-500">
                No structured report generated for the selected run.
              </p>
            ) : (
              <div className="space-y-3 text-xs">
                <div>
                  <div className="font-semibold text-slate-100">{report.title}</div>
                  <p className="mt-1 text-slate-300">{report.executive_summary}</p>
                </div>
                {report.sections?.map((sec, i) => (
                  <div
                    key={`${sec.heading}-${i}`}
                    className="rounded-lg border border-[#1e2636] bg-[#0b0f17] p-3"
                  >
                    <div className="mb-1 flex items-center justify-between">
                      <span className="font-medium text-slate-200">{sec.heading}</span>
                      {sec.source_type && <Badge variant="outline">{sec.source_type}</Badge>}
                    </div>
                    <pre className="whitespace-pre-wrap font-sans text-slate-300">
                      {sec.content}
                    </pre>
                  </div>
                ))}
                {report.limitations && report.limitations.length > 0 && (
                  <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-2.5 text-amber-200">
                    <div className="font-medium">Evidence Gaps / Limitations</div>
                    <ul className="mt-1 list-disc pl-4">
                      {report.limitations.map((l, i) => (
                        <li key={i}>{l}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
