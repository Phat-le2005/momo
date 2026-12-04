"use client";

import Link from "next/link";
import { StoreShell } from "@/components/StoreShell";
import { StripeTestCards } from "@/components/StripeTestCards";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { CommerceApiError, commerceFetch, getStoredCustomerToken, paymentCheckoutUrl, subscribeCustomerSession, type PaymentDTO } from "@/lib/commerce-api";
import { paymentStatusLabelVi, orderStatusLabelVi } from "@/lib/commerce-utils";

import { paymentAffordances } from "@/lib/user-workflow";

type HostedStatus = { order_status: string; payment: PaymentDTO };

function ReturnContent() {
  const token = useSyncExternalStore(subscribeCustomerSession, getStoredCustomerToken, () => null);
  const { provider } = useParams<{ provider: string }>();
  const orderId = useSearchParams().get("order_id");
  const expectedProvider =
    provider === "stripe" ? "STRIPE_SANDBOX" : provider === "zalopay" ? "ZALOPAY_SANDBOX" : null;
  const path = orderId && expectedProvider
    ? `/api/v1/store/orders/${encodeURIComponent(orderId)}/hosted-payment`
    : null;

  return <HostedStatusPanel key={JSON.stringify([path, token])}
    path={path} expectedProvider={expectedProvider} token={token} />;
}

function HostedStatusPanel({ path, expectedProvider, token }: {
  path: string | null; expectedProvider: string | null; token: string | null;
}) {
  const [details, setDetails] = useState<HostedStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [resuming, setResuming] = useState(false);
  const [expired, setExpired] = useState(false);
  const [lastRead, setLastRead] = useState<Date | null>(null);
  const [refresh, setRefresh] = useState(0);
  const requestEpoch = useRef(0);
  const resumeLock = useRef(false);

  useEffect(() => {
    if (!path || !token) return;
    const controller = new AbortController();
    const epoch = ++requestEpoch.current;
    const current = () => !controller.signal.aborted && epoch === requestEpoch.current &&
      getStoredCustomerToken() === token;
    const deadline = Date.now() + 60_000;
    let timer: ReturnType<typeof setTimeout>;
    async function poll(endpoint: string) {
      try {
        const result = await commerceFetch<HostedStatus>(endpoint, {
          customerToken: token, signal: AbortSignal.any([controller.signal, AbortSignal.timeout(8_000)]),
        });
        if (!current()) return;
        if (result.payment.provider !== expectedProvider) {
          setDetails(null);
          setError("Đường dẫn không khớp với nhà cung cấp của đơn hàng.");
          return;
        }
        setDetails(result);
        setLastRead(new Date());
        setError(null);
        if (!paymentAffordances({ status: result.order_status }, result.payment).shouldReadAgain) return;
      } catch (err) {
        if (!current()) return;
        const denied = err instanceof CommerceApiError && [401, 403, 404].includes(err.status ?? 0);
        if (denied) {
          setDetails(null);
          setError("Hãy mở bằng phiên mua hàng ban đầu.");
          return;
        }
        setError("Tạm thời chưa đọc được trạng thái. Hệ thống sẽ đọc lại.");
      }
      if (Date.now() + 3000 < deadline) timer = setTimeout(() => void poll(endpoint), 3000);
      else setExpired(true);
    }
    void poll(path);
    return () => { controller.abort(); clearTimeout(timer); };
  }, [path, expectedProvider, token, refresh]);

  const view = details ? paymentAffordances({ status: details.order_status }, details.payment) : null;
  const canResume = !error && !expired && !!view?.canResumeSameAttempt;
  async function resume() {
    if (!path || !token || getStoredCustomerToken() !== token || resumeLock.current || !canResume) return;
    resumeLock.current = true;
    const epoch = ++requestEpoch.current;
    setResuming(true);
    try {
      const result = await commerceFetch<HostedStatus>(path + "/resume", { method: "POST", customerToken: token });
      if (epoch !== requestEpoch.current || getStoredCustomerToken() !== token) return;
      if (result.payment.provider !== expectedProvider) return;
      setDetails(result);
      setLastRead(new Date());
      setError(null);
      const next = paymentAffordances({ status: result.order_status }, result.payment);
      const redirect = next.canOpenCheckout ? paymentCheckoutUrl(result.payment) : null;
      if (redirect) window.location.assign(redirect);
      else if (next.shouldReadAgain) setRefresh((value) => value + 1);
    } catch {
      if (epoch === requestEpoch.current && getStoredCustomerToken() === token) {
        setError("Chưa xác định kết quả tiếp tục phiên. Hãy đọc lại trạng thái đơn.");
      }
    } finally {
      resumeLock.current = false;
      setResuming(false);
    }
  }

  const shared = details?.payment.credential_scope === "SHARED_SANDBOX";
  const redirect = details && view?.canOpenCheckout && !error && !expired
    ? paymentCheckoutUrl(details.payment) : null;
  const showStripeTestCards = details?.payment.provider === "STRIPE_SANDBOX" && (Boolean(redirect) || canResume);

  return (
    <StoreShell>
    <section className="fs-card fs-payment-card space-y-4">
      <h1 className="fs-heading">Trạng thái thanh toán</h1>
      <p className="text-sm text-slate-600">
        {shared
          ? "Đơn trình diễn. FinShop chỉ cập nhật kết quả sau khi đối chiếu với ZaloPay."
          : "FinShop xác nhận thanh toán sau khi kiểm tra kết quả từ nhà cung cấp."}
      </p>
      {!showStripeTestCards && <p className="text-xs text-slate-600">Giao dịch kiểm thử. Không sử dụng tiền thật.</p>}
      {(!path || !token || error) && <p role="alert">{error ?? (token
        ? "Thiếu thông tin để đọc trạng thái đơn hàng." : "Hãy mở bằng phiên mua hàng ban đầu.")}</p>}
      {path && token && !details && !error && <p role="status">Đang đọc trạng thái…</p>}
      {expired && <p role="status">Đã hết thời gian chờ. Chưa thể kết luận giao dịch thất bại.</p>}
      {lastRead && <p className="text-xs text-slate-600">Đọc gần nhất: {lastRead.toLocaleTimeString("vi-VN")}</p>}
      {path && token && <button type="button" disabled={resuming} className="text-blue-700 underline"
        onClick={() => {
          setExpired(false);
          setRefresh((value) => value + 1);
        }}>Đọc lại thanh toán</button>}
      {details && (
        <div aria-live="polite" className="space-y-2 rounded-xl border border-slate-200 p-4">
          <p>Thanh toán · {view?.uncertain ? "Chưa xác định · cần đối soát"
            : view?.awaitingSync ? "Đã ghi nhận · đang đồng bộ đơn"
            : paymentStatusLabelVi(details.payment.status, details.payment.provider, details.payment.credential_scope)}</p>
          {shared && details.payment.query_next_attempt_at && (
            <p>Đối soát từ {new Date(details.payment.query_next_attempt_at).toLocaleString("vi-VN")}</p>
          )}
          <p>Đơn hàng · {orderStatusLabelVi(details.order_status)}</p>
          {details.payment.reconciliation_required && <p>Cần đối soát trước khi xử lý tiếp.</p>}
        </div>
      )}
      {showStripeTestCards && <StripeTestCards />}
      {redirect && <a href={redirect}>Mở phiên thanh toán</a>}
      {canResume && (
        <button type="button" className="rounded-lg bg-[var(--fs-action)] px-4 py-2 font-semibold text-white" onClick={() => void resume()} disabled={resuming}>
          Tiếp tục phiên hiện tại
        </button>
      )}
      <div><Link href="/orders" className="fs-quiet-link">Xem đơn hàng</Link></div>
    </section>
    </StoreShell>
  );
}

export default function HostedPaymentReturn() {
  return <Suspense fallback={<p>Đang đọc trạng thái thanh toán…</p>}><ReturnContent /></Suspense>;
}
