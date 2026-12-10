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

const weighted = buildAnalysis({
  band: "Buy",
  display_score: 78.4,
  regime: "trending",
  market_regime: "risk_on",
  adjustments: ["trending regime", "earnings in 3 days"],
  flags: ["event_risk"],
  event_risk: true,
  days_to_earnings: 3,
  factors: [
    { id: "supertrend", score: 100, weight: 24.0, base_weight: 20, contribution: 24, quality: "ok", reasons: ["Daily Supertrend flipped up 3 bars ago"] },
    { id: "fundamentals", score: 42, weight: 11.5, base_weight: 8, contribution: 4.8, quality: "ok", reasons: [] },
  ],
  fundamentals: { score: 42, quality: "ok", items: [{ name: "revenue_growth_score", value: 12, unit: "points", reason: "Revenue growth above peers" }] },
  narrative: { text: "Trend is up and momentum agrees.", source: "llm", model: "mock-model-1" },
});

async function openWeighted(page: Page, body = weighted): Promise<void> {
  await mockApi(page, {
    "GET /api/v1/tickers/AAPL/analysis": { body },
    "GET /api/v1/tickers/AAPL/bars": { body: bars },
  });
  await page.goto("/ticker/AAPL");
}

test("TS-UI-027 e2e_us009_regime_badge_and_weights_adjusted_explanation_with_before_after", async ({ page }) => {
  await openWeighted(page);
  const regime = page.getByRole("region", { name: "Regime" });
  await expect(regime.locator(".regime-badge")).toHaveText("Trending");
  await expect(regime).toContainText("Market: Risk on");
  await expect(regime).toContainText("Weights adjusted: trending regime, earnings in 3 days.");
  await regime.getByRole("button", { name: "Show base vs adjusted weights" }).click();
  const table = regime.getByRole("table", { name: "Base and adjusted weights" });
  await expect(table.getByRole("row", { name: /Supertrend 20.0 24.0/ })).toBeVisible();
  await expect(table.getByRole("row", { name: /Fundamentals 8.0 11.5/ })).toBeVisible();
  await expect(page.getByRole("region", { name: "Summary" })).toContainText("Written by a language model (mock-model-1)");
  await expect(page.getByRole("region", { name: "Disclaimer" })).toContainText(FIXTURE_DISCLAIMER);
});

test("TS-UI-028 e2e_us010_earnings_countdown_and_event_risk_flag_shown", async ({ page }) => {
  await openWeighted(page);
  await expect(page.getByRole("region", { name: "Summary" })).toContainText("Event risk: earnings in 3 trading days");
  const fundamentals = page.getByRole("region", { name: "Fundamentals" });
  await expect(fundamentals).toContainText("Earnings in 3 trading days");
  await expect(fundamentals).toContainText("Revenue growth above peers");
  await expect(page.getByRole("region", { name: "Disclaimer" })).toContainText(FIXTURE_DISCLAIMER);
});

test("TS-UI-028 no event risk flag and a template tag when nothing fired", async ({ page }) => {
  await openWeighted(
    page,
    buildAnalysis({ regime: "ranging", adjustments: [], event_risk: false, days_to_earnings: 12, narrative: { text: "Plain words.", source: "template", model: null } }),
  );
  const summary = page.getByRole("region", { name: "Summary" });
  await expect(summary.locator(".regime-badge")).toHaveText("Ranging");
  await expect(summary).not.toContainText("Event risk");
  await expect(summary).toContainText("Template text");
});
