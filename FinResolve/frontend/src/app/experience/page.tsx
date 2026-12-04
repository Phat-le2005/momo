"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { CaseWorkflowPanel } from "@/components/experience/CaseWorkflowPanel";
import { NavIcon, type NavIconKey } from "@/components/WorkspaceNavigation";
import {
  formatMetricOrEmpty,
  formatPercentOrEmpty,
  listExperienceIncidents,
  type BusinessIncidentGroup,
} from "@/lib/experience-api";
import { formatVnd, labelOrderStatusVi, labelPaymentStatusVi } from "@/lib/experience-utils";
import { IS_PRODUCTION_UI } from "@/lib/runtime-mode";
import { useExperienceSession } from "@/providers/ExperienceSessionProvider";

type PortalCommerceOrder = {
  order_code: string;
  status: string;
  payment_status: string;
  total_vnd: number;
};

type PortalLiveOverview = {
  source_status: "CURRENT" | "STALE" | "UNAVAILABLE";
  observed_at: string | null;
  orders_observed: number | null;
  active_incidents: number;
  verified_recoveries: number;
  open_work: number;
  business_health: {
    rps: number | null;
    p95_latency_ms: number | null;
    error_rate: number | null;
    outbox_lag: number | null;
  };
  incidents: Array<{
    id: string;
    title_vi: string;
    observed_at: string;
    state: string;
    case_id: string | null;
    verified_at: string | null;
  }>;
};

const incidentStatus: Record<string, string> = {
  OBSERVED: "Đã ghi nhận",
  INVESTIGATING: "Đang điều tra",
  RECOVERY_PENDING: "Chờ phục hồi",
  ESCALATED: "Cần xử lý",
  RECOVERED: "Đã ghi nhận phục hồi",
  CLOSED: "Đã đóng",
  DISMISSED: "Đã loại trừ",
};

const QUICK_WORKSPACES: ReadonlyArray<{
  href: string;
  label: string;
  desc: string;
  icon: NavIconKey;
}> = [
  {
    href: "/experience/guardian",
    label: "AI Guardian",
    desc: "Sơ đồ bảo vệ thời gian thực & nhật ký giám sát.",
    icon: "guardian",
  },
  {
    href: "/experience/business",
    label: "Giao dịch & Đơn hàng",
    desc: "Tra cứu đơn hàng, thanh toán và hoàn tiền đồng bộ.",
    icon: "business",
  },
  {
    href: "/demo?tab=mission-control",
    label: "Mission Control",
    desc: "Kịch bản kiểm thử sự cố và kích hoạt tình huống LIVE.",
    icon: "mission",
  },
  {
    href: "/demo?tab=agent-console&source=mission-control",
    label: "Agent Console",
    desc: "Theo dõi 6 Agent điều tra, công cụ gọi đọc và bằng chứng.",
    icon: "console",
  },
];

export default function ExperienceOverviewPage() {
  return (
    <Suspense fallback={<p role="status">Đang mở tổng quan…</p>}>
      <OverviewRoute />
    </Suspense>
  );
}

function OverviewRoute() {
  const requestedCase = useSearchParams().get("case");
  const state = useExperienceSession();
  if (requestedCase) {
    return (
      <div className="space-y-4">
        <Link href="/experience" className="fr-link text-sm">
          ← Tổng quan
        </Link>
        <div className="fr-page-header">
          <h1>Hồ sơ thử nghiệm</h1>
        </div>
        <CaseWorkflowPanel key={requestedCase} />
      </div>
    );
  }
  return <Overview key={JSON.stringify([state.sessionToken, state.worldEpoch])} state={state} />;
}

function Overview({ state }: { state: ReturnType<typeof useExperienceSession> }) {
  const {
    sessionToken,
    overview,
    incidentSummary,
    error,
    loading,
    envName,
    retryBootstrap,
    refreshNow,
    refreshSummaryNow,
  } = state;
  const [groups, setGroups] = useState<BusinessIncidentGroup[]>();
  const [groupError, setGroupError] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [portalOrders, setPortalOrders] = useState<PortalCommerceOrder[] | null>();
  const [live, setLive] = useState<PortalLiveOverview | null>();
  const updatedAt = overview?.updated_at;

  useEffect(() => {
    if (IS_PRODUCTION_UI || !sessionToken) return;
    const controller = new AbortController();
    listExperienceIncidents(
      sessionToken,
      {
        page: 1,
        page_size: 4,
        grouped: true,
        status_filter: "NEEDS_USER",
        sort_by: "priority",
      },
      controller.signal,
    )
      .then((result) => {
        if (!controller.signal.aborted) {
          setGroups(result.groups);
          setGroupError(false);
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) setGroupError(true);
      });
    return () => controller.abort();
  }, [sessionToken, updatedAt, refresh]);

  useEffect(() => {
    if (!IS_PRODUCTION_UI) return;
    const controller = new AbortController();
    fetch("/api/v1/platform/commerce-overview", { cache: "no-store", signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error("Commerce overview unavailable");
        const orders = (await response.json()) as PortalCommerceOrder[];
        if (!controller.signal.aborted) setPortalOrders(orders);
      })
      .catch(() => {
        if (!controller.signal.aborted) setPortalOrders(null);
      });
    return () => controller.abort();
  }, [refresh]);

  useEffect(() => {
    if (!IS_PRODUCTION_UI) return;
    const controller = new AbortController();
    async function readLive() {
      try {
        const response = await fetch("/api/v1/platform/live-overview", {
          cache: "no-store",
          signal: controller.signal,
        });
        if (!response.ok) throw new Error("Live overview unavailable");
        const summary = (await response.json()) as PortalLiveOverview;
        if (!controller.signal.aborted) setLive(summary);
      } catch {
        if (!controller.signal.aborted) setLive(null);
      }
    }
    void readLive();
    const timer = window.setInterval(() => void readLive(), 30_000);
    return () => {
      window.clearInterval(timer);
      controller.abort();
    };
  }, [refresh]);

  const counts = incidentSummary?.counts;
  const lastScan = IS_PRODUCTION_UI
    ? live?.observed_at
    : overview?.freshness_meta?.last_successful_scan_at ?? overview?.guardian.last_scan_at;
  const sourceAvailable = IS_PRODUCTION_UI
    ? live?.source_status === "CURRENT"
    : !error &&
      overview?.guardian.connectivity_status === "CONNECTED" &&
      incidentSummary?.source_available === true &&
      ["FRESH", "AGING"].includes(incidentSummary.freshness);
  const waitingForSource = IS_PRODUCTION_UI
    ? live === undefined
    : !sourceAvailable && (loading || (!!overview && !incidentSummary && !groupError));
  const health = IS_PRODUCTION_UI
    ? (sourceAvailable ? live?.business_health : undefined)
    : overview?.business_health;
  const pending = sourceAvailable ? (IS_PRODUCTION_UI ? live?.open_work : counts?.needs_user) : undefined;
  const sourceLabel = sourceAvailable
    ? (IS_PRODUCTION_UI ? "Đã đọc nguồn FinShop" : "Đã đọc nguồn")
    : live?.source_status === "STALE"
      ? "Dữ liệu giám sát đã cũ"
      : waitingForSource
        ? "Đang kiểm tra nguồn"
        : state.isReadOnlyPreview && !IS_PRODUCTION_UI
          ? "Phiên chỉ xem"
          : "Chưa xác nhận dữ liệu";

  const stats: ReadonlyArray<{
    label: string;
    value: number | null | undefined;
    href: string;
    icon: NavIconKey;
    sub: string;
  }> = [
    {
      label: "Sự cố đang mở",
      value: sourceAvailable ? (IS_PRODUCTION_UI ? live?.active_incidents : counts?.active) : undefined,
      href: IS_PRODUCTION_UI ? "#live-incidents" : "/experience/incidents",
      icon: "guardian",
      sub: sourceAvailable
        ? (IS_PRODUCTION_UI ? "Trong workspace FinShop" : "Đang theo dõi trong phiên")
        : "Chờ xác nhận dữ liệu nguồn",
    },
    {
      label: "Đơn hàng quan sát",
      value: sourceAvailable ? (IS_PRODUCTION_UI ? live?.orders_observed : overview?.kpis.orders_observed) : undefined,
      href: IS_PRODUCTION_UI ? "#finshop-orders-heading" : "/experience/business",
      icon: "business",
      sub: sourceAvailable ? "Đồng bộ từ FinShop LIVE" : "Chờ xác nhận dữ liệu nguồn",
    },
    {
      label: "Đã xác minh phục hồi",
      value: sourceAvailable ? (IS_PRODUCTION_UI ? live?.verified_recoveries : counts?.verified_recovered) : undefined,
      href: IS_PRODUCTION_UI ? "#live-incidents" : "/experience/reports",
      icon: "reports",
      sub: sourceAvailable ? "Đạt kiểm chứng hậu điều kiện" : "Chờ xác nhận dữ liệu nguồn",
    },
  ];

  const healthStats = [
    ["Lưu lượng", health?.rps, formatMetricOrEmpty(health?.rps, " req/s", 2)],
    ["Độ trễ (p95)", health?.p95_latency_ms, formatMetricOrEmpty(health?.p95_latency_ms, " ms")],
    ["Tỷ lệ lỗi HTTP", health?.error_rate, formatPercentOrEmpty(health?.error_rate)],
    ["Hàng đợi đồng bộ", health?.outbox_lag, formatMetricOrEmpty(health?.outbox_lag, " sự kiện")],
  ] as const;

  const hasHealthMetrics = healthStats.some(([, measure]) => measure != null);

  const refreshSource = () => {
    if (IS_PRODUCTION_UI) {
      setRefresh((value) => value + 1);
      return;
    }
    if (!sessionToken) {
      void retryBootstrap();
      return;
    }
    void refreshNow().then(refreshSummaryNow);
    setRefresh((value) => value + 1);
  };

  return (
    <div className="fr-overview">
      {/* Unified Deep Plum -> Berry Hero Banner */}
      <header className="fr-overview-heading">
        <div>
          <p>{envName}</p>
          <h1>Vận hành hôm nay</h1>
        </div>
        <div className="fr-overview-source">
          <span className="fr-overview-status" data-ready={sourceAvailable}>
            {sourceLabel}
          </span>
          {lastScan && (
            <time dateTime={lastScan}>
              Lần quét thành công gần nhất · {new Date(lastScan).toLocaleString("vi-VN")}
            </time>
          )}
        </div>
      </header>

      {IS_PRODUCTION_UI && (
        <section className="fr-panel fr-panel-pad" aria-labelledby="finshop-orders-heading">
          <h2 id="finshop-orders-heading" className="fr-section-heading">Đơn hàng FinShop gần đây</h2>
          {portalOrders === undefined && (
            <p className="fr-explainer mt-2" role="status">Đang đọc đơn hàng…</p>
          )}
          {portalOrders === null && (
            <div className="mt-2 flex flex-wrap items-center gap-3">
              <p className="fr-explainer" role="alert">Chưa đọc được đơn hàng từ FinShop.</p>
              <button className="fr-button" type="button" onClick={() => setRefresh((value) => value + 1)}>
                Thử lại
              </button>
            </div>
          )}
          {portalOrders?.length === 0 && (
            <p className="fr-explainer mt-2">Chưa có đơn hàng trong phạm vi FinShop đang theo dõi.</p>
          )}
          {!!portalOrders?.length && (
            <div className="fr-table-scroll mt-3">
              <table className="w-full text-left text-sm">
                <thead className="text-[#6d6682]">
                  <tr>
                    <th className="py-2 pr-4" scope="col">Mã đơn</th>
                    <th className="py-2 pr-4" scope="col">Trạng thái đơn</th>
                    <th className="py-2 pr-4" scope="col">Thanh toán</th>
                    <th className="whitespace-nowrap py-2 text-right" scope="col">Tổng tiền</th>
                  </tr>
                </thead>
                <tbody>
                  {portalOrders.map((order) => (
                    <tr key={order.order_code} className="border-t border-[#ECE6F2]">
                      <th className="py-2 pr-4 font-semibold" scope="row">{order.order_code}</th>
                      <td className="py-2 pr-4">{labelOrderStatusVi(order.status)}</td>
                      <td className="py-2 pr-4">{labelPaymentStatusVi(order.payment_status)}</td>
                      <td className="whitespace-nowrap py-2 text-right tabular-nums">{formatVnd(order.total_vnd)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {/* Always-Visible 3-KPI Strip (honest dash when source unverified) */}
      <dl className="fr-overview-stats" aria-label="Chỉ số trong phiên hiện tại">
        {stats.map((item) => (
          <div key={item.label} className="fr-panel flex flex-col justify-between gap-3">
            <div className="flex items-start justify-between gap-2">
              <dt>
                <Link href={item.href}>
                  {item.label} <span aria-hidden="true">↗</span>
                </Link>
              </dt>
              <span className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-[#FDF1F7] text-[#A50064]">
                <NavIcon name={item.icon} className="h-4 w-4" />
              </span>
            </div>
            <div>
              <dd>{item.value != null ? item.value : <span>—</span>}</dd>
              <p className="mt-1 text-xs text-[#6d6682]">{item.sub}</p>
            </div>
          </div>
        ))}
      </dl>

      {IS_PRODUCTION_UI && (
        <section id="live-incidents" className="fr-panel fr-panel-pad" aria-labelledby="live-incidents-heading">
          <h2 id="live-incidents-heading" className="fr-section-heading">Ghi nhận vận hành gần đây</h2>
          {live === undefined && <p className="fr-explainer mt-2" role="status">Đang đọc ghi nhận…</p>}
          {live === null && <p className="fr-explainer mt-2" role="alert">Chưa đọc được ghi nhận vận hành.</p>}
          {live?.incidents.length === 0 && (
            <p className="fr-explainer mt-2">Workspace FinShop chưa ghi nhận sự cố.</p>
          )}
          {!!live?.incidents.length && (
            <ul className="mt-3 divide-y divide-[#ECE6F2]">
              {live.incidents.map((incident) => (
                <li key={incident.id} className="flex flex-wrap items-start justify-between gap-3 py-3">
                  <div>
                    <h3 className="text-sm font-semibold">{incident.title_vi}</h3>
                    <p className="fr-explainer mt-1 text-xs">
                      {incident.case_id ?? incident.id} ·{" "}
                      <time dateTime={incident.observed_at}>{new Date(incident.observed_at).toLocaleString("vi-VN")}</time>
                    </p>
                  </div>
                  <span className="text-sm font-semibold">
                    {incident.verified_at
                      ? "Đã xác minh phục hồi"
                      : incidentStatus[incident.state] ?? "Chưa xác định"}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {/* Main 2-Column Operations Grid */}
      <div className="fr-overview-grid">
        <section className="fr-panel fr-priority" aria-labelledby="priority-heading">
          <div className="fr-priority-head">
            <div>
              <h2 id="priority-heading" className="fr-section-heading">
                Việc cần bạn xử lý
              </h2>
              <p>
                {sourceAvailable
                  ? (IS_PRODUCTION_UI
                    ? (pending ? "FinShop có công việc đang chờ xử lý." : "FinShop hiện không có việc đang chờ xử lý.")
                    : incidentSummary?.executive_summary_vi)
                  : waitingForSource
                    ? "Đang xác nhận trạng thái cửa hàng."
                    : "Chưa xác nhận được công việc từ nguồn."}
              </p>
            </div>
            {pending !== undefined && (
              <span className="fr-priority-count" aria-label={pending + " việc cần xử lý"}>
                {pending}
              </span>
            )}
          </div>
          {groupError && (
            <div role="alert" className="fr-priority-notice">
              {groups?.length
                ? "Đang hiển thị danh sách từ lần đọc trước."
                : "Chưa đọc được danh sách công việc."}
              <button type="button" className="fr-button" onClick={refreshSource}>
                Đọc lại
              </button>
            </div>
          )}
          {!IS_PRODUCTION_UI && !groups && !groupError && sourceAvailable && (
            <p role="status" className="fr-priority-notice">
              Đang tải danh sách công việc…
            </p>
          )}
          {groups?.length === 0 && !groupError && pending === 0 && (
            <p className="fr-priority-notice">Không có việc nào cần bạn can thiệp lúc này.</p>
          )}
          {!!groups?.length && (
            <ul className="fr-inbox-list fr-priority-list">
              {groups.map((group) => (
                <li key={group.group_id}>
                  <Link
                    href={"/experience/incidents/" + encodeURIComponent(group.lead_incident_id)}
                    className="fr-inbox-row"
                  >
                    <div className="min-w-0">
                      <p className="font-semibold">{group.title_vi}</p>
                      <p className="fr-explainer">
                        {group.recommended_action.actor_label_vi} ·{" "}
                        {group.recommended_action.action_vi}
                      </p>
                    </div>
                    <span className="fr-link text-sm">
                      Xem hồ sơ <span aria-hidden="true">→</span>
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
          <div className="fr-priority-actions">
            {IS_PRODUCTION_UI ? (
              <button type="button" className="fr-button" onClick={refreshSource}>
                Kiểm tra lại nguồn
              </button>
            ) : sourceAvailable ? (
              <Link href="/experience/approvals#can-ho-tro" className="fr-button fr-primary">
                Mở danh sách việc
              </Link>
            ) : (
              <>
                <Link href="/demo?tab=mission-control" className="fr-button fr-primary">
                  Mở tình huống thử
                </Link>
                <button
                  type="button"
                  className="fr-button"
                  disabled={loading}
                  onClick={refreshSource}
                >
                  Kiểm tra lại nguồn
                </button>
              </>
            )}
            <Link href={IS_PRODUCTION_UI ? "#live-incidents" : "/experience/incidents"} className="fr-link text-sm">
              {IS_PRODUCTION_UI ? "Ghi nhận gần đây" : "Tất cả sự cố"}
            </Link>
          </div>
        </section>

        <section className="fr-panel fr-panel-pad fr-health-summary" aria-labelledby="health-heading">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 id="health-heading" className="fr-section-heading">
              Giám sát hệ thống
            </h2>
            <Link href="/experience/monitoring" className="fr-link text-sm">
              Xem giám sát
            </Link>
          </div>
          <dl className="mt-4 grid grid-cols-2 gap-2.5 text-sm">
            {healthStats.map(([label, measure, value]) => (
              <div
                key={label}
                className="rounded-xl border border-[#ECE6F2] bg-[#FAF8FC] px-3 py-2.5"
              >
                <dt className="text-[11px] font-medium text-[#6d6682]">{label}</dt>
                <dd className="mt-1 text-sm font-bold text-[#161326] tabular-nums">
                  {measure != null ? value : "—"}
                </dd>
              </div>
            ))}
          </dl>
          {!hasHealthMetrics && (
            <p className="fr-explainer mt-3 text-xs">
              {IS_PRODUCTION_UI ? "Chưa có số liệu mới từ FinShop." : "Chưa nhận được số liệu giám sát trong phiên này."}
            </p>
          )}
        </section>
      </div>

      {/* Quick Operational Workspaces */}
      <section aria-label="Lối tắt khu vực vận hành" className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {QUICK_WORKSPACES.map((item) => (
          <Link
            key={item.href}
            href={item.href}
            className="lp-card fr-panel group flex flex-col justify-between p-4"
          >
            <div className="flex items-start gap-3">
              <span className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[#FDF1F7] text-[#A50064] transition-colors group-hover:bg-[#A50064] group-hover:text-white">
                <NavIcon name={item.icon} className="h-4 w-4" />
              </span>
              <div className="min-w-0">
                <div className="text-sm font-bold text-[#161326] group-hover:text-[#A50064]">
                  {item.label}
                </div>
                <p className="mt-1 text-xs leading-relaxed text-[#5C5770]">{item.desc}</p>
              </div>
            </div>
          </Link>
        ))}
      </section>
    </div>
  );
}
