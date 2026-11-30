// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
// US-008 on the Track Record screen against the real API (TS-UI-024 to TS-UI-026). The stack has
// one freshly published run, so the outcome tracker has no forward bars yet: the screen is
// checked in whichever state the API reports (empty, or filled with outcomes), never skipped.
import { expect, test } from "@playwright/test";
import { api } from "./stack";

interface TrackRecord {
  picks_total: number;
  picks: { outcomes: Record<string, unknown> }[];
  stats: { n: number; small_sample: boolean }[];
}

interface Backtests {
  hypothetical: boolean;
  items: { id: string }[];
}

test("e2e_us008_track_record_screen_matches_the_api_and_shows_the_disclaimer", async ({ page }) => {
  const { status, body } = await api<TrackRecord>("/api/v1/track-record?limit=25");
  expect(status).toBe(200);
  await page.goto("/track-record");
  await expect(page.getByRole("heading", { level: 1, name: "Track record" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Disclaimer" })).toContainText("Past and backtested performance does not predict future results");
  if (body.picks_total === 0) {
    await expect(page.getByText("No past picks yet")).toBeVisible();
    return;
  }
  const buys = page.getByRole("region", { name: "Buys at 5 trading days" });
  await expect(buys).toBeVisible();
  // Every statistic prints its sample size beside it.
  await expect(buys.locator(".stat-tile")).toHaveCount(4);
  for (const text of await buys.locator(".stat-tile").allInnerTexts()) expect(text).toMatch(/n = \d/);
  const rows = page.getByRole("table", { name: "Past picks and outcomes" }).locator("tbody tr");
  await expect(rows).toHaveCount(Math.min(body.picks_total, 25));
  const classes = await rows.evaluateAll((els) => els.map((el) => el.className));
  expect(new Set(classes).size).toBe(1);
});

test("e2e_us008_backtest_tab_separate_and_labeled_hypothetical_on_the_stack", async ({ page }) => {
  const { status, body } = await api<Backtests>("/api/v1/backtests");
  expect(status).toBe(200);
  expect(body.hypothetical).toBe(true);
  await page.goto("/track-record");
  await page.getByRole("tab", { name: "Backtest (hypothetical)" }).click();
  const panel = page.getByRole("region", { name: "Backtest (hypothetical)" });
  await expect(panel.getByRole("note").first()).toContainText("Hypothetical: backtested, not real trading");
  await expect(page.getByRole("table", { name: "Past picks and outcomes" })).toHaveCount(0);
  if (body.items.length === 0) {
    await expect(panel.getByText("No backtests yet")).toBeVisible();
    return;
  }
  for (const text of await panel.locator(".stat-tile").allInnerTexts()) expect(text).toMatch(/hypothetical/i);
});
