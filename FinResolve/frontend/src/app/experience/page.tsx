"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { CaseWorkflowPanel } from "@/components/experience/CaseWorkflowPanel";
import { formatMetricOrEmpty, formatPercentOrEmpty, listExperienceIncidents, type BusinessIncidentGroup } from "@/lib/experience-api";
import { useExperienceSession } from "@/providers/ExperienceSessionProvider";

export default function ExperienceOverviewPage() {
  return <Suspense fallback={<p role="status">Đang mở tổng quan…</p>}><OverviewRoute /></Suspense>;
}

function OverviewRoute() {
  const requestedCase = useSearchParams().get("case");
  const state = useExperienceSession();
  if (requestedCase) {
    return <div className="space-y-4">
      <Link href="/experience" className="fr-link text-sm">← Tổng quan</Link>
      <div className="fr-page-header"><h1>Hồ sơ thử nghiệm</h1></div>
      <CaseWorkflowPanel key={requestedCase} />
    </div>;
  }
  return <Overview key={JSON.stringify([state.sessionToken, state.worldEpoch])} state={state} />;
}

function Overview({ state }: { state: ReturnType<typeof useExperienceSession> }) {
  const { sessionToken, overview, incidentSummary, error, loading, envName } = state;
  const [groups, setGroups] = useState<BusinessIncidentGroup[]>();
  const [groupError, setGroupError] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const updatedAt = overview?.updated_at;
  useEffect(() => {
    if (!sessionToken) return;
    const controller = new AbortController();
    listExperienceIncidents(sessionToken, { page: 1, page_size: 4, grouped: true, sort_by: "priority" }, controller.signal)
      .then(result => {
        if (!controller.signal.aborted) {
          setGroups(result.groups);
          setGroupError(false);
        }
      })
      .catch(() => { if (!controller.signal.aborted) setGroupError(true); });
    return () => controller.abort();
  }, [sessionToken, updatedAt, refresh]);

  const counts = incidentSummary?.counts;
  const health = overview?.business_health;
  const stats = [
    ["Cần bạn xử lý", counts?.needs_user],
    ["Sự cố đang mở", counts?.active],
    ["Đơn hàng quan sát", overview?.kpis.orders_observed],
    ["Thanh toán ghi nhận", overview?.kpis.payments_observed],
    ["Đã kiểm chứng phục hồi", counts?.verified_recovered],
  ] as const;

  return <div className="space-y-5">
    <header className="fr-page-header flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1>Tổng quan điều hành</h1>
        <p>{error ? (incidentSummary ? "Dữ liệu từ lần đọc trước." : "Chưa đọc được tình hình kinh doanh.") :
          incidentSummary?.executive_summary_vi ?? (loading ? "Đang đọc dữ liệu cửa hàng…" : "Chưa có kết quả giám sát từ nguồn hiện tại.")}</p>
        <p>{envName}{updatedAt && <> · <time dateTime={updatedAt}>Cập nhật lúc {new Date(updatedAt).toLocaleString("vi-VN")}</time></>}</p>
      </div>
      <Link href="/experience/approvals#can-ho-tro" className="fr-button fr-primary">Mở danh sách việc</Link>
    </header>

    <dl className="fr-panel fr-facts" aria-label="Chỉ số trong phiên hiện tại">
      {stats.map(([label, value]) => <div key={label}>
        <dt>{label}</dt><dd className={label === "Cần bạn xử lý" && value ? "text-blue-800!" : undefined}>{label === "Cần bạn xử lý"
          ? <Link className="fr-link" href="/experience/approvals#can-ho-tro">{value ?? "—"}</Link>
          : value ?? "—"}</dd>
      </div>)}
    </dl>

    <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
      <section className="fr-panel fr-panel-pad" aria-labelledby="priority-heading">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="priority-heading" className="fr-section-heading">Việc cần chú ý</h2>
          <Link href="/experience/incidents" className="fr-link text-sm">Xem tất cả sự cố</Link>
        </div>
        {groupError && <div role="alert" className="mt-3 flex flex-wrap items-center justify-between gap-3 text-sm text-red-800">
          {groups ? "Chưa đọc lại được. Đang hiển thị lần đọc trước." : "Chưa đọc được danh sách sự cố."}
          <button type="button" className="fr-button" onClick={() => setRefresh(n => n + 1)}>Đọc lại</button>
        </div>}
        {!groups && !groupError && <p role="status" className="fr-explainer mt-3">{sessionToken ? "Đang tải danh sách ưu tiên…" : "Đang xác nhận phạm vi phiên…"}</p>}
        {groups?.length === 0 && <p className="fr-explainer mt-3">{groupError ? "Lần đọc trước không có sự cố ưu tiên." : "Chưa có sự cố ưu tiên trong phiên này."}</p>}
        {!!groups?.length && <ul className="fr-inbox-list">{groups.map(group => <li key={group.group_id}>
          <Link href={"/experience/incidents/" + encodeURIComponent(group.lead_incident_id)} className="fr-inbox-row">
            <div className="min-w-0">
              <p className="font-semibold">{group.title_vi}</p>
              <p className="fr-explainer">{group.recommended_action.actor_label_vi} · {group.recommended_action.action_vi}</p>
            </div>
            <span className="fr-link text-sm">Xem chi tiết →</span>
          </Link>
        </li>)}</ul>}
      </section>

      <section className="fr-panel fr-panel-pad" aria-labelledby="health-heading">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="health-heading" className="fr-section-heading">Sức khỏe vận hành (Business Health)</h2>
          <Link href="/experience/monitoring" className="fr-link text-sm">Xem giám sát</Link>
        </div>
        <dl className="mt-3 divide-y divide-slate-200 text-sm">
          {[
            ["Lưu lượng", formatMetricOrEmpty(health?.rps, " req/s")],
            ["Độ trễ phản hồi (p95)", formatMetricOrEmpty(health?.p95_latency_ms, " ms")],
            ["Tỷ lệ lỗi HTTP", formatPercentOrEmpty(health?.error_rate)],
            ["Hàng đợi đồng bộ", formatMetricOrEmpty(health?.outbox_lag, " sự kiện")],
          ].map(([label, value]) => <div key={label} className="flex justify-between gap-2 py-2.5">
            <dt className="fr-explainer">{label}</dt><dd className="text-right font-semibold tabular-nums">{value}</dd>
          </div>)}
        </dl>
        <div className="flex flex-wrap gap-3 border-t border-slate-200 pt-3 text-sm">
          <Link href="/experience/guardian" className="fr-link">Xem Guardian</Link>
          <Link href="/experience/business" className="fr-link">Xem giao dịch</Link>
        </div>
      </section>
    </div>

    <section className="fr-panel fr-panel-pad flex flex-wrap items-center justify-between gap-3">
      <div>
        <h2 className="fr-section-heading">Kết quả kiểm chứng</h2>
        <p className="fr-explainer mt-1">
          {counts ? <>{counts.total} sự cố ghi nhận · {counts.verified_recovered} đã xác minh phục hồi · {counts.ai_handling} đang xử lý</> : "Chưa có số liệu kiểm chứng từ phiên này."}
        </p>
      </div>
      <Link href="/experience/reports" className="fr-link text-sm">Mở báo cáo</Link>
    </section>
  </div>;
}
