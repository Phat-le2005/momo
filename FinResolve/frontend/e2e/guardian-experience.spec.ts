/**
 * Reproducible Playwright E2E Browser Acceptance Spec (Prompt 15.5 Unified Workspace).
 *
 * Run against the live 9-service Docker Compose stack:
 *   FINRESOLVE_WEB_URL=http://127.0.0.1:3000 npx playwright test e2e/guardian-experience.spec.ts
 *
 * Zero silent `if (isVisible)` skips on mandatory workspace features.
 */

import { expect, test } from "@playwright/test";

const BASE_URL = process.env.FINRESOLVE_WEB_URL ?? "http://localhost:3000";
const workspaceNav = "Điều hướng FinResolve";

test("Policy Center supports discovery and pinned versions without an application session", async ({ page, context }, info) => {
  const apiRequests: string[] = [];
  page.on("request", (request) => {
    if (new URL(request.url()).pathname.startsWith("/api/v1/")) apiRequests.push(request.url());
  });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`${BASE_URL}/policies`);
  await expect(page.getByRole("heading", { name: "Chính sách & tri thức" })).toBeVisible();
  await expect(page.getByText("60 kết quả nghiên cứu")).toBeVisible();
  await expect(page.getByText(/Agent tra cứu 57 bản ghi P0/)).toBeVisible();
  await page.screenshot({ path: info.outputPath("policy-library.png"), animations: "disabled" });

  await page.getByRole("textbox", { name: "Tìm chính sách" }).focus();
  await page.keyboard.type("hoan tien the ATM");
  await page.getByRole("combobox", { name: "Nhóm chính sách" }).selectOption("MOMO");
  await page.getByRole("button", { name: "Tra cứu" }).click();
  await expect(page).toHaveURL(/pack=MOMO/);
  await expect(page.getByRole("textbox", { name: "Tìm chính sách" })).toHaveValue("hoan tien the ATM");
  await page.getByRole("link", { name: /ATM/i }).first().click();
  await expect(page).toHaveURL(/revision=[a-f0-9]{64}/);
  await expect(page.getByRole("heading", { name: "Diễn giải từ nguồn" })).toBeVisible();
  const external = page.getByRole("link", { name: /Mở tài liệu gốc/ }).first();
  await expect(external).toHaveAttribute("target", "_blank");
  await expect(external).toHaveAttribute("rel", "noopener noreferrer");
  await page.reload();
  await expect(page.getByRole("heading", { name: "Nguồn đối chiếu" })).toBeVisible();
  await page.screenshot({ path: info.outputPath("policy-detail.png"), animations: "disabled" });
  await page.goBack();
  await expect(page.getByRole("textbox", { name: "Tìm chính sách" })).toHaveValue("hoan tien the ATM");

  await page.goto(`${BASE_URL}/policies/MOMO-LAZADA-24/research-2026-11-29`);
  await expect(page.getByRole("heading", { name: "Đối chiếu các nguồn khác nhau" })).toBeVisible();
  await expect(page.getByText(/MOMO-LAZADA-48@/)).toBeVisible();
  await page.screenshot({ path: info.outputPath("policy-compare.png"), animations: "disabled", fullPage: true });

  await page.goto(`${BASE_URL}/policies/MOMO-REFUND-AUTO/research-2026-11-29?revision=f5f2f3f095a380bfd2b89e139e5095a253e204ce55acd6a7d13735cf695e6987`);
  await expect(page.getByText(/đã loại phiên bản này khỏi tra cứu/)).toBeVisible();
  await expect(page.getByRole("heading", { name: "Lịch sử phiên bản" })).toBeVisible();

  await page.getByRole("link", { name: "Mô phỏng", exact: true }).click();
  await expect(page.getByText("Chờ trạng thái xác thực cuối cùng")).toBeVisible();
  await page.getByRole("link", { name: /Mua sau mốc/ }).click();
  await expect(page.getByText("Cần xem xét ngoại lệ")).toBeVisible();
  await page.screenshot({ path: info.outputPath("policy-playground.png"), animations: "disabled" });
  await page.getByRole("link", { name: "Danh mục nguồn", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Danh mục nguồn" })).toBeVisible();
  await expect(page.getByText("Chưa rà soát toàn văn. Chỉ dùng để tìm văn bản.").first()).toBeVisible();

  for (const width of [768, 360]) {
    await page.setViewportSize({ width, height: 844 });
    await page.goto(`${BASE_URL}/policies?snapshot=candidate`);
    await expect(page.getByText("72 kết quả nghiên cứu")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  }
  await page.screenshot({ path: info.outputPath("policy-mobile.png"), animations: "disabled" });
  expect(await context.cookies()).toEqual([]);
  expect(apiRequests).toEqual([]);
});

test.describe("FinResolve Unified Workspace E2E (Prompt 15.5)", () => {
  test("The product landing page opens the Experience Overview", async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (err) => errors.push(err.message));

    await page.goto(BASE_URL, { waitUntil: "domcontentloaded" });
    const experience = page.getByRole("link", { name: /Trang Admin/ });
    await expect(experience).toHaveAttribute("href", "/experience");
    await experience.click();
    await expect(page).toHaveURL(`${BASE_URL}/experience`);
    await expect(page.getByRole("heading", { name: "Việc cần bạn xử lý" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Giám sát hệ thống" })).toBeVisible();
    // Prompt 15.5 invariant: Overview must NOT render full Incident Management table!
    await expect(page.getByText("Quản lý sự cố vận hành")).toHaveCount(0);
    expect(errors).toEqual([]);
  });

  test("Independent App Router workspaces share session, navigate cleanly, and expose zero secrets", async ({
    page,
  }) => {
    const errors: string[] = [];
    page.on("pageerror", (err) => errors.push(err.message));

    const leakedSecrets: string[] = [];
    page.on("response", async (resp) => {
      if (resp.url().includes("/api/v1/experience/")) {
        const text = await resp.text().catch(() => "");
        for (const forbidden of [
          "GEMINI_API_KEY",
          "COMMERCE_WRITE_KEY",
          "COMMAND_AUTH_SIGNING_SECRET",
          "EXPERIENCE_OPERATOR_TOKEN",
          "chaos_admin_key",
        ]) {
          if (text.includes(forbidden)) {
            leakedSecrets.push(forbidden);
          }
        }
      }
    });

    await page.goto(`${BASE_URL}/experience`, { waitUntil: "domcontentloaded" });
    await expect(page.getByRole("heading", { name: "Vận hành hôm nay" })).toBeVisible({ timeout: 20000 });
    const nav = page.getByRole("navigation", { name: workspaceNav });
    const tools = nav.locator("details").filter({ hasText: "Thêm công cụ" });
    async function openTools() {
      if (await tools.getAttribute("open") === null) await tools.locator("summary").click();
      await expect(tools).toHaveAttribute("open", "");
    }

    // 1. Navigate to Business workspace & verify real /experience/business/* APIs
    const bizSummaryPromise = page.waitForResponse(
      (resp) =>
        resp.url().includes("/api/v1/experience/business/summary") && resp.status() === 200,
    );
    await nav.getByRole("link", { name: "Giao dịch", exact: true }).click();
    await page.waitForURL("**/experience/business", { timeout: 15000 });
    await bizSummaryPromise;

    const ordersPromise = page.waitForResponse(
      (resp) => resp.url().includes("/api/v1/experience/business/orders") && resp.status() === 200,
    );
    await page.getByRole("tab", { name: "Đơn hàng" }).click();
    await ordersPromise;
    await expect(page.getByText(/Danh sách đơn hàng/i)).toBeVisible();

    const paymentsPromise = page.waitForResponse(
      (resp) =>
        resp.url().includes("/api/v1/experience/business/payments") && resp.status() === 200,
    );
    await page.getByRole("tab", { name: "Thanh toán" }).click();
    await paymentsPromise;
    await expect(page.getByRole("heading", { name: /^Giao dịch thanh toán \(\d+\)$/ })).toBeVisible();

    // 2. Navigate to Monitoring workspace & verify real server analytics time-window switch
    await openTools();
    await nav.getByRole("link", { name: "Giám sát", exact: true }).click();
    await page.waitForURL("**/experience/monitoring", { timeout: 15000 });
    const analyticsPromise = page.waitForResponse(
      (resp) =>
        resp.url().includes("/api/v1/experience/analytics/timeseries?window=1h") &&
        resp.status() === 200,
    );
    await page.getByRole("button", { name: "1h", exact: true }).click();
    await analyticsPromise;

    // 3. Navigate to Incident Management workspace & verify server-backed API
    await nav.getByRole("link", { name: "Tổng quan", exact: true }).click();
    await expect(page).toHaveURL(`${BASE_URL}/experience`);
    const incidentsPromise = page.waitForResponse(
      (resp) =>
        new URL(resp.url()).pathname === "/api/v1/experience/incidents" &&
        new URL(resp.url()).searchParams.get("status_filter") !== "NEEDS_USER" &&
        resp.status() === 200,
    );
    await page.getByRole("link", { name: "Tất cả sự cố", exact: true }).click();
    await page.waitForURL("**/experience/incidents", { timeout: 15000 });
    await incidentsPromise;
    await expect(page.getByText("Quản lý sự cố vận hành").first()).toBeVisible();
    await page.getByRole("button", { name: /Cần tôi xử lý/i }).first().click();
    await page.getByRole("button", { name: /Tất cả/i }).first().click();

    // 4. Navigate to AI Guardian workspace & verify Living Business Network + Focus Mode
    await openTools();
    await nav.getByRole("link", { name: "AI Guardian", exact: true }).click();
    await page.waitForURL("**/experience/guardian", { timeout: 15000 });
    await expect(page.getByText("AI Guardian — Bảo vệ tự hành").first()).toBeVisible();
    await page.getByRole("button", { name: "Mở Focus Mode" }).click();
    await expect(page.getByText("Guardian Live Experience").first()).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByText("AI Guardian — Bảo vệ tự hành").first()).toBeVisible();

    // 5. Navigate to Approvals, Reports, and Sandbox workspaces
    await page.getByRole("link", { name: "Việc cần xử lý", exact: true }).click();
    await page.waitForURL("**/experience/approvals", { timeout: 15000 });
    await expect(page.getByText(/Đề xuất đang chờ bạn phê duyệt/i)).toBeVisible();

    await page.getByRole("link", { name: "Báo cáo", exact: true }).click();
    await page.waitForURL("**/experience/reports", { timeout: 15000 });
    await expect(page.getByText(/Báo cáo hiệu quả bảo vệ AI Guardian/i)).toBeVisible();

    await openTools();
    await nav.getByRole("link", { name: "Phòng thử nghiệm", exact: true }).click();
    await page.waitForURL((url) => url.pathname === "/experience/sandbox");
    await expect(page.getByRole("link", { name: "Quay về vận hành" })).toHaveAttribute(
      "href", "/experience/reports",
    );
    await expect(
      page.getByRole("heading", { name: "Nguyên tắc bảo mật Sandbox", exact: true }),
    ).toBeVisible();

    // 6. Reload preserves current route and session
    await page.reload({ waitUntil: "domcontentloaded" });
    await expect(page).toHaveURL(/\/experience\/sandbox\?returnTo=/);
    await expect(
      page.getByRole("heading", { name: "Nguyên tắc bảo mật Sandbox", exact: true }),
    ).toBeVisible({ timeout: 15000 });

    // 7. Browser Back returns to /experience/reports cleanly
    await page.goBack();
    await expect(page).toHaveURL(/\/experience\/reports$/);

    expect(leakedSecrets).toEqual([]);
    expect(errors).toEqual([]);
  });

  test("Workspace tools retain the originating page across tabs and browser Back", async ({ page }) => {
    await page.goto(`${BASE_URL}/experience/operations`, { waitUntil: "domcontentloaded" });
    const nav = page.getByRole("navigation", { name: workspaceNav });
    async function openTool(name: string) {
      const link = nav.getByRole("link", { name, exact: true });
      if (!await link.isVisible()) await nav.getByText("Thêm công cụ", { exact: true }).click();
      await link.click();
    }

    await openTool("Agent Console");
    await expect(page.getByRole("heading", { name: /Agent Console/ })).toBeVisible();
    const back = page.getByRole("link", { name: "Quay về vận hành" });
    await expect(back).toHaveAttribute("href", "/experience/operations");
    await page.getByRole("tab", { name: "Mission Control" }).click();
    await expect(page).toHaveURL(/tab=mission-control/);
    await page.goBack();
    await expect(page).toHaveURL(/tab=agent-console/);
    await back.click();
    await expect(page).toHaveURL(/\/experience\/operations$/);

    await openTool("Phòng thử nghiệm");
    await page.getByRole("link", { name: "Quy trình kiểm chứng" }).click();
    await expect(page).toHaveURL(/view=workflow/);
    await expect(back).toHaveAttribute("href", "/experience/operations");
    await back.click();
    await expect(page).toHaveURL(/\/experience\/operations$/);
  });

  test("Mobile viewport (390x844) renders cleanly without horizontal overflow", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(`${BASE_URL}/experience`, { waitUntil: "domcontentloaded" });
    await expect(page.getByRole("heading", { name: "Giám sát hệ thống" })).toBeVisible({
      timeout: 20000,
    });
    const hasOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth + 4,
    );
    expect(hasOverflow).toBe(false);
  });

  test("Platform sign-in shares the mobile workspace and protects its data", async ({ page, request }) => {
    const status = await request.get(`${BASE_URL}/api/v1/platform/status`);
    expect([401, 403]).toContain(status.status());
    expect(status.headers()["www-authenticate"]).toBeUndefined();

    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(`${BASE_URL}/experience/operations#health`, { waitUntil: "networkidle" });
    await expect(page.getByRole("heading", { name: "Đăng nhập Platform" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Sức khỏe hệ thống" })).toHaveCount(0);
    await page.getByRole("button", { name: "Mở menu điều hướng" }).click();
    await page.getByRole("dialog").getByRole("link", { name: "Tổng quan", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Vận hành hôm nay" })).toBeVisible();
  });
});


test("Gemini Gateway admin renders account status and redacts credentials with fake API", async ({ page }) => {
  const token = "synthetic-admin-token";
  const key = "synthetic-provider-credential";
  const model = "gemini-fixture";
  const project = "910001";
  let enabled = false;
  let probes = 0;
  const cors = {
    "access-control-allow-origin": "*",
    "access-control-allow-headers": "content-type,x-gemini-admin-token",
    "access-control-allow-methods": "GET,POST,PATCH,OPTIONS",
  };
  await page.route("**/api/v1/admin/gemini-gateway/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (request.method() === "OPTIONS") {
      await route.fulfill({ status: 204, headers: cors });
    } else if (request.headers()["x-gemini-admin-token"] !== token) {
      await route.fulfill({ status: 401, headers: cors, json: { error: { message: "Unauthorized" } } });
    } else if (path.endsWith("/status")) {
      await route.fulfill({ headers: cors, json: {
        enabled: true, env_pool: false, usage_hours: 24, rpd_resets_at: 1800000000,
        accounts: [{ id: "fixture", label: "Synthetic account", project, models: [model],
                     enabled, failover: false, health: "VERIFIED", checked_at: 1800000000 }],
        models: [{ project, model, quota_state: "VERIFIED", expires_at: 1800000000,
                   rpm: 0, rpm_limit: 5, tpm_reserved: 0, tpm_limit: 100,
                   rpd: 0, rpd_limit: 10, queue_depth: 0, cooldown_reason: null }],
        usage: [], actual_billing: [],
      } });
    } else if (request.method() === "PATCH" && path.endsWith("/accounts/fixture")) {
      enabled = request.postDataJSON().enabled;
      await route.fulfill({ status: 200, headers: cors, json: {} });
    } else if (request.method() === "POST" && path.endsWith("/probe/" + model)) {
      probes += 1;
      await route.fulfill({ status: 200, headers: cors, json: { total_tokens: 25 } });
    } else if (request.method() === "POST" && path.endsWith("/accounts")) {
      expect(request.postDataJSON().api_key).toBe(key);
      await route.fulfill({ status: 201, headers: cors, json: {} });
    } else {
      throw new Error("Unexpected synthetic admin request");
    }
  });

  await page.goto(BASE_URL + "/admin/gemini-gateway");
  const tokenInput = page.locator('input[type="password"]').first();
  await tokenInput.fill("wrong");
  await page.locator('main > form button[type="submit"]').click();
  await expect(page.locator("main").getByRole("alert")).toHaveText("Unauthorized");
  await tokenInput.fill(token);
  await page.locator('main > form button[type="submit"]').click();
  const account = page.getByRole("row").filter({ hasText: "Synthetic account" });
  await expect(account).toBeVisible();
  await account.getByRole("button", { name: "Bật", exact: true }).click();
  const probe = account.getByRole("button", { name: "Gọi thử", exact: true });
  await probe.click();
  await expect(page.locator("main").getByRole("status")).toBeVisible();
  expect(probes).toBe(1);
  await account.getByRole("button", { name: "Tắt", exact: true }).click();
  await expect(probe).toHaveCount(0);

  const details = page.locator("details").filter({ has: page.locator('input[name="api_key"]') });
  await details.locator("summary").click();
  await details.locator('input[name="label"]').fill("Synthetic account");
  await details.locator('input[name="project"]').fill(project);
  await details.locator('input[name="api_key"]').fill(key);
  await details.locator('input[name="models"]').fill(model);
  await details.locator('button[type="submit"]').click();
  await expect(details.locator('input[name="api_key"]')).toHaveValue("");
  await expect(page.locator("body")).not.toContainText(key);
});
