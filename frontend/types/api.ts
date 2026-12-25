export interface UserProfile {
  id: string;
  email: string;
  full_name: string;
  role: string;
  is_active: boolean;
  permissions: string[];
  created_at: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  user: UserProfile;
}

export interface WorkflowRunSummary {
  run_id: string;
  user_id: string;
  user_request: string;
  status: string;
  approval_status: string;
  error_message: string | null;
  created_at: string;
  completed_at: string | null;
  duration_ms: number | null;
}

export interface WorkflowRunDetail {
  run_id: string;
  status: string;
  task_plan: Record<string, unknown> | null;
  research_results: Record<string, unknown> | null;
  database_results: Record<string, unknown> | null;
  report_data: Record<string, unknown> | null;
  proposed_actions: Array<Record<string, unknown>>;
  approval_status: string;
  errors: Array<Record<string, unknown>>;
  execution_trace: string[];
  final_response: string | null;
  created_at: string;
}

export interface WorkflowAnalytics {
  total_runs: number;
  completed_runs: number;
  failed_runs: number;
  awaiting_approval_runs: number;
  rejected_runs: number;
  cancelled_runs: number;
  pending_approvals: number;
  completion_rate: number;
  error_rate: number;
  avg_duration_ms: number | null;
  tool_usage: Record<string, number>;
  agent_usage: Record<string, number>;
  recent_runs: WorkflowRunSummary[];
}

export interface ApprovalRecord {
  id: string;
  run_id: string;
  requested_by_user_id: string;
  tool_name: string;
  proposed_parameters: Record<string, unknown>;
  action_summary: string;
  impact_level: string;
  idempotency_key: string;
  status: string;
  decided_by_user_id: string | null;
  decision_reason: string | null;
  expires_at: string;
  created_at: string;
  decided_at: string | null;
}

export interface ActionLogRecord {
  id: string;
  run_id: string | null;
  approval_id: string | null;
  executed_by_user_id: string | null;
  tool_name: string;
  idempotency_key: string;
  parameters: Record<string, unknown>;
  status: string;
  result_payload: Record<string, unknown> | null;
  error_message: string | null;
  executed_at: string;
}

export interface ApprovalDecisionResponse {
  approval: ApprovalRecord;
  action_log: ActionLogRecord | null;
  workflow_status: string;
  final_response: string | null;
}

export interface ToolInfo {
  name: string;
  description: string;
  category: string;
  requires_approval: boolean;
  timeout_seconds: number;
  permitted: boolean;
  required_permissions: string[];
}

export interface SystemOverview {
  app_name: string;
  environment: string;
  llm: {
    provider: string;
    reasoning_model: string;
    fast_model: string;
    timeout_seconds: number;
  };
  integrations: {
    nexus_knowledge_url: string;
    nexus_knowledge_configured: boolean;
    email_provider: string;
    ticket_provider: string;
    redis_enabled: boolean;
    langfuse_enabled: boolean;
  };
  tools: ToolInfo[];
}
