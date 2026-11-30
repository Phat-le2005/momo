import { expect, test } from "@playwright/test";

const web = process.env.E2E_BASE_URL ?? "http://localhost:3000";

test("verified case becomes advisory memory while missing payment stays unresolved", async ({ page }) => {
  await page.goto(`${web}/experience`);
  const scenario = page.getByRole("combobox", { name: "Tình huống chạy thử" });
  const create = page.getByRole("button", { name: "Chạy thử một đơn MOCK" });
  const memory = page.locator("details").filter({ hasText: "Bộ nhớ hồ sơ" });
  const result = page.getByRole("heading", { name: "Kết quả xử lý" }).locator("..").locator("..");

  await scenario.selectOption("payment_sync");
  await create.click();
  const approve = page.getByRole("button", { name: "Phê duyệt mô phỏng" });
  await expect(approve).toBeVisible({ timeout: 20_000 });
  const verifiedCase = new URL(page.url()).searchParams.get("case");
  expect(verifiedCase).toMatch(/^CASE-/);
  await approve.click();
  await expect(result.getByText("Đã kiểm chứng", { exact: true })).toBeVisible({
    timeout: 40_000,
  });
  await memory.locator("summary").click();
  await expect(memory.getByText(/RUN-.+SEQUENTIAL/)).toBeVisible();

  await scenario.selectOption("missing_payment");
  await create.click();
  await expect(result.getByText("Chờ bằng chứng", { exact: true })).toBeVisible({
    timeout: 20_000,
  });
  await memory.locator("summary").click();
  await expect(memory.getByRole("heading", { name: "Ca đã kiểm chứng từng gặp" })).toBeVisible();
  await expect(memory.getByText(verifiedCase!, { exact: false })).toBeVisible();
  await expect(approve).toHaveCount(0);
  console.log(
    `Verified ${verifiedCase}; reused by ${new URL(page.url()).searchParams.get("case")} (WAITING_EVIDENCE)`,
  );
});
