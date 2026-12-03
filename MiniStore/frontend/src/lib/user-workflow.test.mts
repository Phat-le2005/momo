import assert from "node:assert/strict";
import { test } from "node:test";
import { checkoutScope, paymentAffordances, validQuantity } from "./user-workflow.ts";
import { CommerceApiError, commerceFetch, ensureCustomerBootstrap, mutationOutcomeUnknown } from "./commerce-api.ts";
import { paymentStatusLabelVi } from "./commerce-utils.ts";

const pending = { status: "PENDING_PAYMENT" };
const payment = (status: string, provider = "LOCAL_MOCK") => ({
  status, provider, reconciliation_required: false, refundable_remaining_vnd: 1000,
});

test("unresolved or conflicting payments have no pay or cancel action", () => {
  for (const view of [
    paymentAffordances(pending, payment("UNKNOWN")),
    paymentAffordances(pending, null),
    paymentAffordances({ ...pending, payment_status: "PENDING" }, payment("SUCCEEDED")),
    paymentAffordances(pending, { ...payment("INITIATED"), reconciliation_required: true }),
  ]) {
    assert.ok(view.uncertain);
    assert.equal(view.canOpenCheckout || view.canSimulate || view.canCancel || view.canRequestRefund, false);
  }
});

test("separate order, payment and refund transitions", () => {
  assert.ok(paymentAffordances(pending, payment("INITIATED")).canCancel);
  assert.ok(paymentAffordances(pending, payment("INITIATED")).canSimulate);
  assert.equal(paymentAffordances(pending, payment("PENDING")).canCancel, false);
  assert.equal(paymentAffordances(pending, payment("FAILED")).canSimulate, false);
  const waiting = paymentAffordances(pending, payment("SUCCEEDED"));
  assert.ok(waiting.awaitingSync);
  assert.equal(waiting.canCancel || waiting.canSimulate, false);
  assert.equal(paymentAffordances({ status: "CANCELLED" }, payment("SUCCEEDED")).uncertain, true);
  assert.ok(paymentAffordances({ status: "CONFIRMED" }, payment("PARTIALLY_REFUNDED")).canRequestRefund);
  assert.equal(paymentAffordances({ status: "CONFIRMED" }, payment("REFUNDED")).canRequestRefund, false);
});

test("Shared ZaloPay can dispatch the initial intent but cannot retry a dispatched create", () => {
  const intent = {
    ...payment("INITIATED", "ZALOPAY_SANDBOX"),
    credential_scope: "SHARED_SANDBOX",
    hosted_create_state: "INTENT",
  };
  assert.equal(paymentAffordances(pending, intent).canResumeSameAttempt, true);
  for (const dispatched of [
    { ...intent, status: "UNKNOWN", hosted_create_state: "UNKNOWN" },
    { ...intent, status: "UNKNOWN", hosted_create_state: "IN_FLIGHT" },
    { ...intent, hosted_create_state: "IN_FLIGHT" },
    { ...intent, status: "PENDING", hosted_create_state: "BOUND" },
  ]) {
    assert.equal(paymentAffordances(pending, dispatched).canResumeSameAttempt, false);
  }
  assert.equal(paymentAffordances(pending, { ...intent, status: "UNKNOWN" }).canResumeSameAttempt, false);
  assert.equal(paymentAffordances(pending, { ...intent, reconciliation_required: true }).canResumeSameAttempt, false);
  assert.equal(paymentAffordances({ ...pending, payment_status: "PENDING" }, intent).canResumeSameAttempt, false);
  assert.equal(paymentAffordances({ status: "CANCELLED" }, intent).canResumeSameAttempt, false);
  assert.equal(paymentAffordances(pending, { ...intent, provider: "STRIPE_SANDBOX" }).canResumeSameAttempt, false);
  assert.equal(paymentAffordances({ status: "CONFIRMED" }, {
    ...intent, status: "SUCCEEDED", hosted_create_state: "BOUND",
  }).canRequestRefund, false);
});

test("recover the same Stripe create attempt, with conservative Shared Sandbox scope", () => {
  const stripe = { ...payment("UNKNOWN", "STRIPE_SANDBOX"), hosted_create_state: "UNKNOWN" };
  assert.ok(paymentAffordances(pending, stripe).canResumeSameAttempt);
  assert.equal(paymentAffordances(pending, stripe).canOpenCheckout, false);
  const shared = { ...stripe, provider: "ZALOPAY_SANDBOX", credential_scope: "SHARED_SANDBOX" };
  assert.equal(paymentAffordances(pending, shared).canResumeSameAttempt, false);
  assert.equal(paymentAffordances({ status: "CONFIRMED" }, { ...shared, status: "SUCCEEDED" }).canRequestRefund, false);
  assert.match(paymentStatusLabelVi("SUCCEEDED", "VNPAY_SANDBOX"), /VNPAY Sandbox/);
  assert.doesNotMatch(paymentStatusLabelVi("SUCCEEDED"), /MOCK/);
  assert.match(paymentStatusLabelVi("SUCCEEDED", "ZALOPAY_SANDBOX", "SHARED_SANDBOX"), /Query/);
});

test("only safe quantities and exact customer/world scope", () => {
  for (const bad of [0, -1, 1.5, 51, Infinity, NaN]) assert.equal(validQuantity(bad), false);
  assert.ok(validQuantity(2, 2));
  assert.equal(validQuantity(3, 2), false);
  const id = { id: "customer-A", commerce_session_id: "world", merchant_id: "shop" };
  assert.notEqual(checkoutScope(id, 1), checkoutScope(id, 2));
  assert.notEqual(checkoutScope(id, 1), checkoutScope({ ...id, id: "customer-B" }, 1));
});

test("bootstrap shares one guest request and keeps an existing token on a 503", async (context) => {
  const values = new Map<string, string>();
  const browser = Object.assign(new EventTarget(), { localStorage: {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => values.set(key, value),
  } });
  context.mock.method(globalThis, "fetch", async (url: string) => {
    if (url.endsWith("/bootstrap")) return Response.json({ commerce_session: { world_epoch: 1 } });
    if (url.endsWith("/customers/guest")) return Response.json({ session_token: "test-guest" });
    if (url.endsWith("/customers/me")) return Response.json(
      { error: { code: "INTERNAL_ERROR", message: "detail must not be shown" } }, { status: 503 },
    );
    throw new Error("Unexpected endpoint");
  });
  Object.defineProperty(globalThis, "window", { configurable: true, value: browser });
  try {
    const first = ensureCustomerBootstrap();
    const second = ensureCustomerBootstrap();
    assert.equal(first, second);
    assert.equal((await first).activeCustomer.session_token, "test-guest");
    await assert.rejects(ensureCustomerBootstrap(), (error) =>
      error instanceof CommerceApiError && error.status === 503 && error.code === "INTERNAL_ERROR" &&
      mutationOutcomeUnknown(error) && !error.message.includes("detail must not be shown"),
    );
    assert.equal([...values.values()][0], "test-guest");
    const mock = (globalThis.fetch as unknown as { mock: { calls: { arguments: unknown[] }[] } }).mock;
    assert.equal(mock.calls.filter(call => String(call.arguments[0]).endsWith("/customers/guest")).length, 1);
  } finally {
    Reflect.deleteProperty(globalThis, "window");
  }
});

test("a lost response keeps mutation outcome unknown", async (context) => {
  context.mock.method(globalThis, "fetch", async () => { throw new TypeError("connection lost"); });
  await assert.rejects(commerceFetch("/api/v1/store/checkout", { method: "POST" }), (error) =>
    error instanceof CommerceApiError && error.code === "NETWORK_ERROR" && mutationOutcomeUnknown(error),
  );
});
