"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import {
  getExperienceBusinessOrderDetail,
  type ExperienceBusinessOrderDetailResponse,
} from "@/lib/experience-api";
import {
  formatVnd,
  labelOrderStatusVi,
  labelPaymentStatusVi,
  translateBusinessEventVi,
} from "@/lib/experience-utils";
import { useExperienceSession } from "@/providers/ExperienceSessionProvider";

export default function BusinessOrderDetailPage() {
  const params = useParams<{ orderId: string }>();
  const { sessionToken } = useExperienceSession();
  const orderId = decodeURIComponent(params?.orderId ?? "");

  const [state, setState] = useState<{
    key: string;
    data: ExperienceBusinessOrderDetailResponse | null;
    error: string | null;
  }>({ key: "", data: null, error: null });

  const activeKey = sessionToken && orderId ? `${sessionToken}:${orderId}` : "";

  useEffect(() => {
    if (!sessionToken || !orderId || !activeKey) return;
    const controller = new AbortController();
    getExperienceBusinessOrderDetail(sessionToken, orderId, controller.signal)
      .then((res) => setState({ key: activeKey, data: res, error: null }))
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setState({
          key: activeKey,
          data: null,
          error: err instanceof Error ? err.message : "Không thể tải chi tiết đơn hàng.",
        });
      });
    return () => controller.abort();
  }, [sessionToken, orderId, activeKey]);

  const isCurrent = state.key === activeKey && activeKey !== "";
  const loading = Boolean(activeKey) && !isCurrent;
  const data = isCurrent ? state.data : null;
  const error = isCurrent ? state.error : null;

  const order = data?.order ?? null;
  const rawItems = order && Array.isArray(order.items) ? (order.items as Array<Record<string, unknown>>) : [];

  return (
    <div className="space-y-5">
      <nav aria-label="Breadcrumb" className="text-xs text-[#64748B]">
        <Link
          href="/experience/business?tab=orders"
          className="font-semibold text-[#2563EB] hover:underline"
        >
          ← Quay lại Danh sách đơn hàng
        </Link>
      </nav>

      {loading && <div className="h-48 animate-pulse rounded-3xl bg-white" />}
      {!loading && error && (
        <div role="alert" className="rounded-3xl border border-[#FECACA] bg-[#FEF2F2] p-5 text-xs text-[#991B1B]">
          {error}
        </div>
      )}

      {data && order && (
        <>
          {/* Active Incidents ONLY if present (Exception-Driven!) */}
          {data.active_incidents.length > 0 && (
            <section className="rounded-3xl border border-[#FECACA] bg-[#FEF2F2] p-5">
              <h2 className="text-xs font-bold uppercase tracking-wider text-[#B91C1C]">
                Đơn hàng đang có {data.active_incidents.length} sự cố cần chú ý
              </h2>
              <ul className="mt-2.5 space-y-2">
                {data.active_incidents.map((inc) => (
                  <li key={inc.incident_id} className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-sm font-bold text-[#991B1B]">{inc.title_vi}</span>
                    <Link
                      href={`/experience/incidents/${encodeURIComponent(inc.incident_id)}`}
                      className="rounded-xl bg-[#DC2626] px-3.5 py-1.5 text-xs font-semibold text-white"
                    >
                      Mở hồ sơ sự cố →
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {/* Order Header */}
          <section className="rounded-3xl border border-[#DBEAFE] bg-white p-6 shadow-xs">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div>
                <h1 className="font-mono text-xl font-bold text-[#0B1739]">{orderId}</h1>
                <p className="mt-1 text-xs text-[#64748B]">
                  Trạng thái đơn:{" "}
                  <strong className="text-[#0B1739]">
                    {labelOrderStatusVi(String(order.status ?? ""))}
                  </strong>
                </p>
              </div>
              <div className="text-right">
                <p className="text-xs text-[#64748B]">Tổng giá trị đơn</p>
                <p className="mt-0.5 tabular-nums text-2xl font-bold text-[#0B1739]">
                  {formatVnd(Number(order.total_amount_vnd ?? order.amount_vnd ?? 0))}
                </p>
              </div>
            </div>
          </section>

          {/* Products / Items */}
          <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 shadow-xs">
            <h2 className="text-sm font-bold text-[#0B1739]">Sản phẩm trong đơn ({rawItems.length})</h2>
            {rawItems.length === 0 ? (
              <p className="mt-2 text-xs text-[#64748B]">
                Chưa có chi tiết dòng sản phẩm từ hệ thống nguồn.
              </p>
            ) : (
              <div className="mt-3 overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-[#E2E8F0] text-[10px] uppercase text-[#64748B]">
                      <th className="py-2 pr-3">Sản phẩm</th>
                      <th className="py-2 pr-3 text-right">Số lượng</th>
                      <th className="py-2 pr-3 text-right">Đơn giá</th>
                      <th className="py-2 text-right">Thành tiền</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#F1F5F9]">
                    {rawItems.map((it, idx) => {
                      const qty = Number(it.quantity ?? 1);
                      const unit = Number(it.unit_price_vnd ?? it.price_vnd ?? 0);
                      return (
                        <tr key={idx}>
                          <td className="py-2 pr-3 font-semibold text-[#0B1739]">
                            {String(it.product_name ?? it.sku ?? it.variant_id ?? "Sản phẩm")}
                          </td>
                          <td className="py-2 pr-3 text-right tabular-nums">{qty}</td>
                          <td className="py-2 pr-3 text-right tabular-nums">{formatVnd(unit)}</td>
                          <td className="py-2 text-right tabular-nums font-semibold">
                            {formatVnd(Number(it.line_total_vnd ?? qty * unit))}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {/* Related Payments & Order-Only Timeline */}
          <div className="grid gap-5 lg:grid-cols-2">
            <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 shadow-xs">
              <h2 className="text-sm font-bold text-[#0B1739]">
                Giao dịch thanh toán ({data.payments.length})
              </h2>
              {data.payments.length === 0 ? (
                <p className="mt-2 text-xs text-[#64748B]">Chưa có giao dịch thanh toán gắn với đơn này.</p>
              ) : (
                <ul className="mt-3 space-y-2 text-xs">
                  {data.payments.map((p, i) => (
                    <li
                      key={String(p.payment_id ?? p.id ?? i)}
                      className="flex items-center justify-between rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] px-3.5 py-2.5"
                    >
                      <div>
                        <p className="font-mono font-bold text-[#0B1739]">
                          {String(p.payment_id ?? p.id)}
                        </p>
                        <p className="text-[11px] text-[#64748B]">
                          {labelPaymentStatusVi(String(p.status ?? ""))}
                        </p>
                      </div>
                      <span className="tabular-nums font-bold text-[#0B1739]">
                        {formatVnd(Number(p.amount_vnd ?? 0))}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 shadow-xs">
              <h2 className="text-sm font-bold text-[#0B1739]">
                Tiến trình đơn hàng ({data.timeline.length})
              </h2>
              {data.timeline.length === 0 ? (
                <p className="mt-2 text-xs text-[#64748B]">Chưa có mốc tiến trình chi tiết.</p>
              ) : (
                <ol className="mt-3 space-y-2 border-l-2 border-[#DBEAFE] pl-3.5 text-xs">
                  {data.timeline.map((ev, i) => (
                    <li key={i}>
                      <p className="font-semibold text-[#0B1739]">
                        {translateBusinessEventVi(String(ev.event_type ?? ev.type ?? ""))}
                      </p>
                      {Boolean(ev.occurred_at || ev.created_at) && (
                        <p className="text-[10px] text-[#64748B]">
                          {new Date(String(ev.occurred_at ?? ev.created_at)).toLocaleString("vi-VN")}
                        </p>
                      )}
                    </li>
                  ))}
                </ol>
              )}
            </section>
          </div>

          {/* Collapsible Historical Recovered Incidents */}
          {data.historical_incidents.length > 0 && (
            <details className="rounded-2xl border border-[#E2E8F0] bg-white p-4 text-xs">
              <summary className="cursor-pointer font-bold text-[#334155]">
                Lịch sử sự cố đã phục hồi ({data.historical_incidents.length})
              </summary>
              <ul className="mt-3 space-y-2">
                {data.historical_incidents.map((inc) => (
                  <li key={inc.incident_id} className="flex items-center justify-between">
                    <span className="text-[#475569]">{inc.title_vi}</span>
                    <Link
                      href={`/experience/incidents/${encodeURIComponent(inc.incident_id)}`}
                      className="font-semibold text-[#2563EB] hover:underline"
                    >
                      Xem lại →
                    </Link>
                  </li>
                ))}
              </ul>
            </details>
          )}
        </>
      )}
    </div>
  );
}
