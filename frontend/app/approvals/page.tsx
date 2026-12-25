"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, RefreshCw, ShieldAlert, X } from "lucide-react";
import { useState } from "react";

import { useAuth } from "@/components/auth/auth-context";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { formatDateTime, statusBadgeVariant } from "@/lib/format";
import {
  cancelApprovalRequest,
  fetchActionLogs,
  fetchApprovals,
  submitApprovalDecision,
} from "@/services/nexus-api";

export default function ApprovalsPage() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const [reasons, setReasons] = useState<Record<string, string>>({});
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const canApprove = user?.permissions.includes("actions:approve") ?? false;
  const canReadAudit = user?.permissions.includes("audit:read") ?? false;

  const approvalsQuery = useQuery({
    queryKey: ["approvals", "all"],
    queryFn: () => fetchApprovals(),
    refetchInterval: 10000,
  });

  const actionLogsQuery = useQuery({
    queryKey: ["approvals", "action-logs"],
    queryFn: fetchActionLogs,
    enabled: canReadAudit,
  });

  const decisionMutation = useMutation({
    mutationFn: ({
      id,
      decision,
      reason,
    }: {
      id: string;
      decision: "approved" | "rejected";
      reason?: string;
    }) => submitApprovalDecision(id, decision, reason),
    onSuccess: (res) => {
      setErrorMsg(null);
      setFeedback(
        `Approval ${res.approval.status}. Workflow status: ${res.workflow_status}.`
      );
      queryClient.invalidateQueries({ queryKey: ["approvals"] });
      queryClient.invalidateQueries({ queryKey: ["workflows"] });
    },
    onError: (err) => {
      setFeedback(null);
      setErrorMsg(err instanceof Error ? err.message : "Failed to submit decision.");
    },
  });

  const cancelMutation = useMutation({
    mutationFn: ({ id, reason }: { id: string; reason?: string }) =>
      cancelApprovalRequest(id, reason),
    onSuccess: () => {
      setErrorMsg(null);
      setFeedback("Approval request cancelled.");
      queryClient.invalidateQueries({ queryKey: ["approvals"] });
      queryClient.invalidateQueries({ queryKey: ["workflows"] });
    },
    onError: (err) => {
      setFeedback(null);
      setErrorMsg(err instanceof Error ? err.message : "Failed to cancel approval.");
    },
  });

  const allApprovals = approvalsQuery.data ?? [];
  const pending = allApprovals.filter((a) => a.status === "pending");
  const decided = allApprovals.filter((a) => a.status !== "pending");

  return (
    <div className="mx-auto max-w-7xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-100">Approval Centre</h1>
          <p className="text-xs text-slate-400">
            Review exact proposed action payloads before authorizing execution.
          </p>
        </div>
        <Button variant="outline" size="sm" onClick={() => approvalsQuery.refetch()}>
          <RefreshCw className="h-3.5 w-3.5" />
          Refresh
        </Button>
      </div>

      {feedback && (
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs text-emerald-300">
          {feedback}
        </div>
      )}
      {errorMsg && (
        <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-300">
          {errorMsg}
        </div>
      )}

      {/* Pending Queue */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <ShieldAlert className="h-4 w-4 text-amber-400" />
            Pending Approvals ({pending.length})
          </CardTitle>
          <CardDescription>
            Actions paused via LangGraph interrupt awaiting authorized human decision
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {approvalsQuery.isLoading ? (
            <p className="text-xs text-slate-400">Loading approvals...</p>
          ) : pending.length === 0 ? (
            <div className="rounded-lg border border-dashed border-[#232d3f] py-8 text-center text-xs text-slate-400">
              No pending approval requests.
            </div>
          ) : (
            pending.map((item) => (
              <div
                key={item.id}
                className="space-y-3 rounded-xl border border-[#232d3f] bg-[#0b0f17] p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="space-y-0.5">
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-xs font-semibold text-sky-300">
                        {item.tool_name}
                      </span>
                      <Badge variant="warning">{item.impact_level} impact</Badge>
                    </div>
                    <p className="text-sm text-slate-200">{item.action_summary}</p>
                  </div>
                  <div className="text-right text-[11px] text-slate-400">
                    <div>Created: {formatDateTime(item.created_at)}</div>
                    <div>Expires: {formatDateTime(item.expires_at)}</div>
                  </div>
                </div>

                <pre className="max-h-44 overflow-auto rounded-lg border border-[#1e2636] bg-[#131924] p-3 font-mono text-[11px] text-slate-300">
                  {JSON.stringify(item.proposed_parameters, null, 2)}
                </pre>

                <div className="flex flex-wrap items-center gap-2">
                  <input
                    type="text"
                    placeholder="Decision / cancellation reason (optional)"
                    value={reasons[item.id] ?? ""}
                    onChange={(e) =>
                      setReasons((prev) => ({ ...prev, [item.id]: e.target.value }))
                    }
                    className="min-w-[220px] flex-1 rounded-lg border border-[#232d3f] bg-[#131924] px-3 py-1.5 text-xs text-slate-100 placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
                  />
                  {canApprove && (
                    <>
                      <Button
                        size="sm"
                        disabled={decisionMutation.isPending}
                        onClick={() =>
                          decisionMutation.mutate({
                            id: item.id,
                            decision: "approved",
                            reason: reasons[item.id],
                          })
                        }
                      >
                        <Check className="h-3.5 w-3.5" />
                        Approve & Execute
                      </Button>
                      <Button
                        size="sm"
                        variant="danger"
                        disabled={decisionMutation.isPending}
                        onClick={() =>
                          decisionMutation.mutate({
                            id: item.id,
                            decision: "rejected",
                            reason: reasons[item.id],
                          })
                        }
                      >
                        <X className="h-3.5 w-3.5" />
                        Reject
                      </Button>
                    </>
                  )}
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={cancelMutation.isPending}
                    onClick={() =>
                      cancelMutation.mutate({ id: item.id, reason: reasons[item.id] })
                    }
                  >
                    Cancel
                  </Button>
                </div>
              </div>
            ))
          )}
        </CardContent>
      </Card>

      {/* Previous Decisions & Action Logs */}
      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Previous Approval Decisions</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 text-xs">
            {decided.length === 0 ? (
              <p className="text-slate-500">No historical decisions yet.</p>
            ) : (
              decided.slice(0, 10).map((item) => (
                <div
                  key={item.id}
                  className="flex items-center justify-between rounded-lg border border-[#1e2636] bg-[#0b0f17] p-3"
                >
                  <div className="min-w-0 flex-1 pr-3">
                    <div className="truncate font-medium text-slate-200">{item.action_summary}</div>
                    <div className="mt-0.5 text-[11px] text-slate-400">
                      {item.tool_name} · {formatDateTime(item.decided_at ?? item.created_at)}
                    </div>
                  </div>
                  <Badge variant={statusBadgeVariant(item.status)}>{item.status}</Badge>
                </div>
              ))
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Action Execution Logs</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 text-xs">
            {!canReadAudit ? (
              <p className="text-slate-500">Requires Manager or Admin role to view action logs.</p>
            ) : (actionLogsQuery.data?.length ?? 0) === 0 ? (
              <p className="text-slate-500">No executed actions recorded yet.</p>
            ) : (
              actionLogsQuery.data?.slice(0, 10).map((log) => (
                <div
                  key={log.id}
                  className="flex items-center justify-between rounded-lg border border-[#1e2636] bg-[#0b0f17] p-3"
                >
                  <div className="min-w-0 flex-1 pr-3">
                    <div className="font-mono font-medium text-slate-200">{log.tool_name}</div>
                    <div className="mt-0.5 truncate text-[11px] text-slate-400">
                      {log.error_message ?? formatDateTime(log.executed_at)}
                    </div>
                  </div>
                  <Badge variant={statusBadgeVariant(log.status)}>{log.status}</Badge>
                </div>
              ))
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
