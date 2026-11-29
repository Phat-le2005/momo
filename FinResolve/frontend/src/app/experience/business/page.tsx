"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  listExperienceIncidents,
  translateBusinessEventVi,
  type BusinessIncident,
} from "@/lib/experience-api";
import { useExperienceSession } from "@/providers/ExperienceSessionProvider";

type BusinessTab = "overview" | "orders" | "payments" | "refunds" | "inventory";

const TABS: ReadonlyArray<{ id: BusinessTab; label: string }> = [
  { id: "overview", label: "Tổng quan kinh doanh" },
  { id: "orders", label: "Đơn hàng" },
  { id: "payments", label: "Thanh toán" },
  { id: "refunds", label: "Hoàn tiền" },
  { id: "inventory", label: "Tồn kho" },
];

function formatTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export default function ExperienceBusinessPage() {
  const { sessionToken, worldEpoch, overview, storefrontUrl } = useExperienceSession();
  const [tab, setTab] = useState<BusinessTab>("overview");
  const [incidents, setIncidents] = useState<BusinessIncident[]>([]);

  useEffect(() => {
    if (!sessionToken) return;
    const controller = new AbortController();
    listExperienceIncidents(
      sessionToken,
      { page: 1, page_size: 50, grouped: false },
      controller.signal,
    )
      .then((res) => setIncidents(res.items))
      .catch(() => {
        // non-blocking
      });
    return () => controller.abort();
  }, [sessionToken, worldEpoch, overview?.updated_at]);

  const events = overview?.recent_business_events ?? [];
  const incidentByOrder = new Map<string, BusinessIncident>();
  const incidentByPayment = new Map<string, BusinessIncident>();
  for (const inc of incidents) {
    if (inc.affected_order_id && !incidentByOrder.has(inc.affected_order_id)) {
      incidentByOrder.set(inc.affected_order_id, inc);
    }
    if (inc.affected_payment_id && !incidentByPayment.has(inc.affected_payment_id)) {
      incidentByPayment.set(inc.affected_payment_id, inc);
    }
  }

  const orderEvents = events.filter((e) => e.order_id);
  const paymentEvents = events.filter((e) => e.payment_id);
  const refundIncidents = incidents.filter((i) => i.category === "REFUND");
  const inventoryIncidents = incidents.filter((i) => i.category === "INVENTORY");

  return (
    <div className="space-y-5">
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

      {tab === "overview" && (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {[
            { label: "Đơn hàng đã quan sát", val: overview?.kpis.orders_observed ?? 0 },
            { label: "Giao dịch thanh toán", val: overview?.kpis.payments_observed ?? 0 },
            { label: "Sự cố hoàn tiền", val: refundIncidents.length },
            { label: "Sai lệch tồn kho", val: inventoryIncidents.length },
          ].map((k) => (
            <div key={k.label} className="rounded-2xl border border-[#E2E8F0] bg-white p-5 shadow-xs">
              <p className="text-xs text-[#64748B]">{k.label}</p>
              <p className="mt-1 tabular-nums text-2xl font-bold text-[#0B1739]">{k.val}</p>
            </div>
          ))}
        </div>
      )}

      {(tab === "overview" || tab === "orders") && (
        <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 shadow-xs">
          <h2 className="text-sm font-bold text-[#0B1739]">
            Hoạt động đơn hàng gần đây ({orderEvents.length})
          </h2>
          {orderEvents.length === 0 ? (
            <p className="mt-3 text-xs text-[#64748B]">
              Chưa ghi nhận đơn hàng mới trong phiên này. Hãy tạo đơn hàng tại FinShop LIVE.
            </p>
          ) : (
            <div className="mt-3 overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[#E2E8F0] text-[10px] uppercase text-[#64748B]">
                    <th className="py-2 pr-3">Mã đơn</th>
                    <th className="py-2 pr-3">Hoạt động</th>
                    <th className="py-2 pr-3">Sự cố liên quan</th>
                    <th className="py-2 text-right">Thời điểm</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#F1F5F9]">
                  {orderEvents.map((ev) => {
                    const linked = ev.order_id ? incidentByOrder.get(ev.order_id) : undefined;
                    return (
                      <tr key={ev.event_id}>
                        <td className="py-2.5 pr-3 font-mono font-semibold text-[#0B1739]">
                          {ev.order_id}
                        </td>
                        <td className="py-2.5 pr-3 text-[#334155]">
                          {translateBusinessEventVi(ev.event_type)}
                        </td>
                        <td className="py-2.5 pr-3">
                          {linked ? (
                            <Link
                              href={`/experience/incidents/${encodeURIComponent(linked.incident_id)}`}
                              className="font-semibold text-[#B91C1C] hover:underline"
                            >
                              {linked.title_vi} →
                            </Link>
                          ) : (
                            <span className="text-[#047857]">Bình thường</span>
                          )}
                        </td>
                        <td className="py-2.5 text-right text-[#64748B]">
                          {formatTime(ev.occurred_at)}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {tab === "payments" && (
        <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 shadow-xs">
          <h2 className="text-sm font-bold text-[#0B1739]">
            Giao dịch thanh toán quan sát ({paymentEvents.length})
          </h2>
          {paymentEvents.length === 0 ? (
            <p className="mt-3 text-xs text-[#64748B]">Chưa có giao dịch thanh toán trong phiên.</p>
          ) : (
            <div className="mt-3 overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[#E2E8F0] text-[10px] uppercase text-[#64748B]">
                    <th className="py-2 pr-3">Mã giao dịch</th>
                    <th className="py-2 pr-3">Đơn hàng</th>
                    <th className="py-2 pr-3">Trạng thái</th>
                    <th className="py-2 pr-3">Đối chiếu sự cố</th>
                    <th className="py-2 text-right">Thời điểm</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#F1F5F9]">
                  {paymentEvents.map((ev) => {
                    const linked = ev.payment_id ? incidentByPayment.get(ev.payment_id) : undefined;
                    return (
                      <tr key={ev.event_id}>
                        <td className="py-2.5 pr-3 font-mono font-semibold text-[#0B1739]">
                          {ev.payment_id}
                        </td>
                        <td className="py-2.5 pr-3 font-mono text-[#475569]">
                          {ev.order_id ?? "—"}
                        </td>
                        <td className="py-2.5 pr-3 text-[#334155]">
                          {translateBusinessEventVi(ev.event_type)}
                        </td>
                        <td className="py-2.5 pr-3">
                          {linked ? (
                            <Link
                              href={`/experience/incidents/${encodeURIComponent(linked.incident_id)}`}
                              className="font-semibold text-[#B91C1C] hover:underline"
                            >
                              {linked.title_vi} →
                            </Link>
                          ) : (
                            <span className="text-[#047857]">Chưa ghi nhận bất thường</span>
                          )}
                        </td>
                        <td className="py-2.5 text-right text-[#64748B]">
                          {formatTime(ev.occurred_at)}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {tab === "refunds" && (
        <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 shadow-xs">
          <h2 className="text-sm font-bold text-[#0B1739]">
            Hoàn tiền &amp; Bất thường hoàn tiền ({refundIncidents.length})
          </h2>
          {refundIncidents.length === 0 ? (
            <p className="mt-3 text-xs text-[#64748B]">
              Chưa ghi nhận bất thường hoàn tiền nào trong phiên hiện tại.
            </p>
          ) : (
            <ul className="mt-3 space-y-2.5">
              {refundIncidents.map((inc) => (
                <li key={inc.incident_id}>
                  <Link
                    href={`/experience/incidents/${encodeURIComponent(inc.incident_id)}`}
                    className="flex items-center justify-between gap-3 rounded-2xl border border-[#E2E8F0] bg-[#F8FAFC] p-3.5 hover:border-[#2563EB]"
                  >
                    <div>
                      <p className="text-sm font-bold text-[#0B1739]">{inc.title_vi}</p>
                      <p className="mt-0.5 text-xs text-[#64748B]">{inc.summary_vi}</p>
                    </div>
                    <span className="shrink-0 text-xs font-semibold text-[#2563EB]">
                      Xem đối chiếu →
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {tab === "inventory" && (
        <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 shadow-xs">
          <h2 className="text-sm font-bold text-[#0B1739]">
            Giám sát sai lệch tồn kho ({inventoryIncidents.length})
          </h2>
          {inventoryIncidents.length === 0 ? (
            <p className="mt-3 text-xs text-[#64748B]">
              Chưa phát hiện sai lệch tồn kho hoặc số lượng giữ hàng trong phiên này.
            </p>
          ) : (
            <ul className="mt-3 space-y-2.5">
              {inventoryIncidents.map((inc) => (
                <li key={inc.incident_id}>
                  <Link
                    href={`/experience/incidents/${encodeURIComponent(inc.incident_id)}`}
                    className="flex items-center justify-between gap-3 rounded-2xl border border-[#E2E8F0] bg-[#F8FAFC] p-3.5 hover:border-[#2563EB]"
                  >
                    <div>
                      <p className="text-sm font-bold text-[#0B1739]">{inc.title_vi}</p>
                      <p className="mt-0.5 text-xs text-[#64748B]">{inc.summary_vi}</p>
                    </div>
                    <span className="shrink-0 text-xs font-semibold text-[#2563EB]">
                      Xem chi tiết →
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
    </div>
  );
}
