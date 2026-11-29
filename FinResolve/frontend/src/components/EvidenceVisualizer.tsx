"use client";

import type { ObservedFact } from "@/lib/experience-api";

export interface EvidenceVisualizerProps {
  evidenceViewType: string;
  observedFacts: ObservedFact[];
  evidences: Array<{
    id: string;
    kind: string;
    source: string;
    source_ref: string;
    confidence: number | null;
    observed_at: string;
    payload_json: Record<string, unknown>;
  }>;
}

const DOMAIN_BADGE: Record<string, { label: string; cls: string }> = {
  PAYMENT: {
    label: "Đối chiếu thanh toán & đơn hàng",
    cls: "bg-[#EFF6FF] text-[#1D4ED8] border-[#BFDBFE]",
  },
  REFUND: {
    label: "Đối chiếu tài chính hoàn tiền",
    cls: "bg-[#FEF2F2] text-[#B91C1C] border-[#FECACA]",
  },
  RECEIPT: {
    label: "Đối chiếu ảnh biên lai OCR & giao dịch",
    cls: "bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]",
  },
  INVENTORY: {
    label: "Đối chiếu số lượng tồn kho & giữ hàng",
    cls: "bg-[#F0FDF4] text-[#15803D] border-[#BBF7D0]",
  },
  OPERATIONAL: {
    label: "Đối chiếu chỉ số vận hành & ngưỡng",
    cls: "bg-[#F8FAFC] text-[#334155] border-[#CBD5E1]",
  },
};

function verificationBadgeVi(level: string): string {
  switch (level.toUpperCase()) {
    case "OBSERVED_FACT":
      return "Dữ liệu thực tế";
    case "CLAIM":
      return "Thông tin khách khai báo";
    case "DERIVED_STAT":
      return "Phân tích thống kê";
    default:
      return "Bằng chứng quan sát";
  }
}

/**
 * Domain-Specialized Evidence Visualization (Prompt 15.4 Section 15).
 * Surfaces actual conflicting values (amounts, statuses, stock counts, thresholds)
 * instead of raw evidence IDs or JSON dumps. Never fabricates missing fields.
 */
export function EvidenceVisualizer({
  evidenceViewType,
  observedFacts,
  evidences,
}: EvidenceVisualizerProps) {
  const badge = DOMAIN_BADGE[evidenceViewType.toUpperCase()] ?? DOMAIN_BADGE.OPERATIONAL;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span
          className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${badge.cls}`}
        >
          {badge.label}
        </span>
        <span className="text-[11px] text-[#64748B]">
          {observedFacts.length} dữ kiện đối chiếu · {evidences.length} bản ghi bằng chứng
        </span>
      </div>

      {observedFacts.length === 0 ? (
        <div className="rounded-xl border border-dashed border-[#CBD5E1] bg-[#F8FAFC] p-4 text-xs text-[#64748B]">
          Chưa đủ dữ liệu đối chiếu chi tiết cho sự cố này (hệ thống không tự suy diễn giá trị).
        </div>
      ) : (
        <div className="overflow-hidden rounded-xl border border-[#E2E8F0]">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-[#E2E8F0] bg-[#F8FAFC] text-[10px] font-bold uppercase tracking-wider text-[#64748B]">
                <th className="px-3 py-2">Thông tin</th>
                <th className="px-3 py-2 text-right">Giá trị quan sát</th>
                <th className="px-3 py-2 text-right">Mong đợi / Ngưỡng</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#F1F5F9] bg-white">
              {observedFacts.map((fact, idx) => (
                <tr key={`${fact.name_vi}-${idx}`}>
                  <td className="px-3 py-2">
                    <div className="font-semibold text-[#0F172A]">{fact.name_vi}</div>
                    <div className="text-[10px] text-[#64748B]">
                      {verificationBadgeVi(fact.verification_level)}
                    </div>
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums font-bold text-[#0B1739]">
                    {String(fact.observed_value)}
                    {fact.unit && !String(fact.observed_value).includes(fact.unit)
                      ? ` ${fact.unit}`
                      : ""}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums text-[#64748B]">
                    {fact.expected_or_threshold !== null && fact.expected_or_threshold !== undefined
                      ? String(fact.expected_or_threshold)
                      : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
