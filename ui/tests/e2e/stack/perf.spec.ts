// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
// NFR-003 (TS-UI-039): the Today screen's first meaningful paint, taken as the first pick card or
// empty-side line being visible, is under 1.5 seconds from navigation start.
import { expect, test } from "@playwright/test";

const BUDGET_MS = 1500;

test("e2e_ui_today_first_meaningful_paint_under_1_5s", async ({ page }) => {
  // Warm the HTTP connection and server caches the way a returning user would have them.
  await page.goto("/settings");
  const start = Date.now();
  await page.goto("/");
  await expect(
    page.getByRole("region", { name: "Picks" }).getByRole("article").or(page.getByText(/No qualifying (buys|sells) today/)).first(),
  ).toBeVisible({ timeout: 10_000 });
  const elapsed = Date.now() - start;
  test.info().annotations.push({ type: "first-meaningful-paint-ms", description: String(elapsed) });
  console.log(`today first meaningful paint: ${elapsed} ms`);
  expect(elapsed).toBeLessThan(BUDGET_MS);
});
