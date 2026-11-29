"use client";

import { useMemo, useState } from "react";
import type { ExperienceAnomaly, ExperienceOverviewResponse } from "@/lib/experience-api";
import {
  humanizeAnomalyRationale,
  labelAnomalyType,
  labelLifecycleState,
  labelSeverity,
  recommendUserAction,
} from "@/lib/business-language";

export interface ActionCenterPanelProps {
  overview: ExperienceOverviewResponse | null;
  onSelectAnomaly: (anomaly: ExperienceAnomaly) => void;
}

type IncidentFilter =
  | "ALL"
  | "ACTIVE"
  | "AI_CHECKING"
  | "NEEDS_APPROVAL"
  | "RECOVERED"
  | "NEEDS_SUPPORT";

const FILTER_OPTIONS: ReadonlyArray<{ id: IncidentFilter; label: string }> = [
  { id: "ALL", label: "Tất cả" },
  { id: "ACTIVE", label: "Đang xảy ra" },
  { id: "AI_CHECKING", label: "AI đang kiểm tra" },
  { id: "NEEDS_APPROVAL", label: "Cần bạn xác nhận" },
  { id: "RECOVERED", label: "Đã phục hồi" },
  { id: "NEEDS_SUPPORT", label: "Cần hỗ trợ" },
];

/**
 * Unified Incident Action Center — "Việc cần bạn xử lý" (Prompt 15.3.1 P0 #4).
 * Provides plain-Vietnamese incident filtering, search by order/payment/type, and
 * clear next-step recommendations for store owners and operators.
 */
export function ActionCenterPanel({ overview, onSelectAnomaly }: ActionCenterPanelProps) {
  const [filter, setFilter] = useState<IncidentFilter>("ALL");
  const [searchQuery, setSearchQuery] = useState("");

  const anomalies = useMemo(() => overview?.anomalies ?? [], [overview?.anomalies]);
  const pendingCaseIds = useMemo(
    () => new Set((overview?.approvals ?? []).map((p) => p.case_id)),
    [overview?.approvals],
  );

  const urgentCount = useMemo(
    () =>
      anomalies.filter(
        (a) =>
          a.lifecycle_state === "ESCALATED" ||
          a.verification_verdict === "UNKNOWN_OUTCOME" ||
          (a.linked_case_id !== null && pendingCaseIds.has(a.linked_case_id)),
      ).length,
    [anomalies, pendingCaseIds],
  );

  const aiHandlingCount = useMemo(
    () =>
      anomalies.filter((a) =>
        ["OBSERVED", "INVESTIGATING", "RECOVERY_PENDING"].includes(a.lifecycle_state),
      ).length,
    [anomalies],
  );

  const verifiedCount = useMemo(
    () =>
      anomalies.filter(
        (a) => a.lifecycle_state === "RECOVERED" && a.verification_verdict === "VERIFIED_RECOVERY",
      ).length,
    [anomalies],
  );

  const filteredAnomalies = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return anomalies.filter((a) => {
      const hasApproval = Boolean(a.linked_case_id && pendingCaseIds.has(a.linked_case_id));
      if (filter === "ACTIVE") {
        if (a.lifecycle_state === "RECOVERED" || a.lifecycle_state === "CLOSED") return false;
      } else if (filter === "AI_CHECKING") {
        if (!["OBSERVED", "INVESTIGATING", "RECOVERY_PENDING"].includes(a.lifecycle_state)) {
          return false;
        }
      } else if (filter === "NEEDS_APPROVAL") {
        if (!hasApproval && a.lifecycle_state !== "WAITING_APPROVAL") return false;
      } else if (filter === "RECOVERED") {
        if (a.lifecycle_state !== "RECOVERED") return false;
      } else if (filter === "NEEDS_SUPPORT") {
        if (a.lifecycle_state !== "ESCALATED" && a.verification_verdict !== "UNKNOWN_OUTCOME") {
          return false;
        }
      }

      if (!q) return true;
      const haystack = [
        labelAnomalyType(a.anomaly_type),
        a.anomaly_type,
        a.detector_code,
        a.affected_order_id ?? "",
        a.affected_payment_id ?? "",
        a.linked_case_id ?? "",
        a.rationale ?? "",
        humanizeAnomalyRationale(a.rationale, a.anomaly_type),
      ]
        .join(" ")
        .toLowerCase();
      return haystack.includes(q);
    });
  }, [anomalies, filter, searchQuery, pendingCaseIds]);

  return (
    <section
      aria-label="Trung tâm việc cần bạn xử lý"
      className="rounded-3xl border border-[#DBEAFE] bg-white p-5 shadow-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-base font-bold text-[#0B1739]">Việc cần bạn xử lý</h2>
          <p className="text-xs text-[#64748B]">
            Tập trung các vấn đề cần quyết định ngay, lọc theo trạng thái và tìm nhanh theo mã đơn
            hoặc giao dịch.
          </p>
        </div>
        <div className="flex flex-wrap gap-1.5 text-[11px] font-semibold">
          <span className="rounded-full bg-[#FEF2F2] px-2.5 py-0.5 text-[#B91C1C]">
            Cần xử lý: {urgentCount}
          </span>
          <span className="rounded-full bg-[#EAF3FF] px-2.5 py-0.5 text-[#1D4ED8]">
            AI đang kiểm tra: {aiHandlingCount}
          </span>
          <span className="rounded-full bg-[#ECFDF5] px-2.5 py-0.5 text-[#047857]">
            Đã phục hồi: {verifiedCount}
          </span>
        </div>
      </div>

      {/* Filter Pills + Search Input */}
      <div className="mt-4 flex flex-col gap-2.5 sm:flex-row sm:items-center sm:justify-between">
        <div
          role="group"
          aria-label="Lọc sự cố theo trạng thái"
          className="flex flex-wrap items-center gap-1.5"
        >
          {FILTER_OPTIONS.map((opt) => (
            <button
              key={opt.id}
              type="button"
              onClick={() => setFilter(opt.id)}
              aria-pressed={filter === opt.id}
              className={`rounded-full px-3 py-1 text-xs font-semibold transition ${
                filter === opt.id
                  ? "bg-[#2563EB] text-white shadow-xs"
                  : "border border-[#E2E8F0] bg-[#F8FAFC] text-[#475569] hover:border-[#BFDBFE] hover:text-[#0B1739]"
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>

        <div className="relative w-full sm:w-64">
          <input
            type="search"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Tìm tên sự cố, mã đơn, mã GD..."
            aria-label="Tìm kiếm sự cố theo tên, mã đơn hoặc mã giao dịch"
            className="w-full rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] px-3 py-1.5 text-xs text-[#0F172A] placeholder:text-[#94A3B8] focus:border-[#2563EB] focus:bg-white focus:outline-none"
          />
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
      ) : filteredAnomalies.length === 0 ? (
        <div className="mt-4 rounded-2xl border border-dashed border-[#CBD5E1] bg-[#F5F8FD] p-5 text-center text-xs text-[#64748B]">
          Không có sự cố nào khớp với bộ lọc hoặc từ khóa tìm kiếm hiện tại.
        </div>
      ) : (
        <div className="mt-4 space-y-2.5">
          {filteredAnomalies.slice(0, 12).map((anom) => {
            const hasApproval = Boolean(
              anom.linked_case_id && pendingCaseIds.has(anom.linked_case_id),
            );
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
                    <span className="rounded-full border border-[#E2E8F0] bg-white px-2 py-0.5 text-[10px] font-semibold text-[#475569]">
                      {labelSeverity(anom.severity)}
                    </span>
                    <span className="rounded-full border border-[#DBEAFE] bg-white px-2 py-0.5 text-[10px] font-semibold text-[#1D4ED8]">
                      {labelLifecycleState(anom.lifecycle_state)}
                    </span>
                  </div>
                  <p className="mt-1 line-clamp-1 text-xs text-[#475569]">
                    {humanizeAnomalyRationale(anom.rationale, anom.anomaly_type)}
                  </p>
                  <p className="mt-0.5 text-[11px] text-[#64748B]">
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
