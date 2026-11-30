"use client";

import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { commerceFetch, paymentCheckoutUrl, type PaymentDTO } from "@/lib/commerce-api";
import { paymentStatusLabelVi, orderStatusLabelVi } from "@/lib/commerce-utils";

type HostedStatus = { order_status: string; payment: PaymentDTO };

function ReturnContent() {
  const { provider } = useParams<{ provider: string }>();
  const orderId = useSearchParams().get("order_id");
  const expectedProvider =
    provider === "stripe" ? "STRIPE_SANDBOX" : provider === "zalopay" ? "ZALOPAY_SANDBOX" : null;
  const path = orderId && expectedProvider
    ? `/api/v1/store/orders/${encodeURIComponent(orderId)}/hosted-payment`
    : null;
  const [details, setDetails] = useState<HostedStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [resuming, setResuming] = useState(false);

  useEffect(() => {
    if (!path) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll(endpoint: string, remaining: number) {
      try {
        const result = await commerceFetch<HostedStatus>(endpoint, { merchantToken: null });
        if (stopped) return;
        if (result.payment.provider !== expectedProvider) {
          setError("Đường dẫn không khớp với nhà cung cấp của đơn hàng.");
          return;
        }
        setDetails(result);
        setError(null);
        if (remaining > 0 && result.order_status === "PENDING_PAYMENT") {
          timer = setTimeout(() => void poll(endpoint, remaining - 1), 3000);
        }
      } catch {
        if (!stopped) setError("Không thể đọc trạng thái. Hãy mở bằng phiên mua hàng ban đầu.");
      }
    }
    void poll(path, 19);
    return () => { stopped = true; clearTimeout(timer); };
  }, [path, expectedProvider]);

  async function resume() {
    if (!path || resuming) return;
    setResuming(true);
    try {
      const result = await commerceFetch<HostedStatus>(`${path}/resume`, {
        method: "POST",
        merchantToken: null,
      });
      if (result.payment.provider !== expectedProvider) return;
      setDetails(result);
      setError(null);
      const redirect = paymentCheckoutUrl(result.payment);
      if (redirect) window.location.assign(redirect);
    } catch {
      setError("Chưa thể tiếp tục. Hãy kiểm tra lại đơn hàng sau.");
    } finally {
      setResuming(false);
    }
  }

  const payable = details?.order_status === "PENDING_PAYMENT" &&
    details.payment.status !== "SUCCEEDED";
  const createState = details?.payment.hosted_create_state;
  const shared = details?.payment.credential_scope === "SHARED_SANDBOX";
  const redirect = details ? paymentCheckoutUrl(details.payment) : null;
  const canResume = payable && (createState === "INTENT" ||
    (provider === "stripe" && (createState === "UNKNOWN" || createState === "IN_FLIGHT")));

  return (
    <main className="mx-auto max-w-xl space-y-5 px-6 py-12 text-slate-900">
      <h1 className="text-2xl font-black">Trạng thái thanh toán Sandbox</h1>
      <p className="text-sm text-slate-600">
        {shared
          ? "ZaloPay Shared Sandbox · chỉ dùng thẻ test. FinShop đối soát qua Query. Callback không được hỗ trợ."
          : "FinShop chỉ xác nhận thanh toán khi có bằng chứng đã kiểm chứng từ nhà cung cấp."}
      </p>
      {(!path || error) && <p role="alert">{error ?? "Thiếu thông tin đơn hàng Sandbox."}</p>}
      {details && (
        <div aria-live="polite" className="space-y-2 rounded-xl border border-slate-200 p-4">
          <p>Thanh toán · {paymentStatusLabelVi(details.payment.status, details.payment.provider, details.payment.credential_scope)}</p>
          {shared && <p>Đơn thử nghiệm · không có thẩm quyền tài chính Owned Sandbox.</p>}
          {shared && details.payment.query_next_attempt_at && (
            <p>Truy vấn từ {new Date(details.payment.query_next_attempt_at).toLocaleString("vi-VN")}</p>
          )}
          <p>Đơn hàng · {orderStatusLabelVi(details.order_status)}</p>
          {details.payment.reconciliation_required && <p>Cần đối soát trước khi xử lý tiếp.</p>}
        </div>
      )}
      {payable && redirect && <a href={redirect}>Mở phiên thanh toán</a>}
      {canResume && (
        <button type="button" className="rounded-lg bg-slate-900 px-4 py-2 text-white" onClick={() => void resume()} disabled={resuming}>
          Tiếp tục phiên hiện tại
        </button>
      )}
      <div><Link href="/orders" className="text-blue-700 underline">Xem đơn hàng</Link></div>
    </main>
  );
}

export default function HostedPaymentReturn() {
  return <Suspense fallback={<p>Đang đọc trạng thái thanh toán…</p>}><ReturnContent /></Suspense>;
}
