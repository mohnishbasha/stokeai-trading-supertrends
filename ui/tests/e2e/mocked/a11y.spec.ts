// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { buildBarsResponse, must } from "../../../src/test/barsFixtures";
import {
  buildAnalysis,
  buildBacktestDetail,
  buildBacktestList,
  buildPick,
  buildProblem,
  buildRankings,
  buildRecommendations,
  buildRun,
  buildRunDetail,
  buildRunList,
  buildTrackRecord,
  buildTradeList,
  buildTradeSummary,
  buildActiveTrade,
  buildActiveTrades,
  buildJournal,
  buildTradingStatus,
  buildWatchlist,
  buildWatchlistItem,
  FIXTURE_DATE,
} from "../../../src/test/fixtures";
import { mockApi, type Routes } from "./api";

// NFR-011 and DESIGN accessibility rules, run in the real browser so layout, contrast and focus
// styles are real (jsdom cannot judge them; see TS-A11Y-003 and TS-A11Y-014).
const bars = buildBarsResponse({ sessions: 60 });
const analysis = buildAnalysis({ band: "Buy", display_score: 78.4, confidence: 71, composite: 56.8 });

const routes: Routes = {
  "GET /api/v1/recommendations": { body: buildRecommendations() },
  "GET /api/v1/rankings": { body: buildRankings() },
  "GET /api/v1/tickers/AAPL/analysis": { body: analysis },
  "GET /api/v1/tickers/AAPL/bars": { body: bars },
  "GET /api/v1/watchlist": {
    body: buildWatchlist({
      count: 1,
      groups: [{ slug: "semis-datacenters", name: "Semis & Datacenters", position: 1, symbols: ["NVDA"] }],
      items: [buildWatchlistItem({ symbol: "NVDA", name: "Nvidia", groups: ["semis-datacenters"] })],
    }),
  },
  "GET /api/v1/track-record": { body: buildTrackRecord() },
  "GET /api/v1/backtests": { body: buildBacktestList() },
  "GET /api/v1/backtests/01BACKTEST0000000000000001": { body: buildBacktestDetail() },
  "GET /api/v1/runs": { body: buildRunList([buildRun()]) },
  "GET /api/v1/runs/run-1": { body: buildRunDetail() },
  "GET /api/v1/trades": { body: buildTradeList() },
  "GET /api/v1/trades/summary": { body: buildTradeSummary() },
  "GET /api/v1/trades/active": { body: buildActiveTrades([buildActiveTrade(), buildActiveTrade({ exit_signal: "invalidated" })]) },
  "GET /api/v1/trades/journal": { body: buildJournal() },
  "GET /api/v1/trading/status": {
    body: buildTradingStatus({
      gate: "on",
      enabled: true,
      key_configured: true,
      breaker: { tripped: true, peak_equity: 100000, equity: 84000, drawdown_pct: 16, limit_pct: 15 },
    }),
  },
};

const PATHS: Record<string, string> = {
  today: "/",
  ticker: "/ticker/AAPL",
  watchlist: "/watchlist",
  "track-record": "/track-record",
  runs: "/runs",
  trades: "/trades",
  "trades-active": "/trades/active",
  "trades-journal": "/trades/journal",
  guide: "/guide/risk-and-trades",
  settings: "/settings",
  date: `/date/${FIXTURE_DATE}`,
};

async function setTheme(page: Page, theme: "dark" | "light"): Promise<void> {
  await page.addInitScript((t) => {
    localStorage.setItem("supertrends.ui", JSON.stringify({ state: { theme: t, overlays: {} }, version: 0 }));
  }, theme);
}

async function settle(page: Page, path: string): Promise<void> {
  await page.goto(path);
  await expect(page.locator("#main h1")).toBeVisible();
  await expect(page.locator(".skeleton")).toHaveCount(0);
}

async function seriousViolations(page: Page): Promise<string[]> {
  const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
  return result.violations
    .filter((v) => v.impact === "serious" || v.impact === "critical")
    .map((v) => `${v.id} [${v.impact}] ${v.nodes.map((n) => n.target.join(" ")).join(" | ")}`);
}

for (const [theme, id] of [["dark", "TS-A11Y-001"], ["light", "TS-A11Y-002"]] as const) {
  for (const [name, path] of Object.entries(PATHS)) {
    test(`${id} e2e_a11y_axe_zero_serious_or_critical_on_every_route_${theme}_theme: ${name}`, async ({ page }) => {
      await setTheme(page, theme);
      await mockApi(page, routes);
      await settle(page, path);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      expect(await seriousViolations(page)).toEqual([]);
    });
  }
}

for (const theme of ["dark", "light"] as const) {
  test(`TS-UI-927 e2e_a11y_open_disclosures_on_today_and_watchlist_${theme}_theme`, async ({ page }) => {
    await setTheme(page, theme);
    const rich = buildPick({
      ticker: "ORCL",
      narrative: { text: "ORCL trades above its Supertrend line. ".repeat(8).trim(), source: "template", model: null },
      levels: { next_target: 236, resistance: [229.5, 236], support: [215.1, 208.7], cloud_34_50: [206.3, 210.8], fib: { "0.618": 220.5 } },
    });
    await mockApi(page, { ...routes, "GET /api/v1/recommendations/latest": { body: buildRecommendations({ buys: [rich] }) } });
    await settle(page, "/");
    const levels = page.getByRole("button", { name: "All levels for ORCL" });
    await levels.click();
    await expect(levels).toHaveAttribute("aria-expanded", "true");
    await page.getByRole("button", { name: "Read more of the ORCL narrative" }).click();
    expect(await seriousViolations(page)).toEqual([]);
    await settle(page, "/watchlist");
    await page.getByRole("button", { name: "Manage lists" }).click();
    await page.getByRole("button", { name: "Edit lists for NVDA" }).click();
    expect(await seriousViolations(page)).toEqual([]);
  });
}

test("TS-A11Y-004 e2e_a11y_buy_sell_distinguished_by_label_icon_or_shape_not_color_alone", async ({ page }) => {
  await mockApi(page, routes);
  await settle(page, "/");
  const buy = page.getByRole("region", { name: "Buys" }).locator(".badge--buy").first();
  const sell = page.getByRole("region", { name: "Sells" }).locator(".badge--sell").first();
  await expect(buy).toContainText(/buy/i);
  await expect(sell).toContainText(/sell/i);
  // Different words and different glyph geometry: grayscale or color-blind users lose nothing.
  const shape = (badge: typeof buy) => badge.locator("svg").first().evaluate((el) => el.innerHTML);
  const buyShape = await shape(buy);
  const sellShape = await shape(sell);
  expect(buyShape).not.toBe("");
  expect(sellShape).not.toBe("");
  expect(buyShape).not.toBe(sellShape);
  // The same holds with every color rule removed (a grayscale rendering).
  await page.addStyleTag({ content: "html { filter: grayscale(1); }" });
  await expect(buy).toBeVisible();
  await expect(sell).toBeVisible();
});

test("TS-A11Y-005 e2e_a11y_trend_ribbon_has_text_alternative_for_direction_changes", async ({ page }) => {
  await mockApi(page, routes);
  await settle(page, "/");
  const ribbon = page.getByRole("region", { name: "Buys" }).locator(".ribbon").first();
  const label = await ribbon.getAttribute("aria-label");
  const text = label ?? (await ribbon.locator("[aria-label]").first().getAttribute("aria-label"));
  expect(text ?? "").toMatch(/up|down/i);
  expect(text ?? "").toMatch(/flip|change/i);
  // Up cells are tall, down cells short: direction is also encoded by height.
  const heights = await ribbon.locator(".ribbon__track rect, .ribbon__cell").evaluateAll((els) =>
    new Set(els.map((el) => Math.round(el.getBoundingClientRect().height))).size,
  );
  expect(heights).toBeGreaterThan(1);
});

test("TS-A11Y-006 e2e_a11y_score_dial_exposes_value_and_band_to_assistive_tech", async ({ page }) => {
  await mockApi(page, routes);
  await settle(page, "/");
  const dial = page.getByRole("region", { name: "Buys" }).getByRole("img", { name: /^Score 82/ }).first();
  await expect(dial).toHaveAttribute("aria-label", /Score 82.* out of 100, band Strong Buy/i);
});

test("TS-A11Y-007 e2e_a11y_keyboard_only_navigation_reaches_every_interactive_element", async ({ page }) => {
  await mockApi(page, routes);
  for (const path of ["/", "/ticker/AAPL", "/watchlist", "/track-record", "/runs", "/settings"]) {
    await settle(page, path);
    const interactive = await page.locator("#main a[href], #main button:not([disabled]), #main input:not([disabled]), #main select, #main [tabindex]:not([tabindex='-1'])").evaluateAll((els) =>
      els.filter((el) => (el as HTMLElement).offsetParent !== null).map((el) => el as HTMLElement),
    ).then((els) => els.length);
    expect(interactive).toBeGreaterThan(0);
    const reached = new Set<string>();
    for (let i = 0; i < 400; i += 1) {
      await page.keyboard.press("Tab");
      const id = await page.evaluate(() => {
        const el = document.activeElement as HTMLElement | null;
        if (el === null || el === document.body) return "body";
        if (!el.dataset["a11yId"]) el.dataset["a11yId"] = String(Math.random());
        return el.dataset["a11yId"];
      });
      if (id !== "body") reached.add(id);
      if (reached.size > 0 && (await page.evaluate(() => document.activeElement === document.body))) break;
    }
    // Every visible interactive element inside main took focus at least once.
    const unreached = await page.evaluate(() => {
      const sel = "#main a[href], #main button:not([disabled]), #main input:not([disabled]), #main select, #main textarea, #main [tabindex]:not([tabindex='-1'])";
      return Array.from(document.querySelectorAll<HTMLElement>(sel))
        .filter((el) => el.offsetParent !== null && !el.dataset["a11yId"])
        // Roving tabindex (tabs, toolbars): the other members are reached with arrow keys.
        .filter((el) => el.getAttribute("tabindex") !== "-1")
        // Radios of one group share a single tab stop; arrow keys move inside the group.
        .filter((el) => !(el instanceof HTMLInputElement && el.type === "radio" && document.querySelector(`input[type=radio][name="${el.name}"][data-a11y-id]`) !== null))
        .map((el) => `${el.tagName.toLowerCase()}${el.getAttribute("aria-label") ? `[${el.getAttribute("aria-label")}]` : ""}`);
    });
    expect(unreached, path).toEqual([]);
  }
});

test("TS-A11Y-008 e2e_a11y_focus_visible_on_all_controls_and_chart_keyboard_reachable", async ({ page }) => {
  await mockApi(page, routes);
  await settle(page, "/ticker/AAPL");
  await expect(page.getByRole("application", { name: /^Price chart for AAPL/ })).toBeVisible();
  const missing: string[] = [];
  for (let i = 0; i < 60; i += 1) {
    await page.keyboard.press("Tab");
    const info = await page.evaluate(() => {
      const el = document.activeElement as HTMLElement | null;
      if (el === null || el === document.body) return null;
      const s = getComputedStyle(el);
      const ring = s.outlineStyle !== "none" && parseFloat(s.outlineWidth) >= 2;
      const shadow = s.boxShadow !== "none";
      return { name: `${el.tagName.toLowerCase()}.${el.className}`, ok: el.matches(":focus-visible") && (ring || shadow) };
    });
    if (info !== null && !info.ok) missing.push(info.name);
  }
  expect(missing).toEqual([]);
  const chart = page.getByRole("application", { name: /^Price chart for AAPL/ });
  await chart.focus();
  await expect(chart).toBeFocused();
  await page.keyboard.press("End");
  await expect(page.getByTestId("chart-live")).toContainText(`${must(bars.bars.at(-1)).t}: open`);
});

test("TS-A11Y-009 e2e_a11y_chart_has_data_table_alternative_with_same_values", async ({ page }) => {
  await mockApi(page, routes);
  await settle(page, "/ticker/AAPL");
  await page.getByRole("button", { name: "View as table" }).click();
  const table = page.getByRole("table", { name: /AAPL daily bars/ });
  await expect(table.getByRole("row")).toHaveCount(bars.bars.length + 1);
  const newest = must(bars.bars.at(-1));
  const first = table.locator("tbody tr").first();
  await expect(first).toContainText(newest.t);
  await expect(first).toContainText(newest.c.toFixed(2));
});

test("TS-A11Y-010 e2e_a11y_error_and_empty_states_announced_via_live_region_or_role_alert", async ({ page }) => {
  await mockApi(page, {
    ...routes,
    "GET /api/v1/recommendations/latest": { status: 500, body: buildProblem({ detail: "Store unavailable." }) },
  });
  await page.goto("/");
  await expect(page.getByRole("alert")).toContainText("Could not load today's picks");
  // Empty state: no picks at all.
  const empty = buildRecommendations({ buys: [], sells: [] });
  await mockApi(page, { "GET /api/v1/recommendations/latest": { body: empty } });
  await page.reload();
  await expect(page.locator("#main [role='status'], #main [role='alert'], #main [aria-live]").first()).toBeVisible();
});

test("TS-A11Y-011 e2e_a11y_reduced_motion_preference_disables_animations", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await mockApi(page, {
    ...routes,
    "GET /api/v1/recommendations/latest": () => ({ body: buildRecommendations() }),
  });
  await page.goto("/");
  await expect(page.locator("#main h1")).toBeVisible();
  const offenders = await page.evaluate(() =>
    Array.from(document.querySelectorAll<HTMLElement>("body *"))
      .filter((el) => {
        const s = getComputedStyle(el);
        const animated = s.animationName !== "none" && parseFloat(s.animationDuration) > 0.01;
        const transitions = s.transitionDuration.split(",").some((d) => parseFloat(d) > 0.01) && s.transitionProperty !== "none";
        return animated || transitions;
      })
      .map((el) => `${el.tagName.toLowerCase()}.${el.className}`),
  );
  expect(offenders).toEqual([]);
});

test("TS-A11Y-012 e2e_a11y_text_resize_200_percent_no_loss_of_content", async ({ page }) => {
  await mockApi(page, routes);
  for (const path of ["/", "/ticker/AAPL", "/watchlist", "/track-record", "/runs", "/settings"]) {
    await page.goto(path);
    await page.addStyleTag({ content: "html { font-size: 200% !important; }" });
    await expect(page.locator("#main h1")).toBeVisible();
    await expect(page.getByRole("region", { name: "Disclaimer" }).first()).toBeVisible();
    // No horizontal page scroll at 1280 CSS px wide (WCAG 1.4.4 and 1.4.10 spirit) and nothing clipped.
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    if (overflow > 1) {
      const wide = await page.evaluate(() => Array.from(document.querySelectorAll<HTMLElement>("body *")).filter((e) => e.getBoundingClientRect().right > document.documentElement.clientWidth + 1).slice(0, 8).map((e) => `${e.tagName.toLowerCase()}.${e.className} ${Math.round(e.getBoundingClientRect().right)} vs ${document.documentElement.clientWidth}`));
      throw new Error(`${path} overflows by ${overflow}px: ${wide.join("; ")}`);
    }
    const nav = page.getByRole("navigation", { name: "Primary" }).getByRole("link");
    for (const link of await nav.all()) await expect(link).toBeVisible();
  }
});

test("TS-A11Y-931 e2e_a11y_default_text_cards_and_factor_table_fit_without_clipping_or_mid_word_breaks", async ({ page }) => {
  await mockApi(page, routes);
  await page.setViewportSize({ width: 1280, height: 900 });
  // Today: nothing inside a pick card reaches past the card's own edge (no clipped narrative, meter, or ribbon).
  await settle(page, "/");
  const spill = await page.evaluate(() =>
    Array.from(document.querySelectorAll<HTMLElement>(".pick-card")).flatMap((card) => {
      const edge = card.getBoundingClientRect().right;
      return Array.from(card.querySelectorAll<HTMLElement>("*"))
        .filter((e) => e.getBoundingClientRect().right > edge + 1)
        .slice(0, 3)
        .map((e) => `${e.tagName.toLowerCase()}.${String(e.className)} ${Math.round(e.getBoundingClientRect().right)} > ${Math.round(edge)}`);
    }),
  );
  expect(spill).toEqual([]);
  // Ticker: numbers and header words in the factor table never break mid-word, and the table stays inside its card
  // (it may scroll inside its own region, which WCAG 1.4.10 allows for data tables).
  await settle(page, "/ticker/AAPL");
  const table = page.locator(".factor-table");
  await expect(table).toBeVisible();
  const broken = await table.evaluate((t) =>
    Array.from(t.querySelectorAll<HTMLElement>("thead th, td.num")).filter((c) => {
      const text = (c.textContent ?? "").trim();
      if (!text || text.includes(" ") || c.querySelector(".sr-only")) return false;
      const r = document.createRange();
      r.selectNodeContents(c);
      return r.getClientRects().length > 1 || c.scrollWidth > c.clientWidth + 1;
    }).map((c) => (c.textContent ?? "").trim()),
  );
  expect(broken).toEqual([]);
  const fits = await page.evaluate(() => {
    const card = document.querySelector(".factor-table")?.closest(".card");
    if (!card) return false;
    return document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1 && card.scrollWidth <= card.clientWidth + 1;
  });
  expect(fits).toBe(true);
});

test("TS-A11Y-930 e2e_a11y_axe_negative_control_flags_seeded_contrast_and_label_violations", async ({ page }) => {
  await mockApi(page, routes);
  await settle(page, "/");
  await page.evaluate(() => {
    const p = document.createElement("p");
    p.textContent = "seeded low contrast";
    p.style.cssText = "color:#777;background:#808080";
    const b = document.createElement("button");
    document.querySelector("#main")?.append(p, b);
  });
  const found = await seriousViolations(page);
  expect(found.join("\n")).toMatch(/color-contrast/);
  expect(found.join("\n")).toMatch(/button-name/);
});
