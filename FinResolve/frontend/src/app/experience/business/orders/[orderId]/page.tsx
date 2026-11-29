"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  getExperienceBusinessOrderDetail,
  type ExperienceBusinessOrderDetailResponse,
} from "@/lib/experience-api";
import {
  formatVnd,
  isStaleResponse,
  labelOrderStatusVi,
  labelPaymentStatusVi,
  labelRefundStatusVi,
  translateBusinessEventVi,
} from "@/lib/experience-utils";
import { useExperienceSession } from "@/providers/ExperienceSessionProvider";

function parseOptionalNumber(val: unknown): number | null {
  if (val === null || val === undefined || val === "") return null;
  const n = Number(val);
  return Number.isFinite(n) ? n : null;
}

export default function BusinessOrderDetailPage() {
  const params = useParams<{ orderId: string }>();
  const { sessionToken, worldEpoch, overview } = useExperienceSession();
  const orderId = decodeURIComponent(params?.orderId ?? "");

  const [state, setState] = useState<{
    key: string;
    data: ExperienceBusinessOrderDetailResponse | null;
    error: string | null;
    refreshing: boolean;
  }>({ key: "", data: null, error: null, refreshing: false });

  const seqRef = useRef(0);
  const appliedSeqRef = useRef(0);
  const scopeKey = sessionToken && orderId ? `${sessionToken}:e${worldEpoch}:${orderId}` : "";
  const liveTrigger = overview?.updated_at ?? "";

  const loadOrder = useCallback(
    (signal?: AbortSignal) => {
      if (!sessionToken || !orderId || !scopeKey) return;
      const mySeq = ++seqRef.current;
      getExperienceBusinessOrderDetail(sessionToken, orderId, signal)
        .then((res) => {
          if (signal?.aborted || isStaleResponse(mySeq, appliedSeqRef.current)) return;
          appliedSeqRef.current = mySeq;
          setState({ key: scopeKey, data: res, error: null, refreshing: false });
        })
        .catch((err: unknown) => {
          if (signal?.aborted || isStaleResponse(mySeq, appliedSeqRef.current)) return;
          appliedSeqRef.current = mySeq;
          setState((prev) => ({
            key: scopeKey,
            data: prev.key === scopeKey ? prev.data : null,
            error: err instanceof Error ? err.message : "Không thể tải chi tiết đơn hàng.",
            refreshing: false,
          }));
        });
    },
    [sessionToken, orderId, scopeKey],
  );

  const handleManualRefresh = () => {
    setState((prev) => (prev.key === scopeKey ? { ...prev, refreshing: true } : prev));
    loadOrder();
  };

  useEffect(() => {
    if (!scopeKey) return;
    const controller = new AbortController();
    loadOrder(controller.signal);
    return () => controller.abort();
  }, [scopeKey, liveTrigger, loadOrder]);

  const isCurrent = state.key === scopeKey && scopeKey !== "";
  const loading = Boolean(scopeKey) && !isCurrent;
  const data = isCurrent ? state.data : null;
  const error = isCurrent ? state.error : null;

  const order = data?.order ?? null;
  const rawItems =
    order && Array.isArray(order.items) ? (order.items as Array<Record<string, unknown>>) : [];
  const totalVnd = parseOptionalNumber(
    order?.total_vnd ?? order?.total_amount_vnd ?? order?.amount_vnd,
  );
  const payRec = data?.payment_reconciliation ?? null;
  const partialErrors = data?.partial_errors ?? { payments: false, timeline: false, refunds: false };
  const refunds = data?.refunds ?? [];

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <nav aria-label="Breadcrumb" className="text-xs text-[#64748B]">
          <Link
            href="/experience/business?tab=orders"
            className="font-semibold text-[#2563EB] hover:underline"
          >
            ← Quay lại Danh sách đơn hàng
          </Link>
        </nav>
        <div className="flex items-center gap-3 text-[11px] text-[#64748B]">
          {data?.observed_at && (
            <span>
              Cập nhật lúc {new Date(data.observed_at).toLocaleTimeString("vi-VN")}
              {state.refreshing ? " · Đang làm mới..." : ""}
            </span>
          )}
          <button
            type="button"
            onClick={handleManualRefresh}
            className="rounded-lg border border-[#CBD5E1] bg-white px-2.5 py-1 text-xs font-semibold text-[#334155] hover:bg-[#F8FAFC]"
          >
            Làm mới
          </button>
        </div>
      </div>

      {loading && <div className="h-48 animate-pulse rounded-3xl bg-white" />}
      {!loading && error && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-3xl border border-[#FECACA] bg-[#FEF2F2] p-5 text-xs text-[#991B1B]"
        >
          <span>{error}</span>
          <button
            type="button"
            onClick={handleManualRefresh}
            className="rounded-xl bg-[#DC2626] px-3 py-1.5 font-semibold text-white"
          >
            Thử lại
          </button>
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
                  <li
                    key={inc.incident_id}
                    className="flex flex-wrap items-center justify-between gap-2"
                  >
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

          {/* Payment Contradiction Warning if present */}
          {payRec?.has_contradiction && (
            <section
              role="alert"
              className="rounded-2xl border border-[#FDE68A] bg-[#FFFBEB] p-4 text-xs text-[#92400E]"
            >
              <strong>Phát hiện mâu thuẫn trạng thái thanh toán:</strong>{" "}
              {labelPaymentStatusVi(payRec.status)} ({payRec.contradiction_reason ?? "Cần đối soát"}).
            </section>
          )}

          {/* Order Header */}
          <section className="rounded-3xl border border-[#DBEAFE] bg-white p-6 shadow-xs">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div>
                <h1 className="font-mono text-xl font-bold text-[#0B1739]">{orderId}</h1>
                <div className="mt-1.5 flex flex-wrap items-center gap-3 text-xs text-[#64748B]">
                  <span>
                    Trạng thái đơn:{" "}
                    <strong className="text-[#0B1739]">
                      {labelOrderStatusVi(
                        typeof order.status === "string" ? order.status : null,
                      )}
                    </strong>
                  </span>
                  {payRec && (
                    <span>
                      Thanh toán:{" "}
                      <strong className="text-[#0B1739]">
                        {labelPaymentStatusVi(payRec.status)}
                      </strong>
                    </span>
                  )}
                </div>
              </div>
              <div className="text-right">
                <p className="text-xs text-[#64748B]">Tổng giá trị đơn</p>
                <p className="mt-0.5 tabular-nums text-2xl font-bold text-[#0B1739]">
                  {formatVnd(totalVnd)}
                </p>
              </div>
            </div>
          </section>

          {/* Products / Items (never fabricate qty=1 or price=0 when missing!) */}
          <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 shadow-xs">
            <h2 className="text-sm font-bold text-[#0B1739]">
              Sản phẩm trong đơn ({rawItems.length})
            </h2>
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
                      const qty = parseOptionalNumber(it.quantity);
                      const unit = parseOptionalNumber(it.unit_price_vnd ?? it.price_vnd);
                      const lineTotal =
                        parseOptionalNumber(it.line_total_vnd) ??
                        (qty !== null && unit !== null ? qty * unit : null);
                      return (
                        <tr key={idx}>
                          <td className="py-2 pr-3 font-semibold text-[#0B1739]">
                            {String(it.product_name ?? it.sku ?? it.variant_id ?? "Chưa xác định")}
                          </td>
                          <td className="py-2 pr-3 text-right tabular-nums">
                            {qty !== null ? qty : "Chưa có dữ liệu"}
                          </td>
                          <td className="py-2 pr-3 text-right tabular-nums">{formatVnd(unit)}</td>
                          <td className="py-2 text-right tabular-nums font-semibold">
                            {formatVnd(lineTotal)}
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
              {partialErrors.payments ? (
                <p role="alert" className="mt-2 text-xs text-[#B91C1C]">
                  Chưa thể tải dữ liệu giao dịch.
                </p>
              ) : data.payments.length === 0 ? (
                <p className="mt-2 text-xs text-[#64748B]">
                  Đơn này chưa có giao dịch thanh toán.
                </p>
              ) : (
                <ul className="mt-3 space-y-2 text-xs">
                  {data.payments.map((p, i) => (
                    <li
                      key={String(p.payment_id ?? p.id ?? i)}
                      className="flex items-center justify-between rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] px-3.5 py-2.5"
                    >
                      <div>
                        <p className="font-mono font-bold text-[#0B1739]">
                          {String(p.payment_id ?? p.id ?? "Chưa xác định")}
                        </p>
                        <p className="text-[11px] text-[#64748B]">
                          {labelPaymentStatusVi(
                            typeof p.status === "string" ? p.status : null,
                          )}
                        </p>
                      </div>
                      <span className="tabular-nums font-bold text-[#0B1739]">
                        {formatVnd(parseOptionalNumber(p.amount_vnd))}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
              {refunds.length > 0 && (
                <div className="mt-4 border-t border-[#F1F5F9] pt-3">
                  <h3 className="text-xs font-bold text-[#0B1739]">
                    Hoàn tiền liên quan ({refunds.length})
                  </h3>
                  <ul className="mt-2 space-y-1.5 text-xs">
                    {refunds.map((rf, idx) => (
                      <li
                        key={String(rf.id ?? rf.refund_id ?? idx)}
                        className="flex items-center justify-between rounded-lg bg-[#F8FAFC] px-3 py-1.5"
                      >
                        <span className="text-[#475569]">
                          {labelRefundStatusVi(typeof rf.status === "string" ? rf.status : null)}
                        </span>
                        <span className="tabular-nums font-semibold text-[#0B1739]">
                          {formatVnd(parseOptionalNumber(rf.amount_vnd))}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </section>

            <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 shadow-xs">
              <h2 className="text-sm font-bold text-[#0B1739]">
                Tiến trình đơn hàng ({data.timeline.length})
              </h2>
              {partialErrors.timeline ? (
                <p role="alert" className="mt-2 text-xs text-[#B91C1C]">
                  Chưa thể tải tiến trình đơn hàng.
                </p>
              ) : data.timeline.length === 0 ? (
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
                          {new Date(String(ev.occurred_at ?? ev.created_at)).toLocaleString(
                            "vi-VN",
                          )}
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
