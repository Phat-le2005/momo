"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { StoreShell } from "@/components/StoreShell";
import { StripeTestCards } from "@/components/StripeTestCards";
import {
  type CartDTO,
  CommerceApiError,
  type CustomerIdentityDTO,
  type OrderDTO,
  type PaymentDTO,
  paymentCheckoutUrl,
  type PaymentMethodDTO,
  type PaymentContextDTO,
  commerceFetch,
  ensureCustomerBootstrap,
  getStoredCustomerToken,
  hostedPaymentReturnPath,
  mutationOutcomeUnknown,
  subscribeCustomerSession,
} from "@/lib/commerce-api";
import { formatVnd, orderStatusLabelVi, paymentStatusLabelVi } from "@/lib/commerce-utils";
import { phoneHint, validVietnamesePhone } from "@/lib/phone";

import { checkoutScope, clearPendingCheckout, getPendingCheckout, paymentAffordances, retainPendingCheckout, validQuantity } from "@/lib/user-workflow";


function CheckoutContent() {
  const searchParams = useSearchParams();
  const token = useSyncExternalStore(subscribeCustomerSession, getStoredCustomerToken, () => null);
  return <CheckoutWorkspace key={JSON.stringify([token, searchParams.toString()])}
    directVariantId={searchParams.get("variant_id")}
    directQty={Number(searchParams.get("qty") ?? "1")}
    liveSessionId={searchParams.get("live_session_id")}
    existingOrderId={searchParams.get("order_id")} />;
}

type CheckoutSnapshot = { order: OrderDTO; payment: PaymentDTO; idempotent_replay: boolean };
type CheckoutPrice = Omit<CartDTO, "cart_id">;
const checkoutEndpoint = "/api/v1/store/checkout";

function focusStripeCheckoutHeading(heading: HTMLHeadingElement | null) {
  heading?.focus();
}

function CheckoutWorkspace({ directVariantId, directQty, liveSessionId, existingOrderId }: {
  directVariantId: string | null;
  directQty: number;
  liveSessionId: string | null;
  existingOrderId: string | null;
}) {
  const [customer, setCustomer] = useState<CustomerIdentityDTO | null>(null);
  const [cart, setCart] = useState<CheckoutPrice | null>(null);
  const [recipientName, setRecipientName] = useState("");
  const [recipientPhone, setRecipientPhone] = useState("");
  const [phoneError, setPhoneError] = useState(false);
  const phoneInput = useRef<HTMLInputElement>(null);
  const [shippingAddress, setShippingAddress] = useState("");
  const [customerNote, setCustomerNote] = useState("");
  const [paymentContext, setPaymentContext] = useState<PaymentContextDTO>();
  const [paymentMethods, setPaymentMethods] = useState<PaymentMethodDTO[]>([]);
  const [selectedPaymentMethod, setSelectedPaymentMethod] = useState("");
  const selectedMethod = paymentMethods.find((method) =>
    method.available && method.id === selectedPaymentMethod,
  );
  const paymentMethod = selectedMethod?.id;
  const [scope, setScope] = useState<string | null>(null);
  const [pendingKey, setPendingKey] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [refresh, setRefresh] = useState(0);
  const [submitting, setSubmitting] = useState(false);
  const [paying, setPaying] = useState(false);
  const [paymentUncertain, setPaymentUncertain] = useState(false);
  const [createdOrder, setCreatedOrder] = useState<OrderDTO | null>(null);
  const [createdPayment, setCreatedPayment] = useState<PaymentDTO | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [payNotice, setPayNotice] = useState<string | null>(null);
  const busy = useRef(false);
  const invalidDirect = Boolean(directVariantId &&
    (!validQuantity(directQty) || directVariantId.length < 2 || directVariantId.length > 64 ||
      (liveSessionId && liveSessionId.length > 64)));

  useEffect(() => {
    const controller = new AbortController();
    async function init() {
      setLoading(true);
      setError(null);
      setCart(null);
      try {
        const { bootstrap, activeCustomer } = await ensureCustomerBootstrap({ existingOnly: existingOrderId !== null });
        const token = activeCustomer.session_token;
        const current = () => !controller.signal.aborted && getStoredCustomerToken() === token;
        if (!current()) return;
        const options = { customerToken: token, signal: controller.signal };
        setCustomer(activeCustomer);
        const available = bootstrap.payment_methods.filter((method) => method.available);
        setPaymentContext(bootstrap.payment_context);
        setPaymentMethods(available);
        setSelectedPaymentMethod((value) =>
          value ? (available.some((method) => method.id === value) ? value : "") : available[0]?.id ?? "",
        );
        if (existingOrderId !== null) {
          const detail = await commerceFetch<{ order: OrderDTO }>(
            "/api/v1/store/orders/" + encodeURIComponent(existingOrderId), options,
          );
          if (!current()) return;
          setCreatedOrder(detail.order);
          setCreatedPayment(detail.order.payment);
          if (detail.order.payment?.status !== "INITIATED") setPaymentUncertain(false);
          return;
        }

        const context = checkoutScope(activeCustomer, bootstrap.commerce_session.world_epoch);
        setScope(context);
        const savedKey = getPendingCheckout(context);
        setPendingKey(savedKey);
        if (savedKey) {
          try {
            const result = await commerceFetch<CheckoutSnapshot>(checkoutEndpoint + "/lookup", {
              ...options, headers: { "X-Idempotency-Key": savedKey },
            });
            if (!current()) return;
            window.history.replaceState(null, "", "/checkout?order_id=" + encodeURIComponent(result.order.id));
            clearPendingCheckout(context, savedKey);
            setPendingKey(null);
            setCreatedOrder(result.order);
            setCreatedPayment(result.payment);
          } catch (err) {
            if (current()) setError(err instanceof CommerceApiError && err.status === 404
              ? "Chưa thấy đơn đã ghi nhận. Yêu cầu trước vẫn có thể đang xử lý. Hãy kiểm tra lại trước khi đặt đơn khác."
              : "Chưa thể xác minh yêu cầu đặt hàng. Hãy kiểm tra lại.");
          }
          return;
        }
        if (invalidDirect) {
          setError("Phân loại hoặc số lượng mua nhanh không hợp lệ (1–50).");
          return;
        }
        const price = directVariantId
          ? await commerceFetch<CheckoutPrice>(checkoutEndpoint + "/quote", {
              ...options, method: "POST",
              body: JSON.stringify({ direct_items: [{
                variant_id: directVariantId, quantity: directQty, live_session_id: liveSessionId,
              }] }),
            })
          : await commerceFetch<CartDTO>("/api/v1/store/cart", options);
        if (current()) setCart(price);
      } catch (err) {
        if (!controller.signal.aborted) setError(err instanceof Error ? err.message : "Không tải được trang thanh toán");
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }
    void init();
    return () => controller.abort();
  }, [directVariantId, directQty, existingOrderId, invalidDirect, liveSessionId, refresh]);

  const canSubmit = !loading && !submitting && !!paymentMethod && !!scope && !!customer &&
    !pendingKey && !!cart?.items.length && !cart.voucher_error &&
    cart.items.every((line) => validQuantity(line.quantity, line.available_qty));
  const paymentView = createdOrder ? paymentAffordances(createdOrder, createdPayment) : null;
  const checkoutRedirect = createdPayment && paymentView?.canOpenCheckout && !paymentUncertain
    ? paymentCheckoutUrl(createdPayment) : null;
  const resumeHref = createdOrder && createdPayment
    ? hostedPaymentReturnPath(createdPayment.provider, createdOrder.id) : null;
  const localPaymentEnabled = paymentContext?.customer_test_controls === true &&
    paymentMethods.some((method) => method.id === "LOCAL_MOCK");

  async function handleCreateOrder(e: React.FormEvent) {
    e.preventDefault();
    if (!canSubmit || !cart || !scope || busy.current || !customer ||
      getStoredCustomerToken() !== customer.session_token) return;
    if (getPendingCheckout(scope)) {
      setRefresh((value) => value + 1);
      return;
    }
    const recipient = recipientName.trim();
    const phone = recipientPhone.trim();
    const address = shippingAddress.trim();
    if (!validVietnamesePhone(phone)) {
      setPhoneError(true);
      phoneInput.current?.focus();
      return;
    }
    if (recipient.length < 2 || address.length < 5) {
      setError("Kiểm tra họ tên và địa chỉ trước khi đặt hàng.");
      return;
    }

    busy.current = true;
    setSubmitting(true);
    setError(null);
    let key: string | null = null;
    const token = customer.session_token;
    try {
      key = retainPendingCheckout(scope);
      const result = await commerceFetch<CheckoutSnapshot>(checkoutEndpoint, {
        method: "POST",
        customerToken: token,
        headers: { "X-Idempotency-Key": key },
        body: JSON.stringify({
          recipient_name: recipient,
          recipient_phone: phone,
          shipping_address: address,
          customer_note: customerNote.trim(),
          voucher_code: cart.applied_voucher_code,
          payment_method: paymentMethod,
          expected_total_vnd: cart.total_vnd,
          ...(cart.cart_fingerprint && { expected_cart_fingerprint: cart.cart_fingerprint }),
          ...(directVariantId && { direct_items: [{
            variant_id: directVariantId, quantity: directQty, live_session_id: liveSessionId,
          }] }),
        }),
      });
      if (getStoredCustomerToken() !== token) return;
      const href = "/checkout?order_id=" + encodeURIComponent(result.order.id);
      const redirect = result.payment.provider !== "STRIPE_SANDBOX" &&
        paymentAffordances(result.order, result.payment).canOpenCheckout
        ? paymentCheckoutUrl(result.payment) : null;
      window.history.replaceState(null, "", href);
      clearPendingCheckout(scope, key);
      setCreatedOrder(result.order);
      setCreatedPayment(result.payment);
      if (redirect) window.location.assign(redirect);
    } catch (err) {
      if (getStoredCustomerToken() !== token) return;
      if (key && (mutationOutcomeUnknown(err) ||
        (err instanceof CommerceApiError && err.status === 409 && err.message.includes("CHECKOUT_IDEMPOTENCY_CONFLICT")))) {
        setPendingKey(key);
        setError("Chưa xác định kết quả đặt hàng. Hãy kiểm tra yêu cầu hiện tại, tránh tạo đơn trùng.");
      } else {
        if (key) clearPendingCheckout(scope, key);
        setCart(null);
        setError(err instanceof Error ? err.message : "Không thể tạo đơn hàng");
      }
    } finally {
      busy.current = false;
      setSubmitting(false);
    }
  }

  async function handleSimulateMockPayment(outcome: "SUCCEEDED" | "FAILED" | "PENDING" | "UNKNOWN") {
    if (!createdOrder || !customer || busy.current || paymentUncertain ||
      !localPaymentEnabled || !paymentView?.canSimulate) return;
    const token = customer.session_token;
    if (getStoredCustomerToken() !== token) return;
    busy.current = true;
    setPaying(true);
    setError(null);
    const path = "/api/v1/store/orders/" + encodeURIComponent(createdOrder.id);
    let acknowledged = false;
    try {
      const result = await commerceFetch<{ payment: PaymentDTO }>(path + "/mock-pay", {
        method: "POST", customerToken: token,
        body: JSON.stringify({ outcome, auto_sync_order: true }),
      });
      if (getStoredCustomerToken() !== token) return;
      acknowledged = true;
      setCreatedPayment(result.payment);
      setPayNotice("Kết quả thử nghiệm: " +
        paymentStatusLabelVi(result.payment.status, result.payment.provider, result.payment.credential_scope));
      const detail = await commerceFetch<{ order: OrderDTO }>(path, { customerToken: token });
      if (getStoredCustomerToken() !== token) return;
      setCreatedOrder(detail.order);
      setCreatedPayment(detail.order.payment);
    } catch (err) {
      if (getStoredCustomerToken() !== token) return;
      if (acknowledged || mutationOutcomeUnknown(err)) {
        setPaymentUncertain(true);
        setError(acknowledged
          ? "Đã nhận kết quả thử nghiệm. Chưa tải lại được trạng thái đơn."
          : "Chưa xác định kết quả thanh toán. Hãy đọc lại trạng thái đơn.");
      } else {
        setError(err instanceof Error ? err.message : "Lỗi xử lý thanh toán thử nghiệm");
      }
    } finally {
      busy.current = false;
      setPaying(false);
    }
  }

  if (!loading && createdOrder && createdPayment?.provider === "STRIPE_SANDBOX" && checkoutRedirect) {
    return (
      <StoreShell customerName={customer?.display_name}>
        <section className="fs-card mx-auto max-w-3xl" aria-labelledby="stripe-checkout-heading">
          <header className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3 border-b border-[var(--fs-line)] px-4 py-4 sm:px-6 sm:py-5">
            <div>
              <h1 id="stripe-checkout-heading" ref={focusStripeCheckoutHeading} tabIndex={-1}
                className="fs-heading scroll-mt-20">Thanh toán qua Stripe</h1>
              <p className="mt-1 text-sm text-[var(--fs-muted)]">Đơn hàng {createdOrder.order_code}</p>
            </div>
            <div>
              <p className="text-sm text-[var(--fs-muted)]">Tổng thanh toán</p>
              <p className="text-xl font-bold tabular-nums text-[var(--fs-ink)]">{formatVnd(createdOrder.total_vnd)}</p>
            </div>
          </header>

          <div className="px-4 py-5 sm:px-6"><StripeTestCards /></div>

          <footer className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--fs-line)] px-4 py-4 sm:px-6">
            <Link href={"/orders?order_id=" + encodeURIComponent(createdOrder.id)} className="fs-quiet-link">
              Xem đơn hàng
            </Link>
            <a href={checkoutRedirect}
              className="inline-flex min-h-11 items-center justify-center rounded-lg bg-[var(--fs-action)] px-4 text-center text-sm font-bold text-white hover:bg-[#a91a3d]">
              Mở trang thanh toán Stripe
            </a>
          </footer>
        </section>
      </StoreShell>
    );
  }

  return (
    <StoreShell customerName={customer?.display_name}>
      <h1 className="fs-heading mb-4">Thanh toán đơn hàng</h1>

      {error && (
        <div role="alert" className="mb-4 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-semibold text-rose-800">
          {error}
        </div>
      )}

      {(error || pendingKey || createdOrder) && (
        <button type="button" disabled={loading || paying || submitting} onClick={() => setRefresh(value => value + 1)}
          className="mb-4 rounded-xl border px-3 py-2 text-xs font-bold disabled:opacity-50">
          {pendingKey ? "Kiểm tra yêu cầu đặt hàng" : "Đọc lại trạng thái"}
        </button>
      )}
      {loading ? <p role="status" className="py-4 text-sm">Đang đọc dữ liệu thanh toán…</p> : createdOrder && createdPayment ? (
        <div className="mx-auto max-w-2xl space-y-4 rounded-2xl border border-slate-200 bg-white p-5">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
            <div>
              <p className="text-xs font-semibold text-slate-500">Mã đơn hàng</p>
              <p className="text-lg font-black text-slate-900">{createdOrder.order_code}</p>
            </div>
            <div className="text-right">
              <p className="text-xs text-slate-500">Tổng thanh toán xác thực</p>
              <p className="text-xl font-black text-[var(--fs-action)]">
                {formatVnd(createdOrder.total_vnd)}
              </p>
            </div>
          </div>

          <div className="grid gap-2 rounded-xl bg-slate-50 p-3 text-xs sm:grid-cols-2">
            <div>
              <span className="text-slate-500">Trạng thái đơn hàng: </span>
              <strong className="text-slate-900">{orderStatusLabelVi(createdOrder.status)}</strong>
            </div>
            <div>
              <span className="text-slate-500">Trạng thái thanh toán: </span>
              <strong className="text-slate-900">
                {paymentView?.uncertain ? "Chưa xác định · cần đối soát"
                  : paymentView?.awaitingSync ? "Đã ghi nhận thanh toán · đang đồng bộ đơn"
                  : paymentStatusLabelVi(createdPayment.status, createdPayment.provider, createdPayment.credential_scope)}
              </strong>
            </div>
            <div>
              <span className="text-slate-500">Mã giao dịch </span>
              <code className="break-all font-mono text-[11px]">{createdPayment.provider_ref}</code>
            </div>
            <div>
              <span className="text-slate-500">Đồng bộ đơn: </span>
              <strong>{createdPayment.is_synced_to_order ? "Đã đồng bộ" : "Đang chờ worker"}</strong>
            </div>
          </div>

          {payNotice && (
            <div role="status" className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-xs font-semibold text-slate-800">
              {payNotice}
            </div>
          )}

          {checkoutRedirect && (
            <a href={checkoutRedirect}
              className="inline-block rounded-xl bg-blue-700 px-4 py-2 text-xs font-bold text-white">
              Mở phiên thanh toán hiện tại
            </a>
          )}
          {resumeHref && createdOrder.status === "PENDING_PAYMENT" && (
            <Link href={resumeHref} className="block text-xs font-bold text-blue-700">Xem trạng thái thanh toán →</Link>
          )}

          {localPaymentEnabled && paymentView?.canSimulate && !paymentUncertain && (
            <div className="rounded-2xl border border-amber-200 bg-amber-50/70 p-4">
              <p className="text-xs font-extrabold text-amber-900">
                Cổng Thanh Toán Thử Nghiệm (LOCAL_MOCK — Không phải tiền thật hay VNPAY)
              </p>
              <p className="mt-1 text-[11px] text-amber-800">
                Chọn kết quả callback mô phỏng từ cổng thanh toán để kiểm chứng luồng nghiệp vụ thực tế:
              </p>
              <div className="mt-3 flex flex-wrap gap-2">
                <button
                  type="button"
                  disabled={paying}
                  onClick={() => void handleSimulateMockPayment("SUCCEEDED")}
                  className="rounded-xl bg-[var(--fs-action)] px-4 py-2 text-xs font-extrabold text-white hover:bg-[#e02047] disabled:bg-slate-300"
                >
                  ✓ Thanh toán thành công (SUCCEEDED)
                </button>
                <button
                  type="button"
                  disabled={paying}
                  onClick={() => void handleSimulateMockPayment("PENDING")}
                  className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-bold text-slate-700"
                >
                  Chờ xử lý (PENDING)
                </button>
                <button
                  type="button"
                  disabled={paying}
                  onClick={() => void handleSimulateMockPayment("FAILED")}
                  className="rounded-xl border border-rose-300 bg-white px-3 py-2 text-xs font-bold text-rose-700"
                >
                  Thất bại (FAILED)
                </button>
                <button
                  type="button"
                  disabled={paying}
                  onClick={() => void handleSimulateMockPayment("UNKNOWN")}
                  className="rounded-xl border border-amber-400 bg-white px-3 py-2 text-xs font-bold text-amber-800"
                >
                  Timeout (UNKNOWN)
                </button>
              </div>
            </div>
          )}

          <div className="flex justify-between pt-2">
            <Link href="/" className="text-xs font-semibold text-slate-600 hover:underline">
              ← Tiếp tục mua sắm
            </Link>
            <Link
              href={"/orders?order_id=" + encodeURIComponent(createdOrder.id)}
              className="rounded-xl bg-[#161823] px-4 py-2 text-xs font-bold text-white"
            >
              Xem lịch sử đơn hàng →
            </Link>
          </div>
        </div>
      ) : existingOrderId !== null || pendingKey ? (
        <Link href="/orders" className="text-sm font-bold text-blue-700">Mở lịch sử đơn hàng</Link>
      ) : (
        <form onSubmit={handleCreateOrder} className="fs-order-grid">
          <div className="fs-card fs-checkout-form space-y-4 p-5">
            <h2 className="text-base font-bold text-slate-900">Thông tin nhận hàng</h2>
            {customer && (
              <button type="button" className="text-xs font-bold text-blue-700" onClick={() => {
                setRecipientName(customer.display_name);
                setRecipientPhone(customer.phone);
                setPhoneError(Boolean(customer.phone) && !validVietnamesePhone(customer.phone));
                setShippingAddress(customer.default_address);
              }}>
                Dùng thông tin trong hồ sơ{customer.is_test_identity ? " (khách thử nghiệm)" : ""}
              </button>
            )}
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="block text-xs font-semibold text-slate-700">
                Họ tên người nhận
                <input
                  required
                  minLength={2} maxLength={120}
                  value={recipientName}
                  onChange={(e) => setRecipientName(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm outline-none focus:border-[#fe2c55]"
                />
              </label>
              <div className="text-xs text-slate-700">
                <label htmlFor="checkout-phone" className="block font-semibold">Số điện thoại</label>
                <input
                  id="checkout-phone"
                  ref={phoneInput}
                  required
                  type="tel" autoComplete="tel" maxLength={32}
                  value={recipientPhone}
                  onChange={(e) => {
                    setRecipientPhone(e.target.value);
                    setPhoneError(false);
                  }}
                  onBlur={() => setPhoneError(Boolean(recipientPhone) && !validVietnamesePhone(recipientPhone))}
                  aria-invalid={phoneError}
                  aria-describedby={phoneError ? "checkout-phone-error" : undefined}
                  placeholder="090 123 4567"
                  className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm outline-none focus:border-[#fe2c55]"
                />
                {phoneError && <span id="checkout-phone-error" className="mt-1 block font-normal text-rose-700">{phoneHint}</span>}
              </div>
            </div>
            <label className="block text-xs font-semibold text-slate-700">
              Địa chỉ giao hàng
              <input
                required
                  minLength={5} maxLength={300}
                  value={shippingAddress}
                onChange={(e) => setShippingAddress(e.target.value)}
                className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm outline-none focus:border-[#fe2c55]"
              />
            </label>
            <label className="block text-xs font-semibold text-slate-700">
              Ghi chú giao hàng (tùy chọn)
              <input
                maxLength={500}
                value={customerNote}
                onChange={(e) => setCustomerNote(e.target.value)}
                placeholder="VD: Giao giờ hành chính"
                className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm outline-none focus:border-[#fe2c55]"
              />
            </label>

            <div className="border-t border-slate-100 pt-4">
              <h2 className="text-base font-bold text-slate-900">Phương thức thanh toán</h2>
              {paymentMethods.length === 0 ? (
                <div role="status" className="mt-2.5 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950">
                  <p>Cửa hàng chưa có phương thức thanh toán khả dụng. Giỏ hàng của bạn vẫn được giữ.</p>
                  <Link href="/cart" className="mt-2 inline-block font-semibold underline">Quay về giỏ hàng</Link>
                </div>
              ) : (
                <fieldset className="mt-2.5 space-y-2">
                  <legend className="sr-only">Chọn phương thức thanh toán</legend>
                  {paymentMethods.map((method) => (
                    <label
                      key={method.id}
                      className={`flex cursor-pointer items-center gap-3 rounded-xl border p-3 ${paymentMethod === method.id
                        ? "border-[var(--fs-action)] bg-rose-50/50" : "border-slate-200 bg-white hover:border-slate-400"}`}
                    >
                      <input type="radio" name="pm" checked={paymentMethod === method.id} onChange={() => setSelectedPaymentMethod(method.id)} />
                      <span>
                        <strong className="block text-sm">{method.label_vi}</strong>
                        <span className="text-xs text-slate-600">
                          {method.is_mock ? "Phòng thử nghiệm nội bộ" : "Mở trang thanh toán của nhà cung cấp"}
                        </span>
                      </span>
                    </label>
                  ))}
                </fieldset>
              )}
              {selectedMethod?.test_payment && (
                <p className="mt-3 text-xs text-slate-600">Giao dịch kiểm thử. Không sử dụng tiền thật.</p>
              )}
              {paymentContext?.profile === "SHARED_TEST" && (
                <p className="mt-1 text-xs text-slate-600">Môi trường thử nghiệm dùng chung. Kết quả chỉ áp dụng cho đơn thử nghiệm này.</p>
              )}
            </div>
          </div>

          <aside className="fs-card fs-order-summary space-y-3 p-5">
            <h2 className="text-base font-bold text-slate-900">Tóm tắt đơn hàng</h2>
            {liveSessionId && <p className="text-xs text-slate-600">Mua từ phiên LIVE</p>}
            {cart?.voucher_error && <p role="alert" className="text-xs text-rose-700">{cart.voucher_error}</p>}
            {cart ? (
              <div className="space-y-2 text-xs">
                {cart.items.map((it) => (
                  <div key={it.variant_id} className="flex justify-between gap-2">
                    <span className="line-clamp-1 text-slate-700">
                      {it.product_title} × {it.quantity}
                    </span>
                    <span className="shrink-0 font-semibold">{formatVnd(it.line_total_vnd)}</span>
                  </div>
                ))}
                {cart.items.length === 0 && <p>Giỏ hàng đang trống.</p>}
                <div className="space-y-1.5 border-t border-slate-200 pt-2">
                  <div className="flex justify-between text-slate-600">
                    <span>Tạm tính</span>
                    <span>{formatVnd(cart.subtotal_vnd)}</span>
                  </div>
                  <div className="flex justify-between text-emerald-700">
                    <span>Giảm giá</span>
                    <span>−{formatVnd(cart.discount_vnd)}</span>
                  </div>
                  <div className="flex justify-between text-slate-600">
                    <span>Vận chuyển</span>
                    <span>{formatVnd(cart.shipping_fee_vnd)}</span>
                  </div>
                  <div className="flex justify-between border-t border-slate-200 pt-2 text-base font-black text-slate-900">
                    <span>Tổng cộng</span>
                    <span className="text-[var(--fs-action)]">{formatVnd(cart.total_vnd)}</span>
                  </div>
                </div>
              </div>
            ) : null}

            <button
              type="submit"
              disabled={!canSubmit}
              className="w-full rounded-xl bg-[var(--fs-action)] py-3 text-sm font-extrabold text-white hover:bg-[#e02047] disabled:bg-slate-300"
            >
              {submitting ? "Đang tạo đơn..." : paymentContext?.profile === "PRODUCT_TEST" ? "Tiếp tục thanh toán" : "Đặt hàng ngay"}
            </button>
          </aside>
        </form>
      )}
    </StoreShell>
  );
}

export default function CheckoutPage() {
  return (
    <Suspense fallback={<div className="p-8 text-center text-sm">Đang tải trang thanh toán...</div>}>
      <CheckoutContent />
    </Suspense>
  );
}
