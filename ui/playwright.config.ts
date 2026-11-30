// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { defineConfig } from "@playwright/test";

// Real-stack E2E against a running deployment (smoke convention: SMOKE_BASE_URL).
// The mocked suite lives in tests/e2e/mocked and runs from playwright.mocked.config.ts.
export default defineConfig({
  testDir: "./tests/e2e",
  testIgnore: ["mocked/**", "demo/**"],
  use: { baseURL: process.env["SMOKE_BASE_URL"] ?? "http://localhost:8080" },
  reporter: [["list"], ["html", { open: "never" }]],
});
