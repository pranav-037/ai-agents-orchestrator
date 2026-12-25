"use client";

import { useQuery } from "@tanstack/react-query";
import { BarChart3, Clock, Cpu, Wrench } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { formatDurationMs } from "@/lib/format";
import { fetchWorkflowAnalytics } from "@/services/nexus-api";

export default function AnalyticsPage() {
  const analyticsQuery = useQuery({
    queryKey: ["workflows", "analytics"],
    queryFn: fetchWorkflowAnalytics,
  });

  const data = analyticsQuery.data;
  const agentEntries = Object.entries(data?.agent_usage ?? {}).sort((a, b) => b[1] - a[1]);
  const toolEntries = Object.entries(data?.tool_usage ?? {}).sort((a, b) => b[1] - a[1]);
  const maxAgent = Math.max(...agentEntries.map(([, v]) => v), 1);
  const maxTool = Math.max(...toolEntries.map(([, v]) => v), 1);

  return (
    <div className="mx-auto max-w-7xl space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-slate-100">Platform Analytics</h1>
        <p className="text-xs text-slate-400">
          Real-time completion rates, latency, agent routing distribution, and tool usage.
        </p>
      </div>

      <div className="grid gap-4 sm:grid-cols-3">
        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardDescription>Completion Rate</CardDescription>
            <BarChart3 className="h-4 w-4 text-emerald-400" />
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold text-slate-100">
              {data?.completion_rate ?? 0}%
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardDescription>Average Latency</CardDescription>
            <Clock className="h-4 w-4 text-sky-400" />
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold text-slate-100">
              {formatDurationMs(data?.avg_duration_ms)}
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardDescription>Error Rate</CardDescription>
            <Cpu className="h-4 w-4 text-rose-400" />
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold text-rose-300">{data?.error_rate ?? 0}%</div>
          </CardContent>
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Cpu className="h-4 w-4 text-sky-400" />
              Agent Usage
            </CardTitle>
            <CardDescription>Invocations across recorded workflow traces</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-xs">
            {agentEntries.length === 0 ? (
              <p className="text-slate-500">No agent trace metrics recorded yet.</p>
            ) : (
              agentEntries.map(([name, count]) => (
                <div key={name} className="space-y-1">
                  <div className="flex justify-between text-slate-300">
                    <span className="font-mono">{name}</span>
                    <span>{count}</span>
                  </div>
                  <div className="h-2 w-full overflow-hidden rounded-full bg-slate-800">
                    <div
                      className="h-full bg-sky-500"
                      style={{ width: `${Math.round((count / maxAgent) * 100)}%` }}
                    />
                  </div>
                </div>
              ))
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Wrench className="h-4 w-4 text-emerald-400" />
              Tool Usage
            </CardTitle>
            <CardDescription>Controlled tool executions logged in audit trail</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-xs">
            {toolEntries.length === 0 ? (
              <p className="text-slate-500">No tool executions recorded yet.</p>
            ) : (
              toolEntries.map(([name, count]) => (
                <div key={name} className="space-y-1">
                  <div className="flex justify-between text-slate-300">
                    <span className="font-mono">{name}</span>
                    <Badge variant="outline">{count}</Badge>
                  </div>
                  <div className="h-2 w-full overflow-hidden rounded-full bg-slate-800">
                    <div
                      className="h-full bg-emerald-500"
                      style={{ width: `${Math.round((count / maxTool) * 100)}%` }}
                    />
                  </div>
                </div>
              ))
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
