"use client";

import { useEffect, useState } from "react";
import { GuardianBadge } from "@/components/GuardianBadge";
import { LivingBusinessNetwork } from "@/components/LivingBusinessNetwork";
import {
  formatMetricOrEmpty,
  translateBusinessEventVi,
  type ExperienceAnomaly,
  type ExperienceOverviewResponse,
} from "@/lib/experience-api";
import type { VisualStateSnapshot } from "@/lib/guardian-visual-state";

export interface GuardianFocusModeProps {
  overview: ExperienceOverviewResponse | null;
  snapshot: VisualStateSnapshot<ExperienceAnomaly>;
  storefrontUrl: string;
  isReadOnlyPreview: boolean;
  scanning: boolean;
  onScanNow: () => Promise<void>;
  onSelectAnomaly: (anomaly: ExperienceAnomaly) => void;
  onOpenOperatorModal: () => void;
  onExit: () => void;
}

function humanizeStoryLabel(kind: string, fallback: string, trace: Record<string, unknown>): string {
  const tool = String(trace?.tool_name ?? "").toLowerCase();
  if (tool === "get_payment_record" || tool === "find_payment_candidates") {
    return "Đang kiểm tra giao dịch thanh toán.";
  }
  if (tool === "get_order") {
    return "Đang đối chiếu trạng thái và phiên bản đơn hàng.";
  }
  if (tool === "get_policy") {
    return "Đang kiểm tra điều kiện an toàn từ Policy RAG.";
  }
  if (tool === "get_refund_record") {
    return "Đang kiểm tra lịch sử hoàn tiền để chống hoàn trùng.";
  }
  if (kind === "ACTION_PROPOSED") {
    return "Đề xuất đồng bộ lại đơn hàng đã thanh toán.";
  }
  return fallback || kind;
}

/**
 * Guardian Focus Mode 2.0 — Judge Presentation Stage (z-40 so modals/drawers at z-[60]/z-[70]
 * always layer cleanly above).
 * Desktop 3-column stage: Left (MiniStore Activity) | Center (Living Business Network 2.0) |
 * Right (Live AI Investigation & Same-Anomaly Before/After).
 */
export function GuardianFocusMode({
  overview,
  snapshot,
  storefrontUrl,
  isReadOnlyPreview,
  scanning,
  onScanNow,
  onSelectAnomaly,
  onOpenOperatorModal,
  onExit,
}: GuardianFocusModeProps) {
  const [monitorOpen, setMonitorOpen] = useState(false);

  // Escape key cleanly exits Focus Mode
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        onExit();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onExit]);

  const ba = snapshot.beforeAfter;

  return (
    <div
      role="region"
      aria-label="Guardian Live Experience — Chế độ trình diễn tập trung"
      className="fixed inset-0 z-40 flex flex-col overflow-y-auto bg-[#F8FAFF] text-[#0B1739]"
    >
      {/* Minimalist Presentation Top Bar */}
      <header className="sticky top-0 z-20 flex flex-wrap items-center justify-between gap-3 border-b border-[#DBEAFE] bg-white/95 px-5 py-3 backdrop-blur-md">
        <div className="flex flex-wrap items-center gap-3">
          <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-gradient-to-br from-[#2563EB] to-[#0284C7] text-xs font-bold text-white">
            FR
          </span>
          <div>
            <p className="text-sm font-bold tracking-tight text-[#0B1739]">
              Guardian Live Experience
            </p>
            <p className="text-[11px] text-[#64748B]">
              Presentation Stage · Nguồn thật (LOCAL_MOCK) · Nhấn Esc để thoát
            </p>
          </div>
          <GuardianBadge state={snapshot.guardianState} />
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <a
            href={storefrontUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="rounded-xl border border-[#BFDBFE] bg-[#EAF3FF] px-3.5 py-2 text-xs font-semibold text-[#1D4ED8] transition hover:bg-[#DBEAFE]"
          >
            Mở FinShop LIVE ↗
          </a>
          <button
            type="button"
            onClick={() => setMonitorOpen((v) => !v)}
            className="rounded-xl border border-[#E2E8F0] bg-white px-3 py-2 text-xs font-semibold text-[#334155] transition hover:bg-[#F8FAFF]"
          >
            {monitorOpen ? "Ẩn Sandbox Monitor" : "Sandbox Monitor"}
          </button>
          {isReadOnlyPreview ? (
            <button
              type="button"
              onClick={onOpenOperatorModal}
              className="rounded-xl border border-[#FDE68A] bg-[#FFFBEB] px-3 py-2 text-xs font-semibold text-[#B45309] hover:bg-[#FEF3C7]"
            >
              Kích hoạt Operator
            </button>
          ) : (
            <button
              type="button"
              disabled={scanning}
              onClick={() => void onScanNow()}
              className="rounded-xl bg-[#2563EB] px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-[#1D4ED8] disabled:opacity-50"
            >
              {scanning ? "Đang quét..." : "Quét ngay"}
            </button>
          )}
          <button
            type="button"
            onClick={onExit}
            className="rounded-xl border border-[#CBD5E1] bg-white px-3.5 py-2 text-xs font-semibold text-[#0B1739] transition hover:bg-[#F1F5F9]"
          >
            Thoát Focus Mode ✕
          </button>
        </div>
      </header>

      {/* Collapsible Sandbox Monitor (Telemetry Panel — honestly named!) */}
      {monitorOpen && (
        <div className="border-b border-[#DBEAFE] bg-[#EAF3FF]/60 px-6 py-3">
          <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-4 text-xs">
            <div className="flex flex-wrap items-center gap-5">
              <span className="font-bold text-[#1D4ED8]">Sandbox Monitor (Telemetry)</span>
              <span>
                <strong className="text-[#0B1739]">Phiên:</strong>{" "}
                <span className="font-mono">{overview?.session_id ?? "—"}</span>
              </span>
              <span>
                <strong className="text-[#0B1739]">Epoch:</strong> #{overview?.world_epoch ?? 1}
              </span>
              <span>
                <strong className="text-[#0B1739]">RPS:</strong>{" "}
                {formatMetricOrEmpty(overview?.business_health.rps, " req/s", 2)}
              </span>
              <span>
                <strong className="text-[#0B1739]">P95:</strong>{" "}
                {formatMetricOrEmpty(overview?.business_health.p95_latency_ms, " ms", 0)}
              </span>
              <span>
                <strong className="text-[#0B1739]">Outbox Lag:</strong>{" "}
                {formatMetricOrEmpty(overview?.business_health.outbox_lag)}
              </span>
            </div>
            <span className="text-[11px] font-medium text-[#475569]">
              Chỉ hiển thị telemetry thực · Khóa Chaos Admin chỉ tồn tại ở Backend
            </span>
          </div>
        </div>
      )}

      {/* 3-Column Presentation Stage */}
      <div className="mx-auto grid w-full max-w-[1440px] flex-1 gap-5 px-5 py-6 xl:grid-cols-12">
        {/* Left 3 cols: MiniStore Live Business Activity */}
        <aside className="space-y-4 xl:col-span-3">
          <section className="rounded-3xl border border-[#E2E8F0] bg-white p-4 shadow-xs">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-xs font-bold uppercase tracking-wider text-[#64748B]">
                1. Doanh nghiệp (MiniStore)
              </h3>
              <span className="font-mono text-[11px] font-semibold text-[#2563EB]">
                {formatMetricOrEmpty(overview?.kpis.orders_observed)} đơn
              </span>
            </div>
            {!overview || overview.recent_business_events.length === 0 ? (
              <p className="mt-3 rounded-2xl border border-dashed border-[#CBD5E1] bg-[#F8FAFF] p-4 text-xs text-[#64748B]">
                Chưa có sự kiện mới từ FinShop LIVE trong Epoch hiện tại.
              </p>
            ) : (
              <ul className="mt-3 space-y-2">
                {overview.recent_business_events.slice(0, 6).map((ev) => (
                  <li
                    key={ev.event_id}
                    className="rounded-xl border border-[#F1F5F9] bg-[#F8FAFF] px-3 py-2 text-xs"
                  >
                    <p className="truncate font-semibold text-[#0B1739]">
                      {translateBusinessEventVi(ev.event_type)}
                    </p>
                    <p className="mt-0.5 truncate font-mono text-[10px] text-[#64748B]">
                      {ev.order_id ?? ev.event_id}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </aside>

        {/* Center 6 cols: Living Business Network 2.0 + Guardian Core 2.0 */}
        <div className="xl:col-span-6">
          <LivingBusinessNetwork snapshot={snapshot} onSelectAnomaly={onSelectAnomaly} />
        </div>

        {/* Right 3 cols: Same-Anomaly Before/After + AI Investigation Storytelling */}
        <aside className="space-y-4 xl:col-span-3">
          {/* Same-Anomaly Before & After Comparison */}
          <section className="rounded-3xl border border-[#DBEAFE] bg-white p-4 shadow-xs">
            <h3 className="text-xs font-bold uppercase tracking-wider text-[#1D4ED8]">
              Trước &amp; Sau (Cùng 1 sự cố)
            </h3>
            {ba ? (
              <div className="mt-3 space-y-2.5 text-xs">
                <div className="flex items-center justify-between gap-2 font-mono text-[11px] text-[#64748B]">
                  <span>{ba.anomalyId}</span>
                  <span className="font-semibold text-[#0B1739]">{ba.targetRef}</span>
                </div>
                <div className="rounded-xl border border-[#FEF2F2] bg-[#FEF2F2]/70 p-2.5">
                  <p className="text-[10px] font-bold uppercase text-[#B91C1C]">Trước xử lý</p>
                  <p className="mt-0.5 text-[#7F1D1D]">{ba.beforeSummaryVi}</p>
                </div>
                <div className="rounded-xl border border-[#DBEAFE] bg-[#F8FAFF] p-2.5">
                  <p className="text-[10px] font-bold uppercase text-[#1D4ED8]">Hành động</p>
                  <p className="mt-0.5 text-[#1E3A8A]">{ba.actionTakenVi}</p>
                </div>
                <div
                  className={`rounded-xl border p-2.5 ${
                    ba.outcome === "VERIFIED_RECOVERY"
                      ? "border-[#A7F3D0] bg-[#ECFDF5] text-[#065F46]"
                      : ba.outcome === "UNKNOWN_OUTCOME"
                        ? "border-[#FDE68A] bg-[#FFFBEB] text-[#92400E]"
                        : "border-[#E2E8F0] bg-[#F8FAFC] text-[#475569]"
                  }`}
                >
                  <p className="text-[10px] font-bold uppercase">
                    Sau kiểm chứng ({ba.verificationVerdict ?? ba.outcome})
                  </p>
                  <p className="mt-0.5">{ba.afterSummaryVi}</p>
                </div>
              </div>
            ) : (
              <p className="mt-3 rounded-2xl border border-dashed border-[#CBD5E1] bg-[#F8FAFF] p-4 text-xs text-[#64748B]">
                Chưa có sự cố nào trong phiên này để so sánh Trước &amp; Sau.
              </p>
            )}
          </section>

          {/* Humanized Live AI Investigation */}
          <section className="rounded-3xl border border-[#E2E8F0] bg-white p-4 shadow-xs">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-xs font-bold uppercase tracking-wider text-[#64748B]">
                AI đang làm gì?
              </h3>
              <span className="rounded-full bg-[#EAF3FF] px-2 py-0.5 text-[10px] font-semibold text-[#1D4ED8]">
                {overview?.timeline.length ?? 0} bước
              </span>
            </div>
            {!overview || overview.timeline.length === 0 ? (
              <p className="mt-3 text-xs text-[#64748B]">
                Chưa có hoạt động điều tra nào được ghi nhận.
              </p>
            ) : (
              <ol className="mt-3 space-y-2">
                {overview.timeline.slice(0, 6).map((item) => (
                  <li
                    key={item.id}
                    className="rounded-xl border border-[#EFF6FF] bg-[#F8FAFF] p-2.5 text-xs"
                  >
                    <p className="font-semibold text-[#0B1739]">
                      {humanizeStoryLabel(item.kind, item.label_vi, item.technical_trace)}
                    </p>
                    {item.case_id && (
                      <p className="mt-0.5 font-mono text-[10px] text-[#2563EB]">{item.case_id}</p>
                    )}
                  </li>
                ))}
              </ol>
            )}
          </section>
        </aside>
      </div>
    </div>
  );
}
