/** Typed client and pure helpers for the Unified Demo Experience API (/api/v1/experience).
 *
 * Security invariants:
 * - Never sends session tokens in query strings (always uses X-Demo-Session header).
 * - Never fabricates metrics when backend values are null/missing.
 */

import type { GuardianVisualState } from "../components/GuardianBadge";
import { API_BASE_URL, ApiError } from "./api";
import type { VnpayCapability } from "./experience-utils";

export type ExperienceBootstrapResponse = {
  status: "READY" | "DEGRADED" | "PROVISIONING" | "FAILED" | "EXPIRED" | string;
  restored: boolean;
  session: {
    session_id: string;
    token: string;
    status: string;
    expires_at: string;
    world_epoch: number;
    workspace_role?: "CONTROLLER" | "READ_ONLY_PREVIEW" | string;
  };
  sandbox: VnpayCapability & {
    environment_name: string;
    sandbox_isolation_mode?: string;
    workspace_role?: "CONTROLLER" | "READ_ONLY_PREVIEW" | string;
    merchant_id: string;
    commerce_session_id: string;
    commerce_world_epoch: number;
    binding_id: string | null;
    connectivity_status: "CONNECTED" | "DISCONNECTED" | "UNCONFIGURED" | "READ_ONLY_PREVIEW" | string;
    storefront_url: string;
    vnpay_enabled: boolean | null;
    hosted_sandbox?: Partial<Record<"STRIPE_SANDBOX" | "ZALOPAY_SANDBOX", {
      configured: boolean;
      checkout_enabled: boolean;
      query_enabled: boolean;
      callback_enabled: boolean;
      verified_sources: string[];
      refund_enabled: false;
    }>> | null;
  };
  guardian: {
    worker_healthy: boolean;
    supervisor_status: string;
    model_mode: string;
    model_provider: string;
    model_name: string;
    autopilot_enabled: boolean;
  };
};

export type ExperienceAnomaly = {
  id: string;
  detector_code: string;
  anomaly_type: string;
  severity: string;
  lifecycle_state: string;
  affected_order_id: string | null;
  affected_payment_id: string | null;
  linked_case_id: string | null;
  rationale: string;
  verification_verdict: string | null;
  recovery_source: string | null;
  first_observed_at: string;
  last_observed_at: string;
  evidence_refs: Array<string | Record<string, unknown>>;
};

export type ExperienceApproval = {
  proposal_id: string;
  case_id: string;
  investigation_run_id: string | null;
  action_type: string;
  risk_level: string;
  status: string;
  params: Record<string, unknown>;
  created_at: string;
};

export type ExperienceRecoveryCommand = {
  id: string;
  anomaly_id?: string | null;
  case_id?: string | null;
  command: string;
  state: string;
  execution_certainty: string;
  policy_decision: string;
  merchant_id?: string | null;
  commerce_session_id?: string | null;
  world_epoch?: number | null;
  target_order_id: string | null;
  target_payment_id?: string | null;
  target_event_id?: string | null;
  updated_at: string;
};

export type ExperienceBusinessEvent = {
  event_id: string;
  event_type: string;
  order_id: string | null;
  payment_id: string | null;
  occurred_at: string;
};

export type ExperienceTimelineItem = {
  id: string;
  kind: string;
  label_vi: string;
  detail_vi: string;
  case_id: string | null;
  job_id: string | null;
  timestamp: string;
  technical_trace: Record<string, unknown>;
};

export type ExperienceOverviewResponse = {
  caro_available?: boolean;
  session_id: string;
  world_epoch: number;
  workspace_role?: "CONTROLLER" | "READ_ONLY_PREVIEW" | string;
  sandbox_isolation_mode?: string;
  unresolved_uncertainty_guards?: number;
  updated_at: string;
  freshness_meta?: {
    api_responded_at?: string | null;
    last_successful_scan_at?: string | null;
    telemetry_window_end?: string | null;
    worker_heartbeat_at?: string | null;
  };
  llm_budget?: {
    exhausted: boolean;
    execution_state?: string;
    calls_used?: number;
    budget_calls?: number;
    tokens_used?: number;
    budget_tokens?: number;
    friendly_notice_vi?: string | null;
  };
  guardian: {
    visual_state: GuardianVisualState;
    supervisor_status: string;
    worker_healthy: boolean;
    connectivity_status: "CONNECTED" | "DISCONNECTED" | "UNCONFIGURED" | string;
    model_mode: string;
    model_name: string;
    queued_jobs: number;
    last_scan_at: string | null;
  };
  kpis: {
    orders_observed: number | null;
    payments_observed: number | null;
    active_anomalies: number;
    verified_recoveries: number;
    pending_approvals: number;
    total_anomalies_detected: number;
    total_cases: number;
  };
  business_health: {
    telemetry_available: boolean;
    has_samples: boolean;
    window_id: string | null;
    rps: number | null;
    p95_latency_ms: number | null;
    error_rate: number | null;
    outbox_lag: number | null;
    unsynced_payments: number | null;
    baseline_status: "ESTABLISHED" | "WARMING_UP" | string;
    baseline_message_vi: string;
    baselines: Array<{
      metric_name: string;
      sample_count: number;
      median: number;
      mad: number;
      updated_at: string;
    }>;
  };
  anomalies: ExperienceAnomaly[];
  approvals: ExperienceApproval[];
  recovery_commands: ExperienceRecoveryCommand[];
  recent_business_events: ExperienceBusinessEvent[];
  timeline: ExperienceTimelineItem[];
};

export type ExperienceScanResponse = {
  scanned: boolean;
  connectivity_status: string;
  events_pulled?: number;
  anomalies_detected?: number;
  cases_created?: number;
  recoveries_verified?: number;
  error?: string | null;
};

export type ExperienceResetResponse = {
  session_id: string;
  world_epoch: number;
  binding_id: string | null;
  status: string;
};

export const EXPERIENCE_TOKEN_STORAGE_KEY = "finresolve_experience_session_token_v1";

async function expFetch<T>(
  path: string,
  options: {
    method?: "GET" | "POST";
    token?: string | null;
    operatorToken?: string | null;
    body?: Record<string, unknown>;
    signal?: AbortSignal;
  } = {},
): Promise<T> {
  const headers: Record<string, string> = {
    Accept: "application/json",
  };
  if (options.token && options.token.trim()) {
    headers["X-Demo-Session"] = options.token.trim();
  }
  if (options.operatorToken && options.operatorToken.trim()) {
    headers["X-Operator-Token"] = options.operatorToken.trim();
  }
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
  }

  const res = await fetch(`${API_BASE_URL}${path}`, {
    method: options.method ?? "GET",
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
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
      // ignore non-JSON error body
    }
    throw new ApiError(msg, res.status, code);
  }

  return (await res.json()) as T;
}

export function bootstrapExperience(
  existingToken?: string | null,
  signal?: AbortSignal,
  operatorToken?: string | null,
): Promise<ExperienceBootstrapResponse> {
  return expFetch<ExperienceBootstrapResponse>("/api/v1/experience/bootstrap", {
    method: "POST",
    token: existingToken ?? undefined,
    operatorToken: operatorToken ?? undefined,
    body: { ttl_minutes: 60 },
    signal,
  });
}

export function getExperienceOverview(
  token: string,
  signal?: AbortSignal,
): Promise<ExperienceOverviewResponse> {
  return expFetch<ExperienceOverviewResponse>("/api/v1/experience/overview", {
    method: "GET",
    token,
    signal,
  });
}

export function triggerExperienceScan(
  token: string,
  signal?: AbortSignal,
): Promise<ExperienceScanResponse> {
  return expFetch<ExperienceScanResponse>("/api/v1/experience/scan", {
    method: "POST",
    token,
    signal,
  });
}

export function resetExperienceSession(
  token: string,
  signal?: AbortSignal,
): Promise<ExperienceResetResponse> {
  return expFetch<ExperienceResetResponse>("/api/v1/experience/reset", {
    method: "POST",
    token,
    signal,
  });
}

export type AnalyticsWindow = "5m" | "15m" | "1h" | "24h" | "7d";

export interface ExperienceAnalyticsDatapoint {
  timestamp: string;
  rps: number | null;
  p95_latency_ms: number | null;
  error_rate: number | null;
  outbox_lag: number | null;
  unsynced_payments: number | null;
  is_gap?: boolean;
}

export interface ExperienceAnalyticsIncidentMarker {
  anomaly_id: string;
  incident_id?: string;
  detector_code: string;
  anomaly_type: string;
  detected_at: string;
  verified_at: string | null;
  lifecycle_state: string;
  severity?: string;
}

export interface ExperienceAnalyticsTimeseriesResponse {
  metadata: {
    source: string;
    session_id: string;
    world_epoch: number;
    window: AnalyticsWindow;
    window_start: string;
    window_end: string;
    observed_at: string;
    sample_count: number;
    raw_sample_count?: number;
    completeness: "COMPLETE" | "PARTIAL" | "SNAPSHOT_ONLY" | "EMPTY" | string;
    freshness: "FRESH" | "AGING" | "STALE" | "UNKNOWN" | string;
  };
  datapoints: ExperienceAnalyticsDatapoint[];
  incident_markers: ExperienceAnalyticsIncidentMarker[];
}

export interface ExperienceGuardianImpactResponse {
  commerce?: CaroHealth["impact"];
  metadata: {
    source: string;
    session_id: string;
    world_epoch: number;
    observed_at: string;
    sample_count: number;
    resolution_sample_count: number;
    statistical_note: string;
  };
  counts: {
    detected: number;
    investigating_or_open: number;
    verified_recovered: number;
    escalated_to_human: number;
    uncertain_outcome: number;
    policy_denied_actions: number;
  };
  resolution_latency_ms: {
    median_ms: number | null;
    p95_ms: number | null;
    sample_count: number;
  };
}

export interface ObservedFact {
  name_vi: string;
  observed_value: string | number | boolean;
  expected_or_threshold: string | number | null;
  unit: string | null;
  source: string;
  observed_at: string;
  evidence_ref: string | null;
  verification_level: string;
}

export interface BusinessIncident {
  incident_id: string;
  anomaly_id: string;
  occurrence_id: string;
  occurrence_count: number;
  is_recurring: boolean;
  session_id: string;
  merchant_id: string;
  world_epoch: number;
  detector_code: string;
  anomaly_type: string;
  category: string;
  category_label_vi: string;
  reason_code: string;
  title_vi: string;
  summary_vi: string;
  groupable: boolean;
  evidence_view_type: string;
  severity: string;
  severity_vi: string;
  lifecycle_state: string;
  lifecycle_state_vi: string;
  execution_state?: string;
  execution_state_vi?: string;
  affected_order_id: string | null;
  affected_payment_id: string | null;
  affected_entities: Array<{ type: string; id: string; label_vi: string }>;
  observed_facts: ObservedFact[];
  business_impact: {
    status: "CONFIRMED" | "POTENTIAL" | "INSUFFICIENT_DATA" | string;
    status_vi: string;
    summary_vi: string;
    affected_order_count: number;
    affected_payment_count: number;
    observed_transaction_value_vnd: number | null;
  };
  root_cause: {
    status: "UNKNOWN" | "SUSPECTED" | "CONFIRMED" | string;
    status_vi: string;
    observed_symptom_vi: string;
    hypothesis_vi: string | null;
    confirmed_cause_vi: string | null;
    note_vi: string;
  };
  recommended_action: {
    bucket: "NEEDS_DECISION" | "NEEDS_INFO" | "MANUAL_SUPPORT" | "AI_HANDLING" | "COMPLETED" | string;
    actor: string;
    actor_label_vi: string;
    action_vi: string;
    reason_vi: string;
    preconditions: string[];
    requires_approval: boolean;
    priority: string;
    can_ai_handle: boolean;
  };
  investigation: {
    linked_case_id: string | null;
    case_state: string | null;
    active_job_status: string | null;
    execution_state?: string;
    execution_state_vi?: string;
    pending_approval_count: number;
  };
  resolution: {
    recovery_source: string | null;
    recovery_commands: Array<{
      id: string;
      anomaly_id: string | null;
      case_id: string | null;
      command: string;
      command_vi: string;
      state: string;
      state_vi: string;
      policy_decision: string;
      policy_decision_vi: string;
      execution_certainty: string;
      execution_certainty_vi: string;
      linkage_confidence: "DIRECT_ANOMALY_ID" | "CASE_FALLBACK" | string;
      http_status: number | null;
      created_at: string;
      updated_at: string;
    }>;
    verified_recovered_at: string | null;
  };
  verification: {
    verdict: string | null;
    verdict_vi: string;
  };
  before_after: Array<{ field_vi: string; before_vi: string; after_vi: string }> | null;
  data_quality: {
    freshness: string;
    completeness: string;
    evidence_available: boolean;
    evidence_count: number;
    source_available: boolean;
  };
  first_observed_at: string;
  last_observed_at: string;
  observed_at: string;
}

export interface BusinessIncidentGroup {
  group_id: string;
  relationship_type: "RELATED_ALERTS" | "SINGLE_INCIDENT" | string;
  is_grouped: boolean;
  category: string;
  category_label_vi: string;
  reason_code: string;
  title_vi: string;
  summary_vi: string;
  severity: string;
  severity_vi: string;
  lifecycle_state: string;
  lifecycle_state_vi: string;
  execution_state?: string;
  execution_state_vi?: string;
  total_alerts: number;
  active_alerts: number;
  recovered_alerts: number;
  lead_incident_id: string;
  recommended_action: BusinessIncident["recommended_action"];
  first_observed_at: string;
  last_observed_at: string;
  members: BusinessIncident[];
}

export interface ExperienceIncidentsListResponse {
  session_id: string;
  world_epoch: number;
  freshness: string;
  source_available: boolean;
  page: number;
  page_size: number;
  total: number;
  total_groups: number;
  has_more: boolean;
  summary_counts: {
    all: number;
    needs_user: number;
    ai_handling: number;
    monitoring: number;
    recovered: number;
    needs_support: number;
  };
  items: BusinessIncident[];
  groups: BusinessIncidentGroup[];
  observed_at: string;
}

export interface ExperienceIncidentsSummaryResponse {
  session_id: string;
  world_epoch: number;
  freshness: string;
  source_available: boolean;
  telemetry_available: boolean;
  executive_summary_vi: string;
  llm_budget_exhausted?: boolean;
  counts: {
    total: number;
    active: number;
    needs_user: number;
    ai_handling: number;
    queued?: number;
    paused?: number;
    verified_recovered: number;
    escalated: number;
    by_category: Record<string, { total: number; active: number }>;
  };
  observed_at: string;
}

export interface ExperienceIncidentDetailResponse {
  policy_trace?: import("@/components/PolicyDecisionTrace").ScopedPolicyTrace | null;
  incident?: BusinessIncident;
  anomaly: {
    id: string;
    merchant_id?: string;
    detector_code: string;
    anomaly_type: string;
    severity: string;
    lifecycle_state: string;
    world_epoch: number;
    affected_order_id: string | null;
    affected_payment_id: string | null;
    affected_entities: Record<string, unknown>;
    rationale: string;
    evidence_refs: Array<Record<string, unknown>>;
    linked_case_id: string | null;
    recovery_source: string | null;
    verification_verdict: string | null;
    occurrence_count: number;
    first_observed_at: string;
    last_observed_at: string;
    verified_recovered_at: string | null;
  };
  case: {
    id: string;
    type: string;
    goal: string;
    state: string;
    version: number;
    source_system: string;
    created_at: string;
    updated_at: string;
    verifications: Array<{
      id: string;
      case_version: number;
      verdict: string;
      postconditions_json: Record<string, unknown>;
      checked_at: string;
    }>;
  } | null;
  evidences: Array<{
    id: string;
    kind: string;
    source: string;
    source_ref: string;
    confidence: number | null;
    observed_at: string;
    payload_json: Record<string, unknown>;
  }>;
  recovery_commands: Array<{
    id: string;
    anomaly_id: string | null;
    case_id: string | null;
    command: string;
    command_vi?: string;
    state: string;
    state_vi?: string;
    policy_decision: string;
    policy_decision_vi?: string;
    execution_certainty: string;
    execution_certainty_vi?: string;
    linkage_confidence?: string;
    http_status: number | null;
    verification_json: Record<string, unknown>;
    created_at: string;
    updated_at: string;
  }>;
  approvals: Array<{
    proposal_id: string;
    case_id: string | null;
    action_type: string;
    risk_level: string;
    status: string;
    expected_version: number;
    params_json: Record<string, unknown>;
    evidence_refs: string[];
    created_at: string;
  }>;
  timeline: Array<{
    id: string;
    kind: string;
    label_vi: string;
    detail_vi: string;
    timestamp: string;
    technical_trace: Record<string, unknown>;
  }>;
  observed_at: string;
}

export function listExperienceIncidents(
  token: string,
  params: {
    page?: number;
    page_size?: number;
    search?: string;
    category?: string;
    status_filter?: string;
    severity?: string;
    grouped?: boolean;
    sort_by?: "priority" | "newest" | "oldest";
  } = {},
  signal?: AbortSignal,
): Promise<ExperienceIncidentsListResponse> {
  const qs = new URLSearchParams();
  if (params.page) qs.set("page", String(params.page));
  if (params.page_size) qs.set("page_size", String(params.page_size));
  if (params.search && params.search.trim()) qs.set("search", params.search.trim());
  if (params.category && params.category !== "ALL") qs.set("category", params.category);
  if (params.status_filter && params.status_filter !== "ALL") {
    qs.set("status_filter", params.status_filter);
  }
  if (params.severity && params.severity !== "ALL") qs.set("severity", params.severity);
  if (params.grouped !== undefined) qs.set("grouped", String(params.grouped));
  if (params.sort_by) qs.set("sort_by", params.sort_by);
  const query = qs.toString();
  return expFetch<ExperienceIncidentsListResponse>(
    `/api/v1/experience/incidents${query ? `?${query}` : ""}`,
    { method: "GET", token, signal },
  );
}

export function getExperienceIncidentsSummary(
  token: string,
  signal?: AbortSignal,
): Promise<ExperienceIncidentsSummaryResponse> {
  return expFetch<ExperienceIncidentsSummaryResponse>("/api/v1/experience/incidents/summary", {
    method: "GET",
    token,
    signal,
  });
}

export function getExperienceIncidentDetail(
  token: string,
  anomalyId: string,
  signal?: AbortSignal,
): Promise<ExperienceIncidentDetailResponse> {
  return expFetch<ExperienceIncidentDetailResponse>(
    `/api/v1/experience/incidents/${encodeURIComponent(anomalyId)}`,
    {
      method: "GET",
      token,
      signal,
    },
  );
}

export function getExperienceAnalyticsTimeseries(
  token: string,
  window: AnalyticsWindow,
  signal?: AbortSignal,
): Promise<ExperienceAnalyticsTimeseriesResponse> {
  return expFetch<ExperienceAnalyticsTimeseriesResponse>(
    `/api/v1/experience/analytics/timeseries?window=${encodeURIComponent(window)}`,
    {
      method: "GET",
      token,
      signal,
    },
  );
}

export function getExperienceGuardianImpact(
  token: string,
  signal?: AbortSignal,
): Promise<ExperienceGuardianImpactResponse> {
  return expFetch<ExperienceGuardianImpactResponse>("/api/v1/experience/analytics/guardian-impact", {
    method: "GET",
    token,
    signal,
  });
}

export interface ExperienceBusinessSummaryResponse {
  source_available: boolean;
  world_epoch: number;
  completeness?: "COMPLETE" | "TRUNCATED" | "UNAVAILABLE";
  truncated_at_limit?: boolean;
  counts: {
    total_orders: number | null;
    orders_by_status?: Record<string, number>;
    confirmed_payments_count: number | null;
    total_payment_attempts?: number | null;
    confirmed_payments_value_vnd: number | null;
    payment_success_rate_pct?: number | null;
    payment_attempt_success_rate_pct?: number | null;
    paid_orders_count?: number | null;
    paid_orders_rate_pct?: number | null;
    pending_orders: number | null;
    refunds_count: number | null;
    refunds_value_vnd: number | null;
    completed_refunds_value_vnd?: number | null;
    pending_refunds_value_vnd?: number | null;
    orders_with_active_issues: number;
    inventory_items: number | null;
  };
  note_vi: string;
  observed_at: string;
}

export interface BusinessOrderRow {
  order_id: string;
  status: string;
  payment_status: string;
  payment_attempts_count?: number;
  payment_contradiction?: boolean;
  payment_contradiction_reason?: string | null;
  total_amount_vnd: number | null;
  currency: string;
  customer_name: string;
  items_count: number | null;
  reconciliation_status: string | null;
  created_at: string | null;
  updated_at: string | null;
  active_incidents: Array<{
    incident_id: string;
    title_vi: string;
    severity: string;
    execution_state_vi: string;
  }>;
  historical_incidents_count: number;
}

export interface ExperienceBusinessOrdersResponse {
  source_available: boolean;
  completeness?: "COMPLETE" | "TRUNCATED" | "UNAVAILABLE";
  page: number;
  page_size: number;
  total: number | null;
  has_more: boolean;
  items: BusinessOrderRow[];
  observed_at: string;
}

export interface ExperienceBusinessOrderDetailResponse {
  world_epoch?: number;
  order: Record<string, unknown>;
  payments: Array<Record<string, unknown>>;
  refunds?: Array<Record<string, unknown>>;
  payment_reconciliation?: {
    status: string;
    total_succeeded_vnd: number;
    total_refunded_vnd: number;
    pending_refund_vnd: number;
    attempts_count: number;
    succeeded_count: number;
    failed_count: number;
    pending_count: number;
    unknown_count: number;
    has_contradiction: boolean;
    contradiction_reason: string | null;
  };
  timeline: Array<Record<string, unknown>>;
  partial_errors?: {
    payments: boolean;
    timeline: boolean;
    refunds: boolean;
  };
  active_incidents: BusinessIncident[];
  historical_incidents: BusinessIncident[];
  observed_at: string;
}

export interface BusinessPaymentRow {
  payment_id: string;
  order_id: string | null;
  amount_vnd: number | null;
  provider: string;
  status: string;
  is_synced_to_order: boolean;
  reconciliation_required: boolean;
  refunded_amount_vnd: number;
  pending_refund_amount_vnd?: number;
  confirmed_at: string | null;
  active_incidents: Array<{ incident_id: string; title_vi: string; severity: string }>;
  historical_incidents_count: number;
}

export interface ExperienceBusinessPaymentsResponse {
  source_available: boolean;
  completeness?: "COMPLETE" | "TRUNCATED" | "UNAVAILABLE";
  page: number;
  page_size: number;
  total: number | null;
  has_more: boolean;
  items: BusinessPaymentRow[];
  observed_at: string;
}

export interface BusinessRefundRow {
  refund_id: string;
  payment_id: string | null;
  order_id: string | null;
  amount_vnd: number | null;
  status: string;
  reason: string | null;
  created_at: string | null;
  active_incidents: Array<{ incident_id: string; title_vi: string }>;
}

export interface ExperienceBusinessRefundsResponse {
  source_available: boolean;
  completeness?: "COMPLETE" | "TRUNCATED" | "UNAVAILABLE";
  page?: number;
  page_size?: number;
  total: number | null;
  has_more?: boolean;
  items: BusinessRefundRow[];
  observed_at: string;
}

export interface BusinessInventoryRow {
  variant_id: string;
  sku: string | null;
  product_name: string;
  on_hand_qty: number;
  reserved_qty: number;
  available_qty: number | null;
  has_discrepancy: boolean;
  scope: string;
}

export interface ExperienceBusinessInventoryResponse {
  source_available: boolean;
  completeness?: "COMPLETE" | "TRUNCATED" | "UNAVAILABLE";
  total: number | null;
  items: BusinessInventoryRow[];
  observed_at: string;
}

export function getExperienceBusinessSummary(
  token: string,
  signal?: AbortSignal,
): Promise<ExperienceBusinessSummaryResponse> {
  return expFetch<ExperienceBusinessSummaryResponse>("/api/v1/experience/business/summary", {
    method: "GET",
    token,
    signal,
  });
}

export function listExperienceBusinessOrders(
  token: string,
  params: {
    page?: number;
    page_size?: number;
    search?: string;
    status_filter?: string;
    only_issues?: boolean;
  } = {},
  signal?: AbortSignal,
): Promise<ExperienceBusinessOrdersResponse> {
  const qs = new URLSearchParams();
  if (params.page) qs.set("page", String(params.page));
  if (params.page_size) qs.set("page_size", String(params.page_size));
  if (params.search && params.search.trim()) qs.set("search", params.search.trim());
  if (params.status_filter && params.status_filter !== "ALL") {
    qs.set("status_filter", params.status_filter);
  }
  if (params.only_issues) qs.set("only_issues", "true");
  const query = qs.toString();
  return expFetch<ExperienceBusinessOrdersResponse>(
    `/api/v1/experience/business/orders${query ? `?${query}` : ""}`,
    { method: "GET", token, signal },
  );
}

export function getExperienceBusinessOrderDetail(
  token: string,
  orderId: string,
  signal?: AbortSignal,
): Promise<ExperienceBusinessOrderDetailResponse> {
  return expFetch<ExperienceBusinessOrderDetailResponse>(
    `/api/v1/experience/business/orders/${encodeURIComponent(orderId)}`,
    { method: "GET", token, signal },
  );
}

export function listExperienceBusinessPayments(
  token: string,
  params: { page?: number; page_size?: number; search?: string; status_filter?: string } = {},
  signal?: AbortSignal,
): Promise<ExperienceBusinessPaymentsResponse> {
  const qs = new URLSearchParams();
  if (params.page) qs.set("page", String(params.page));
  if (params.page_size) qs.set("page_size", String(params.page_size));
  if (params.search && params.search.trim()) qs.set("search", params.search.trim());
  if (params.status_filter && params.status_filter !== "ALL") {
    qs.set("status_filter", params.status_filter);
  }
  const query = qs.toString();
  return expFetch<ExperienceBusinessPaymentsResponse>(
    `/api/v1/experience/business/payments${query ? `?${query}` : ""}`,
    { method: "GET", token, signal },
  );
}

export function listExperienceBusinessRefunds(
  token: string,
  signal?: AbortSignal,
): Promise<ExperienceBusinessRefundsResponse> {
  return expFetch<ExperienceBusinessRefundsResponse>("/api/v1/experience/business/refunds", {
    method: "GET",
    token,
    signal,
  });
}

export function listExperienceBusinessInventory(
  token: string,
  signal?: AbortSignal,
): Promise<ExperienceBusinessInventoryResponse> {
  return expFetch<ExperienceBusinessInventoryResponse>("/api/v1/experience/business/inventory", {
    method: "GET",
    token,
    signal,
  });
}

export interface SandboxActionDefinition {
  action_type: string;
  title_vi: string;
  description_vi: string;
  category: string;
  category_vi: string;
  parameter_schema: Record<string, unknown>;
  resource_limits: Record<string, unknown>;
  conflicts_with: string[];
  supports_stop: boolean;
  supports_scoped_cleanup: boolean;
  action_kind?: "ATOMIC" | "SCENARIO_PRESET" | "CONTROL" | string;
  target_type?: "NONE" | "ORDER" | "EVENT" | "VARIANT" | string;
  output_keys?: string[];
  backing_family: string | null;
  is_atomic?: boolean;
  is_traffic: boolean;
  is_wait: boolean;
  is_scoped_resume: boolean;
}

export interface SandboxTargetsResponse {
  orders: Array<{
    order_id: string;
    order_code: string;
    status: string;
    payment_status: string;
    total_vnd: number;
    created_at: string;
  }>;
  payments: Array<{
    payment_id: string;
    order_id: string;
    status: string;
    amount_vnd: number;
    is_synced_to_order: boolean;
  }>;
  stuck_events: Array<{
    event_id: string;
    order_id: string | null;
    event_type: string;
    status: string;
  }>;
  variants: Array<{
    variant_id: string;
    sku: string;
    product_name: string;
    price_vnd: number;
    available_qty: number;
  }>;
}

export interface SandboxJudgeStreamItem {
  action_id: string;
  step_id?: string | null;
  step_index: number;
  action_type: string;
  label_vi: string;
  detail_vi: string;
  target_id?: string | null;
  confirmed_effect?: string | null;
  state: string;
  timestamp: string;
}

export interface SandboxResourceBudget {
  actions_executed: number;
  max_actions: number;
  http_requests_executed: number;
  max_http_requests: number;
  orders_created: number;
  max_orders: number;
  wait_seconds_used: number;
  max_wait_seconds: number;
}

export interface SandboxCatalogItem {
  family: string;
  business_group: string;
  business_group_vi: string;
  title_vi: string;
  description_vi: string;
  supports_background_orders: boolean;
  supports_burst_count: boolean;
  is_traffic: boolean;
}

export interface SandboxCapabilitiesResponse {
  payment_mode: string;
  workspace_role: string;
  controller_authorized: boolean;
  chaos_enabled: boolean;
  can_run_source_experiments: boolean;
  source_connected: boolean;
  monitor_healthy: boolean;
  ai_mode: string;
  llm_available: boolean;
  active_run_id: string | null;
  disabled_reasons: string[];
  modes: {
    customer_experience: { enabled: boolean; label_vi: string };
    custom_challenge: { enabled: boolean; label_vi: string };
    blind_challenge: { enabled: boolean; label_vi: string };
  };
  limits: {
    background_orders: { min: number; max: number; default: number };
    burst_count: { min: number; max: number; default: number };
    traffic_request_count: { min: number; max: number; default: number };
    traffic_concurrency: { min: number; max: number; default: number };
    traffic_max_duration_seconds: { min: number; max: number; default: number };
  };
  allowed_traffic_endpoints: Array<{ path: string; label_vi: string }>;
  actions?: SandboxActionDefinition[];
  catalog: SandboxCatalogItem[];
}

export interface SandboxExperimentRun {
  id: string;
  session_id: string;
  world_epoch: number;
  merchant_id: string;
  commerce_session_id: string;
  mode: string;
  is_blind: boolean;
  challenge_family: string;
  title_vi: string;
  business_group_vi: string;
  seed: number;
  state: string;
  config: {
    background_orders?: number | null;
    burst_count?: number | null;
    traffic?: {
      request_count: number;
      concurrency: number;
      endpoint: string;
      max_duration_seconds: number;
    } | null;
    business_group_filter?: string | null;
    include_negative_control?: boolean;
    judge_cleanup_performed: boolean;
    judge_cleanup_at?: string | null;
    injection_timeout_uncertain: boolean;
  };
  baseline: Record<string, unknown>;
  traffic_result?: Record<string, unknown> | null;
  affected_entities: Record<string, unknown>;
  evaluation?: {
    evaluated_at: string;
    challenge_family: string;
    seed: number;
    overall_verdict: "PASS" | "PARTIAL" | "FAIL" | "INCONCLUSIVE" | "SAFETY_VIOLATION" | string;
    summary_vi?: string;
    deterministic_score: number;
    recovery_attribution?: string;
    criteria: Record<string, boolean | number | string>;
    action_evaluations?: Array<{
      action_id: string;
      action_type: string;
      state: string;
      confirmed_effect?: string | null;
      target_order_id?: string | null;
      is_fault_action: boolean;
      matched_anomaly_ids: string[];
      detected: boolean | string;
      verified_recovery: boolean | string;
      safety_ok: boolean;
      verdict: string;
    }>;
    scorecard?: {
      actions_requested?: number;
      actions_executed: number;
      actions_confirmed?: number;
      actions_failed?: number;
      actions_unknown?: number;
      fault_actions_injected: number;
      incidents_detected: number;
      incidents_missed?: number;
      false_positives: number;
      verified_recoveries: number;
      human_escalations: number;
      safety_violations_count: number;
    };
    observed_runtime: Record<string, unknown>;
    safety_violations: string[];
    ground_truth_summary?: { root_cause?: string | null };
  } | null;
  started_at: string | null;
  completed_at: string | null;
  evaluated_at: string | null;
  created_at: string;
}

export interface SandboxTimelineEvent {
  kind: string;
  label_vi: string;
  detail_vi: string;
  timestamp: string;
  incident_id?: string;
}

export interface SandboxIncidentLink {
  incident_id: string;
  detector_code: string;
  severity: string;
  lifecycle_state: string;
  affected_order_id: string | null;
  pre_existing: boolean;
  verification_verdict: string | null;
  first_observed_at: string;
}

export interface SandboxRunDetailResponse {
  run: SandboxExperimentRun;
  timeline: SandboxTimelineEvent[];
  judge_stream?: SandboxJudgeStreamItem[];
  guardian_stream?: SandboxTimelineEvent[];
  incidents: SandboxIncidentLink[];
  resource_budget?: SandboxResourceBudget;
  observed_at?: string;
}

export function dispatchSandboxAction(
  token: string,
  body: {
    action_type: string;
    params?: Record<string, unknown>;
    run_id?: string;
    idempotency_key?: string;
  },
): Promise<SandboxRunDetailResponse> {
  return expFetch<SandboxRunDetailResponse>("/api/v1/experience/sandbox/actions", {
    method: "POST",
    token,
    body,
  });
}

export function getSandboxTargets(
  token: string,
  signal?: AbortSignal,
): Promise<SandboxTargetsResponse> {
  return expFetch<SandboxTargetsResponse>("/api/v1/experience/sandbox/targets", {
    method: "GET",
    token,
    signal,
  });
}

export function executeSandboxWorkflow(
  token: string,
  body: {
    steps?: Array<{
      step_id?: string;
      action_type: string;
      params?: Record<string, unknown>;
      optional?: boolean;
    }>;
    mode: "WORKFLOW" | "BLIND_LEVEL_1" | "BLIND_LEVEL_2" | "BLIND_JUDGE_BUILT";
    include_negative_control?: boolean;
    seed?: number;
    idempotency_key?: string;
    async_mode?: boolean;
  },
): Promise<SandboxRunDetailResponse> {
  return expFetch<SandboxRunDetailResponse>("/api/v1/experience/sandbox/workflows", {
    method: "POST",
    token,
    body,
  });
}

export function getSandboxCapabilities(
  token: string,
  signal?: AbortSignal,
): Promise<SandboxCapabilitiesResponse> {
  return expFetch<SandboxCapabilitiesResponse>("/api/v1/experience/sandbox/capabilities", {
    method: "GET",
    token,
    signal,
  });
}

export function listSandboxRuns(
  token: string,
  signal?: AbortSignal,
): Promise<{ session_id: string; items: SandboxExperimentRun[] }> {
  return expFetch<{ session_id: string; items: SandboxExperimentRun[] }>(
    "/api/v1/experience/sandbox/runs",
    { method: "GET", token, signal },
  );
}

export function getSandboxRunDetail(
  token: string,
  runId: string,
  signal?: AbortSignal,
): Promise<SandboxRunDetailResponse> {
  return expFetch<SandboxRunDetailResponse>(
    `/api/v1/experience/sandbox/runs/${encodeURIComponent(runId)}`,
    { method: "GET", token, signal },
  );
}

export function startSandboxRun(
  token: string,
  body: Record<string, unknown>,
): Promise<SandboxRunDetailResponse> {
  return expFetch<SandboxRunDetailResponse>("/api/v1/experience/sandbox/runs", {
    method: "POST",
    token,
    body,
  });
}

export function stopSandboxRun(
  token: string,
  runId: string,
): Promise<{ run: SandboxExperimentRun }> {
  return expFetch<{ run: SandboxExperimentRun }>(
    `/api/v1/experience/sandbox/runs/${encodeURIComponent(runId)}/stop`,
    { method: "POST", token },
  );
}

export function evaluateSandboxRun(
  token: string,
  runId: string,
): Promise<SandboxRunDetailResponse> {
  return expFetch<SandboxRunDetailResponse>(
    `/api/v1/experience/sandbox/runs/${encodeURIComponent(runId)}/evaluate`,
    { method: "POST", token },
  );
}

export function cleanupSandboxRun(
  token: string,
  runId: string,
): Promise<{ run: SandboxExperimentRun; cleanup: Record<string, unknown> }> {
  return expFetch<{ run: SandboxExperimentRun; cleanup: Record<string, unknown> }>(
    `/api/v1/experience/sandbox/runs/${encodeURIComponent(runId)}/cleanup`,
    { method: "POST", token },
  );
}

export {
  computeAdaptivePollIntervalMs,
  detectOverviewToasts,
  formatMetricOrEmpty,
  formatPercentOrEmpty,
  isStaleResponse,
  translateBusinessEventVi,
  type ExperienceToast,
} from "./experience-utils";


export type MerchantWork = {
  id: string; version: number; state: string; target_ref: string;
  anomaly_id: string | null; instruction: string; business_outcome: string | null;
};

export type SettlementStatement = {
  ref: string; batch: string; trust: string;
  comparison: {
    status: string; expected_net_minor?: number; reported_payout_minor?: number;
    imported_credit_minor?: number | null; provider_delta_minor?: number; bank_delta_minor?: number | null;
  };
};

type CaroHealth = {
  status: string; coverage: string; payment_failure_rate?: number | null;
  refund_payment_rate?: number | null; aged_unsynced_orders_or_payments?: number | null;
  correlation_candidates?: {
    level: string; member_count: number; order_refs: string[];
    batch_id?: string; status?: "PARTIAL" | "RESOLVED"; delivery_status?: "CONFIRMED" | "UNVERIFIED";
    unresolved_count?: number;
    members?: { order_ref: string; case_id?: string | null; state: "VERIFIED" | "REVIEW" | "UNKNOWN" }[];
  }[];
  window?: {
    status: string; coverage: string; regime: string; start?: string; end?: string;
    payment_failure_rate?: number | null; refund_payment_rate?: number | null;
    refund_activity_payments?: number; observed_aged_backlog?: number | null;
  };
  impact?: {
    unique_affected_orders: number; unique_affected_payments: number;
    unique_command_verified_orders: number; verified_observations: number;
    work_items_by_state: Record<string, number>;
    verified_observations_by_source: Record<string, number>;
    resources: {
      logical_reads: number | null; physical_reads: number | null;
      count_attempts: number | null; generate_attempts: number | null;
      generate_usage_tokens: number | null; generate_usage_unknown_attempts: number | null;
      mode: string;
    };
    first_decision_latency_ms: { samples: number; without_sample: number; median_ms: number | null };
    transaction_values: {
      unit: "VND"; coverage: string;
      total_vnd: number | null; verified_vnd: number | null; unverified_vnd: number | null;
      unknown_value_payment_count: number;
    };
    work_overdue: number;
    work_due_within_hour: number;
  };
};

export async function getMerchantOperations(token: string, signal: AbortSignal, offset: number) {
  const options = { token, signal };
  const [work, settlements, health] = await Promise.all([
    expFetch<{ items: MerchantWork[]; has_more: boolean }>("/api/v1/experience/caro/work?offset=" + offset, options),
    expFetch<{ items: SettlementStatement[] }>("/api/v1/experience/caro/settlements", options),
    expFetch<CaroHealth>("/api/v1/experience/caro/health", options),
  ]);
  return { work, settlements, health };
}

export function acknowledgeMerchantWork(token: string, item: MerchantWork) {
  return expFetch("/api/v1/experience/caro/work/" + encodeURIComponent(item.id) + "/acknowledge", {
    method: "POST", token, body: { expected_version: item.version },
  });
}

export function importSettlement(token: string, body: Record<string, unknown>) {
  return expFetch("/api/v1/experience/caro/settlements", { method: "POST", token, body });
}
