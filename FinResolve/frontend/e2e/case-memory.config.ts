import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: ".",
  testMatch: "case-memory.spec.ts",
  timeout: 80_000,
  workers: 1,
  outputDir: process.env.E2E_OUTPUT_DIR ?? "../.next/test-results/case-memory",
  use: {
    browserName: "chromium",
    channel: process.env.E2E_CHROMIUM_CHANNEL ?? "chrome",
    headless: true,
  },
});
