"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import {
  getExperienceBusinessSummary,
  listExperienceBusinessInventory,
  listExperienceBusinessOrders,
  listExperienceBusinessPayments,
  listExperienceBusinessRefunds,
  type ExperienceBusinessInventoryResponse,
  type ExperienceBusinessOrdersResponse,
  type ExperienceBusinessPaymentsResponse,
  type ExperienceBusinessRefundsResponse,
  type ExperienceBusinessSummaryResponse,
} from "@/lib/experience-api";
import {
  formatVnd,
  labelOrderStatusVi,
  labelPaymentStatusVi,
  labelRefundStatusVi,
} from "@/lib/experience-utils";
import { useExperienceSession } from "@/providers/ExperienceSessionProvider";

type BusinessTab = "overview" | "orders" | "payments" | "refunds" | "inventory";

const TABS: ReadonlyArray<{ id: BusinessTab; label: string }> = [
  { id: "overview", label: "Tổng quan" },
  { id: "orders", label: "Đơn hàng" },
  { id: "payments", label: "Thanh toán" },
  { id: "refunds", label: "Hoàn tiền" },
  { id: "inventory", label: "Tồn kho" },
];

const ORDER_STATUS_FILTERS = [
  { id: "ALL", label: "Tất cả trạng thái" },
  { id: "PENDING_PAYMENT", label: "Chờ thanh toán" },
  { id: "CONFIRMED", label: "Đã xác nhận" },
  { id: "PROCESSING", label: "Đang chuẩn bị" },
  { id: "SHIPPED", label: "Đang giao" },
  { id: "DELIVERED", label: "Đã giao" },
  { id: "CANCELLED", label: "Đã hủy" },
] as const;

function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("vi-VN", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/**
 * Real Commerce Management Workspace (Prompt 15.6 Sections 14-19).
 * Uses authoritative deduplicated MiniStore orders, payments, refunds, and inventory
 * via `/api/v1/experience/business/*` (1 order = 1 row, exception-driven alerts).
 */
export default function ExperienceBusinessPage() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { sessionToken, worldEpoch, overview, storefrontUrl } = useExperienceSession();

  const tabParam = (searchParams.get("tab") ?? "overview") as BusinessTab;
  const tab: BusinessTab = TABS.some((t) => t.id === tabParam) ? tabParam : "overview";

  const [orderSearch, setOrderSearch] = useState("");
  const [orderStatus, setOrderStatus] = useState("ALL");
  const [onlyIssues, setOnlyIssues] = useState(false);
  const [orderPage, setOrderPage] = useState(1);

  const [paySearch, setPaySearch] = useState("");
  const [payPage, setPayPage] = useState(1);

  const [summary, setSummary] = useState<ExperienceBusinessSummaryResponse | null>(null);
  const [ordersRes, setOrdersRes] = useState<ExperienceBusinessOrdersResponse | null>(null);
  const [paymentsRes, setPaymentsRes] = useState<ExperienceBusinessPaymentsResponse | null>(null);
  const [refundsRes, setRefundsRes] = useState<ExperienceBusinessRefundsResponse | null>(null);
  const [inventoryRes, setInventoryRes] = useState<ExperienceBusinessInventoryResponse | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  const setTab = (next: BusinessTab) => {
    router.replace(`/experience/business?tab=${encodeURIComponent(next)}`);
  };

  const refreshKey = overview
    ? `${overview.kpis.orders_observed ?? ""}:${overview.kpis.payments_observed ?? ""}:${overview.kpis.active_anomalies}:${overview.kpis.verified_recoveries}`
    : "";

  useEffect(() => {
    if (!sessionToken) return;
    const controller = new AbortController();
    const handleErr = (err: unknown) => {
      if (controller.signal.aborted) return;
      setLoadError(
        err instanceof Error ? err.message : "Không thể tải dữ liệu kinh doanh từ hệ thống nguồn.",
      );
    };
    if (tab === "overview") {
      getExperienceBusinessSummary(sessionToken, controller.signal)
        .then((res) => {
          setLoadError(null);
          setSummary(res);
        })
        .catch(handleErr);
      listExperienceBusinessOrders(sessionToken, { page: 1, page_size: 8 }, controller.signal)
        .then(setOrdersRes)
        .catch(handleErr);
    } else if (tab === "orders") {
      listExperienceBusinessOrders(
        sessionToken,
        {
          page: orderPage,
          page_size: 15,
          search: orderSearch.trim() || undefined,
          status_filter: orderStatus !== "ALL" ? orderStatus : undefined,
          only_issues: onlyIssues,
        },
        controller.signal,
      )
        .then((res) => {
          setLoadError(null);
          setOrdersRes(res);
        })
        .catch(handleErr);
    } else if (tab === "payments") {
      listExperienceBusinessPayments(
        sessionToken,
        { page: payPage, page_size: 15, search: paySearch.trim() || undefined },
        controller.signal,
      )
        .then((res) => {
          setLoadError(null);
          setPaymentsRes(res);
        })
        .catch(handleErr);
    } else if (tab === "refunds") {
      listExperienceBusinessRefunds(sessionToken, controller.signal)
        .then((res) => {
          setLoadError(null);
          setRefundsRes(res);
        })
        .catch(handleErr);
    } else if (tab === "inventory") {
      listExperienceBusinessInventory(sessionToken, controller.signal)
        .then((res) => {
          setLoadError(null);
          setInventoryRes(res);
        })
        .catch(handleErr);
    }
    return () => controller.abort();
  }, [
    sessionToken,
    worldEpoch,
    refreshKey,
    tab,
    orderPage,
    orderSearch,
    orderStatus,
    onlyIssues,
    payPage,
    paySearch,
  ]);

  const counts = summary?.counts;

  return (
    <div className="space-y-5">
      {loadError && (
        <div
          role="alert"
          className="rounded-2xl border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-xs text-[#991B1B]"
        >
          <strong>Không thể làm mới dữ liệu kinh doanh:</strong> {loadError}
        </div>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div role="tablist" aria-label="Phân mục kinh doanh" className="flex flex-wrap gap-1.5">
          {TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={tab === t.id}
              onClick={() => setTab(t.id)}
              className={`rounded-xl px-4 py-2 text-xs font-semibold transition ${
                tab === t.id
                  ? "bg-[#2563EB] text-white"
                  : "border border-[#E2E8F0] bg-white text-[#475569] hover:text-[#0B1739]"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
        <a
          href={storefrontUrl}
          target="_blank"
          rel="noreferrer"
          className="rounded-xl border border-[#CBD5E1] bg-white px-3.5 py-2 text-xs font-semibold text-[#0B1739] hover:bg-[#F8FAFC]"
        >
          Mở cửa hàng FinShop LIVE ↗
        </a>
      </div>

      {overview?.caro_available && <Link href="/experience/business/caro" className="inline-block rounded-xl border bg-white px-3.5 py-2 text-sm font-semibold text-[#0B1739]">
        Công việc và đối soát
      </Link>}

      {/* TAB 1: TỔNG QUAN KINH DOANH */}
      {tab === "overview" && (
        <>
          <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            {[
              {
                label: "Tổng số đơn hàng",
                val: counts?.total_orders ?? "—",
                note:
                  summary?.completeness === "TRUNCATED"
                    ? "Tập con trong giới hạn truy vấn"
                    : "Toàn bộ đơn hàng trong phiên",
              },
              {
                label: "Thanh toán đã xác nhận",
                val: formatVnd(counts?.confirmed_payments_value_vnd),
                note: `${counts?.confirmed_payments_count ?? 0} giao dịch thành công`,
              },
              {
                label: "Tỷ lệ thanh toán thành công",
                val:
                  counts?.payment_success_rate_pct !== null &&
                  counts?.payment_success_rate_pct !== undefined
                    ? `${counts.payment_success_rate_pct}%`
                    : "—",
                note: "Trên tổng giao dịch quan sát",
              },
              {
                label: "Đơn đang chờ xử lý",
                val: counts?.pending_orders ?? "—",
                note: "Chờ thanh toán / xác nhận / chuẩn bị",
              },
              {
                label: "Đơn có sự cố đang mở",
                val: counts?.orders_with_active_issues ?? 0,
                note: "Chỉ tính ngoại lệ chưa phục hồi",
              },
            ].map((k) => (
              <div
                key={k.label}
                className="rounded-2xl border border-[#E2E8F0] bg-white p-4 shadow-xs"
              >
                <p className="text-xs text-[#64748B]">{k.label}</p>
                <p className="mt-1 tabular-nums text-xl font-bold text-[#0B1739]">{k.val}</p>
                <p className="mt-1 text-[10px] text-[#94A3B8]">{k.note}</p>
              </div>
            ))}
          </section>
          {summary?.note_vi && <p className="text-[11px] text-[#64748B]">{summary.note_vi}</p>}
        </>
      )}

      {/* TAB 1 (Preview) & TAB 2: ĐƠN HÀNG THỰC (1 order = 1 row) */}
      {(tab === "overview" || tab === "orders") && (
        <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 shadow-xs">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-bold text-[#0B1739]">
                Danh sách đơn hàng ({ordersRes?.total ?? 0})
              </h2>
              <p className="mt-0.5 text-xs text-[#64748B]">
                Mỗi dòng là một đơn hàng duy nhất. Chỉ hiển thị cảnh báo khi có ngoại lệ đang mở.
              </p>
            </div>
            {tab === "overview" && (
              <button
                type="button"
                onClick={() => setTab("orders")}
                className="text-xs font-semibold text-[#2563EB] hover:underline"
              >
                Xem toàn bộ đơn hàng →
              </button>
            )}
          </div>

          {tab === "orders" && (
            <div className="mt-4 flex flex-wrap items-center gap-2.5">
              <input
                type="search"
                value={orderSearch}
                onChange={(e) => {
                  setOrderSearch(e.target.value);
                  setOrderPage(1);
                }}
                placeholder="Tìm mã đơn, tên khách hàng..."
                className="w-full max-w-xs rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] px-3 py-1.5 text-xs focus:border-[#2563EB] focus:bg-white focus:outline-none"
              />
              <select
                value={orderStatus}
                onChange={(e) => {
                  setOrderStatus(e.target.value);
                  setOrderPage(1);
                }}
                className="rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] px-3 py-1.5 text-xs text-[#334155]"
              >
                {ORDER_STATUS_FILTERS.map((f) => (
                  <option key={f.id} value={f.id}>
                    {f.label}
                  </option>
                ))}
              </select>
              <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] px-3 py-1.5 text-xs font-medium text-[#334155]">
                <input
                  type="checkbox"
                  checked={onlyIssues}
                  onChange={(e) => {
                    setOnlyIssues(e.target.checked);
                    setOrderPage(1);
                  }}
                />
                Chỉ đơn cần chú ý
              </label>
            </div>
          )}

          <div className="mt-4 overflow-x-auto">
            <table className="w-full min-w-[720px] text-left text-xs">
              <thead>
                <tr className="border-b border-[#E2E8F0] text-[10px] font-bold uppercase text-[#64748B]">
                  <th className="py-2 pr-3">Đơn hàng</th>
                  <th className="py-2 pr-3">Khách hàng</th>
                  <th className="py-2 pr-3 text-right">Tổng giá trị</th>
                  <th className="py-2 pr-3">Thanh toán</th>
                  <th className="py-2 pr-3">Trạng thái đơn</th>
                  <th className="py-2 pr-3">Cần chú ý</th>
                  <th className="py-2 text-right">Thao tác</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#F1F5F9]">
                {!ordersRes || ordersRes.items.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="py-6 text-center text-[#64748B]">
                      {ordersRes?.source_available === false
                        ? "Chưa kết nối được nguồn dữ liệu đơn hàng."
                        : "Chưa có đơn hàng nào phù hợp."}
                    </td>
                  </tr>
                ) : (
                  ordersRes.items.map((o) => (
                    <tr key={o.order_id} className="hover:bg-[#F8FAFF]">
                      <td className="py-2.5 pr-3">
                        <Link
                          href={`/experience/business/orders/${encodeURIComponent(o.order_id)}`}
                          className="font-mono font-bold text-[#0B1739] hover:text-[#2563EB] hover:underline"
                        >
                          {o.order_id}
                        </Link>
                        <div className="text-[10px] text-[#94A3B8]">
                          {formatDateTime(o.created_at)}
                        </div>
                      </td>
                      <td className="py-2.5 pr-3 text-[#334155]">{o.customer_name}</td>
                      <td className="py-2.5 pr-3 text-right tabular-nums font-semibold text-[#0B1739]">
                        {formatVnd(o.total_amount_vnd)}
                      </td>
                      <td className="py-2.5 pr-3 text-[#334155]">
                        {labelPaymentStatusVi(o.payment_status)}
                      </td>
                      <td className="py-2.5 pr-3 text-[#334155]">{labelOrderStatusVi(o.status)}</td>
                      <td className="py-2.5 pr-3">
                        {o.active_incidents.length > 0 ? (
                          <Link
                            href={`/experience/incidents/${encodeURIComponent(
                              o.active_incidents[0].incident_id,
                            )}`}
                            className="inline-flex items-center gap-1 rounded-full bg-[#FEF2F2] px-2.5 py-0.5 text-[11px] font-semibold text-[#B91C1C] hover:underline"
                          >
                            {o.active_incidents[0].title_vi}
                            {o.active_incidents.length > 1
                              ? ` (+${o.active_incidents.length - 1})`
                              : ""}
                          </Link>
                        ) : (
                          <span className="text-[#94A3B8]">—</span>
                        )}
                      </td>
                      <td className="py-2.5 text-right">
                        <Link
                          href={`/experience/business/orders/${encodeURIComponent(o.order_id)}`}
                          className="font-semibold text-[#2563EB] hover:underline"
                        >
                          Chi tiết →
                        </Link>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          {tab === "orders" &&
            ordersRes &&
            ordersRes.total !== null &&
            ordersRes.total > ordersRes.page_size && (
            <div className="mt-3 flex items-center justify-between text-xs text-[#64748B]">
              <span>
                Trang {ordersRes.page} · Tổng {ordersRes.total} đơn hàng
              </span>
              <div className="flex gap-2">
                <button
                  type="button"
                  disabled={orderPage <= 1}
                  onClick={() => setOrderPage((p) => Math.max(1, p - 1))}
                  className="rounded-xl border border-[#E2E8F0] px-3 py-1 font-semibold disabled:opacity-40"
                >
                  ← Trước
                </button>
                <button
                  type="button"
                  disabled={!ordersRes.has_more}
                  onClick={() => setOrderPage((p) => p + 1)}
                  className="rounded-xl border border-[#E2E8F0] px-3 py-1 font-semibold disabled:opacity-40"
                >
                  Sau →
                </button>
              </div>
            </div>
          )}
        </section>
      )}

      {/* TAB 3: THANH TOÁN (1 payment = 1 row) */}
      {tab === "payments" && (
        <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 shadow-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-bold text-[#0B1739]">
              Giao dịch thanh toán ({paymentsRes?.total ?? 0})
            </h2>
            <input
              type="search"
              value={paySearch}
              onChange={(e) => {
                setPaySearch(e.target.value);
                setPayPage(1);
              }}
              placeholder="Tìm mã giao dịch, mã đơn..."
              className="w-full max-w-xs rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] px-3 py-1.5 text-xs focus:border-[#2563EB] focus:bg-white focus:outline-none"
            />
          </div>
          <div className="mt-4 overflow-x-auto">
            <table className="w-full min-w-[680px] text-left text-xs">
              <thead>
                <tr className="border-b border-[#E2E8F0] text-[10px] font-bold uppercase text-[#64748B]">
                  <th className="py-2 pr-3">Mã giao dịch</th>
                  <th className="py-2 pr-3">Đơn hàng</th>
                  <th className="py-2 pr-3 text-right">Số tiền</th>
                  <th className="py-2 pr-3">Trạng thái</th>
                  <th className="py-2 pr-3">Đồng bộ đơn</th>
                  <th className="py-2 pr-3">Cần chú ý</th>
                  <th className="py-2 text-right">Thời điểm</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#F1F5F9]">
                {!paymentsRes || paymentsRes.items.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="py-6 text-center text-[#64748B]">
                      Chưa có giao dịch thanh toán nào.
                    </td>
                  </tr>
                ) : (
                  paymentsRes.items.map((p) => (
                    <tr key={p.payment_id} className="hover:bg-[#F8FAFF]">
                      <td className="py-2.5 pr-3 font-mono font-bold text-[#0B1739]">
                        {p.payment_id}
                      </td>
                      <td className="py-2.5 pr-3 font-mono">
                        {p.order_id ? (
                          <Link
                            href={`/experience/business/orders/${encodeURIComponent(p.order_id)}`}
                            className="text-[#2563EB] hover:underline"
                          >
                            {p.order_id}
                          </Link>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td className="py-2.5 pr-3 text-right tabular-nums font-semibold">
                        {formatVnd(p.amount_vnd)}
                      </td>
                      <td className="py-2.5 pr-3">{labelPaymentStatusVi(p.status)}</td>
                      <td className="py-2.5 pr-3">
                        {p.is_synced_to_order ? "Đã đồng bộ" : "Chưa đồng bộ"}
                      </td>
                      <td className="py-2.5 pr-3">
                        {p.active_incidents.length > 0 ? (
                          <Link
                            href={`/experience/incidents/${encodeURIComponent(
                              p.active_incidents[0].incident_id,
                            )}`}
                            className="font-semibold text-[#B91C1C] hover:underline"
                          >
                            {p.active_incidents[0].title_vi}
                          </Link>
                        ) : (
                          <span className="text-[#94A3B8]">—</span>
                        )}
                      </td>
                      <td className="py-2.5 text-right text-[#64748B]">
                        {formatDateTime(p.confirmed_at)}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* TAB 4: HOÀN TIỀN THỰC */}
      {tab === "refunds" && (
        <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 shadow-xs">
          <h2 className="text-sm font-bold text-[#0B1739]">
            Bản ghi hoàn tiền ({refundsRes?.total ?? 0})
          </h2>
          <p className="mt-0.5 text-xs text-[#64748B]">
            Yêu cầu hoàn tiền hợp lệ là nghiệp vụ bình thường; chỉ cảnh báo khi có bất thường tài
            chính.
          </p>
          <div className="mt-4 overflow-x-auto">
            <table className="w-full min-w-[640px] text-left text-xs">
              <thead>
                <tr className="border-b border-[#E2E8F0] text-[10px] font-bold uppercase text-[#64748B]">
                  <th className="py-2 pr-3">Mã hoàn tiền</th>
                  <th className="py-2 pr-3">Giao dịch gốc</th>
                  <th className="py-2 pr-3 text-right">Số tiền hoàn</th>
                  <th className="py-2 pr-3">Trạng thái</th>
                  <th className="py-2 pr-3">Cần chú ý</th>
                  <th className="py-2 text-right">Thời điểm</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#F1F5F9]">
                {!refundsRes || refundsRes.items.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="py-6 text-center text-[#64748B]">
                      Chưa có yêu cầu hoàn tiền nào.
                    </td>
                  </tr>
                ) : (
                  refundsRes.items.map((r) => (
                    <tr key={r.refund_id}>
                      <td className="py-2.5 pr-3 font-mono font-bold text-[#0B1739]">
                        {r.refund_id}
                      </td>
                      <td className="py-2.5 pr-3 font-mono text-[#475569]">
                        {r.payment_id ?? "—"}
                      </td>
                      <td className="py-2.5 pr-3 text-right tabular-nums font-semibold">
                        {formatVnd(r.amount_vnd)}
                      </td>
                      <td className="py-2.5 pr-3">{labelRefundStatusVi(r.status)}</td>
                      <td className="py-2.5 pr-3">
                        {r.active_incidents.length > 0 ? (
                          <Link
                            href={`/experience/incidents/${encodeURIComponent(
                              r.active_incidents[0].incident_id,
                            )}`}
                            className="font-semibold text-[#B91C1C] hover:underline"
                          >
                            {r.active_incidents[0].title_vi}
                          </Link>
                        ) : (
                          <span className="text-[#94A3B8]">—</span>
                        )}
                      </td>
                      <td className="py-2.5 text-right text-[#64748B]">
                        {formatDateTime(r.created_at)}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* TAB 5: TỒN KHO THỰC */}
      {tab === "inventory" && (
        <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 shadow-xs">
          <h2 className="text-sm font-bold text-[#0B1739]">
            Tồn kho sản phẩm ({inventoryRes?.total ?? 0})
          </h2>
          <p className="mt-0.5 text-xs text-[#64748B]">
            Dữ liệu tồn kho thực tế từ MiniStore (phạm vi cửa hàng). Chỉ cảnh báo khi phát hiện sai
            lệch số lượng.
          </p>
          <div className="mt-4 overflow-x-auto">
            <table className="w-full min-w-[600px] text-left text-xs">
              <thead>
                <tr className="border-b border-[#E2E8F0] text-[10px] font-bold uppercase text-[#64748B]">
                  <th className="py-2 pr-3">Sản phẩm / SKU</th>
                  <th className="py-2 pr-3 text-right">Tồn kho</th>
                  <th className="py-2 pr-3 text-right">Đang giữ</th>
                  <th className="py-2 pr-3 text-right">Khả dụng</th>
                  <th className="py-2 text-right">Tình trạng</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#F1F5F9]">
                {!inventoryRes || inventoryRes.items.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="py-6 text-center text-[#64748B]">
                      Chưa có dữ liệu tồn kho từ cửa hàng.
                    </td>
                  </tr>
                ) : (
                  inventoryRes.items.map((inv) => (
                    <tr key={inv.variant_id}>
                      <td className="py-2.5 pr-3">
                        <div className="font-semibold text-[#0B1739]">{inv.product_name}</div>
                        <div className="font-mono text-[10px] text-[#94A3B8]">
                          {inv.sku ?? inv.variant_id}
                        </div>
                      </td>
                      <td className="py-2.5 pr-3 text-right tabular-nums font-semibold">
                        {inv.on_hand_qty}
                      </td>
                      <td className="py-2.5 pr-3 text-right tabular-nums">{inv.reserved_qty}</td>
                      <td className="py-2.5 pr-3 text-right tabular-nums">
                        {inv.available_qty !== null ? inv.available_qty : "—"}
                      </td>
                      <td className="py-2.5 text-right">
                        {inv.has_discrepancy ? (
                          <span className="rounded-full bg-[#FEF2F2] px-2.5 py-0.5 text-[10px] font-bold text-[#B91C1C]">
                            Sai lệch tồn kho
                          </span>
                        ) : (
                          <span className="text-[#94A3B8]">—</span>
                        )}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
