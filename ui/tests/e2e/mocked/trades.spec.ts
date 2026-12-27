// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { expect, test } from "@playwright/test";
import { buildActiveTrade, buildActiveTrades, buildJournal, buildPaperTrade, buildTradeList, buildTradeSummary, buildTradingStatus } from "../../../src/test/fixtures";
import { mockApi } from "./api";

// TS-UI-935 (ADR-136): the Trades page, the Guide nav entry, and the Settings Alpaca section in a
// real browser, desktop and mobile widths. Every /api call is mocked; no Alpaca call is possible.
const populated = {
  "GET /api/v1/trades": { body: buildTradeList() },
  "GET /api/v1/trades/summary": { body: buildTradeSummary() },
  "GET /api/v1/trading/status": { body: buildTradingStatus({ gate: "on", enabled: true, key_configured: true }) },
};

test("TS-UI-935 e2e_ui_trades_page_shows_status_stats_and_trades_with_the_disclaimer", async ({ page }) => {
  await mockApi(page, populated);
  await page.goto("/trades");
  await expect(page.getByRole("heading", { level: 1, name: "Paper trades" })).toBeVisible();
  await expect(page.getByText("Paper trading is on.")).toBeVisible();
  await expect(page.getByRole("table", { name: "Paper trades" }).getByRole("link", { name: "ABC" })).toHaveAttribute("href", "/ticker/ABC");
  await expect(page.getByText(/not investment advice/i).first()).toBeVisible();
});

test("TS-UI-935 e2e_ui_trades_empty_state_explains_how_to_opt_in", async ({ page }) => {
  await mockApi(page, {
    "GET /api/v1/trades": { body: buildTradeList([]) },
    "GET /api/v1/trades/summary": { body: buildTradeSummary() },
  });
  await page.goto("/trades");
  await expect(page.getByText("No paper trades yet")).toBeVisible();
  await expect(page.getByText(/SUPERTRENDS_TRADING_ENABLED=true/)).toBeVisible();
  await page.locator("#main").getByRole("link", { name: "How risk and paper trades work" }).first().click();
  await expect(page).toHaveURL(/\/guide\/risk-and-trades$/);
  await expect(page.getByRole("heading", { level: 1, name: "How risk and paper trades work" })).toBeVisible();
});

for (const [name, size] of [
  ["desktop", { width: 1280, height: 800 }],
  ["mobile", { width: 390, height: 844 }],
] as const) {
  test(`TS-UI-935 e2e_ui_guide_nav_entry_after_trades_marks_active_${name}`, async ({ page }) => {
    await page.setViewportSize(size);
    await mockApi(page);
    await page.goto("/guide/risk-and-trades");
    const nav = page.getByRole("navigation", { name: "Primary" });
    const guide = nav.getByRole("link", { name: "Guide: How risk and paper trades work" });
    await expect(guide).toHaveText("Guide");
    await expect(guide).toHaveAttribute("aria-current", "page");
    await expect(nav.getByRole("link", { name: "Trades", exact: true })).toBeVisible();
    const names = await nav.getByRole("link").allTextContents();
    expect(names.indexOf("Guide")).toBe(names.indexOf("Runs") + 1);
    expect(names.indexOf("Signals guide")).toBe(names.indexOf("Guide") + 1);
    expect(names.indexOf("Settings")).toBe(names.indexOf("Signals guide") + 1);
  });
}

test("TS-UI-935 e2e_ui_settings_alpaca_section_has_no_key_inputs", async ({ page }) => {
  await mockApi(page, populated);
  await page.goto("/settings");
  await expect(page.getByRole("heading", { name: "Super Trends API token" })).toBeVisible();
  const alpaca = page.getByRole("region", { name: "Alpaca" });
  await expect(alpaca.getByText("Paper trading is on.")).toBeVisible();
  await expect(alpaca.locator("input")).toHaveCount(0);
});

// TS-UI-942 (FR-1522 to FR-1524): Active trades and Journal in a real browser, desktop and mobile.
const views = {
  ...populated,
  "GET /api/v1/trades/active": {
    body: buildActiveTrades([
      buildActiveTrade(),
      buildActiveTrade({ trade: buildPaperTrade({ id: 2, symbol: "XYZ", status: "filled", exit_reason: null }), exit_signal: "sell_signal" }),
    ]),
  },
  "GET /api/v1/trades/journal": { body: buildJournal() },
};

for (const [name, size] of [
  ["desktop", { width: 1280, height: 800 }],
  ["mobile", { width: 390, height: 844 }],
] as const) {
  test(`TS-UI-942 e2e_ui_active_trades_and_journal_${name}`, async ({ page }) => {
    await page.setViewportSize(size);
    await mockApi(page, views);
    await page.goto("/trades");
    await expect(page.getByRole("navigation", { name: "Paper trades views" })).toHaveCount(0);
    const nav = page.getByRole("navigation", { name: "Primary" });
    await nav.getByRole("link", { name: "Active trades" }).click();
    await expect(page).toHaveURL(/\/trades\/active$/);
    await expect(page.getByRole("heading", { level: 1, name: "Active paper trades" })).toBeVisible();
    await expect(page.getByText("Exit next session: sell pick on this ticker")).toBeVisible();
    await expect(page.getByText(/not investment advice/i).first()).toBeVisible();
    await nav.getByRole("link", { name: "Journal" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Trade journal" })).toBeVisible();
    await expect(page.getByRole("article", { name: /ABC buy, filled/ })).toBeVisible();
    await expect(page.getByText(/not investment advice/i).first()).toBeVisible();
  });
}
