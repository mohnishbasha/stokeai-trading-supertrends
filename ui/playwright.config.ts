// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { defineConfig, devices } from "@playwright/test";

// Real-stack E2E against `make up` (S4-T08), driven like the smoke suite: SMOKE_BASE_URL for the
// stack, SUPERTRENDS_API_TOKEN for writes, E2E_RUN_DATE for the run the global setup publishes.
// Run: make e2e. The mocked suite lives in tests/e2e/mocked (playwright.mocked.config.ts) and the
// demo screenshots in tests/e2e/demo.
export default defineConfig({
  testDir: "./tests/e2e/stack",
  globalSetup: "./tests/e2e/stack/global-setup.ts",
  // One stack, shared state (watchlist, runs): run the stories one at a time.
  workers: 1,
  fullyParallel: false,
  forbidOnly: Boolean(process.env["CI"]),
  retries: process.env["CI"] ? 1 : 0,
  timeout: 60_000,
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report/stack" }]],
  outputDir: "test-results/stack",
  use: {
    baseURL: process.env["SMOKE_BASE_URL"] ?? "http://localhost:8080",
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },
  projects: [{ name: "stack-chromium", use: { ...devices["Desktop Chrome"] } }],
});
