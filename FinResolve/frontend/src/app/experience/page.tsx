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
  const { sessionToken, overview, incidentSummary, error, loading, envName, retryBootstrap, refreshNow, refreshSummaryNow } = state;
  const [groups, setGroups] = useState<BusinessIncidentGroup[]>();
  const [groupError, setGroupError] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const updatedAt = overview?.updated_at;
  useEffect(() => {
    if (!sessionToken) return;
    const controller = new AbortController();
    listExperienceIncidents(sessionToken, {
      page: 1, page_size: 4, grouped: true, status_filter: "NEEDS_USER", sort_by: "priority",
    }, controller.signal)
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
  const lastScan = overview?.freshness_meta?.last_successful_scan_at ?? overview?.guardian.last_scan_at;
  const sourceAvailable = !error && overview?.guardian.connectivity_status === "CONNECTED" &&
    incidentSummary?.source_available === true && ["FRESH", "AGING"].includes(incidentSummary.freshness);
  const waitingForSource = !sourceAvailable && (loading || (!!overview && !incidentSummary && !groupError));
  const pending = sourceAvailable ? counts?.needs_user : undefined;
  const sourceLabel = sourceAvailable ? "Đã đọc nguồn" : waitingForSource ? "Đang kiểm tra nguồn" : "Chưa xác nhận dữ liệu";
  const stats = [
    ["Sự cố đang mở", sourceAvailable ? counts?.active : undefined, "/experience/incidents"],
    ["Đơn hàng quan sát", sourceAvailable ? overview?.kpis.orders_observed : undefined, "/experience/business"],
    ["Đã xác minh phục hồi", sourceAvailable ? counts?.verified_recovered : undefined, "/experience/reports"],
  ] as const;
  const healthStats = [
    ["Lưu lượng", health?.rps, formatMetricOrEmpty(health?.rps, " req/s")],
    ["Độ trễ phản hồi (p95)", health?.p95_latency_ms, formatMetricOrEmpty(health?.p95_latency_ms, " ms")],
    ["Tỷ lệ lỗi HTTP", health?.error_rate, formatPercentOrEmpty(health?.error_rate)],
    ["Hàng đợi đồng bộ", health?.outbox_lag, formatMetricOrEmpty(health?.outbox_lag, " sự kiện")],
  ] as const;
  const refreshSource = () => {
    if (!sessionToken) {
      void retryBootstrap();
      return;
    }
    void refreshNow().then(refreshSummaryNow);
    setRefresh(value => value + 1);
  };

  return <div className="fr-overview">
    <header className="fr-overview-heading">
      <div>
        <p>{envName}</p>
        <h1>Vận hành hôm nay</h1>
      </div>
      <div className="fr-overview-source">
        <span className="fr-overview-status" data-ready={sourceAvailable}>{sourceLabel}</span>
        {lastScan && <time dateTime={lastScan}>Lần quét thành công gần nhất · {new Date(lastScan).toLocaleString("vi-VN")}</time>}
      </div>
    </header>

    <div className="fr-overview-grid">
      <section className="fr-panel fr-priority" aria-labelledby="priority-heading">
        <div className="fr-priority-head">
          <div>
            <h2 id="priority-heading" className="fr-section-heading">Việc cần bạn xử lý</h2>
            <p>{sourceAvailable ? incidentSummary?.executive_summary_vi :
              waitingForSource ? "Đang xác nhận trạng thái cửa hàng." :
              "Chưa thể xác nhận có việc mới. Kiểm tra nguồn hoặc mở một tình huống thử nghiệm."}</p>
          </div>
          {pending !== undefined && <span className="fr-priority-count" aria-label={pending + " việc cần xử lý"}>{pending}</span>}
        </div>
        {groupError && <div role="alert" className="fr-priority-notice">
          {groups?.length ? "Đang hiển thị danh sách từ lần đọc trước." : "Chưa đọc được danh sách công việc."}
          <button type="button" className="fr-button" onClick={refreshSource}>Đọc lại</button>
        </div>}
        {!groups && !groupError && sourceAvailable && <p role="status" className="fr-priority-notice">Đang tải danh sách công việc…</p>}
        {groups?.length === 0 && !groupError && pending === 0 && <p className="fr-priority-notice">Không có việc nào cần bạn can thiệp lúc này.</p>}
        {!!groups?.length && <ul className="fr-inbox-list fr-priority-list">{groups.map(group => <li key={group.group_id}>
          <Link href={"/experience/incidents/" + encodeURIComponent(group.lead_incident_id)} className="fr-inbox-row">
            <div className="min-w-0">
              <p className="font-semibold">{group.title_vi}</p>
              <p className="fr-explainer">{group.recommended_action.actor_label_vi} · {group.recommended_action.action_vi}</p>
            </div>
            <span className="fr-link text-sm">Xem hồ sơ <span aria-hidden="true">→</span></span>
          </Link>
        </li>)}</ul>}
        <div className="fr-priority-actions">
          {sourceAvailable
            ? <Link href="/experience/approvals#can-ho-tro" className="fr-button fr-primary">Mở danh sách việc</Link>
            : <><Link href="/experience/sandbox" className="fr-button fr-primary">Mở tình huống thử</Link>
              <button type="button" className="fr-button" disabled={loading} onClick={refreshSource}>Kiểm tra lại nguồn</button></>}
          <Link href="/experience/incidents" className="fr-link text-sm">Tất cả sự cố</Link>
        </div>
      </section>

      <section className="fr-panel fr-panel-pad fr-health-summary" aria-labelledby="health-heading">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="health-heading" className="fr-section-heading">Giám sát hệ thống</h2>
          <Link href="/experience/monitoring" className="fr-link text-sm">Xem giám sát</Link>
        </div>
        {healthStats.some(([, measure]) => measure != null)
          ? <dl className="mt-3 divide-y divide-slate-200 text-sm">
          {healthStats.map(([label, , value]) => <div key={label} className="flex justify-between gap-2 py-2.5">
            <dt className="fr-explainer">{label}</dt><dd className="text-right font-semibold tabular-nums">{value}</dd>
          </div>)}
        </dl> : <p className="fr-explainer mt-3">Chưa nhận được số liệu giám sát trong phiên này.</p>}
      </section>
    </div>

    {sourceAvailable && <dl className="fr-overview-stats" aria-label="Chỉ số trong phiên hiện tại">
      {stats.map(([label, value, href]) => <div className="fr-panel" key={label}>
        <dt><Link href={href}>{label} <span aria-hidden="true">↗</span></Link></dt>
        <dd>{value ?? <span>Chưa có dữ liệu</span>}</dd>
      </div>)}
    </dl>}
  </div>;
}
