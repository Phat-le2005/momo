"use client";

import type { ExperienceAnomaly, ExperienceOverviewResponse } from "@/lib/experience-api";
import {
  labelAnomalyType,
  labelLifecycleState,
  labelSeverity,
  recommendUserAction,
} from "@/lib/business-language";

export interface ActionCenterPanelProps {
  overview: ExperienceOverviewResponse | null;
  onSelectAnomaly: (anomaly: ExperienceAnomaly) => void;
}

/**
 * Action Center — "Việc cần bạn xử lý" (Prompt 15.3 Section 17).
 * Organizes incidents in plain Vietnamese by business urgency so store owners know
 * immediately what needs attention vs what AI has already handled.
 */
export function ActionCenterPanel({ overview, onSelectAnomaly }: ActionCenterPanelProps) {
  const anomalies = overview?.anomalies ?? [];
  const approvals = overview?.approvals ?? [];
  const pendingCaseIds = new Set(approvals.map((p) => p.case_id));

  const urgentItems = anomalies.filter(
    (a) =>
      a.lifecycle_state === "ESCALATED" ||
      a.verification_verdict === "UNKNOWN_OUTCOME" ||
      (a.linked_case_id !== null && pendingCaseIds.has(a.linked_case_id)),
  );
  const aiHandlingItems = anomalies.filter(
    (a) =>
      ["OBSERVED", "INVESTIGATING", "RECOVERY_PENDING"].includes(a.lifecycle_state) &&
      !urgentItems.some((u) => u.id === a.id),
  );
  const verifiedItems = anomalies.filter(
    (a) => a.lifecycle_state === "RECOVERED" && a.verification_verdict === "VERIFIED_RECOVERY",
  );

  return (
    <section
      aria-label="Trung tâm việc cần bạn xử lý"
      className="rounded-3xl border border-[#DBEAFE] bg-white p-5 shadow-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-base font-bold text-[#0B1739]">Việc cần bạn xử lý</h2>
          <p className="text-xs text-[#64748B]">
            Tập trung các vấn đề cần quyết định ngay và theo dõi những việc AI đang bảo vệ.
          </p>
        </div>
        <div className="flex flex-wrap gap-1.5 text-[11px] font-semibold">
          <span className="rounded-full bg-[#FEF2F2] px-2.5 py-0.5 text-[#B91C1C]">
            Cần xử lý: {urgentItems.length}
          </span>
          <span className="rounded-full bg-[#EAF3FF] px-2.5 py-0.5 text-[#1D4ED8]">
            AI đang kiểm tra: {aiHandlingItems.length}
          </span>
          <span className="rounded-full bg-[#ECFDF5] px-2.5 py-0.5 text-[#047857]">
            Đã phục hồi: {verifiedItems.length}
          </span>
        </div>
      </div>

      {anomalies.length === 0 ? (
        <div className="mt-4 rounded-2xl border border-dashed border-[#CBD5E1] bg-[#F5F8FD] p-5 text-center text-xs text-[#64748B]">
          Hiện chưa ghi nhận sự cố nào cần thao tác trong phiên này.
          {!overview?.business_health.telemetry_available && (
            <span className="mt-1 block text-[#94A3B8]">
              (Lưu ý: chưa có đầy đủ telemetry vận hành để khẳng định trạng thái toàn hệ thống.)
            </span>
          )}
        </div>
      ) : (
        <div className="mt-4 space-y-2.5">
          {[...urgentItems, ...aiHandlingItems, ...verifiedItems.slice(0, 3)]
            .slice(0, 6)
            .map((anom) => {
              const hasApproval = Boolean(anom.linked_case_id && pendingCaseIds.has(anom.linked_case_id));
              const rec = recommendUserAction(
                anom.lifecycle_state,
                anom.verification_verdict,
                hasApproval,
              );
              return (
                <button
                  key={anom.id}
                  type="button"
                  onClick={() => onSelectAnomaly(anom)}
                  className="flex w-full flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#E2E8F0] bg-[#F8FAFF] p-3.5 text-left transition hover:border-[#2563EB] hover:bg-[#EAF3FF]/45"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-bold text-[#0B1739]">
                        {labelAnomalyType(anom.anomaly_type)}
                      </span>
                      <span className="rounded-full bg-white px-2 py-0.5 text-[10px] font-semibold text-[#475569] border border-[#E2E8F0]">
                        {labelSeverity(anom.severity)}
                      </span>
                      <span className="rounded-full bg-white px-2 py-0.5 text-[10px] font-semibold text-[#1D4ED8] border border-[#DBEAFE]">
                        {labelLifecycleState(anom.lifecycle_state)}
                      </span>
                    </div>
                    <p className="mt-1 text-xs text-[#64748B]">
                      {anom.affected_order_id ? `Đơn hàng ${anom.affected_order_id} · ` : ""}
                      {rec.title}
                    </p>
                  </div>
                  <span
                    className={`shrink-0 rounded-xl px-3 py-1.5 text-xs font-semibold ${
                      rec.tone === "urgent"
                        ? "bg-[#FEF2F2] text-[#B91C1C]"
                        : rec.tone === "success"
                          ? "bg-[#ECFDF5] text-[#047857]"
                          : "bg-[#EAF3FF] text-[#1D4ED8]"
                    }`}
                  >
                    Xem chi tiết →
                  </span>
                </button>
              );
            })}
        </div>
      )}
    </section>
  );
}
