import { API_BASE_URL, ApiError } from "./api";
import type { TraceEventEnvelope } from "./agent-console-api";

export type WorkflowHypothesis = {
  code: string;
  description: string;
  status: string;
  rationale_vi: string;
  supporting_evidence_refs: string[];
  contradicting_evidence_refs: string[];
  missing_facts: string[];
  candidate_tests: string[];
};

export type WorkflowExplanation = {
  summary_vi: string;
  stop_reason: string;
  reasoning_lifecycle: string;
  replanning_rounds: number;
  missing_facts: string[];
  hypotheses: WorkflowHypothesis[];
  accepted_hypotheses: WorkflowHypothesis[];
  rejected_hypotheses: WorkflowHypothesis[];
  inconclusive_hypotheses: WorkflowHypothesis[];
  action_rationale: {
    selected_action: string;
    status: string;
    why_selected_vi: string;
    alternatives_considered_vi: string;
    policy_guards: string[];
    verified_postconditions: string[];
  };
  evidence_links: {
    evidence_id: string;
    kind?: string;
    source?: string;
    source_ref?: string;
    linked_hypotheses: string[];
    supports_conclusion: boolean;
  }[];
  audience_views: {
    customer_vi: string;
    merchant_vi: string;
    engineer_vi: string;
  };
};

export type WorkflowReport = {
  schema_version: string; scope: "WHOLE_CASE"; session_id: string; world_epoch: number;
  case_id: string; order_id: string | null; amount: number | null; source_mode: string;
  model_mode: string; case_state: string; case_version: number; outcome: string; summary_vi: string;
  initial: Record<string, unknown>; current: Record<string, unknown>; unknowns: string[];
  steps: { name: string; status: string; reason_vi: string }[];
  runs: { run_id: string; status: string }[];
  evidence: Record<string, unknown>[]; proposals: { id: string; action_type: string; status: string }[];
  approvals: Record<string, unknown>[]; executions: Record<string, unknown>[];
  verifications: Record<string, unknown>[];
  events: (TraceEventEnvelope & { business_step: string; order_id: string | null })[];
  total_events: number; history_complete: boolean; metrics: Record<string, unknown>;
  explanation?: WorkflowExplanation;
};

export async function workflowRequest<T>(token: string, path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE_URL}/api/v1${path}`, {
    ...init, cache: "no-store", headers: { "Content-Type": "application/json", "X-Demo-Session": token, ...init?.headers },
  });
  const body = await res.json();
  if (!res.ok) throw new ApiError(body.error?.message ?? "Không đọc được hồ sơ. Phiên có thể đã hết hạn hoặc không có quyền; hãy về workspace để chạy đúng luồng.", res.status, body.error?.code ?? "WORKFLOW_ERROR");
  return body as T;
}

export function getWorkflow(token: string, caseId: string, signal?: AbortSignal) {
  return workflowRequest<WorkflowReport>(token, `/experience/case-workflow/${encodeURIComponent(caseId)}`, { signal });
}

export function downloadWorkflow(report: WorkflowReport) {
  const blob = new Blob([JSON.stringify(report, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url; anchor.download = `finresolve-case-${report.case_id}.json`; anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
