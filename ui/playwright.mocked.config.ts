// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { defineConfig, devices } from "@playwright/test";

// Mocked E2E: the built UI served by `vite preview`, every /api call answered by page.route.
// No backend is needed. Port from E2E_PORT (default 4173). Run: npm run e2e:mocked
const port = Number(process.env["E2E_PORT"] ?? "4173");

export default defineConfig({
  testDir: "./tests/e2e/mocked",
  fullyParallel: true,
  forbidOnly: Boolean(process.env["CI"]),
  retries: process.env["CI"] ? 1 : 0,
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report/mocked" }]],
  use: { baseURL: `http://127.0.0.1:${port}`, trace: "retain-on-failure" },
  projects: [{ name: "mocked-chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    command: `npm run build && npx vite preview --host 127.0.0.1 --port ${port} --strictPort`,
    url: `http://127.0.0.1:${port}`,
    reuseExistingServer: !process.env["CI"],
    timeout: 120_000,
  },
});
