// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { expect, test } from "@playwright/test";
import { buildBacktestDetail, buildBacktestList, buildTrackRecord } from "../../../src/test/fixtures";
import { mockApi } from "./api";

const base = {
  "GET /api/v1/track-record": { body: buildTrackRecord() },
  "GET /api/v1/backtests": { body: buildBacktestList() },
  "GET /api/v1/backtests/01BACKTEST0000000000000001": { body: buildBacktestDetail() },
};

test("e2e_us008_track_record_tiles_show_sample_sizes_and_small_sample_label", async ({ page }) => {
  await mockApi(page, base);
  await page.goto("/track-record");
  const buys = page.getByRole("region", { name: "Buys at 5 trading days" });
  await expect(buys.getByText("n = 150")).toHaveCount(4);
  await expect(buys.getByText("Small sample")).toHaveCount(0);
  const sells = page.getByRole("region", { name: "Sells at 5 trading days" });
  await expect(sells.getByText("n = 12")).toHaveCount(4);
  await expect(sells.getByText("Small sample")).toHaveCount(4);
  await page.getByRole("tab", { name: "20 days" }).click();
  await expect(page.getByRole("region", { name: "Buys at 20 trading days" })).toBeVisible();
  await expect(page).toHaveURL(/horizon=20/);
  await expect(page.getByRole("region", { name: "Disclaimer" })).toContainText("Past and backtested performance does not predict future results");
});

test("e2e_us008_track_record_losing_picks_shown_with_equal_prominence", async ({ page }) => {
  await mockApi(page, base);
  await page.goto("/track-record");
  const rows = page.getByRole("table", { name: "Past picks and outcomes" }).locator("tbody tr");
  await expect(rows).toHaveCount(3);
  await expect(rows.locator(".outcome")).toHaveText(["Hit", "Miss", "Miss"]);
  // Same class, same size and weight for the winner and each loser, none dimmed.
  const style = await rows.locator(".outcome").evaluateAll((els) =>
    els.map((el) => {
      const s = getComputedStyle(el);
      const box = el.getBoundingClientRect();
      return `${s.fontWeight}|${s.fontSize}|${s.opacity}|${Math.round(box.height)}`;
    }),
  );
  expect(new Set(style).size).toBe(1);
  const rowStyle = await rows.evaluateAll((els) => els.map((el) => `${getComputedStyle(el).opacity}|${getComputedStyle(el).color}`));
  expect(new Set(rowStyle).size).toBe(1);
  await expect(rows.first().locator("a").first()).toHaveText("GHI");
});

test("e2e_us008_track_record_filters_are_sent_to_the_api_and_kept_in_the_url", async ({ page }) => {
  const seen: string[] = [];
  await mockApi(page, {
    ...base,
    "GET /api/v1/track-record": (route) => {
      seen.push(route.request().url());
      return { body: buildTrackRecord() };
    },
  });
  await page.goto("/track-record");
  await page.getByLabel("Side").selectOption("sell");
  await page.getByLabel("From").fill("2026-01-01");
  await expect(page).toHaveURL(/side=sell/);
  await expect(page).toHaveURL(/from=2026-01-01/);
  await expect.poll(() => seen.some((u) => u.includes("side=sell") && u.includes("from=2026-01-01"))).toBe(true);
});

test("e2e_us008_backtest_tab_separate_and_labeled_hypothetical", async ({ page }) => {
  await mockApi(page, base);
  await page.goto("/track-record");
  await expect(page.getByRole("table", { name: "Past picks and outcomes" })).toBeVisible();
  await page.getByRole("tab", { name: "Backtest (hypothetical)" }).click();
  await expect(page).toHaveURL(/tab=backtest/);
  await expect(page.getByRole("table", { name: "Past picks and outcomes" })).toHaveCount(0);
  const panel = page.getByRole("region", { name: "Backtest (hypothetical)" });
  await expect(panel.getByRole("region", { name: /Buys at 5 trading days/ })).toBeVisible();
  const tiles = panel.locator(".stat-tile");
  await expect(tiles).toHaveCount(8);
  for (const text of await tiles.allInnerTexts()) expect(text).toMatch(/hypothetical/i);
  await expect(panel.locator("figure")).toContainText(/hypothetical/i);
  await expect(panel.getByRole("note").first()).toContainText("Hypothetical: backtested, not real trading");
});

test("e2e_us008_track_record_empty_state_when_no_outcomes", async ({ page }) => {
  await mockApi(page, {
    ...base,
    "GET /api/v1/track-record": { body: buildTrackRecord({ picks: [], picks_total: 0, stats: [], distributions: [] }) },
  });
  await page.goto("/track-record");
  await expect(page.getByText("No past picks yet")).toBeVisible();
  await expect(page.getByRole("region", { name: "Disclaimer" })).toBeVisible();
});
