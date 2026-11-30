// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { expect, test, type Page } from "@playwright/test";
import { buildBarsResponse, must } from "../../../src/test/barsFixtures";
import { buildAnalysis, buildPick, buildRecommendations, FIXTURE_DISCLAIMER } from "../../../src/test/fixtures";
import { mockApi } from "./api";

// The production CSP from src/supertrends/api/security_headers.py. vite preview sends none, so the
// document response is re-served with it to prove the chart library runs under the strict policy.
const CSP =
  "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; " +
  "connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; " +
  "form-action 'self'; frame-ancestors 'none'";

const bars = buildBarsResponse({ sessions: 60 });
const analysis = buildAnalysis({ band: "Buy", display_score: 78.4, confidence: 71, composite: 56.8 });

async function openTicker(page: Page, path = "/ticker/AAPL"): Promise<string[]> {
  await mockApi(page, {
    "GET /api/v1/tickers/AAPL/analysis": { body: analysis },
    "GET /api/v1/tickers/AAPL/bars": { body: bars },
    "GET /api/v1/recommendations": { body: buildRecommendations() },
  });
  await page.route("**/ticker/**", async (route) => {
    if (route.request().resourceType() !== "document") return route.fallback();
    const response = await route.fetch();
    await route.fulfill({ response, headers: { ...response.headers(), "content-security-policy": CSP } });
  });
  const violations: string[] = [];
  page.on("console", (msg) => {
    if (/Content Security Policy/i.test(msg.text())) violations.push(msg.text());
  });
  await page.goto(path);
  await expect(page.getByRole("application", { name: /^Price chart for AAPL/ })).toBeVisible();
  return violations;
}

test("TS-UI-016 the Supertrend series length and last value match the payload, under the strict CSP", async ({ page }) => {
  const violations = await openTicker(page);
  const st = must(bars.overlays["supertrend"]);
  const chart = page.getByRole("region", { name: "Chart" });
  await expect(chart).toHaveAttribute("data-supertrend-length", String(st.length));
  await expect(chart).toHaveAttribute("data-supertrend-last", String(must(st.at(-1))["value"]));
  await expect(chart.locator("canvas").first()).toBeVisible();
  await expect(page.getByRole("link", { name: "Charting by TradingView" })).toHaveAttribute("href", "https://www.tradingview.com/");
  await expect(page.getByRole("region", { name: "Disclaimer" })).toContainText(FIXTURE_DISCLAIMER);
  expect(violations).toEqual([]);
});

test("TS-UI-017 an overlay toggle persists across a reload", async ({ page }) => {
  await openTicker(page);
  const sma50 = page.getByRole("button", { name: "SMA 50", exact: true });
  await expect(sma50).toHaveAttribute("aria-pressed", "false");
  await sma50.click();
  await expect(sma50).toHaveAttribute("aria-pressed", "true");
  await page.reload();
  await expect(page.getByRole("button", { name: "SMA 50", exact: true })).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "Reset overlays" }).click();
  await expect(page.getByRole("button", { name: "SMA 50", exact: true })).toHaveAttribute("aria-pressed", "false");
});

test("TS-UI-018 the chart is keyboard reachable and has a data table alternative", async ({ page }) => {
  await openTicker(page);
  const region = page.getByRole("application", { name: /^Price chart for AAPL/ });
  await region.focus();
  await expect(region).toBeFocused();
  await page.keyboard.press("End");
  await expect(page.getByTestId("chart-live")).toContainText(`${must(bars.bars.at(-1)).t}: open`);
  await page.keyboard.press("ArrowLeft");
  await expect(page.getByTestId("chart-live")).toContainText(`${must(bars.bars.at(-2)).t}: open`);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("toolbar", { name: "Chart controls" })).toBeFocused();
  await page.getByRole("button", { name: "View as table" }).click();
  const table = page.getByRole("table", { name: /AAPL daily bars/ });
  await expect(table).toBeVisible();
  await expect(table.getByRole("row")).toHaveCount(bars.bars.length + 1);
  await page.getByRole("button", { name: "View as chart" }).click();
  await expect(region).toBeVisible();
});

test("TS-UI-023 a picked ticker draws the invalidation level from its pick", async ({ page }) => {
  await mockApi(page, {
    "GET /api/v1/tickers/AAPL/analysis": { body: buildAnalysis({ picked: { side: "buy", rank: 1, recommendation_id: "rec-7" } }) },
    "GET /api/v1/tickers/AAPL/bars": { body: bars },
    "GET /api/v1/recommendations": {
      body: buildRecommendations({ buys: [buildPick({ ticker: "AAPL", recommendation_id: "rec-7", invalidation: { level: 186.4, rule: "daily close below the Supertrend line" } })] }),
    },
  });
  await page.goto("/ticker/AAPL");
  await expect(page.getByRole("region", { name: "Key levels" })).toContainText("186.40: daily close below the Supertrend line");
  await expect(page.getByRole("region", { name: "Chart" })).toHaveAttribute("data-invalidation", "186.4");
});
