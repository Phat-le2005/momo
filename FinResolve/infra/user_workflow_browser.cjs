/* Runs only in the disposable UW01 Compose network. The only stub is the hosted
 * payment read in J04. Checkout faults abort a response after the real server commits. */
const { chromium, request } = require("playwright");
const { strict: assert } = require("node:assert");
const { randomUUID } = require("node:crypto");

const SHOP = "http://commerce-web:3100";
const STORE = "http://commerce-api:8100/api/v1/store";
const MERCHANT = "http://commerce-api:8100/api/v1/merchant";
const WEB = "http://web:3000";
const FIN_API = "http://api:8000/api/v1";
const FIN = FIN_API + "/experience";
const custKey = "finshop_customer_token_v2";
const address = {
  recipient_name: "Synthetic UW01 customer",
  recipient_phone: "0900000024",
  shipping_address: "UW01 synthetic delivery only",
  payment_method: "LOCAL_MOCK",
};
const approvedHosts = new Set(["commerce-web", "commerce-api", "web", "api"]);
const failures = [];
let browser;
let api;
let currentController;
let knownCommerceCase;

async function call(method, url, headers, data, wanted) {
  const response = await api.fetch(url, { method, headers, ...(data !== undefined && { data }) });
  if (wanted !== undefined) {
    assert.equal(response.status(), wanted, method + " " + new URL(url).pathname);
    if (!response.ok()) return;
  }
  assert.ok(response.ok(), method + " " + new URL(url).pathname + " HTTP " + response.status());
  return response.json();
}

async function pageFor() {
  const context = await browser.newContext();
  await context.route("**/*", route => {
    const { hostname, protocol } = new URL(route.request().url());
    if ((protocol === "http:" || protocol === "https:") && !approvedHosts.has(hostname)) {
      return route.abort("blockedbyclient");
    }
    return route.fallback();
  });
  const page = await context.newPage();
  page.setDefaultTimeout(12000);
  page.on("dialog", (dialog) => void dialog.accept());
  return page;
}

const customerHeaders = (token) => ({ "X-Customer-Token": token });
const merchantHeaders = (token) => ({ "X-Merchant-Token": token });
const demoHeaders = (token) => ({ "X-Demo-Session": token });

async function newCustomer(page) {
  await page.goto(SHOP + "/profile");
  await page.waitForFunction(key => !!localStorage.getItem(key), custKey);
  const token = await page.evaluate(key => localStorage.getItem(key), custKey);
  const me = await call("GET", STORE + "/customers/me", customerHeaders(token));
  return { token, id: me.id };
}

async function addCart(token, variant, qty = 1) {
  return call("POST", STORE + "/cart/items", customerHeaders(token), { variant_id: variant, quantity: qty });
}

async function makeOrder(token, item, outcome, auto = false) {
  const body = { ...address, direct_items: [{ variant_id: item, quantity: 1 }], idempotency_key: randomUUID() };
  const { order, payment } = await call("POST", STORE + "/checkout", customerHeaders(token), body, 201);
  if (outcome) {
    await call("POST", STORE + "/orders/" + order.id + "/mock-pay", customerHeaders(token), {
      outcome, auto_sync_order: auto,
    });
  }
  return { order, payment };
}

async function sourceDetail(token, id) {
  return call("GET", STORE + "/orders/" + id, customerHeaders(token));
}
async function syntheticVariant(min = 1) {
  const catalog = await call("GET", STORE + "/products");
  const product = catalog.find(row => row.variants.some(v => v.available_qty >= min && v.is_active));
  assert.ok(product, "fixture needs stock");
  return { product, variant: product.variants.find(v => v.available_qty >= min && v.is_active) };
}

async function fillCheckout(page) {
  await page.getByLabel("Họ tên người nhận").fill(address.recipient_name);
  await page.getByLabel("Số điện thoại").fill(address.recipient_phone);
  await page.getByLabel("Địa chỉ giao hàng").fill(address.shipping_address);
}

async function expiresAfterCommit(page) {
  const commits = [];
  await page.route("**/api/v1/store/checkout", async route => {
    if (route.request().method() !== "POST") return route.fallback();
    const response = await route.fetch();
    if (!response.ok()) return route.fulfill({ response });
    const data = await response.json();
    commits.push({ order: data.order.id, payment: data.payment.id,
      key: route.request().headers()["x-idempotency-key"],
      body: route.request().postDataJSON(), live: route.request().postDataJSON().direct_items?.[0]?.live_session_id,
      amount: data.order.total_vnd });
    return route.abort("connectionreset");
  });
  return commits;
}

async function journey(id, action) {
  const page = await pageFor();
  const readErrors = [];
  const browserErrors = [];
  page.on("pageerror", error => { browserErrors.push(String(error.message).slice(0, 160)); });
  page.on("requestfailed", request => {
    if (request.url().includes("/api/v1/")) {
      browserErrors.push(new URL(request.url()).pathname + ": " + request.failure()?.errorText);
    }
  });
  page.on("response", response => {
    if (response.status() >= 400 && response.url().includes("/api/v1/")) {
      readErrors.push([response.status(), new URL(response.url()).pathname]);
    }
  });
  try {
    const result = await action(page);
    console.log(JSON.stringify({ journey: id, ...result }));
    return result;
  } catch (error) {
    failures.push(id);
    const message = String(error.message).replace(/uw01-[a-f0-9]+-[a-f0-9]+/gi, "[fixture]");
    console.log(JSON.stringify({ journey: id, status: "FAIL",
      error: message.split("\n").slice(0, 9).join(" ").slice(0, 900),
      path: new URL(page.url()).pathname, caseQuery: new URL(page.url()).searchParams.get("case"), recentErrors: readErrors.slice(-8), browserErrors: browserErrors.slice(-8) }));
  } finally {
    await page.context().close();
  }
}

async function sessionProof(page) {
  let guestPosts = 0;
  await page.route("**/api/v1/store/customers/guest", async route => { guestPosts++; await route.fallback(); });
  const customer = await newCustomer(page);
  assert.equal(guestPosts, 1);
  const { variant } = await syntheticVariant(2);
  const { order } = await makeOrder(customer.token, variant.id);
  const original = await addCart(customer.token, variant.id);
  for (const fault of ["503", "network"]) {
    const intercept = route => fault === "503"
      ? route.fulfill({ status: 503, contentType: "application/json",
          headers: { "access-control-allow-origin": SHOP, "access-control-allow-credentials": "true" },
          body: '{"error":{"code":"INTERNAL_ERROR"}}' })
      : route.abort("connectionreset");
    await page.route("**/api/v1/store/customers/me", intercept);
    await page.goto(SHOP + "/cart");
    await page.getByRole("button", { name: "Tải lại giỏ" }).waitFor();
    assert.equal(await page.getByText("Giỏ hàng đang trống.").count(), 0);
    assert.equal(await page.evaluate(key => localStorage.getItem(key), custKey), customer.token);
    await page.unroute("**/api/v1/store/customers/me", intercept);
    await page.getByRole("button", { name: "Tải lại giỏ" }).click();
    await page.getByRole("link", { name: "Tiến hành thanh toán" }).waitFor();
  }
  const cart = await call("GET", STORE + "/cart", customerHeaders(customer.token));
  assert.equal(cart.cart_id, original.cart_id);
  assert.equal((await sourceDetail(customer.token, order.id)).order.id, order.id);
  assert.equal(guestPosts, 1);
  const old = await page.context().newPage();
  let releaseOld;
  const held = new Promise(resolve => { releaseOld = resolve; });
  let startedOld;
  const started = new Promise(resolve => { startedOld = resolve; });
  await old.route("**/api/v1/store/cart", async route => {
    if (route.request().method() !== "GET" || route.request().headers()["x-customer-token"] !== customer.token) return route.fallback();
    const response = await route.fetch();
    startedOld();
    await held;
    await route.fulfill({ response }).catch(() => undefined);
  });
  await old.goto(SHOP + "/cart");
  await Promise.race([started, new Promise((_, reject) => {
    const timeout = setTimeout(() => reject(new Error("Old cart request did not start")), 8000);
    void started.then(() => clearTimeout(timeout));
  })]);
  await page.goto(SHOP + "/profile");
  await page.getByRole("button", { name: "Đăng xuất & Tạo phiên mới" }).click();
  await page.waitForFunction(({ key, previous }) => {
    const token = localStorage.getItem(key);
    return token && token !== previous;
  }, { key: custKey, previous: customer.token });
  const token = await page.evaluate(key => localStorage.getItem(key), custKey);
  releaseOld();
  await old.getByText("Giỏ hàng đang trống.", { exact: true }).waitFor();
  await old.close();
  await page.goto(SHOP + "/orders");
  await page.getByText("Bạn chưa có đơn hàng nào.", { exact: false }).waitFor();
  await call("GET", STORE + "/orders/" + order.id, customerHeaders(token), undefined, 404);
  await call("GET", STORE + "/customers/me", customerHeaders(customer.token), undefined, 401);
  assert.equal(guestPosts, 2);
  return { status: "PASS", transientGuestPosts: 0, newGuestPosts: 1,
    cart: original.cart_id, order: order.id, sameCustomer: true, foreignOrderStatus: 404, staleCartHidden: true };
}

async function cartProof(page) {
  const customer = await newCustomer(page);
  const catalog = await call("GET", STORE + "/products");
  const selected = catalog.flatMap(product => product.variants.map(variant => ({ product, variant })))
    .filter(({ variant }) => variant.is_active && variant.available_qty >= 4)
    .sort((a, b) => b.variant.price_vnd - a.variant.price_vnd)[0];
  assert.ok(selected);
  await page.goto(SHOP + "/products/" + selected.product.id);
  await page.getByRole("button").filter({ hasText: selected.variant.title }).first().click();
  await page.getByRole("button", { name: "Thêm vào giỏ" }).click();
  await page.getByText("Đã thêm sản phẩm vào giỏ hàng!").waitFor();
  await page.goto(SHOP + "/cart");
  const increase = page.getByRole("button", { name: "Tăng số lượng" });
  const patch = page.waitForResponse(response => response.request().method() === "PATCH" && response.url().includes("/cart/items/"));
  await increase.evaluate(node => { node.click(); node.click(); });
  await patch;
  const cart = await call("GET", STORE + "/cart", customerHeaders(customer.token));
  assert.equal(cart.items[0].quantity, 2);
  const voucher = page.getByRole("button", { name: "FINSHOP30K", exact: true });
  await voucher.click();
  await page.getByText("Đang áp dụng:", { exact: false }).waitFor();
  const quote = await call("GET", STORE + "/cart", customerHeaders(customer.token));
  assert.ok(quote.discount_vnd > 0);
  await page.getByRole("link", { name: "Tiến hành thanh toán" }).click();
  await fillCheckout(page);
  const commits = await expiresAfterCommit(page);
  const place = page.getByRole("button", { name: "Đặt hàng ngay" });
  await place.evaluate(node => { node.click(); node.click(); });
  await page.getByRole("button", { name: "Kiểm tra yêu cầu đặt hàng" }).waitFor();
  assert.equal(commits.length, 1);
  assert.equal(commits[0].body.expected_total_vnd, quote.total_vnd);
  assert.equal(commits[0].body.expected_cart_fingerprint, quote.cart_fingerprint);
  await page.reload();
  await page.waitForURL(SHOP + "/checkout?order_id=" + commits[0].order);
  await page.getByText("Mã đơn hàng", { exact: true }).waitFor();
  const source = await sourceDetail(customer.token, commits[0].order);
  const list = await call("GET", STORE + "/orders", customerHeaders(customer.token));
  assert.deepEqual(list.map(row => row.id), [source.order.id]);
  assert.equal(source.order.payment.id, commits[0].payment);
  assert.equal(source.order.total_vnd, quote.total_vnd);
  assert.equal((await call("GET", STORE + "/cart", customerHeaders(customer.token))).items.length, 0);
  const replay = await call("GET", STORE + "/checkout/lookup", {
    ...customerHeaders(customer.token), "X-Idempotency-Key": commits[0].key,
  });
  assert.equal(replay.order.id, source.order.id);
  return { status: "PASS", order: source.order.id, payment: commits[0].payment,
    orders: list.length, postDispatches: commits.length, amount: quote.total_vnd,
    voucherDiscount: quote.discount_vnd, sameOrderOnLookup: true };
}

async function liveProof(page) {
  const customer = await newCustomer(page);
  const live = await call("GET", STORE + "/live");
  const pinned = live.pinned_product;
  assert.ok(pinned.available_qty > 1);
  const catalog = await call("GET", STORE + "/products");
  const separate = catalog.flatMap(row => row.variants).find(v => v.id !== pinned.variant_id && v.available_qty > 3);
  const cart = await addCart(customer.token, separate.id);
  await page.goto(SHOP + "/live");
  await page.getByRole("button", { name: "Mua ngay", exact: true }).first().click();
  await page.getByRole("button", { name: "Xem giá và tiếp tục" }).click();
  await page.waitForURL(url => url.pathname === "/checkout" && url.searchParams.get("live_session_id") === live.id);
  await fillCheckout(page);
  const place = page.getByRole("button", { name: "Đặt hàng ngay" });
  const fresh = await call("POST", STORE + "/checkout/quote", customerHeaders(customer.token), {
    direct_items: [{ variant_id: pinned.variant_id, quantity: 1, live_session_id: live.id }],
  });
  const staff = await merchantSession();
  await call("PATCH", MERCHANT + "/live/" + live.id + "/products/" + pinned.id, merchantHeaders(staff),
    { flash_sale_price_vnd: fresh.items[0].unit_price_vnd - 5000, flash_sale_duration_minutes: 10 });
  await place.click();
  await page.getByText(/PRICE_MANIPULATION_REJECTED/).waitFor();
  assert.equal((await call("GET", STORE + "/orders", customerHeaders(customer.token))).length, 0);
  await page.getByRole("button", { name: "Đọc lại trạng thái" }).click();
  const commits = await expiresAfterCommit(page);
  await place.click();
  await page.getByRole("button", { name: "Kiểm tra yêu cầu đặt hàng" }).waitFor();
  assert.equal(commits.length, 1);
  await page.reload();
  await page.waitForURL(SHOP + "/checkout?order_id=" + commits[0].order);
  await page.getByText("Mã đơn hàng", { exact: true }).waitFor();
  assert.equal(commits[0].live, live.id);
  assert.equal(commits[0].body.payment_method, "LOCAL_MOCK");
  assert.notEqual(commits[0].amount, fresh.total_vnd);
  const orders = await call("GET", STORE + "/orders", customerHeaders(customer.token));
  assert.equal(orders.length, 1);
  assert.deepEqual((await call("GET", STORE + "/cart", customerHeaders(customer.token))).items, cart.items);
  await page.goto(SHOP + "/checkout?variant_id=" + pinned.variant_id + "&qty=1.5");
  await page.getByText(/số lượng mua nhanh không hợp lệ/).waitFor();
  assert.equal(await place.isDisabled(), true);
  return { status: "PASS", order: commits[0].order, payment: commits[0].payment, orders: orders.length,
    live: live.id, cartUnchanged: true, staleQuoteRejected: true, oldTotal: fresh.total_vnd, newTotal: commits[0].amount };
}

async function merchantSession() {
  const login = await call("POST", MERCHANT + "/auth/login", undefined, {
    username: "merchant_owner", password: process.env.UW01_MERCHANT_PASSWORD,
  });
  return login.merchant_token;
}

async function openMerchant(page) {
  await page.goto(SHOP + "/merchant");
  await page.getByLabel("Tên đăng nhập").fill("merchant_owner");
  await page.getByLabel("Mật khẩu").fill(process.env.UW01_MERCHANT_PASSWORD);
  await page.getByRole("button", { name: "Đăng nhập Kênh Người Bán" }).click();
  await page.getByRole("button", { name: "Đăng xuất", exact: true }).waitFor();
  return page.evaluate(() => localStorage.getItem("finshop_merchant_token_v2"));
}

async function paymentProof(page) {
  const customer = await newCustomer(page);
  const { variant } = await syntheticVariant(10);
  const unknown = await makeOrder(customer.token, variant.id, "UNKNOWN");
  const pending = await makeOrder(customer.token, variant.id, "PENDING");
  const confirmed = await makeOrder(customer.token, variant.id, "SUCCEEDED", true);
  const unsynced = await makeOrder(customer.token, variant.id, "SUCCEEDED");
  const cancelled = await makeOrder(customer.token, variant.id);
  await call("POST", STORE + "/orders/" + cancelled.order.id + "/cancel", customerHeaders(customer.token));
  await page.goto(SHOP + "/orders");
  const article = order => page.getByRole("article").filter({ hasText: order.order.order_code });
  const fixtures = [unknown, pending, unsynced, confirmed, cancelled];
  for (const item of fixtures) {
    const card = article(item);
    await card.waitFor();
    assert.equal(await card.getByRole("link", { name: /Thanh toán MOCK|Mở thanh toán thử nghiệm/ }).count(), 0);
    assert.equal(await card.getByRole("button", { name: "Hủy đơn", exact: true }).count(), 0);
  }
  assert.equal((await sourceDetail(customer.token, unknown.order.id)).order.payment.status, "UNKNOWN");
  const stale = (await sourceDetail(customer.token, unsynced.order.id)).order;
  assert.equal(stale.payment.status, "SUCCEEDED");
  assert.equal(stale.status, "PENDING_PAYMENT");
  await article(unknown).getByText(/Chưa xác định/).waitFor();
  await article(unsynced).getByText(/đang đồng bộ đơn/).waitFor();
  await page.goto(SHOP + "/checkout?order_id=UNKNOWN-ORDER");
  await page.getByRole("link", { name: "Mở lịch sử đơn hàng" }).waitFor();
  assert.equal(await page.getByRole("button", { name: "Đặt hàng ngay" }).count(), 0);

  let polls = 0;
  const hosted = "**/api/v1/store/orders/STUB-STRIPE/hosted-payment";
  const cors = { "access-control-allow-origin": SHOP, "access-control-allow-credentials": "true" };
  await page.route(hosted, async route => {
    polls++;
    if (polls === 1) return route.fulfill({ status: 503, headers: cors, json: {} });
    return route.fulfill({ status: 200, headers: cors, json: {
      order_status: "PENDING_PAYMENT", payment: {
        provider: "STRIPE_SANDBOX", status: "UNKNOWN", hosted_create_state: "UNKNOWN",
        credential_scope: "OWNED_SANDBOX", reconciliation_required: false,
      },
    } });
  });
  let resumes = 0;
  await page.route(hosted + "/resume", async route => {
    resumes++;
    return route.fulfill({ status: 200, headers: cors, json: {
      order_status: "CONFIRMED", payment: {
        provider: "STRIPE_SANDBOX", status: "SUCCEEDED", reconciliation_required: false,
      },
    } });
  });
  await page.goto(SHOP + "/payment/stripe/return?order_id=STUB-STRIPE");
  await page.getByText(/Tạm thời chưa đọc được trạng thái/).waitFor();
  await page.getByRole("button", { name: "Tiếp tục phiên hiện tại" }).click();
  await page.getByText(/Đã thanh toán Sandbox/).waitFor();
  assert.equal(resumes, 1);
  assert.ok(polls >= 2);
  const sharedHosted = "**/api/v1/store/orders/STUB-ZALOPAY-SHARED/hosted-payment";
  let sharedCreateState = "INTENT";
  let sharedResumes = 0;
  const sharedResponse = () => ({
    order_status: "PENDING_PAYMENT",
    payment: {
      provider: "ZALOPAY_SANDBOX",
      credential_scope: "SHARED_SANDBOX",
      hosted_create_state: sharedCreateState,
      status: sharedCreateState === "INTENT" ? "INITIATED" : "UNKNOWN",
      reconciliation_required: false,
    },
  });
  await page.route(sharedHosted, route => route.fulfill({ status: 200, headers: cors, json: sharedResponse() }));
  await page.route(sharedHosted + "/resume", route => {
    assert.equal(route.request().method(), "POST");
    assert.equal(sharedCreateState, "INTENT");
    sharedResumes++;
    sharedCreateState = "IN_FLIGHT";
    return route.fulfill({ status: 200, headers: cors, json: sharedResponse() });
  });
  await page.goto(SHOP + "/payment/zalopay/return?order_id=STUB-ZALOPAY-SHARED");
  const resumeShared = page.getByRole("button", { name: "Tiếp tục phiên hiện tại" });
  await resumeShared.waitFor();
  await resumeShared.evaluate(button => {
    button.click();
    button.click();
  });
  const unresolved = page.getByText("Thanh toán · Chưa xác định · cần đối soát", { exact: true });
  await unresolved.waitFor();
  assert.equal(await resumeShared.count(), 0);
  assert.equal(await page.getByRole("link", { name: "Mở phiên thanh toán" }).count(), 0);
  sharedCreateState = "UNKNOWN";
  const unknownRead = page.waitForResponse(response =>
    response.url().endsWith("/STUB-ZALOPAY-SHARED/hosted-payment") && response.request().method() === "GET");
  await page.getByRole("button", { name: "Đọc lại thanh toán" }).click();
  assert.equal((await (await unknownRead).json()).payment.hosted_create_state, "UNKNOWN");
  await unresolved.waitFor();
  assert.equal(await resumeShared.count(), 0);
  assert.equal(await page.getByRole("link", { name: "Mở phiên thanh toán" }).count(), 0);
  assert.equal(sharedResumes, 1);
  return { status: "PASS", sourceUnknown: unknown.order.id, sourceUnsynced: unsynced.order.id,
    actualStates: fixtures.length, wrongOrderHadNoCheckout: true, hostedMockPolls: polls, hostedMockResumes: resumes,
    sharedIntentResumes: sharedResumes, sharedInFlightBlocked: true, sharedUnknownBlocked: true };
}

async function supportProof(page) {
  const customer = await newCustomer(page);
  const { variant } = await syntheticVariant(4);
  const { order } = await makeOrder(customer.token, variant.id, "SUCCEEDED", true);
  const path = STORE + "/orders/" + order.id;
  await call("POST", path + "/complaints", customerHeaders(customer.token), {
    description: "UW01 second OPEN case fixture",
  });
  await page.goto(SHOP + "/orders?order_id=" + order.id);
  const card = page.getByRole("article").filter({ hasText: order.order_code });
  await card.waitFor();
  await card.getByRole("button", { name: "Gửi khiếu nại" }).click();
  const modal = page.getByRole("dialog", { name: "Khiếu nại đơn hàng" });
  await modal.getByPlaceholder("Mô tả vấn đề").fill("UW01 khách cần hỗ trợ đơn thử nghiệm");
  await modal.getByRole("button", { name: "Gửi khiếu nại" }).evaluate(node => { node.click(); node.click(); });
  await page.getByText(/Đã tiếp nhận khiếu nại CMP-/).waitFor();
  const detail = await sourceDetail(customer.token, order.id);
  assert.equal(detail.complaints.length, 2);
  const target = detail.complaints.find(row => row.description.startsWith("UW01 khách"));
  await card.getByRole("button", { name: "Bổ sung mã cho " + target.id }).click();
  await modal.getByPlaceholder("Mã biên lai tham chiếu", { exact: false }).fill("UW01-EXACT-CLAIM");
  await modal.getByRole("button", { name: "Lưu mã giao dịch" }).click();
  await page.getByText("Mã đã khai: UW01-EXACT-CLAIM").waitFor();
  await card.getByRole("button", { name: "Yêu cầu hoàn tiền" }).click();
  const refundModal = page.getByRole("dialog", { name: "Yêu cầu hoàn tiền" });
  await refundModal.getByPlaceholder("Số tiền yêu cầu hoàn").fill("1000");
  await refundModal.getByPlaceholder("Lý do hoàn tiền").fill("UW01 yêu cầu thử nghiệm");
  await refundModal.getByRole("button", { name: "Gửi yêu cầu hoàn tiền" }).evaluate(node => { node.click(); node.click(); });
  await page.getByText(/Đã tiếp nhận yêu cầu hoàn tiền/).waitFor();
  const after = await sourceDetail(customer.token, order.id);
  assert.equal(after.refund_requests.length, 1);
  assert.equal(after.order.payment.refunded_amount_vnd, 0);
  assert.equal(after.complaints.find(row => row.id === target.id).claimed_receipt_ref, "UW01-EXACT-CLAIM");
  assert.equal(after.complaints.find(row => row.id !== target.id).claimed_receipt_ref, null);
  const merchant = await pageFor();
  const staff = await openMerchant(merchant);
  const refund = after.refund_requests[0];
  try {
    await merchant.getByRole("button", { name: "Hoàn tiền & Khiếu nại" }).click();
    const reply = "UW01 phản hồi của người bán";
    const complaintInput = merchant.getByRole("textbox", { name: "Phản hồi khiếu nại " + target.id });
    await complaintInput.fill(reply);
    await complaintInput.locator("..").getByRole("button", { name: "Lưu phản hồi" }).click();
    await merchant.getByText("Phản hồi đã lưu: " + reply, { exact: true }).waitFor();
    const refundInput = merchant.getByRole("textbox", { name: "Phản hồi yêu cầu " + refund.id });
    await refundInput.fill("UW01 từ chối yêu cầu thử");
    const refundCard = refundInput.locator("../..");
    await refundCard.getByRole("button", { name: "Từ chối", exact: true }).click();
    await merchant.getByText("Phản hồi: UW01 từ chối yêu cầu thử", { exact: true }).waitFor();
    await page.reload();
    await page.getByText("Phản hồi của người bán: " + reply, { exact: true }).waitFor();
    await page.getByText("Phản hồi của người bán: UW01 từ chối yêu cầu thử", { exact: true }).waitFor();
    const result = await sourceDetail(customer.token, order.id);
    assert.equal(result.refund_requests[0].status, "REJECTED");
    assert.equal(result.order.payment.refunded_amount_vnd, 0);
    assert.equal(result.complaints.find(row => row.id === target.id).merchant_response, reply);
    assert.ok(staff);
  } finally {
    await merchant.context().close();
  }
  return { status: "PASS", order: order.id, complaint: target.id, refund: refund.id,
    complaintCount: after.complaints.length, refundCount: after.refund_requests.length,
    exactSupplement: true, customerReadback: true, actualRefundVnd: 0 };
}

async function merchantProof(page) {
  const customer = await newCustomer(page);
  const { variant } = await syntheticVariant();
  const { order } = await makeOrder(customer.token, variant.id, "SUCCEEDED", true);
  const staff = await openMerchant(page);
  const gets = [];
  let writes = 0;
  let failAfterWrite = false;
  const cors = { "access-control-allow-origin": SHOP, "access-control-allow-credentials": "true" };
  await page.route("**/api/v1/merchant/**", async route => {
    const url = new URL(route.request().url());
    const method = route.request().method();
    if (method === "GET") gets.push(url.pathname);
    if (method === "PATCH" && url.pathname.endsWith("/status")) {
      writes++;
      const response = await route.fetch();
      failAfterWrite = true;
      return route.fulfill({ response });
    }
    if (method === "GET" && (url.pathname.endsWith("/payments") || (url.pathname.endsWith("/orders") && failAfterWrite))) {
      return route.fulfill({ status: 503, headers: cors, json: {} });
    }
    if (method === "GET" && url.searchParams.get("q") === "missing-query") {
      const response = await route.fetch();
      await new Promise(resolve => setTimeout(resolve, 700));
      await route.fulfill({ response }).catch(() => undefined);
      return;
    }
    return route.fallback();
  });
  await page.getByRole("button", { name: "Đơn hàng & Đối soát" }).click();
  await page.getByText(order.order_code, { exact: false }).waitFor();
  assert.equal(gets.filter(path => path.endsWith("/payments")).length, 0);
  await page.getByRole("button", { name: "Thanh toán", exact: true }).click();
  await page.getByRole("alert").filter({ hasText: /Chưa tải lại/ }).waitFor();
  assert.equal(await page.evaluate(() => localStorage.getItem("finshop_merchant_token_v2")), staff);
  await page.getByRole("button", { name: "Đơn hàng & Đối soát" }).click();
  const search = page.getByPlaceholder("Tìm theo mã đơn");
  await search.fill("missing-query");
  await search.press("Enter");
  await search.fill(order.order_code);
  await search.press("Enter");
  await page.getByText(order.order_code, { exact: false }).waitFor();
  await page.waitForTimeout(800);
  assert.equal(await page.getByText(order.order_code, { exact: false }).count(), 1);
  const beforeWrite = gets.length;
  await page.getByRole("button", { name: "Đóng gói", exact: true }).evaluate(node => { node.click(); node.click(); });
  await page.getByRole("status").filter({ hasText: /Chưa tải lại được một phần/ }).waitFor();
  assert.equal(writes, 1);
  const afterWrite = gets.slice(beforeWrite);
  assert.deepEqual(new Set(afterWrite), new Set(["/api/v1/merchant/orders", "/api/v1/merchant/overview"]));
  failAfterWrite = false;
  await page.getByRole("button", { name: "Tải lại mục này" }).click();
  await page.getByText(/Đang đóng gói/).first().waitFor();
  assert.equal((await sourceDetail(customer.token, order.id)).order.status, "PROCESSING");
  return { status: "PASS", order: order.id, writes, postWriteReads: afterWrite, wrongQueryOverwrote: false,
    payment503KeptSession: true, sourceOrderStatus: "PROCESSING" };
}

async function controllerSession() {
  if (currentController) return currentController;
  const headers = { "X-Operator-Token": process.env.UW01_OPERATOR_TOKEN };
  if (process.env.UW01_CONTROLLER_TOKEN) headers["X-Demo-Session"] = process.env.UW01_CONTROLLER_TOKEN;
  currentController = (await call("POST", FIN + "/bootstrap", headers, {})).session;
  assert.equal(currentController.workspace_role, "CONTROLLER");
  return currentController;
}

async function activateExperience(page, token, sessionId) {
  await page.addInitScript(value => {
    sessionStorage.setItem("finresolve_experience_session_token_v1", value);
  }, token);
  const bootstrapped = page.waitForResponse(response => response.url() === FIN + "/bootstrap" && response.request().method() === "POST");
  await page.goto(WEB + "/experience/business");
  const response = await bootstrapped;
  assert.ok(response.ok(), "Experience browser bootstrap failed: HTTP " + response.status());
  const { session } = await response.json();
  assert.equal(session.session_id, sessionId, "Experience browser bootstrap rotated the scoped session");
  await page.waitForFunction(id => {
    try { return JSON.parse(sessionStorage.getItem("finresolve_demo_session_v1")).session_id === id; }
    catch { return false; }
  }, sessionId, { timeout: 20000 });
}

async function until(read, expected, wait = 30000) {
  const deadline = Date.now() + wait;
  let value;
  do {
    value = await read();
    if (expected(value)) return value;
    await new Promise(resolve => setTimeout(resolve, 500));
  } while (Date.now() < deadline);
  throw new Error("Timed out waiting for source-backed state");
}

async function approveMockWorkflow() {
  const merchant = await pageFor();
  try {
    const demo = await call("POST", FIN_API + "/demo/sessions", undefined, {
      max_cases: 10, seed_fixtures: false,
    });
    const headers = demoHeaders(demo.token);
    const workflow = FIN + "/case-workflow";
    const created = await call("POST", workflow, { ...headers, "X-Idempotency-Key": randomUUID() },
      { scenario: "payment_sync", world_epoch: 1 }, 201);
    const reportUrl = workflow + "/" + created.case_id;
    const before = await until(() => call("GET", reportUrl, headers), row => row?.outcome !== "RUNNING");
    assert.equal(before.outcome, "WAITING_APPROVAL");
    assert.equal(before.executions.length, 0);
    await merchant.addInitScript(session => {
      sessionStorage.setItem("finresolve_demo_session_v1", JSON.stringify(session));
    }, demo);
    await merchant.goto(WEB + "/cases?case=" + created.case_id);
    const approve = merchant.getByRole("button", { name: "Phê duyệt thử nghiệm (MOCK)", exact: true });
    await approve.waitFor();
    assert.equal(await approve.isDisabled(), true);
    await merchant.getByRole("checkbox", { name: /SIMULATED_DEMO_APPROVAL/ }).check();
    await approve.click();
    await merchant.getByText(/Phê duyệt thử nghiệm:/).waitFor();
    const after = await until(() => call("GET", reportUrl, headers), row => row?.outcome === "VERIFIED", 50000);
    await merchant.getByText(/Verification/).first().waitFor();
    assert.equal(after.current.order_status, "PAID");
    assert.equal(after.executions.length, 1);
    assert.equal(after.metrics.provider_calls, 0);
    return { proposal: before.proposals[0].id, executions: after.executions.length,
      verification: after.outcome, providerCalls: after.metrics.provider_calls };
  } finally {
    await merchant.context().close();
  }
}

async function finProof(page) {
  const controller = await controllerSession();
  assert.equal(controller.workspace_role, "CONTROLLER");
  await activateExperience(page, controller.token, controller.session_id);
  const shopper = await pageFor();
  try {
    const customer = await newCustomer(shopper);
    const { variant } = await syntheticVariant();
    const { order } = await makeOrder(customer.token, variant.id, "SUCCEEDED");
    const initial = (await sourceDetail(customer.token, order.id)).order;
    assert.equal(initial.status, "PENDING_PAYMENT");
    assert.equal(initial.payment.status, "SUCCEEDED");
    await until(async () => {
      await call("POST", FIN + "/scan", demoHeaders(controller.token), {});
      return (await call("GET", FIN + "/incidents?grouped=false&page_size=50", demoHeaders(controller.token))).items
        .find(row => row.affected_order_id === order.id && row.detector_code === "D01");
    }, row => !!row?.investigation?.linked_case_id, 45000);
    const incident = await until(async () => (await call("GET", FIN + "/incidents?grouped=false&page_size=50", demoHeaders(controller.token))).items
      .find(row => row.affected_order_id === order.id && row.detector_code === "D01"),
    row => row?.resolution?.recovery_commands?.some(command => command.state === "VERIFIED"), 50000);
    const caseId = incident.investigation.linked_case_id;
    knownCommerceCase = caseId;
    const command = incident.resolution.recovery_commands.find(item => item.state === "VERIFIED");
    const links = page.locator("a[href^='/experience/incidents/" + incident.anomaly_id + "']");
    let openedThroughBusiness = false;
    if (await links.count()) {
      await links.first().click();
      openedThroughBusiness = true;
    } else {
      await page.goto(WEB + "/experience/incidents/" + incident.anomaly_id + "?tab=investigation");
    }
    const caseLink = page.getByRole("link", { name: "Mở hồ sơ Case", exact: true });
    const href = await caseLink.getAttribute("href");
    assert.equal(new URL(href, WEB).searchParams.get("case"), caseId, "Incident Case link differs from the linked Case");
    await caseLink.click();
    await page.waitForURL(url => url.pathname === "/cases", { waitUntil: "commit" });
    assert.equal(new URL(page.url()).searchParams.get("case"), caseId, "Navigation selected a different Case");
    await page.getByRole("heading", { name: "Case Center", exact: true }).waitFor();
    await page.getByRole("button", { name: new RegExp(caseId) }).waitFor();
    const same = await page.evaluate(() => JSON.parse(sessionStorage.getItem("finresolve_demo_session_v1")).session_id);
    assert.equal(same, controller.session_id);
    const readback = (await sourceDetail(customer.token, order.id)).order;
    assert.equal(readback.status, "CONFIRMED");
    await shopper.goto(SHOP + "/orders?order_id=" + order.id);
    await shopper.getByRole("article").filter({ hasText: order.order_code }).getByText("Đơn hàng: Đã xác nhận").waitFor();
    const approval = await approveMockWorkflow();
    return { status: "PASS", case: caseId, anomaly: incident.anomaly_id, execution: command.id,
      order: order.id, world: incident.world_epoch, openedThroughBusiness,
      sourceOrderStatus: readback.status, customerReadback: true, separateMockApproval: approval };
  } finally {
    await shopper.context().close();
  }
}

async function scopeProof(page) {
  const controller = await controllerSession();
  const session = demoHeaders(controller.token);
  await activateExperience(page, controller.token, controller.session_id);
  const customerPage = await pageFor();
  try {
    const customer = await newCustomer(customerPage);
    const { variant } = await syntheticVariant(3);
    const { order, payment } = await makeOrder(customer.token, variant.id, "SUCCEEDED", true);
    const batch = "UW01-BATCH-" + randomUUID().slice(0, 8);
    const started = new Date(Date.now() - 60 * 60_000).toISOString();
    const ended = new Date(Date.now() + 60 * 60_000).toISOString();
    const now = new Date().toISOString();
    const submit = (ref, source_kind, lines) => call("POST", FIN + "/caro/settlements", session, {
      statement_ref: ref, batch_ref: batch, source_kind, declared_complete: true,
      period_start: started, period_end: ended,
      csv_text: "line_id,kind,reference,amount_minor,currency,occurred_at\n" + lines.join("\n"),
    });
    const amount = payment.amount_vnd;
    const payout = "UW01-PAYOUT";
    await submit("UW01-SYN-" + batch, "SYNTHETIC_FIXTURE", [
      ["p", "PAYMENT", payment.id, amount, "VND", now].join(","),
      ["out", "PAYOUT", payout, amount, "VND", now].join(","),
    ]);
    await submit("UW01-BANK-" + batch, "MERCHANT_IMPORTED_BANK_STATEMENT", [
      ["bank", "BANK_CREDIT", payout, amount - 400, "VND", now].join(","),
    ]);
    const findWork = async () => (await call("GET", FIN + "/caro/work?limit=100", session)).items
      .find(row => row.target_ref === batch);
    const open = await findWork();
    assert.equal(open?.state, "OPEN");
    await page.goto(WEB + "/experience/business/caro");
    const item = page.getByRole("article").filter({ hasText: batch }).filter({ has: page.getByRole("button", { name: "Tiếp nhận" }) });
    await item.waitFor();
    const stale = "**/api/v1/experience/caro/work/" + open.id + "/acknowledge";
    await page.route(stale, route => route.continue({ postData: { expected_version: open.version + 10 } }), { times: 1 });
    await item.getByRole("button", { name: "Tiếp nhận" }).click();
    await page.getByText(/Công việc đã thay đổi/).waitFor();
    assert.equal((await findWork()).state, "OPEN");
    await item.getByRole("button", { name: "Tiếp nhận" }).click();
    await until(findWork, row => row?.state === "ACKNOWLEDGED");
    await page.getByText(batch + " · Đã tiếp nhận", { exact: true }).waitFor();
    assert.equal((await findWork()).version, open.version + 1);
    assert.equal((await sourceDetail(customer.token, order.id)).order.payment.refunded_amount_vnd, 0);

    const previewPage = await pageFor();
    try {
      const preview = (await call("POST", FIN + "/bootstrap", undefined, {})).session;
      assert.equal(preview.workspace_role, "READ_ONLY_PREVIEW");
      await call("POST", FIN + "/caro/work/" + open.id + "/acknowledge", demoHeaders(preview.token), { expected_version: open.version }, 403);
      await previewPage.addInitScript(value => {
        sessionStorage.setItem("finresolve_experience_session_token_v1", value);
      }, preview.token);
      await previewPage.goto(WEB + "/experience/business/caro");
      await previewPage.getByText(/Cần phiên điều khiển MiniStore/).waitFor();
      assert.equal(await previewPage.getByRole("button", { name: "Tiếp nhận" }).count(), 0);
      if (knownCommerceCase) {
        await previewPage.goto(WEB + "/cases?case=" + knownCommerceCase);
        await previewPage.getByText("Không tìm thấy hồ sơ yêu cầu trong phiên này.", { exact: true }).waitFor();
        assert.equal(await previewPage.getByRole("button", { name: /Thực thi qua Policy/ }).count(), 0);
      }
    } finally {
      await previewPage.context().close();
    }
    await page.goto(WEB + "/cases?case=CASE-UW01-DOES-NOT-EXIST");
    await page.getByText("Không tìm thấy hồ sơ yêu cầu trong phiên này.", { exact: true }).waitFor();
    assert.equal(await page.getByRole("button", { name: /phê duyệt MOCK/i }).count(), 0);
    assert.ok(page.url().includes("CASE-UW01-DOES-NOT-EXIST"));
    return { status: "PASS", work: open.id, staleRejected: true, state: "ACKNOWLEDGED",
      previewForbidden: true, foreignCaseChecked: Boolean(knownCommerceCase), missingCaseDidNotFallBack: true };
  } finally {
    await customerPage.context().close();
  }
}

async function run() {
  assert.match(process.env.UW01_PROJECT ?? "", /^finresolve-(?:uw01-candidate(?:-final|-workflow)?|ux01-candidate(?:-workflow)?|(?:riec01|prpe01|uoi01)-(?:legacy|adaptive-workflow))$/);
  assert.ok(process.env.UW01_OPERATOR_TOKEN && process.env.UW01_MERCHANT_PASSWORD);
  browser = await chromium.launch();
  api = await request.newContext();
  try {
    const cases = [
      ["J01", sessionProof], ["J02", cartProof], ["J03", liveProof], ["J04", paymentProof],
      ["J05", supportProof], ["J06", merchantProof], ["J07", finProof], ["J08", scopeProof],
    ];
    const selected = new Set(process.argv.slice(2));
    for (const [id, action] of cases) {
      if (!selected.size || selected.has(id)) await journey(id, action);
    }
  } finally {
    await api.dispose();
    await browser.close();
  }
  if (failures.length) process.exitCode = 1;
}

run().catch(error => { console.error(String(error.message).split("\n")[0]); process.exitCode = 1; });
