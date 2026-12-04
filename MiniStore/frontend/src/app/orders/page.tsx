"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { StoreShell } from "@/components/StoreShell";
import { StoreDialog } from "@/components/StoreDialog";
import {
  CommerceApiError,
  type ComplaintDTO,
  type CustomerIdentityDTO,
  type RefundRequestDTO,
  type OrderDTO,
  VNPAY_SANDBOX_STOREFRONT,
  hostedPaymentReturnPath,
  commerceFetch,
  ensureCustomerBootstrap,
  getStoredCustomerToken,
  mutationOutcomeUnknown,
  subscribeCustomerSession,
} from "@/lib/commerce-api";
import {
  formatVnd,
  orderStatusLabelVi,
  paymentProviderLabelVi,
  paymentStatusLabelVi,
  reconciliationLabelVi,
} from "@/lib/commerce-utils";

import { paymentAffordances } from "@/lib/user-workflow";


export default function OrdersPage() {
  return <Suspense fallback={<p>Đang đọc lịch sử đơn hàng…</p>}><OrdersContent /></Suspense>;
}

function OrdersContent() {
  const token = useSyncExternalStore(subscribeCustomerSession, getStoredCustomerToken, () => null);
  const orderId = useSearchParams().get("order_id");
  return <OrdersWorkspace key={token ?? "guest"} orderId={orderId} />;
}

type OrderDetail = {
  order: OrderDTO;
  timeline: { event_id: string; event_type: string; occurred_at: string }[];
  complaints: ComplaintDTO[];
  refund_requests: RefundRequestDTO[];
};

const orderPath = "/api/v1/store/orders";
const timelineLabels: Record<string, string> = {
  ORDER_CREATED: "Đã đặt đơn",
  PAYMENT_INITIATED: "Khởi tạo giao dịch",
  PAYMENT_CONFIRMED: "Đã ghi nhận thanh toán",
  ORDER_CONFIRMED: "Đơn được xác nhận",
  ORDER_CANCELLED: "Đơn đã hủy",
  ORDER_SHIPPED: "Đơn đã gửi giao",
  ORDER_DELIVERED: "Đơn đã giao",
  COMPLAINT_CREATED: "Tiếp nhận khiếu nại",
  REFUND_REQUESTED: "Tiếp nhận yêu cầu hoàn tiền",
};
const supportLabels: Record<string, string> = {
  OPEN: "Đang xem xét", REQUESTED: "Đã tiếp nhận yêu cầu", UNDER_REVIEW: "Đang xem xét",
  IN_REVIEW: "Đang xem xét", RESPONDED: "Đã phản hồi", RESOLVED: "Đã xử lý",
  CLOSED: "Đã đóng", APPROVED: "Yêu cầu đã được duyệt", REJECTED: "Yêu cầu bị từ chối",
};

function OrdersWorkspace({ orderId }: { orderId: string | null }) {
  const [customer, setCustomer] = useState<CustomerIdentityDTO | null>(null);
  const [orders, setOrders] = useState<OrderDTO[] | null>(null);
  const [loadError, setLoadError] = useState("");
  const [detail, setDetail] = useState<OrderDetail | null>(null);
  const [detailError, setDetailError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [activeComplaintOrder, setActiveComplaintOrder] = useState<string | null>(null);
  const [complaintText, setComplaintText] = useState("");
  const [supplementId, setSupplementId] = useState<string | null>(null);
  const [receiptRef, setReceiptRef] = useState("");
  const [activeRefundOrder, setActiveRefundOrder] = useState<OrderDTO | null>(null);
  const [refundAmount, setRefundAmount] = useState("");
  const [refundReason, setRefundReason] = useState("");
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const lock = useRef(false);
  const complaintOrder = detail && detail.order.id === activeComplaintOrder
    ? detail.order : orders?.find(order => order.id === activeComplaintOrder);
  const transactionRef = complaintOrder?.payment?.provider_txn_no;

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const { activeCustomer } = await ensureCustomerBootstrap({ existingOnly: orderId !== null });
        const customerToken = activeCustomer.session_token;
        if (controller.signal.aborted || getStoredCustomerToken() !== customerToken) return;
        const list = await commerceFetch<OrderDTO[]>(orderPath, { customerToken, signal: controller.signal });
        if (controller.signal.aborted || getStoredCustomerToken() !== customerToken) return;
        setCustomer(activeCustomer);
        setOrders(list);
        setLoadError("");
      } catch (err) {
        if (!controller.signal.aborted) setLoadError(err instanceof Error ? err.message : "Không tải được đơn hàng");
      }
    }
    void load();
    return () => controller.abort();
  }, [orderId, refresh]);

  useEffect(() => {
    if (!orderId || !customer) return;
    const customerToken = customer.session_token;
    const controller = new AbortController();
    void commerceFetch<OrderDetail>(orderPath + "/" + encodeURIComponent(orderId), {
      customerToken, signal: controller.signal,
    }).then((data) => {
      if (!controller.signal.aborted && getStoredCustomerToken() === customerToken) {
        setDetail(data);
        setDetailError("");
      }
    }).catch((err: Error) => {
      if (!controller.signal.aborted && getStoredCustomerToken() === customerToken) {
        setDetail(null);
        setDetailError(err.message);
      }
    });
    return () => controller.abort();
  }, [customer, orderId, refresh]);

  function showDetail(id: string) {
    if (id !== orderId) {
      setDetail(null);
      setDetailError("");
      window.history.replaceState(null, "", "/orders?order_id=" + encodeURIComponent(id));
      return;
    }
    setRefresh((value) => value + 1);
  }

  async function runMutation(
    id: string, action: string, endpoint: string, body: object | undefined,
    onConfirmed: (result: { id?: string }) => string,
  ) {
    const customerToken = customer?.session_token;
    if (!customer || !customerToken || getStoredCustomerToken() !== customerToken || lock.current) return;
    const key = ["finshop:support-pending", customer.commerce_session_id, customer.id, id, action].join(":");
    if (window.sessionStorage.getItem(key)) {
      if (orderId !== id || detail?.order.id !== id) {
        showDetail(id);
        setMessage("Hãy kiểm tra hồ sơ của đơn trước khi thực hiện thêm yêu cầu.");
        return;
      }
      if (!window.confirm("Yêu cầu trước chưa xác định kết quả. Sau khi kiểm tra hồ sơ, bạn có muốn gửi một yêu cầu mới?")) return;
    }
    lock.current = true;
    setPending(true);
    setMessage(null);
    window.sessionStorage.setItem(key, "1");
    try {
      const result = await commerceFetch<{ id?: string }>(endpoint, {
        method: "POST", customerToken, ...(body && { body: JSON.stringify(body) }),
      });
      window.sessionStorage.removeItem(key);
      if (getStoredCustomerToken() !== customerToken) return;
      setMessage(onConfirmed(result));
      showDetail(id);
    } catch (err) {
      if (getStoredCustomerToken() !== customerToken) return;
      if (mutationOutcomeUnknown(err)) {
        setMessage("Chưa xác định kết quả gửi. Hãy kiểm tra hồ sơ vừa tải lại trước khi tạo yêu cầu mới.");
        showDetail(id);
      } else {
        window.sessionStorage.removeItem(key);
        setMessage(err instanceof Error ? err.message : "Yêu cầu đã bị từ chối.");
        if (err instanceof CommerceApiError && err.status === 409) showDetail(id);
      }
    } finally {
      lock.current = false;
      setPending(false);
    }
  }

  function handleCancel(order: OrderDTO) {
    if (lock.current || !paymentAffordances(order, order.payment).canCancel ||
      !window.confirm("Hủy đơn " + order.order_code + " và trả lại phần hàng đang giữ?")) return;
    void runMutation(order.id, "cancel", orderPath + "/" + encodeURIComponent(order.id) + "/cancel", undefined,
      () => "Đã hủy đơn " + order.order_code + ".");
  }

  function handleSubmitComplaint(e: React.FormEvent) {
    e.preventDefault();
    if (!activeComplaintOrder || (supplementId ? !receiptRef.trim() : complaintText.trim().length < 5)) return;
    const endpoint = orderPath + "/" + encodeURIComponent(activeComplaintOrder) + "/complaints";
    void runMutation(activeComplaintOrder, supplementId ? "reference:" + supplementId : "complaint",
      supplementId ? endpoint + "/" + encodeURIComponent(supplementId) + "/transaction-reference" : endpoint,
      supplementId ? { reference: receiptRef.trim() }
        : { category: "PAYMENT_OR_ORDER", description: complaintText.trim(), claimed_receipt_ref: receiptRef.trim() || null },
      (result) => {
        const message = supplementId ? "Đã bổ sung mã cho hồ sơ " + supplementId + "."
          : "Đã gửi khiếu nại " + (result.id ?? "") + ". Bạn có thể xem phản hồi trong chi tiết đơn hàng.";
        setSupplementId(null);
        setActiveComplaintOrder(null);
        setComplaintText("");
        setReceiptRef("");
        return message;
      });
  }

  function handleSubmitRefund(e: React.FormEvent) {
    e.preventDefault();
    if (!activeRefundOrder) return;
    const amount = Number(refundAmount);
    const remaining = activeRefundOrder.payment?.refundable_remaining_vnd ?? 0;
    if (!Number.isSafeInteger(amount) || amount < 1 || amount > remaining || refundReason.trim().length < 3) {
      setMessage("Kiểm tra số tiền nguyên VND còn có thể yêu cầu và lý do hoàn.");
      return;
    }
    void runMutation(activeRefundOrder.id, "refund",
      orderPath + "/" + encodeURIComponent(activeRefundOrder.id) + "/refund-requests",
      { requested_amount_vnd: amount, reason: refundReason.trim() }, (result) => {
        setActiveRefundOrder(null);
        setRefundAmount("");
        setRefundReason("");
        return "Đã tiếp nhận yêu cầu hoàn tiền " + (result.id ?? "") + " để xem xét.";
      });
  }

  return (
    <StoreShell customerName={customer?.display_name}>
      <h1 className="fs-heading mb-4">Lịch sử đơn hàng</h1>

      {message && (
        <div className="mb-4 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs font-semibold text-slate-800 shadow-2xs">
          {message}
        </div>
      )}

      {(loadError || detailError && !orders?.some((order) => order.id === orderId)) && (
        <div role="alert" className="mb-3 text-sm text-rose-700">{loadError || detailError}{" "}
          <button className="underline" onClick={() => setRefresh(value => value + 1)}>Tải lại đơn hàng</button>
        </div>
      )}
      {!orders && !loadError ? (
        <div className="h-48 animate-pulse rounded-2xl bg-slate-200" />
      ) : !orders ? null : orders.length === 0 && !orderId ? (
        <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-500">
          Bạn chưa có đơn hàng nào.{" "}
          <Link href="/" className="font-bold text-[var(--fs-action)] hover:underline">
            Mua sắm ngay →
          </Link>
        </div>
      ) : (
        <div className="space-y-4">
          {orderId && detail?.order.id !== orderId && !orders.some((order) => order.id === orderId) && !detailError && (
            <p role="status">Đang đọc đơn được chọn…</p>
          )}
          {(detail?.order.id === orderId && !orders.some((order) => order.id === orderId) ? [detail.order, ...orders] : orders).map((listedOrder) => {
            const ord = detail?.order.id === listedOrder.id ? detail.order : listedOrder;
            const view = paymentAffordances(ord, ord.payment);
            return (
            <article
              key={ord.id}
              className="fs-card p-4"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
                <div>
                  <span className="text-sm font-black text-slate-900">{ord.order_code}</span>
                  <span className="ml-2 text-xs text-slate-500">
                    {new Date(ord.created_at).toLocaleString("vi-VN")}
                  </span>
                </div>
                <div className="flex flex-wrap gap-1.5 text-[11px] font-bold">
                  <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-slate-800">
                    Đơn hàng: {orderStatusLabelVi(ord.status)}
                  </span>
                  <span className="rounded-full bg-rose-50 px-2.5 py-0.5 text-[var(--fs-action)]">
                    Thanh toán: {view.uncertain ? "Chưa xác định · cần đối soát"
                      : view.awaitingSync ? "Đã ghi nhận · đang đồng bộ đơn"
                      : paymentStatusLabelVi(ord.payment_status, ord.payment?.provider, ord.payment?.credential_scope)}
                  </span>
                  {reconciliationLabelVi(ord.reconciliation_status) && (
                    <span className="rounded-full bg-amber-100 px-2.5 py-0.5 text-amber-900">
                      {reconciliationLabelVi(ord.reconciliation_status)}
                    </span>
                  )}
                </div>
              </div>

              {ord.reconciliation_status === "RECONCILIATION_REQUIRED" && ord.reconciliation_reason && (
                <div className="mt-2.5 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] font-semibold text-amber-900">
                  Cần đối soát: {ord.reconciliation_reason}
                </div>
              )}

              <div className="mt-3 space-y-2">
                {ord.items.map((it) => (
                  <div key={it.id} className="flex items-center justify-between gap-3 text-xs">
                    <div className="flex items-center gap-2.5">
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img
                        src={it.image_url_snapshot || "/products/fash-tshirt.jpg"}
                        alt={it.product_title_snapshot}
                        className="h-12 w-12 rounded-lg bg-slate-50 object-cover"
                      />
                      <div>
                        <p className="font-bold text-slate-900">{it.product_title_snapshot}</p>
                        <p className="text-slate-500">
                          {it.variant_title_snapshot} × {it.quantity}
                        </p>
                      </div>
                    </div>
                    <span className="font-bold text-slate-900">{formatVnd(it.line_total_vnd)}</span>
                  </div>
                ))}
              </div>

              <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-3">
                <div className="text-sm">
                  Tổng tiền:{" "}
                  <strong className="text-base font-black text-[var(--fs-action)]">
                    {formatVnd(ord.total_vnd)}
                  </strong>
                </div>
                <div className="flex flex-wrap gap-2">
                  <button type="button" onClick={() => showDetail(ord.id)}
                    className="rounded-xl border border-slate-300 px-3 py-1.5 text-xs font-semibold">
                  {ord.id === orderId ? "Cập nhật chi tiết" : "Xem chi tiết đơn"}
                  </button>
                  {view.canSimulate || view.canOpenCheckout || view.canResumeSameAttempt ? (
                    <Link href={hostedPaymentReturnPath(ord.payment?.provider ?? "", ord.id) ??
                        "/checkout?order_id=" + encodeURIComponent(ord.id)}
                      className="rounded-xl bg-[var(--fs-action)] px-3 py-1.5 text-xs font-bold text-white">
                      {view.canSimulate ? "Mở thanh toán thử nghiệm" : "Xem thanh toán"}
                    </Link>
                  ) : null}
                  {view.canCancel && (
                    <button type="button" disabled={pending} onClick={() => handleCancel(ord)}
                      className="rounded-xl border border-slate-300 px-3 py-1.5 text-xs font-semibold">Hủy đơn</button>
                  )}
                  {!VNPAY_SANDBOX_STOREFRONT && view.canRequestRefund && ord.payment && (
                    <button type="button" disabled={pending} onClick={() => {
                      setActiveRefundOrder(ord);
                      setRefundAmount(String(ord.payment?.refundable_remaining_vnd ?? ""));
                    }} className="rounded-xl border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs font-bold text-amber-900">
                      Yêu cầu hoàn tiền
                    </button>
                  )}
                  {!VNPAY_SANDBOX_STOREFRONT && (
                    <button
                      type="button"
                      disabled={pending}
                      onClick={() => { setReceiptRef(""); setSupplementId(null); setActiveComplaintOrder(ord.id); }}
                      className="rounded-xl border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700"
                    >
                      Gửi khiếu nại
                    </button>
                  )}
                </div>
              </div>

              {ord.id === orderId && (
                <section className="mt-3 space-y-3 rounded-xl bg-slate-50 p-3 text-xs" aria-label="Chi tiết đơn hàng">
                  {detailError ? <p role="alert">{detailError}</p> : detail?.order.id !== ord.id ? (
                    <p role="status">Đang đọc chi tiết đơn…</p>
                  ) : <>
                    <p>Giao cho {detail.order.recipient_name} · {detail.order.shipping_address}</p>
                    {detail.order.payment?.provider_txn_no && <p className="break-all">
                      Mã giao dịch từ {paymentProviderLabelVi(detail.order.payment.provider)}{" "}
                      <strong className="select-all font-mono">{detail.order.payment.provider_txn_no}</strong>
                    </p>}
                    {detail.order.payment && <p>Đã hoàn theo nguồn: {formatVnd(detail.order.payment.refunded_amount_vnd)}
                      {" · "}Còn có thể yêu cầu: {formatVnd(detail.order.payment.refundable_remaining_vnd)}</p>}
                    <h3 className="font-bold">Lịch sử đơn</h3>
                    {detail.timeline.length ? <ul className="space-y-1">
                      {detail.timeline.slice(-8).map((entry) => <li key={entry.event_id}>
                        {new Date(entry.occurred_at).toLocaleString("vi-VN")} · {timelineLabels[entry.event_type] ?? "Cửa hàng cập nhật trạng thái"}
                      </li>)}
                    </ul> : <p>Chưa có cập nhật.</p>}
                    <h3 className="font-bold">Khiếu nại</h3>
                    {detail.complaints.length ? <ul className="space-y-2">
                      {detail.complaints.map((item) => <li key={item.id} className="border-t pt-2">
                        <p><strong>{item.id}</strong> · {supportLabels[item.status] ?? item.status} · Lời khai (CLAIM)</p>
                        <p>{item.description}</p>
                        {item.claimed_receipt_ref && <p>Mã đã khai: {item.claimed_receipt_ref}</p>}
                        {item.merchant_response && <p>Phản hồi của người bán: {item.merchant_response}</p>}
                        {item.status === "OPEN" && item.category === "PAYMENT_OR_ORDER" && !VNPAY_SANDBOX_STOREFRONT &&
                          detail.order.payment?.provider === "LOCAL_MOCK" && (
                          <button type="button" disabled={pending} className="font-bold text-blue-700" onClick={() => {
                            setReceiptRef("");
                            setSupplementId(item.id);
                            setActiveComplaintOrder(ord.id);
                          }}>Bổ sung mã cho {item.id}</button>
                        )}
                      </li>)}
                    </ul> : <p>Chưa có khiếu nại.</p>}
                    <h3 className="font-bold">Yêu cầu hoàn tiền</h3>
                    {detail.refund_requests.length ? <ul className="space-y-2">
                      {detail.refund_requests.map((item) => <li key={item.id} className="border-t pt-2">
                        <p><strong>{item.id}</strong> · {supportLabels[item.status] ?? item.status} · {formatVnd(item.requested_amount_vnd)}</p>
                        <p>{item.reason}</p>
                        {item.merchant_note && <p>Phản hồi của người bán: {item.merchant_note}</p>}
                      </li>)}
                    </ul> : <p>Chưa có yêu cầu hoàn tiền.</p>}
                  </>}
                </section>
              )}
            </article>
            );
          })}
        </div>
      )}

      {/* Complaint Modal */}
      {activeComplaintOrder && (
        <StoreDialog label="Khiếu nại đơn hàng" onClose={() => setActiveComplaintOrder(null)}>
          <form
            onSubmit={handleSubmitComplaint}
            className="space-y-3"
          >
            <h2 className="text-base font-extrabold">{supplementId ? "Bổ sung mã giao dịch" : "Gửi khiếu nại đơn hàng"}</h2>
            {complaintOrder && <p className="text-sm text-slate-600">Đơn {complaintOrder.order_code} · {formatVnd(complaintOrder.total_vnd)}</p>}
            {!supplementId && <label className="block text-sm font-semibold">
              Mô tả vấn đề
              <textarea
                required
                minLength={5} maxLength={2000}
                rows={3}
                value={complaintText}
                onChange={(e) => setComplaintText(e.target.value)}
                placeholder="Ví dụ: Tôi đã thanh toán nhưng đơn vẫn đang chờ xác nhận."
                className="mt-1 w-full rounded-xl border border-slate-300 p-2.5 text-sm font-normal"
              />
            </label>}
            <div>
              <label className="block text-sm font-semibold">
                {supplementId ? "Mã giao dịch" : "Mã giao dịch (không bắt buộc)"}
                <input
                  required={Boolean(supplementId)}
                  maxLength={128}
                  value={receiptRef}
                  onChange={(e) => setReceiptRef(e.target.value)}
                  aria-describedby="complaint-reference-help"
                  placeholder="Nhập mã nếu bạn có"
                  className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm font-normal"
                />
              </label>
              <p id="complaint-reference-help" className="mt-1 text-xs text-slate-600">
                {supplementId ? "Tìm mã trong biên lai hoặc thông báo thanh toán."
                  : "Nếu có biên lai hoặc thông báo thanh toán, bạn có thể lấy mã ở đó. Bạn vẫn gửi được khiếu nại khi chưa có mã."}
              </p>
              {transactionRef && <button type="button" className="mt-1 text-xs font-bold text-blue-700 hover:underline"
                onClick={() => setReceiptRef(transactionRef)}>Dùng mã giao dịch của đơn này</button>}
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setActiveComplaintOrder(null)}
                className="rounded-xl border border-slate-300 px-4 py-2 text-xs font-semibold"
              >
                Đóng
              </button>
              <button
                type="submit"
                disabled={pending}
                className="rounded-xl bg-[var(--fs-action)] px-4 py-2 text-xs font-bold text-white"
              >
                {supplementId ? "Lưu mã giao dịch" : "Gửi khiếu nại"}
              </button>
            </div>
          </form>
        </StoreDialog>
      )}

      {/* Refund Request Modal */}
      {activeRefundOrder && (
        <StoreDialog label="Yêu cầu hoàn tiền" onClose={() => setActiveRefundOrder(null)}>
          <form
            onSubmit={handleSubmitRefund}
            className="space-y-3"
          >
            <h2 className="text-sm font-extrabold">
              Yêu cầu hoàn tiền ({activeRefundOrder.order_code})
            </h2>
            <p className="text-xs text-slate-600">
              Số dư có thể hoàn tối đa:{" "}
              <strong>
                {formatVnd(
                  activeRefundOrder.payment?.refundable_remaining_vnd ??
                    0,
                )}
              </strong>
            </p>
            <input
              type="number"
              required
              min={1} step={1} max={activeRefundOrder.payment?.refundable_remaining_vnd ?? 0}
              value={refundAmount}
              onChange={(e) => setRefundAmount(e.target.value)}
              aria-label="Số tiền yêu cầu hoàn (VND)" placeholder="Số tiền yêu cầu hoàn (VND)"
              className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs outline-none"
            />
            <input
              required
              minLength={3} maxLength={500}
              value={refundReason}
              onChange={(e) => setRefundReason(e.target.value)}
              aria-label="Lý do hoàn tiền" placeholder="Lý do hoàn tiền..."
              className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs outline-none"
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setActiveRefundOrder(null)}
                className="rounded-xl border border-slate-300 px-4 py-2 text-xs font-semibold"
              >
                Đóng
              </button>
              <button
                type="submit"
                disabled={pending}
                className="rounded-xl bg-[var(--fs-action)] px-4 py-2 text-xs font-bold text-white"
              >
                Gửi yêu cầu hoàn tiền
              </button>
            </div>
          </form>
        </StoreDialog>
      )}
    </StoreShell>
  );
}
