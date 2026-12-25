"use client";

import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Clock,
  RefreshCw,
  ShieldAlert,
} from "lucide-react";
import Link from "next/link";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { formatDateTime, formatDurationMs, statusBadgeVariant } from "@/lib/format";
import { fetchWorkflowAnalytics } from "@/services/nexus-api";

export default function DashboardPage() {
  const analyticsQuery = useQuery({
    queryKey: ["workflows", "analytics"],
    queryFn: fetchWorkflowAnalytics,
    refetchInterval: 15000,
  });

  const data = analyticsQuery.data;

  return (
    <div className="mx-auto max-w-7xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-slate-100">
            Operations Dashboard
          </h1>
          <p className="text-xs text-slate-400">
            Live orchestration overview across all agents, approvals, and workflow runs.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => analyticsQuery.refetch()}
            disabled={analyticsQuery.isFetching}
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </Button>
          <Link href="/workspace">
            <Button size="sm">
              New Workflow
              <ArrowRight className="h-3.5 w-3.5" />
            </Button>
          </Link>
        </div>
      </div>

      {analyticsQuery.isError && (
        <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-300">
          Failed to load dashboard metrics: {analyticsQuery.error.message}
        </div>
      )}

      {/* KPI Strip */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardDescription>Total Agent Runs</CardDescription>
            <Activity className="h-4 w-4 text-sky-400" />
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold text-slate-100">
              {analyticsQuery.isLoading ? "—" : (data?.total_runs ?? 0)}
            </div>
            <p className="mt-1 text-xs text-slate-400">
              Avg duration: {formatDurationMs(data?.avg_duration_ms)}
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardDescription>Successful Executions</CardDescription>
            <CheckCircle2 className="h-4 w-4 text-emerald-400" />
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold text-emerald-400">
              {analyticsQuery.isLoading ? "—" : (data?.completed_runs ?? 0)}
            </div>
            <p className="mt-1 text-xs text-slate-400">
              Completion rate: {data?.completion_rate ?? 0}%
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardDescription>Failed Executions</CardDescription>
            <AlertTriangle className="h-4 w-4 text-rose-400" />
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold text-rose-400">
              {analyticsQuery.isLoading ? "—" : (data?.failed_runs ?? 0)}
            </div>
            <p className="mt-1 text-xs text-slate-400">Error rate: {data?.error_rate ?? 0}%</p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardDescription>Pending Approvals</CardDescription>
            <ShieldAlert className="h-4 w-4 text-amber-400" />
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold text-amber-300">
              {analyticsQuery.isLoading ? "—" : (data?.pending_approvals ?? 0)}
            </div>
            <Link href="/approvals" className="mt-1 inline-block text-xs text-sky-400 hover:underline">
              Review approval queue →
            </Link>
          </CardContent>
        </Card>
      </div>

      {/* Recent Workflows & Execution Statistics */}
      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader className="flex flex-row items-center justify-between">
            <div>
              <CardTitle>Recent Workflows</CardTitle>
              <CardDescription>Latest orchestrated runs and their approval state</CardDescription>
            </div>
            <Link href="/history" className="text-xs text-sky-400 hover:underline">
              View all
            </Link>
          </CardHeader>
          <CardContent>
            {analyticsQuery.isLoading ? (
              <p className="py-8 text-center text-xs text-slate-400">Loading workflows...</p>
            ) : !data?.recent_runs.length ? (
              <div className="rounded-lg border border-dashed border-[#232d3f] py-8 text-center">
                <p className="text-sm text-slate-300">No workflow runs yet.</p>
                <p className="mt-1 text-xs text-slate-500">
                  Launch a task from AI Workspace to see live executions.
                </p>
              </div>
            ) : (
              <div className="divide-y divide-[#1e2636]">
                {data.recent_runs.slice(0, 6).map((run) => (
                  <div
                    key={run.run_id}
                    className="flex flex-wrap items-center justify-between gap-3 py-3"
                  >
                    <div className="min-w-0 flex-1">
                      <Link
                        href={`/monitor?runId=${run.run_id}`}
                        className="block truncate text-sm font-medium text-slate-200 hover:text-sky-300"
                      >
                        {run.user_request}
                      </Link>
                      <div className="mt-0.5 flex items-center gap-3 text-[11px] text-slate-400">
                        <span className="font-mono">{run.run_id.slice(0, 8)}</span>
                        <span className="flex items-center gap-1">
                          <Clock className="h-3 w-3" />
                          {formatDateTime(run.created_at)}
                        </span>
                        <span>{formatDurationMs(run.duration_ms)}</span>
                      </div>
                    </div>
                    <Badge variant={statusBadgeVariant(run.status)}>{run.status}</Badge>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Execution Breakdown</CardTitle>
            <CardDescription>Workflow outcomes & tool activity</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4 text-xs">
            <div className="space-y-2">
              {[
                { label: "Completed", value: data?.completed_runs ?? 0, color: "bg-emerald-500" },
                {
                  label: "Awaiting Approval",
                  value: data?.awaiting_approval_runs ?? 0,
                  color: "bg-amber-500",
                },
                { label: "Rejected / Cancelled", value: (data?.rejected_runs ?? 0) + (data?.cancelled_runs ?? 0), color: "bg-slate-500" },
                { label: "Failed", value: data?.failed_runs ?? 0, color: "bg-rose-500" },
              ].map((row) => {
                const pct = data?.total_runs ? Math.round((row.value / data.total_runs) * 100) : 0;
                return (
                  <div key={row.label} className="space-y-1">
                    <div className="flex justify-between text-slate-300">
                      <span>{row.label}</span>
                      <span>
                        {row.value} ({pct}%)
                      </span>
                    </div>
                    <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                      <div className={`h-full ${row.color}`} style={{ width: `${pct}%` }} />
                    </div>
                  </div>
                );
              })}
            </div>

            <div className="border-t border-[#1e2636] pt-3">
              <div className="mb-2 font-medium text-slate-200">Top Tools Used</div>
              {!data || Object.keys(data.tool_usage).length === 0 ? (
                <p className="text-slate-500">No tool executions recorded yet.</p>
              ) : (
                <div className="space-y-1.5">
                  {Object.entries(data.tool_usage)
                    .sort((a, b) => b[1] - a[1])
                    .slice(0, 5)
                    .map(([name, count]) => (
                      <div key={name} className="flex items-center justify-between text-slate-300">
                        <span className="font-mono text-[11px]">{name}</span>
                        <Badge variant="outline">{count}</Badge>
                      </div>
                    ))}
                </div>
              )}
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
