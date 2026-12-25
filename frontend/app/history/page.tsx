"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowUpRight, Search } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { formatDateTime, formatDurationMs, statusBadgeVariant } from "@/lib/format";
import { fetchWorkflowRuns } from "@/services/nexus-api";

export default function HistoryPage() {
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [search, setSearch] = useState<string>("");

  const runsQuery = useQuery({
    queryKey: ["workflows", "history", statusFilter],
    queryFn: () => fetchWorkflowRuns(statusFilter || undefined),
  });

  const filtered = (runsQuery.data ?? []).filter((r) =>
    r.user_request.toLowerCase().includes(search.toLowerCase()) ||
    r.run_id.toLowerCase().includes(search.toLowerCase())
  );

  return (
    <div className="mx-auto max-w-7xl space-y-5">
      <div>
        <h1 className="text-xl font-semibold text-slate-100">Execution History</h1>
        <p className="text-xs text-slate-400">
          Audit trail of submitted requests, workflow outcomes, durations, and errors.
        </p>
      </div>

      <Card>
        <CardHeader className="flex flex-wrap flex-row items-center justify-between gap-3">
          <div>
            <CardTitle>Workflow Runs</CardTitle>
            <CardDescription>{filtered.length} matching run(s)</CardDescription>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="absolute left-2.5 top-2.5 h-3.5 w-3.5 text-slate-500" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search request or run ID..."
                className="rounded-lg border border-[#232d3f] bg-[#0b0f17] py-1.5 pl-8 pr-3 text-xs text-slate-100 placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
              />
            </div>
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="rounded-lg border border-[#232d3f] bg-[#0b0f17] px-3 py-1.5 text-xs text-slate-100 focus:border-sky-500 focus:outline-none"
            >
              <option value="">All Statuses</option>
              <option value="completed">Completed</option>
              <option value="awaiting_approval">Awaiting Approval</option>
              <option value="rejected">Rejected</option>
              <option value="cancelled">Cancelled</option>
              <option value="failed">Failed</option>
            </select>
          </div>
        </CardHeader>

        <CardContent>
          {runsQuery.isLoading ? (
            <p className="py-8 text-center text-xs text-slate-400">Loading history...</p>
          ) : filtered.length === 0 ? (
            <p className="py-8 text-center text-xs text-slate-500">No matching workflow runs.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-[#1e2636] text-[11px] uppercase text-slate-400">
                  <tr>
                    <th className="py-2.5 pr-4">Run ID</th>
                    <th className="py-2.5 pr-4">User Request</th>
                    <th className="py-2.5 pr-4">Status</th>
                    <th className="py-2.5 pr-4">Duration</th>
                    <th className="py-2.5 pr-4">Created</th>
                    <th className="py-2.5 text-right">Inspect</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#1e2636]">
                  {filtered.map((run) => (
                    <tr key={run.run_id} className="hover:bg-slate-800/30">
                      <td className="py-3 pr-4 font-mono text-slate-400">
                        {run.run_id.slice(0, 8)}
                      </td>
                      <td className="max-w-md py-3 pr-4">
                        <div className="truncate font-medium text-slate-200">{run.user_request}</div>
                        {run.error_message && (
                          <div className="mt-0.5 truncate text-[11px] text-rose-400">
                            {run.error_message}
                          </div>
                        )}
                      </td>
                      <td className="py-3 pr-4">
                        <Badge variant={statusBadgeVariant(run.status)}>{run.status}</Badge>
                      </td>
                      <td className="py-3 pr-4 text-slate-300">
                        {formatDurationMs(run.duration_ms)}
                      </td>
                      <td className="py-3 pr-4 text-slate-400">{formatDateTime(run.created_at)}</td>
                      <td className="py-3 text-right">
                        <Link
                          href={`/monitor?runId=${run.run_id}`}
                          className="inline-flex items-center gap-1 text-sky-400 hover:underline"
                        >
                          Monitor
                          <ArrowUpRight className="h-3 w-3" />
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
