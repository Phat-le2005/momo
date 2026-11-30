"use client";

import Link from "next/link";
import { CaseWorkflowPanel } from "@/components/experience/CaseWorkflowPanel";
import { useEffect, useState } from "react";
import {
  formatMetricOrEmpty,
  formatPercentOrEmpty,
  listExperienceIncidents,
  type BusinessIncidentGroup,
} from "@/lib/experience-api";
import { useExperienceSession } from "@/providers/ExperienceSessionProvider";

/**
 * Clean 5-Section Executive Overview (Prompt 15.5 Section 10).
 * One purpose: in 10 seconds, a store owner understands business status and top priorities.
 * Strictly excludes full incident tables, full timelines, 4-chart grids, large Guardian Network,
 * raw logs, and sandbox chaos controls.
 */
export default function ExperienceOverviewPage() {
  const { sessionToken, worldEpoch, overview, incidentSummary, storefrontUrl } =
    useExperienceSession();
  const [topGroups, setTopGroups] = useState<BusinessIncidentGroup[]>([]);

  const updatedAt = overview?.updated_at ?? "";
  useEffect(() => {
    if (!sessionToken) return;
    const controller = new AbortController();
    listExperienceIncidents(
      sessionToken,
      { page: 1, page_size: 4, grouped: true, sort_by: "priority" },
      controller.signal,
    )
      .then((res) => setTopGroups(res.groups))
      .catch(() => {
        // non-blocking top priority preview
      });
    return () => controller.abort();
  }, [sessionToken, worldEpoch, updatedAt]);

  const kpis = overview?.kpis;
  const health = overview?.business_health;
  const counts = incidentSummary?.counts;

  return (
    <div className="space-y-6">
      <CaseWorkflowPanel />
      {/* A. Tóm tắt điều hành (1 single truthful sentence) */}
      <section
        aria-label="Tóm tắt điều hành"
        className="flex flex-wrap items-center justify-between gap-4 rounded-3xl border border-[#BFDBFE] bg-gradient-to-r from-[#EAF3FF] via-white to-[#F5F8FD] p-5 shadow-xs"
      >
        <div className="min-w-0 flex-1">
          <p className="text-[11px] font-bold uppercase tracking-wider text-[#1D4ED8]">
            Tóm tắt điều hành · Phiên hiện tại
          </p>
          <p className="mt-1 text-base font-bold text-[#0B1739]">
            {incidentSummary?.executive_summary_vi ??
              "Đang đồng bộ dữ liệu thực tế từ hệ thống bán hàng..."}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link
            href="/experience/incidents"
            className="rounded-xl bg-[#2563EB] px-4 py-2 text-xs font-semibold text-white hover:bg-[#1D4ED8]"
          >
            Quản lý sự cố ({counts?.active ?? 0} đang mở) →
          </Link>
          <a
            href={storefrontUrl}
            target="_blank"
            rel="noreferrer"
            className="rounded-xl border border-[#CBD5E1] bg-white px-4 py-2 text-xs font-semibold text-[#0B1739] hover:bg-[#F8FAFC]"
          >
            Mở cửa hàng FinShop ↗
          </a>
        </div>
      </section>

      {/* B. 5 KPI quan trọng */}
      <section aria-label="Chỉ số kinh doanh và bảo vệ chính" className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        {[
          {
            label: "Đơn hàng quan sát",
            value: kpis?.orders_observed != null ? String(kpis.orders_observed) : "—",
            note: "Trong phiên hiện tại",
            tone: "text-[#0B1739]",
          },
          {
            label: "Giao dịch thanh toán",
            value: kpis?.payments_observed != null ? String(kpis.payments_observed) : "—",
            note: "Đã ghi nhận từ cửa hàng",
            tone: "text-[#0B1739]",
          },
          {
            label: "Sự cố đang hoạt động",
            value: String(counts?.active ?? 0),
            note: "Chưa đóng / chưa phục hồi",
            tone: (counts?.active ?? 0) > 0 ? "text-[#B45309]" : "text-[#047857]",
          },
          {
            label: "Cần bạn chú ý",
            value: String(counts?.needs_user ?? 0),
            note: "Cần xác nhận hoặc hỗ trợ",
            tone: (counts?.needs_user ?? 0) > 0 ? "text-[#B91C1C]" : "text-[#0B1739]",
          },
          {
            label: "Đã kiểm chứng phục hồi",
            value: String(counts?.verified_recovered ?? 0),
            note: "Xác minh bởi Verifier độc lập",
            tone: "text-[#047857]",
          },
        ].map((card) => (
          <div
            key={card.label}
            className="rounded-2xl border border-[#E2E8F0] bg-white p-4 shadow-xs"
          >
            <p className="text-xs font-medium text-[#64748B]">{card.label}</p>
            <p className={`mt-1.5 tabular-nums text-2xl font-bold ${card.tone}`}>{card.value}</p>
            <p className="mt-1 text-[11px] text-[#94A3B8]">{card.note}</p>
          </div>
        ))}
      </section>

      {/* C + D: Hoạt động hệ thống (1 điểm nhấn) & Việc cần chú ý (Top 3-4 mục) */}
      <div className="grid gap-6 lg:grid-cols-12">
        {/* C. Một khối sức khỏe vận hành chính */}
        <section
          aria-label="Sức khỏe vận hành (Business Health)"
          className="rounded-3xl border border-[#E2E8F0] bg-white p-5 shadow-xs lg:col-span-5"
        >
          <div className="flex items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-bold text-[#0B1739]">
                Sức khỏe vận hành (Business Health)
              </h2>
              <p className="mt-0.5 text-xs text-[#64748B]">
                Chỉ số đo trực tiếp từ cửa hàng (không giả lập)
              </p>
            </div>
            <Link
              href="/experience/monitoring"
              className="text-xs font-semibold text-[#2563EB] hover:underline"
            >
              Xem biểu đồ →
            </Link>
          </div>

          <div className="mt-4 grid grid-cols-2 gap-3">
            <div className="rounded-2xl bg-[#F8FAFC] p-3.5">
              <p className="text-[11px] text-[#64748B]">Lưu lượng (RPS)</p>
              <p className="mt-1 tabular-nums text-lg font-bold text-[#0B1739]">
                {formatMetricOrEmpty(health?.rps, " req/s")}
              </p>
            </div>
            <div className="rounded-2xl bg-[#F8FAFC] p-3.5">
              <p className="text-[11px] text-[#64748B]">Độ trễ phản hồi (p95)</p>
              <p className="mt-1 tabular-nums text-lg font-bold text-[#0B1739]">
                {formatMetricOrEmpty(health?.p95_latency_ms, " ms")}
              </p>
            </div>
            <div className="rounded-2xl bg-[#F8FAFC] p-3.5">
              <p className="text-[11px] text-[#64748B]">Tỷ lệ lỗi HTTP</p>
              <p className="mt-1 tabular-nums text-lg font-bold text-[#0B1739]">
                {formatPercentOrEmpty(health?.error_rate)}
              </p>
            </div>
            <div className="rounded-2xl bg-[#F8FAFC] p-3.5">
              <p className="text-[11px] text-[#64748B]">Hàng đợi đồng bộ</p>
              <p className="mt-1 tabular-nums text-lg font-bold text-[#0B1739]">
                {formatMetricOrEmpty(health?.outbox_lag, " sự kiện")}
              </p>
            </div>
          </div>

          <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-[#F1F5F9] pt-3 text-xs">
            <Link href="/experience/business" className="font-semibold text-[#2563EB] hover:underline">
              Quản lý đơn hàng &amp; thanh toán →
            </Link>
            <Link href="/experience/guardian" className="font-semibold text-[#475569] hover:text-[#0B1739]">
              Xem AI Guardian →
            </Link>
          </div>
        </section>

        {/* D. Việc cần chú ý (Top 3-4 sự cố thống nhất tên & trạng thái) */}
        <section
          aria-label="Việc cần chú ý"
          className="rounded-3xl border border-[#DBEAFE] bg-white p-5 shadow-xs lg:col-span-7"
        >
          <div className="flex items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-bold text-[#0B1739]">Việc cần chú ý ngay</h2>
              <p className="mt-0.5 text-xs text-[#64748B]">
                Hiển thị tối đa 4 sự cố ưu tiên cao nhất trong phiên hiện tại.
              </p>
            </div>
            <Link
              href="/experience/incidents"
              className="text-xs font-semibold text-[#2563EB] hover:underline"
            >
              Xem tất cả sự cố →
            </Link>
          </div>

          {topGroups.length === 0 ? (
            <div className="mt-4 rounded-2xl border border-dashed border-[#CBD5E1] bg-[#F8FAFC] p-6 text-center text-xs text-[#64748B]">
              Hiện chưa có sự cố nào cần bạn xử lý trong phiên này.
            </div>
          ) : (
            <ul className="mt-4 space-y-2.5">
              {topGroups.map((grp) => (
                <li key={grp.group_id}>
                  <Link
                    href={`/experience/incidents/${encodeURIComponent(grp.lead_incident_id)}`}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#E2E8F0] bg-[#F8FAFF] p-3.5 transition hover:border-[#2563EB] hover:bg-[#EAF3FF]/45"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="text-sm font-bold text-[#0B1739]">{grp.title_vi}</span>
                        <span className="rounded-full bg-white px-2 py-0.5 text-[10px] font-semibold text-[#475569] ring-1 ring-[#E2E8F0]">
                          {grp.category_label_vi}
                        </span>
                      </div>
                      <p className="mt-0.5 line-clamp-1 text-xs text-[#64748B]">
                        {grp.recommended_action.actor_label_vi}: {grp.recommended_action.action_vi}
                      </p>
                    </div>
                    <span className="shrink-0 rounded-xl bg-white px-3 py-1.5 text-xs font-semibold text-[#1D4ED8] ring-1 ring-[#BFDBFE]">
                      Xem chi tiết →
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      {/* E. Giá trị AI mang lại (Compact summary) */}
      <section
        aria-label="Giá trị AI mang lại"
        className="flex flex-wrap items-center justify-between gap-4 rounded-3xl border border-[#E2E8F0] bg-white px-6 py-4 shadow-xs"
      >
        <div className="flex flex-wrap items-center gap-6 text-xs">
          <div>
            <p className="text-[#64748B]">Tổng sự cố phát hiện</p>
            <p className="mt-0.5 tabular-nums text-base font-bold text-[#0B1739]">
              {counts?.total ?? 0}
            </p>
          </div>
          <div>
            <p className="text-[#64748B]">Đã kiểm chứng phục hồi</p>
            <p className="mt-0.5 tabular-nums text-base font-bold text-[#047857]">
              {counts?.verified_recovered ?? 0}
            </p>
          </div>
          <div>
            <p className="text-[#64748B]">AI thực sự đang xử lý</p>
            <p className="mt-0.5 tabular-nums text-base font-bold text-[#1D4ED8]">
              {counts?.ai_handling ?? 0}
            </p>
          </div>
          <div>
            <p className="text-[#64748B]">Đang chờ / Tạm dừng</p>
            <p className="mt-0.5 tabular-nums text-base font-bold text-[#B45309]">
              {(counts?.queued ?? 0) + (counts?.paused ?? 0)}
            </p>
          </div>
        </div>
        <Link
          href="/experience/reports"
          className="text-xs font-semibold text-[#2563EB] hover:underline"
        >
          Xem báo cáo hiệu quả chi tiết →
        </Link>
      </section>
    </div>
  );
}
