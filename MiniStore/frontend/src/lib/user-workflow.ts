import type { OrderDTO, PaymentDTO } from "./commerce-api";

export function validQuantity(quantity: number, available = 50): boolean {
  return Number.isSafeInteger(quantity) && quantity >= 1 && quantity <= Math.min(50, available);
}

type PaymentView = Pick<PaymentDTO,
  "status" | "provider" | "credential_scope" | "hosted_create_state" |
  "reconciliation_required" | "refundable_remaining_vnd">;

export function paymentAffordances(
  order: Pick<OrderDTO, "status"> & Partial<Pick<OrderDTO, "payment_status" | "reconciliation_status">>,
  payment?: PaymentView | null,
) {
  const status = payment?.status;
  const provider = payment?.provider;
  const hosted = provider === "STRIPE_SANDBOX" || provider === "ZALOPAY_SANDBOX";
  const shared = payment?.credential_scope === "SHARED_SANDBOX";
  const pendingOrder = order.status === "PENDING_PAYMENT";
  const paid = status === "SUCCEEDED" || status === "PARTIALLY_REFUNDED" || status === "REFUNDED";
  const created = payment?.hosted_create_state;
  const creating = created === "IN_FLIGHT" || created === "UNKNOWN";
  const conflicting = Boolean(order.payment_status && order.payment_status !== status);
  const uncertain = !status || !provider || conflicting || status === "UNKNOWN" ||
    !!payment?.reconciliation_required || order.reconciliation_status === "RECONCILIATION_REQUIRED" ||
    creating || (order.status === "CANCELLED" && paid);
  const awaitingSync = !uncertain && pendingOrder && status === "SUCCEEDED";
  const payable = !uncertain && pendingOrder && (status === "INITIATED" || status === "PENDING");
  const canDispatchIntent = hosted && created === "INTENT" && status === "INITIATED" &&
    !uncertain && (!shared || provider === "ZALOPAY_SANDBOX");
  const canReplayStripe = provider === "STRIPE_SANDBOX" && !shared && creating &&
    (status === "INITIATED" || status === "PENDING" || status === "UNKNOWN");
  const canResumeSameAttempt = pendingOrder && !conflicting && !paid && (canDispatchIntent || canReplayStripe);
  return {
    uncertain,
    awaitingSync,
    canSimulate: payable && status === "INITIATED" && provider === "LOCAL_MOCK",
    canOpenCheckout: payable && (hosted || (status === "INITIATED" && provider === "VNPAY_SANDBOX")),
    canResumeSameAttempt,
    canCancel: !uncertain && pendingOrder && (status === "INITIATED" || status === "FAILED") &&
      !hosted && (provider === "LOCAL_MOCK" || provider === "VNPAY_SANDBOX"),
    canRequestRefund: !uncertain && !shared && (status === "SUCCEEDED" || status === "PARTIALLY_REFUNDED") &&
      (payment?.refundable_remaining_vnd ?? 0) > 0,
    shouldReadAgain: pendingOrder && !["FAILED", "REFUNDED", "PARTIALLY_REFUNDED"].includes(status ?? ""),
  };
}

export function checkoutScope(customer: {
  id: string; merchant_id: string; commerce_session_id: string;
}, epoch: number): string {
  return [customer.merchant_id, customer.commerce_session_id, epoch, customer.id].join(":");
}

const checkoutPrefix = "finshop:pending-checkout:";

/** Persist only the exact lookup key within this browser tab and customer scope. */
export function getPendingCheckout(scope: string): string | null {
  return window.sessionStorage.getItem(checkoutPrefix + scope);
}

export function retainPendingCheckout(scope: string): string {
  const existing = getPendingCheckout(scope);
  if (existing) return existing;
  const bytes = window.crypto.getRandomValues(new Uint8Array(16));
  const key = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
  window.sessionStorage.setItem(checkoutPrefix + scope, key);
  return key;
}

export function clearPendingCheckout(scope: string, key: string): void {
  if (getPendingCheckout(scope) === key) window.sessionStorage.removeItem(checkoutPrefix + scope);
}
