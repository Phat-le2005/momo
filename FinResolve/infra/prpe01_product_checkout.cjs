const assert = require("node:assert/strict");
const { chromium } = require("playwright");

assert.equal(process.env.UW01_PROJECT, "finresolve-prpe01-product");
(async () => {
  const browser = await chromium.launch({ args: ["--no-sandbox"] });
  try {
    for (const width of [360, 390, 1440]) {
      const context = await browser.newContext({ viewport: { width, height: 900 } });
      await context.route("**/*", route => {
        const { hostname, protocol } = new URL(route.request().url());
        return ["commerce-web", "commerce-api"].includes(hostname) || !/^https?:$/.test(protocol)
          ? route.continue() : route.abort();
      });
      const page = await context.newPage();
      const problems = [];
      page.on("pageerror", error => problems.push(error.name));
      const reply = page.waitForResponse(res => new URL(res.url()).pathname === "/api/v1/store/bootstrap");
      await page.goto("http://commerce-web:3100/checkout?variant_id=VAR-FASH-01-M&qty=1");
      const boot = await (await reply).json();
      assert.equal(boot.payment_context.profile, "PRODUCT_TEST");
      assert.equal(boot.payment_context.customer_test_controls, false);
      assert.ok(boot.payment_methods.every(method => !method.available));
      await page.getByText("Cửa hàng chưa có phương thức thanh toán khả dụng.", { exact: false }).waitFor();
      assert.equal(await page.getByRole("radio").count(), 0);
      assert.equal(await page.getByRole("button", { name: "Tiếp tục thanh toán" }).isDisabled(), true);
      assert.equal(await page.getByText("Mock Sandbox", { exact: true }).count(), 0);
      const goBack = page.getByRole("link", { name: "Quay về giỏ hàng" });
      await goBack.focus();
      assert.equal(await goBack.evaluate(el => el === document.activeElement), true);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
      await page.screenshot({ path: `/evidence/product-checkout-unavailable-${width}.png`, fullPage: true, animations: "disabled" });
      await page.keyboard.press("Enter");
      await page.waitForURL("**/cart");
      assert.deepEqual(problems, []);
      console.log(JSON.stringify({ width, mode: "PRODUCT_TEST_NO_CREDENTIALS", noAvailableMethods: true, submitDisabled: true, keyboardBack: true, viewportOverflow: false }));
      await context.close();
    }
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error.message); process.exitCode = 1; });
