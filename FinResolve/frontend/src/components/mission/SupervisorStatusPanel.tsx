"use client";

import { Panel, StatusPill } from "@/components/StatusPill";
import type { SupervisorStatus } from "@/lib/api";
import {
  resolveSupervisorExecutionBadge,
  resolveWorkerHealthDisplay,
} from "@/lib/session-state";

function formatTimeVi(iso: string | null | undefined): string {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleTimeString("vi-VN", {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
  } catch {
    return iso;
  }
}

export function SupervisorStatusPanel({
  supervisor,
}: {
  supervisor: SupervisorStatus | null;
}) {
  const execBadge = resolveSupervisorExecutionBadge(
    supervisor?.llm_execution_state,
    supervisor?.configured_model_mode,
  );
  const workerHealth = resolveWorkerHealthDisplay(supervisor);
  const tokensUsed = supervisor?.llm_tokens_used ?? 0;
  const tokensBudget = Math.max(1, supervisor?.llm_budget_tokens ?? 300000);
  const tokenPct = Math.min(100, Math.round((tokensUsed / tokensBudget) * 100));
  const pendingApprovals = supervisor?.waiting_approvals_count ?? 0;

  return (
    <Panel
      title="1. Trạng thái Worker & AI Supervisor"
      subtitle="Giám sát thời gian thực sức khỏe Worker nền, telemetry gọi Gemini LLM và ngân sách phiên"
      right={
        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-semibold ${
              workerHealth.tone === "ok"
                ? "border-emerald-300 bg-emerald-50 text-emerald-900"
                : workerHealth.tone === "paused"
                  ? "border-slate-300 bg-slate-100 text-slate-800"
                  : "border-rose-300 bg-rose-50 text-rose-900"
            }`}
            title={workerHealth.detail}
          >
            {workerHealth.tone === "ok" && (
              <span className="mc-pulse-dot h-2 w-2 rounded-full bg-emerald-500 text-emerald-500" />
            )}
            {workerHealth.badge}
          </span>
          <StatusPill status={supervisor?.status ?? "DEGRADED"} />
          <span
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-semibold ${
              execBadge.isLlmConfirmed
                ? "border-emerald-300 bg-emerald-50 text-emerald-900"
                : execBadge.code === "BUDGET_EXHAUSTED"
                  ? "border-rose-300 bg-rose-50 text-rose-900"
                  : "border-blue-200 bg-blue-50 text-blue-900"
            }`}
            title={execBadge.note}
          >
            {execBadge.isLlmConfirmed && (
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
            )}
            {execBadge.badge}
          </span>
        </div>
      }
    >
      {!workerHealth.healthy && supervisor?.autopilot_enabled && (
        <div
          role="alert"
          className="mb-3 rounded-xl border border-amber-300 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-950"
        >
          <strong>Worker nền chưa hoạt động:</strong> {workerHealth.detail}
        </div>
      )}

      <div className="grid gap-3.5 sm:grid-cols-2 lg:grid-cols-4">
        <div className="mc-card-lift relative overflow-hidden rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
          <span className="absolute inset-x-0 top-0 h-1 bg-gradient-to-r from-emerald-500 to-teal-400" />
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>Sức khỏe Worker</span>
            <span
              className={`mc-pulse-dot h-2 w-2 rounded-full ${
                workerHealth.healthy
                  ? "bg-emerald-500 text-emerald-500"
                  : "bg-rose-500 text-rose-500"
              }`}
            />
          </div>
          <div className="mt-2 text-base font-bold text-slate-900">
            {supervisor?.status_label_vi ?? "Đang kiểm tra…"}
          </div>
          <div className="mt-1.5 text-xs text-slate-600">
            Heartbeat:{" "}
            <span className="font-mono font-semibold text-slate-800">
              {formatTimeVi(supervisor?.latest_worker_heartbeat_at)}
            </span>
          </div>
        </div>

        <div className="mc-card-lift relative overflow-hidden rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
          <span className="absolute inset-x-0 top-0 h-1 bg-gradient-to-r from-blue-600 to-indigo-500" />
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>Telemetry gọi LLM</span>
            {(supervisor?.llm_succeeded_count ?? 0) > 0 && (
              <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800">
                LIVE OK
              </span>
            )}
          </div>
          <div className="mt-2 truncate text-sm font-bold text-slate-900">
            {supervisor?.configured_provider
              ? `${supervisor.configured_provider} · ${supervisor.configured_model_name}`
              : "Luật xác định (DEMO_RULES)"}
          </div>
          <div className="mt-1.5 flex flex-wrap items-center gap-x-2.5 gap-y-0.5 text-xs text-slate-600">
            <span>
              Thử: <strong className="text-slate-900">{supervisor?.llm_attempts_count ?? 0}</strong>/
              {supervisor?.llm_budget_calls ?? 30}
            </span>
            <span>
              OK: <strong className="text-emerald-700">{supervisor?.llm_succeeded_count ?? 0}</strong>
            </span>
            <span>
              Lỗi: <strong className="text-rose-700">{supervisor?.llm_failed_count ?? 0}</strong>
            </span>
            <span>
              FB: <strong className="text-slate-800">{supervisor?.llm_fallback_count ?? 0}</strong>
            </span>
          </div>
        </div>

        <div className="mc-card-lift relative overflow-hidden rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
          <span className="absolute inset-x-0 top-0 h-1 bg-gradient-to-r from-violet-500 to-blue-500" />
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>Hàng đợi &amp; Ngân sách Token</span>
            <span className="font-mono text-[11px] font-semibold text-slate-700">{tokenPct}%</span>
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="text-base font-bold text-slate-900">
              {supervisor?.queue_depth ?? 0} đang chạy
            </span>
            <span className="text-xs text-slate-500">
              • {supervisor?.jobs_processed_count ?? 0} xong • {supervisor?.active_cases_count ?? 0} hồ sơ
            </span>
          </div>
          <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
            <div
              className={`h-full rounded-full transition-all duration-500 ${
                tokenPct >= 85
                  ? "bg-gradient-to-r from-rose-500 to-amber-500"
                  : "bg-gradient-to-r from-blue-600 to-indigo-500"
              }`}
              style={{ width: `${Math.max(tokenPct, tokensUsed > 0 ? 4 : 0)}%` }}
            />
          </div>
          <div className="mt-1 font-mono text-[11px] text-slate-500">
            {tokensUsed.toLocaleString("vi-VN")} / {tokensBudget.toLocaleString("vi-VN")} tokens
          </div>
        </div>

        <div
          className={`mc-card-lift relative overflow-hidden rounded-xl border p-4 shadow-2xs ${
            pendingApprovals > 0
              ? "mc-approval-glow border-amber-400 bg-gradient-to-br from-amber-50 to-orange-50/70"
              : "border-amber-200/80 bg-amber-50/40"
          }`}
        >
          <span className="absolute inset-x-0 top-0 h-1 bg-gradient-to-r from-amber-500 to-orange-400" />
          <div className="flex items-center justify-between text-xs font-semibold text-amber-900">
            <span>Chờ con người phê duyệt</span>
            {pendingApprovals > 0 && (
              <span className="rounded-full bg-amber-500 px-2 py-0.5 text-[10px] font-bold text-white">
                Cần duyệt
              </span>
            )}
          </div>
          <div className="mt-2 text-2xl font-extrabold tracking-tight text-amber-950">
            {pendingApprovals} <span className="text-sm font-semibold text-amber-800">đề xuất</span>
          </div>
          <div className="mt-1 text-[11px] leading-snug text-amber-900/90">
            Duyệt xong, backend tự thực thi idempotent &amp; chạy Verifier
          </div>
        </div>
      </div>

      <p className="mt-3 text-xs text-slate-500">
        {supervisor?.monitoring_note_vi ??
          "Giám sát theo sự kiện bởi Worker nền độc lập."}
        {supervisor?.last_llm_error ? ` • Ghi nhận LLM gần nhất: ${supervisor.last_llm_error}` : ""}
      </p>
    </Panel>
  );
}
