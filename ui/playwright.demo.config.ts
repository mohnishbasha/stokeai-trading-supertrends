// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { defineConfig, devices } from "@playwright/test";

// The visual report of `make demo-verify` (scripts/demo_verify.py): the demo spec against a
// running demo (DEMO_BASE_URL, default http://localhost:8090). No web server here; `make demo` starts it.
export default defineConfig({
  testDir: "./tests/e2e/demo",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 20_000 },
  reporter: [["list"]],
  outputDir: "test-results/demo",
  use: {
    baseURL: process.env["DEMO_BASE_URL"] ?? "http://localhost:8090",
    viewport: { width: 1280, height: 900 },
    trace: "off",
  },
  projects: [{ name: "demo-chromium", use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 900 } } }],
});
