// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { expect, test } from "@playwright/test";
import { buildPick, buildRecommendations } from "../../../src/test/fixtures";
import { mockApi } from "./api";

const buy = (rank: number, ticker: string) =>
  buildPick({ recommendation_id: `b${rank}`, rank, ticker, band: "Buy", display_score: 80 - rank, confidence: 70 });
const sell = (rank: number, ticker: string) =>
  buildPick({ recommendation_id: `s${rank}`, side: "sell", rank, ticker, band: "Sell", display_score: 20 + rank, confidence: 65 });

test("TS-UI-005 a run of 3 buys and 2 sells shows exactly those cards", async ({ page }) => {
  await mockApi(page, {
    "GET /api/v1/recommendations/latest": {
      body: buildRecommendations({ buys: [buy(1, "ORCL"), buy(2, "NVDA"), buy(3, "MSFT")], sells: [sell(1, "ZZZ"), sell(2, "YYY")] }),
    },
  });
  await page.goto("/");
  const buys = page.getByRole("region", { name: "Buys" });
  const sells = page.getByRole("region", { name: "Sells" });
  await expect(buys.getByRole("article")).toHaveCount(3);
  await expect(sells.getByRole("article")).toHaveCount(2);
  for (const t of ["ORCL", "NVDA", "MSFT"]) await expect(buys.getByRole("link", { name: t, exact: true })).toBeVisible();
  for (const t of ["ZZZ", "YYY"]) await expect(sells.getByRole("link", { name: t, exact: true })).toBeVisible();
  await expect(page.getByText(/No more qualifying/)).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Disclaimer" })).toBeVisible();
});

test("TS-UI-006 one buy shows one card and the no-more-qualifying-buys line", async ({ page }) => {
  await mockApi(page, {
    "GET /api/v1/recommendations/latest": {
      body: buildRecommendations({
        buys: [buy(1, "ORCL")],
        nearest_miss: { buy: { ticker: "XYZ", display_score: 61.2, reason: "score below the buy threshold of 65" } },
      }),
    },
  });
  await page.goto("/");
  const buys = page.getByRole("region", { name: "Buys" });
  await expect(buys.getByRole("article")).toHaveCount(1);
  await expect(buys.getByText("No more qualifying buys today. Showing 1 of 3.")).toBeVisible();
  await expect(buys.getByText(/Nearest candidate:/)).toContainText("XYZ");
});

test("TS-UI-008 buy and sell differ by shape and word, and survive a grayscale filter", async ({ page }) => {
  await mockApi(page, {
    "GET /api/v1/recommendations/latest": { body: buildRecommendations({ buys: [buy(1, "ORCL")], sells: [sell(1, "ZZZ")] }) },
  });
  await page.goto("/");
  await page.addStyleTag({ content: "html { filter: grayscale(1); }" });
  const buyBadge = page.getByRole("region", { name: "Buys" }).locator(".badge").first();
  const sellBadge = page.getByRole("region", { name: "Sells" }).locator(".badge").first();
  await expect(buyBadge).toHaveText("Buy");
  await expect(sellBadge).toHaveText("Sell");
  await expect(buyBadge.locator("svg")).toHaveAttribute("data-shape", "up");
  await expect(sellBadge.locator("svg")).toHaveAttribute("data-shape", "down");
});

test("TS-UI-011 the group filter shows a group view and restores the published picks", async ({ page }) => {
  await mockApi(page, {
    "GET /api/v1/recommendations/latest": { body: buildRecommendations({ buys: [buy(1, "ORCL"), buy(2, "NVDA")], sells: [] }) },
    "GET /api/v1/watchlist": {
      body: {
        id: 1, name: "Default", count: 1, max: 100, benchmarks: [], items: [],
        groups: [{ slug: "semis-datacenters", name: "Semis & Datacenters", position: 0, symbols: ["NVDA"] }],
      },
    },
    "GET /api/v1/rankings": {
      body: {
        date: "2026-11-13", run_id: "run-1", total: 1, limit: 50, offset: 0, excluded: [], disclaimer: "x",
        items: [{ rank: 1, ticker: "NVDA", display_score: 77, band: "Buy", confidence: 70, composite: 0.5, regime: "trending", st_dir_d: 1, st_dir_w: 1, bars_since_flip: 3, candidate: "buy", flags: [], groups: ["semis-datacenters"], picked: "buy", ribbon: "UUU" }],
      },
    },
  });
  await page.goto("/");
  await page.getByRole("group", { name: "Filter picks by watchlist" }).getByRole("button", { name: "Semis & Datacenters (1)" }).click();
  const view = page.getByRole("region", { name: "Group view: Semis & Datacenters" });
  await expect(view).toContainText("Published picks for all tickers are unchanged.");
  await page.getByRole("button", { name: "Show published picks" }).click();
  await expect(page.getByRole("region", { name: "Buys" }).getByRole("article")).toHaveCount(2);
});
