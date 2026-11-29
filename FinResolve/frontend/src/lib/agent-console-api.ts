/** Typed client and pure helpers for the Agent Console API (/api/v1/agent-console).
 *
 * Security & Integrity Invariants:
 * - Reuses existing session tokens via `X-Demo-Session` header (never leaks in URLs or query parameters).
 * - Never fabricates fake metrics, runs, or verification states.
 * - Enforces truthful status badge coloring: NEVER use success green for unverified, UNKNOWN,
 *   or STILL_INCONSISTENT outcomes.
 */

import { API_BASE_URL, ApiError } from "./api";

export type TraceEventEnvelope = {
  event_id: string;
  schema_version: string;
  session_id: string;
  world_epoch: number;
  merchant_scope: string | null;

  trace_id: string | null;
  run_id: string | null;
  job_id: string | null;
  case_id: string | null;
  incident_id: string | null;

  span_id: string | null;
  parent_span_id: string | null;
  seq: number;

  timestamp: string;
  occurred_at: string | null;
  recorded_at: string;
  started_at: string | null;
  completed_at: string | null;
  duration_ms: number | null;

  actor_role: string;
  component: string;
  kind: string;
  status: string;

  title_vi: string;
  decision_summary: string | null;
  input_summary: string | null;
  output_summary: string | null;

  tool_name: string | null;
  sanitized_arguments: Record<string, unknown> | null;
  sanitized_result: Record<string, unknown> | null;

  evidence_refs: Array<string | Record<string, unknown>>;
  proposal_id: string | null;
  approval_id: string | null;
  command_id: string | null;
  verification_id: string | null;

  attempt: number | null;
  error_code: string | null;
  error_summary: string | null;

  model_mode: string | null;
  provider: string | null;
  model_name: string | null;
  token_usage: Record<string, unknown> | null;

  recovery_origin: string | null;
  payload_redacted: boolean;
  trace_completeness: "COMPLETE" | "PARTIAL" | string;
  metadata: Record<string, unknown>;
};

export type StepNode = {
  id: string;
  step_index: number;
  title_vi: string;
  description_vi: string;
  status:
    | "RUNNING"
    | "VERIFIED"
    | "WAITING_APPROVAL"
    | "BLOCKED"
    | "FAILED"
    | "UNKNOWN"
    | "STILL_INCONSISTENT"
    | "NOT_REACHED"
    | "PASSED"
    | string;
  status_label_vi: string;
  is_current_halt: boolean;
  event_ids: string[];
  summary_vi: string;
  details_json: Record<string, unknown>;
};

export type AgentRunSummary = {
  run_id: string;
  canonical_type: "CASE_INVESTIGATION" | "SUPERVISOR_JOB" | "AUTONOMOUS_RECOVERY" | "CHALLENGE" | string;
  job_id: string | null;
  case_id: string | null;
  order_id: string | null;
  payment_id: string | null;
  anomaly_id: string | null;
  challenge_id: string | null;

  status: "RUNNING" | "VERIFIED" | "WAITING_APPROVAL" | "BLOCKED" | "FAILED" | "UNKNOWN" | "STILL_INCONSISTENT" | string;
  status_label_vi: string;

  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  duration_ms: number | null;

  trigger_summary_vi: string;
  decision_summary_vi: string | null;

  model_mode: string;
  is_fallback: boolean | null;
  tools_called_count: number;
  evidence_count: number;
  verification_verdict: string | null;
  trace_completeness: "COMPLETE" | "PARTIAL" | string;
  events_count: number;
};

export type AgentRunDetail = {
  run_id: string;
  summary: AgentRunSummary;
  flow_steps: StepNode[];
  events: TraceEventEnvelope[];
  total_events_in_run: number;

  evidence_items: Array<{
    id: string;
    kind: string;
    source: string;
    source_ref: string;
    confidence: number | null;
    observed_at: string;
    payload: Record<string, unknown>;
  }>;
  tool_calls: Array<{
    step: number;
    tool_name: string;
    arguments: Record<string, unknown>;
    result: Record<string, unknown>;
    timestamp: string;
    status: string;
  }>;
  proposal: {
    id: string;
    action_type: string;
    risk_level: string;
    status: string;
    evidence_refs: string[];
    params: Record<string, unknown>;
    created_at: string;
  } | null;
  approval: {
    id: string;
    approver_role: string;
    decision: string;
    policy_version: string;
    created_at: string;
    expiry: string;
  } | null;
  command_execution: {
    id: string;
    command?: string;
    state: string;
    execution_certainty?: string;
    policy_decision?: string;
    target_order_id?: string | null;
    target_payment_id?: string | null;
    response?: Record<string, unknown>;
    result?: Record<string, unknown>;
    created_at?: string;
    updated_at?: string;
  } | null;
  verification: {
    id: string;
    verdict: string;
    case_version: number;
    postconditions: Record<string, unknown>;
    checked_at: string;
  } | null;
  d08_backlog_state: {
    anomaly_id: string;
    lifecycle_state: string;
    severity: string;
    rationale: string;
    verification_verdict: string | null;
    note_vi: string;
  } | null;
  redacted_technical_json: Record<string, unknown>;
  proposals: Record<string, unknown>[];
  approvals: Record<string, unknown>[];
  executions: Record<string, unknown>[];
  verifications: Record<string, unknown>[];
};

export type AgentRunListResponse = {
  runs: AgentRunSummary[];
  total_count: number;
  page: number;
  page_size: number;
  has_more: boolean;
};

export type AgentConsoleOverviewResponse = {
  session_id: string;
  world_epoch: number;
  workspace_role: string;
  connectivity_status: string;

  configured_model_mode: string;
  configured_provider: string | null;
  configured_model_name: string | null;

  supervisor_status: string;
  supervisor_status_label_vi: string;
  worker_healthy: boolean;
  autopilot_enabled: boolean;

  total_runs_count: number;
  active_runs_count: number;
  verified_recoveries_count: number;
  waiting_approvals_count: number;
  blocked_actions_count: number;
  failed_runs_count: number;
  unverified_unknown_count: number;

  d08_backlog_active: boolean;
  d08_backlog_note_vi: string;

  recovery_breakdown: {
    pull_reconciled_events: number;
    commerce_self_synced: number | null;
    agent_verified_commands: number;
    unverified_or_unknown: number;
  };
  updated_at: string;
};

export type AgentConsoleEventsPageResponse = {
  events: TraceEventEnvelope[];
  after_seq: number;
  next_cursor: number | null;
  has_more: boolean;
  total_matching: number;
};

async function consoleFetch<T>(
  path: string,
  options: {
    method?: "GET" | "POST";
    token?: string | null;
    signal?: AbortSignal;
  } = {},
): Promise<T> {
  const headers: Record<string, string> = {
    Accept: "application/json",
  };
  if (options.token && options.token.trim()) {
    headers["X-Demo-Session"] = options.token.trim();
  }

  const res = await fetch(`${API_BASE_URL}${path}`, {
    method: options.method ?? "GET",
    headers,
    cache: "no-store",
    signal: options.signal,
  });

  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    let code = `HTTP_${res.status}`;
    try {
      const errBody = (await res.json()) as {
        error?: { code?: string; message?: string };
        detail?: string;
      };
      if (errBody?.error?.message) msg = errBody.error.message;
      else if (typeof errBody?.detail === "string") msg = errBody.detail;
      if (errBody?.error?.code) code = errBody.error.code;
    } catch {
      // ignore
    }
    throw new ApiError(msg, res.status, code);
  }

  return (await res.json()) as T;
}

export function getConsoleOverview(
  token: string,
  signal?: AbortSignal,
): Promise<AgentConsoleOverviewResponse> {
  return consoleFetch<AgentConsoleOverviewResponse>("/api/v1/agent-console/overview", {
    method: "GET",
    token,
    signal,
  });
}

export function listAgentRuns(
  token: string,
  options: {
    status?: string;
    search?: string;
    page?: number;
    pageSize?: number;
    signal?: AbortSignal;
  } = {},
): Promise<AgentRunListResponse> {
  const params = new URLSearchParams();
  if (options.status && options.status !== "ALL") params.set("status", options.status);
  if (options.search?.trim()) params.set("search", options.search.trim());
  if (options.page) params.set("page", String(options.page));
  if (options.pageSize) params.set("page_size", String(options.pageSize));

  const query = params.toString();
  return consoleFetch<AgentRunListResponse>(
    `/api/v1/agent-console/runs${query ? `?${query}` : ""}`,
    {
      method: "GET",
      token,
      signal: options.signal,
    },
  );
}

export function getAgentRunDetail(
  token: string,
  runId: string,
  signal?: AbortSignal,
): Promise<AgentRunDetail> {
  return consoleFetch<AgentRunDetail>(
    `/api/v1/agent-console/runs/${encodeURIComponent(runId)}`,
    {
      method: "GET",
      token,
      signal,
    },
  );
}

export function getRunEventsPage(
  token: string,
  runId: string,
  afterSeq = 0,
  limit = 50,
  signal?: AbortSignal,
): Promise<AgentConsoleEventsPageResponse> {
  return consoleFetch<AgentConsoleEventsPageResponse>(
    `/api/v1/agent-console/runs/${encodeURIComponent(runId)}/events?after_seq=${afterSeq}&limit=${limit}`,
    {
      method: "GET",
      token,
      signal,
    },
  );
}

export {
  deduplicateTraceEvents,
  filterTraceEvents,
  formatRunDuration,
  formatVietnamTime,
  resolveRunStatusBadge,
  resolveStepNodeColor,
} from "./agent-console-utils";
