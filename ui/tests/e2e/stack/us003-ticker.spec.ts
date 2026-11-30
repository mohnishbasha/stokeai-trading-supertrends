// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { expect, test, type Page } from "@playwright/test";
import { api, runDate } from "./stack";

// US-003, US-005, US-007 (Ticker half) against the published fixture run: the screen must show what
// the API says, so every expectation is read from the API first.

type Pick = { ticker: string; invalidation: { level: number; rule: string } };
type Latest = { buys: Pick[]; sells: Pick[] };
type Analysis = {
  supertrend: { dir_d: number | null; dir_w: number | null; bars_since_flip: number | null };
};
type StPoint = { t: string | null; value: number | null; dir: number | null };
type Bars = { overlays: Record<string, unknown> };

async function firstPick(): Promise<Pick | undefined> {
  const latest = await api<Latest>("/api/v1/recommendations/latest");
  expect(latest.status).toBe(200);
  return [...latest.body.buys, ...latest.body.sells][0];
}

function word(dir: number | null): string {
  return dir === 1 ? "Up" : dir === -1 ? "Down" : "n/a";
}

async function openTicker(page: Page, symbol: string): Promise<Bars> {
  const barsResponse = page.waitForResponse((r) => r.url().includes(`/api/v1/tickers/${symbol}/bars`) && r.ok());
  await page.goto(`/ticker/${symbol}`);
  const bars = (await (await barsResponse).json()) as Bars;
  await expect(page.getByRole("application", { name: new RegExp(`^Price chart for ${symbol}`) })).toBeVisible();
  return bars;
}

test("e2e_us003_ticker_shows_supertrend_direction_and_bars_since_flip", async ({ page }) => {
  const pick = await firstPick();
  if (pick === undefined) {
    test.skip(true, `the run for ${runDate()} published no picks`);
    return;
  }
  const analysis = await api<Analysis>(`/api/v1/tickers/${pick.ticker}/analysis`);
  expect(analysis.status).toBe(200);
  const st = analysis.body.supertrend;
  await openTicker(page, pick.ticker);
  await expect(page.getByRole("heading", { level: 1, name: pick.ticker })).toBeVisible();
  const summary = page.getByRole("region", { name: "Summary" });
  const flip = st.bars_since_flip === null ? "" : `, flipped ${String(st.bars_since_flip)} bars ago`;
  await expect(summary).toContainText(`Supertrend: ${word(st.dir_d)} daily, ${word(st.dir_w)} weekly${flip}`);
  await expect(summary.getByRole("img").first()).toBeVisible();
  await expect(page.getByRole("region", { name: "Disclaimer" })).toBeVisible();
});

test("e2e_us005_chart_supertrend_series_length_and_last_value_match_api", async ({ page }) => {
  const pick = await firstPick();
  if (pick === undefined) {
    test.skip(true, `the run for ${runDate()} published no picks`);
    return;
  }
  const bars = await openTicker(page, pick.ticker);
  const series = (bars.overlays["supertrend"] as StPoint[]).filter((p) => p.t !== null && p.value !== null && p.dir !== null);
  expect(series.length).toBeGreaterThan(0);
  const chart = page.getByRole("region", { name: "Chart" });
  await expect(chart).toHaveAttribute("data-supertrend-length", String(series.length));
  await expect(chart).toHaveAttribute("data-supertrend-last", String(series.at(-1)?.value));
  await expect(chart.locator("canvas").first()).toBeVisible();
  // US-005: the overlay controls are there, and a toggle survives a reload (per browser).
  const sma50 = page.getByRole("button", { name: "SMA 50", exact: true });
  const before = await sma50.getAttribute("aria-pressed");
  await sma50.click();
  const after = before === "true" ? "false" : "true";
  await expect(sma50).toHaveAttribute("aria-pressed", after);
  await page.reload();
  await expect(page.getByRole("button", { name: "SMA 50", exact: true })).toHaveAttribute("aria-pressed", after);
  await page.getByRole("button", { name: "Reset overlays" }).click();
  // The data table alternative lists the bars.
  await page.getByRole("button", { name: "View as table" }).click();
  await expect(page.getByRole("table", { name: new RegExp(`${pick.ticker} daily bars`) })).toBeVisible();
});

test("e2e_us007_ticker_shows_the_published_invalidation_level", async ({ page }) => {
  const pick = await firstPick();
  if (pick === undefined) {
    test.skip(true, `the run for ${runDate()} published no picks`);
    return;
  }
  await openTicker(page, pick.ticker);
  await expect(page.getByRole("region", { name: "Key levels" })).toContainText(
    `${pick.invalidation.level.toFixed(2)}: ${pick.invalidation.rule}`,
  );
  await expect(page.getByRole("region", { name: "Chart" })).toHaveAttribute("data-invalidation", String(pick.invalidation.level));
});
