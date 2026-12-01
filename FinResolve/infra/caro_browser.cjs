// Execute in a browser container on the isolated CARO network.
// Read the synthetic Experience controller token from stdin without printing it.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const { randomUUID } = require("node:crypto");

async function run() {
  if (process.env.CARO_ACCEPTANCE_PROJECT !== "finresolve-caro-candidate") {
    throw new Error("Requires the isolated CARO Compose project");
  }
  let token = "";
  for await (const chunk of process.stdin) token += chunk;
  token = token.trim();
  assert.ok(token.length >= 10, "Missing controller test session");
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    await page.addInitScript((session) => {
      sessionStorage.setItem("finresolve_experience_session_token_v1", session);
    }, token);
    await page.goto("http://web:3000/experience/business/caro");
    await page.getByRole("heading", { name: "Công việc và đối soát" }).waitFor();
    await page.getByRole("heading", { name: "Đối soát quyết toán" }).waitFor();
    await page.getByRole("heading", { name: "Tình hình vận hành" }).waitFor();
    await page.getByText("Có chênh lệch", { exact: false }).first().waitFor();
    await page.getByText("Khớp trong phạm vi chứng từ nhập", { exact: false }).first().waitFor();
    assert.equal(await page.locator("main p[role=alert]").count(), 0);
    const stored = await page.request.get("http://api:8000/api/v1/experience/caro/settlements", {
      headers: { "X-Demo-Session": token },
    });
    assert.ok(stored.ok());
    const payment = (await stored.json()).items.flatMap((doc) =>
      doc.trust === "SYNTHETIC" ? doc.lines : []
    ).find((line) => line.kind === "PAYMENT");
    assert.ok(payment, "Seed the browser demo with the isolated HTTP acceptance");
    const suffix = randomUUID().slice(0, 10);
    const batch = "BROWSER-" + suffix;
    const payout = "PAYOUT-" + suffix;
    const at = new Date().toISOString();
    const csvHeader = "line_id,kind,reference,amount_minor,currency,occurred_at\n";

    async function upload(ref, kind, lines) {
      await page.getByLabel("Mã chứng từ", { exact: true }).fill(ref);
      await page.getByLabel("Mã đợt", { exact: true }).fill(batch);
      await page.getByLabel("Bắt đầu kỳ").fill(new Date(Date.now() - 3600000).toISOString());
      await page.getByLabel("Kết thúc kỳ").fill(new Date(Date.now() + 3600000).toISOString());
      await page.getByRole("combobox").selectOption(kind);
      await page.getByLabel("Chứng từ khai báo đủ dữ liệu").check();
      await page.getByLabel("Tệp CSV").setInputFiles({
        name: "caro-fixture.csv", mimeType: "text/csv", buffer: Buffer.from(csvHeader + lines),
      });
      await page.getByRole("button", { name: "Nhập chứng từ" }).click();
      await page.getByText(ref, { exact: false }).first().waitFor();
    }

    const amount = payment.amount_minor;
    await upload("REPORT-" + suffix, "SYNTHETIC_FIXTURE",
      ["sale,PAYMENT," + payment.reference + "," + amount + ",VND," + at,
       "payout,PAYOUT," + payout + "," + amount + ",VND," + at].join("\n"));
    await upload("CREDIT-" + suffix, "MERCHANT_IMPORTED_BANK_STATEMENT",
      "credit,BANK_CREDIT," + payout + "," + (amount - 200) + ",VND," + at);
    const discrepancy = page.getByRole("article").filter({ hasText: "CREDIT-" + suffix });
    await discrepancy.getByText("Có chênh lệch", { exact: false }).first().waitFor();
    const work = page.getByRole("article").filter({ hasText: batch })
      .filter({ has: page.getByRole("button", { name: "Tiếp nhận" }) });
    await work.getByRole("button", { name: "Tiếp nhận" }).click();
    await page.getByText(batch + " · Đã tiếp nhận", { exact: true }).waitFor();
    assert.equal(await page.locator("main p[role=alert]").count(), 0);
    console.log("CARO Chromium uploaded both statements and acknowledged a Finance work item");
  } finally {
    await browser.close();
  }
}

run().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
