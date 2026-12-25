"use client";

import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Layers,
  Terminal,
} from "lucide-react";
import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { formatDateTime, formatDurationMs, statusBadgeVariant } from "@/lib/format";
import { fetchWorkflowRun, fetchWorkflowRuns } from "@/services/nexus-api";

function MonitorContent() {
  const searchParams = useSearchParams();
  const initialRunId = searchParams.get("runId");

  const runsQuery = useQuery({
    queryKey: ["workflows", "list"],
    queryFn: () => fetchWorkflowRuns(),
    refetchInterval: 10000,
  });

  const [selectedRunId, setSelectedRunId] = useState<string | null>(initialRunId);
  const [expandedStep, setExpandedStep] = useState<number | null>(0);
  const [outputTab, setOutputTab] = useState<"summary" | "json" | "logs">("summary");

  useEffect(() => {
    if (!selectedRunId && runsQuery.data && runsQuery.data.length > 0) {
      setSelectedRunId(runsQuery.data[0].run_id);
    }
  }, [runsQuery.data, selectedRunId]);

  const detailQuery = useQuery({
    queryKey: ["workflows", "detail", selectedRunId],
    queryFn: () => fetchWorkflowRun(selectedRunId!),
    enabled: Boolean(selectedRunId),
    refetchInterval: 5000,
  });

  const summary = runsQuery.data?.find((r) => r.run_id === selectedRunId);
  const detail = detailQuery.data;
  const plan = detail?.task_plan as Record<string, unknown> | null | undefined;
  const steps: Array<{ title: string; status: string; payload: unknown }> = [
    {
      title: "1. Supervisor Plan",
      status: plan ? "Success" : detail ? "Skipped" : "Pending",
      payload: plan ?? {},
    },
    {
      title: "2. Research & Database Execution",
      status: detail?.errors?.length ? "Warning" : "Success",
      payload: {
        approval_status: detail?.approval_status,
        status: detail?.status,
      },
    },
    {
      title: "3. Report Synthesis",
      status: detail?.report_data ? "Success" : "Skipped",
      payload: detail?.report_data ?? {},
    },
    {
      title: "4. Action & Approval Gate",
      status:
        detail?.status === "awaiting_approval"
          ? "Pending"
          : detail?.status === "rejected" || detail?.status === "failed"
            ? "Error"
            : "Success",
      payload: {
        workflow_status: detail?.status,
        final_response: detail?.final_response,
      },
    },
  ];

  return (
    <div className="mx-auto max-w-7xl space-y-5">
      {/* Header + Run Selector */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-100">Agent Execution Viewer</h1>
          <p className="text-xs text-slate-400">
            Inspect supervisor plans, node transitions, errors, and structured outputs.
          </p>
        </div>

        <select
          value={selectedRunId ?? ""}
          onChange={(e) => setSelectedRunId(e.target.value)}
          className="max-w-md rounded-lg border border-[#232d3f] bg-[#131924] px-3 py-2 text-xs text-slate-100 focus:border-sky-500 focus:outline-none"
        >
          {runsQuery.data?.map((r) => (
            <option key={r.run_id} value={r.run_id}>
              [{r.status}] {r.user_request.slice(0, 60)} ({r.run_id.slice(0, 8)})
            </option>
          ))}
        </select>
      </div>

      {/* KPI Strip (inspired by Image 1) */}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Card>
          <CardContent className="flex items-center justify-between p-4">
            <div>
              <div className="text-[11px] uppercase tracking-wider text-slate-400">Total Steps</div>
              <div className="mt-1 text-xl font-bold text-slate-100">{steps.length}</div>
            </div>
            <Layers className="h-5 w-5 text-sky-400" />
          </CardContent>
        </Card>
        <Card>
          <CardContent className="flex items-center justify-between p-4">
            <div>
              <div className="text-[11px] uppercase tracking-wider text-slate-400">Errors</div>
              <div className="mt-1 text-xl font-bold text-slate-100">
                {detail?.errors?.length ?? (summary?.error_message ? 1 : 0)}
              </div>
            </div>
            <AlertTriangle className="h-5 w-5 text-amber-400" />
          </CardContent>
        </Card>
        <Card>
          <CardContent className="flex items-center justify-between p-4">
            <div>
              <div className="text-[11px] uppercase tracking-wider text-slate-400">Duration</div>
              <div className="mt-1 text-xl font-bold text-slate-100">
                {formatDurationMs(summary?.duration_ms)}
              </div>
            </div>
            <Clock className="h-5 w-5 text-slate-400" />
          </CardContent>
        </Card>
        <Card>
          <CardContent className="flex items-center justify-between p-4">
            <div>
              <div className="text-[11px] uppercase tracking-wider text-slate-400">Status</div>
              <div className="mt-1">
                <Badge variant={statusBadgeVariant(detail?.status ?? summary?.status)}>
                  {detail?.status ?? summary?.status ?? "—"}
                </Badge>
              </div>
            </div>
            <Activity className="h-5 w-5 text-emerald-400" />
          </CardContent>
        </Card>
      </div>

      {/* Main Split View (inspired by Image 1) */}
      <div className="grid gap-4 lg:grid-cols-12">
        {/* Left: Step Accordion */}
        <Card className="lg:col-span-5">
          <CardHeader>
            <CardTitle>Execution Steps</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            {!selectedRunId ? (
              <p className="text-xs text-slate-500">No workflow runs available to inspect.</p>
            ) : (
              steps.map((step, idx) => {
                const isOpen = expandedStep === idx;
                return (
                  <div
                    key={step.title}
                    className="rounded-lg border border-[#232d3f] bg-[#0b0f17]"
                  >
                    <button
                      type="button"
                      onClick={() => setExpandedStep(isOpen ? null : idx)}
                      className="flex w-full items-center justify-between px-3 py-2.5 text-left text-xs"
                    >
                      <span className="flex items-center gap-2 font-medium text-slate-200">
                        {isOpen ? (
                          <ChevronDown className="h-3.5 w-3.5 text-slate-400" />
                        ) : (
                          <ChevronRight className="h-3.5 w-3.5 text-slate-400" />
                        )}
                        {step.title}
                      </span>
                      <Badge
                        variant={
                          step.status === "Success"
                            ? "success"
                            : step.status === "Error"
                              ? "destructive"
                              : step.status === "Pending" || step.status === "Warning"
                                ? "warning"
                                : "outline"
                        }
                      >
                        {step.status}
                      </Badge>
                    </button>
                    {isOpen && (
                      <div className="border-t border-[#1e2636] p-3">
                        <pre className="max-h-52 overflow-auto rounded bg-[#131924] p-2.5 font-mono text-[11px] text-slate-300">
                          {JSON.stringify(step.payload, null, 2)}
                        </pre>
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </CardContent>
        </Card>

        {/* Right: Execution Flow + Execution Output */}
        <div className="space-y-4 lg:col-span-7">
          <Card>
            <CardHeader>
              <CardTitle>Execution Flow</CardTitle>
            </CardHeader>
            <CardContent>
              <div className="grid gap-3 sm:grid-cols-3">
                {[
                  { name: "Supervisor Agent", active: Boolean(plan), tone: "border-emerald-500/40" },
                  {
                    name: "Research & Database",
                    active: Boolean(plan?.needs_research || plan?.needs_database),
                    tone: "border-sky-500/40",
                  },
                  {
                    name: "Report Agent",
                    active: Boolean(detail?.report_data),
                    tone: "border-violet-500/40",
                  },
                  {
                    name: "Action & Approval",
                    active: detail?.status === "awaiting_approval" || Boolean(plan?.needs_action),
                    tone: "border-amber-500/40",
                  },
                  {
                    name: "Finalizer",
                    active: detail?.status === "completed" || detail?.status === "rejected",
                    tone: "border-emerald-500/40",
                  },
                ].map((node, idx) => (
                  <div
                    key={node.name}
                    className={`rounded-lg border bg-[#0b0f17] p-3 text-xs ${
                      node.active ? node.tone : "border-[#1e2636] opacity-50"
                    }`}
                  >
                    <div className="flex items-center justify-between text-[10px] text-slate-400">
                      <span>Step {idx + 1}</span>
                      {node.active && <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />}
                    </div>
                    <div className="mt-1 font-medium text-slate-100">{node.name}</div>
                  </div>
                ))}
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex flex-row items-center justify-between pb-3">
              <CardTitle className="flex items-center gap-2">
                <Terminal className="h-4 w-4 text-sky-400" />
                Execution Output
              </CardTitle>
              <div className="flex gap-1 rounded-lg border border-[#232d3f] bg-[#0b0f17] p-0.5 text-xs">
                {(["summary", "json", "logs"] as const).map((tab) => (
                  <button
                    key={tab}
                    type="button"
                    onClick={() => setOutputTab(tab)}
                    className={`rounded-md px-2.5 py-1 capitalize ${
                      outputTab === tab
                        ? "bg-slate-800 text-slate-100"
                        : "text-slate-400 hover:text-slate-200"
                    }`}
                  >
                    {tab}
                  </button>
                ))}
              </div>
            </CardHeader>
            <CardContent>
              {!detail ? (
                <p className="text-xs text-slate-500">Select a workflow run to view output.</p>
              ) : outputTab === "summary" ? (
                <div className="space-y-2 rounded-lg border border-[#1e2636] bg-[#0b0f17] p-3 text-xs text-slate-200">
                  <div className="text-slate-400">
                    Started: {formatDateTime(detail.created_at)} · Run ID:{" "}
                    <span className="font-mono">{detail.run_id}</span>
                  </div>
                  <p className="leading-relaxed">
                    {detail.final_response ?? "No final response recorded yet."}
                  </p>
                  {summary?.error_message && (
                    <div className="rounded border border-rose-500/30 bg-rose-500/10 p-2 text-rose-300">
                      Error: {summary.error_message}
                    </div>
                  )}
                </div>
              ) : outputTab === "json" ? (
                <pre className="max-h-72 overflow-auto rounded-lg border border-[#1e2636] bg-[#0b0f17] p-3 font-mono text-[11px] text-slate-300">
                  {JSON.stringify(detail, null, 2)}
                </pre>
              ) : (
                <pre className="max-h-72 overflow-auto rounded-lg border border-[#1e2636] bg-[#0b0f17] p-3 font-mono text-[11px] text-slate-300">
                  {detail.execution_trace?.length
                    ? detail.execution_trace.join("\n")
                    : `Status: ${detail.status}\nApproval Status: ${detail.approval_status}`}
                </pre>
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}

export default function MonitorPage() {
  return (
    <Suspense fallback={<div className="text-xs text-slate-400">Loading monitor...</div>}>
      <MonitorContent />
    </Suspense>
  );
}
