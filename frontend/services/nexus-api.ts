import { apiFetch } from "@/services/api-client";
import type {
  ActionLogRecord,
  ApprovalDecisionResponse,
  ApprovalRecord,
  SystemOverview,
  TokenResponse,
  UserProfile,
  WorkflowAnalytics,
  WorkflowRunDetail,
  WorkflowRunSummary,
} from "@/types/api";

export async function login(email: string, password: string): Promise<TokenResponse> {
  return apiFetch<TokenResponse>("/api/v1/auth/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
}

export async function fetchMe(): Promise<UserProfile> {
  return apiFetch<UserProfile>("/api/v1/auth/me");
}

export async function fetchWorkflowRuns(statusFilter?: string): Promise<WorkflowRunSummary[]> {
  const qs = statusFilter ? `?status=${encodeURIComponent(statusFilter)}` : "";
  return apiFetch<WorkflowRunSummary[]>(`/api/v1/workflows${qs}`);
}

export async function fetchWorkflowRun(runId: string): Promise<WorkflowRunDetail> {
  return apiFetch<WorkflowRunDetail>(`/api/v1/workflows/${runId}`);
}

export async function runWorkflow(
  request: string,
  sessionId?: string
): Promise<WorkflowRunDetail> {
  return apiFetch<WorkflowRunDetail>("/api/v1/workflows/run", {
    method: "POST",
    body: JSON.stringify({ request, session_id: sessionId }),
  });
}

export async function fetchWorkflowAnalytics(): Promise<WorkflowAnalytics> {
  return apiFetch<WorkflowAnalytics>("/api/v1/workflows/analytics/summary");
}

export async function fetchSystemOverview(): Promise<SystemOverview> {
  return apiFetch<SystemOverview>("/api/v1/workflows/system/overview");
}

export async function fetchApprovals(statusFilter?: string): Promise<ApprovalRecord[]> {
  const qs = statusFilter ? `?status=${encodeURIComponent(statusFilter)}` : "";
  return apiFetch<ApprovalRecord[]>(`/api/v1/approvals${qs}`);
}

export async function submitApprovalDecision(
  approvalId: string,
  decision: "approved" | "rejected",
  reason?: string
): Promise<ApprovalDecisionResponse> {
  return apiFetch<ApprovalDecisionResponse>(`/api/v1/approvals/${approvalId}/decision`, {
    method: "POST",
    body: JSON.stringify({ decision, reason: reason || undefined }),
  });
}

export async function cancelApprovalRequest(
  approvalId: string,
  reason?: string
): Promise<ApprovalDecisionResponse> {
  return apiFetch<ApprovalDecisionResponse>(`/api/v1/approvals/${approvalId}/cancel`, {
    method: "POST",
    body: JSON.stringify({ reason: reason || undefined }),
  });
}

export async function fetchActionLogs(): Promise<ActionLogRecord[]> {
  return apiFetch<ActionLogRecord[]>("/api/v1/approvals/actions/logs");
}
