// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
// US-004 and US-006 on the Watchlist screen against the real API (TS-UI-014, TS-UI-020, TS-UI-022).
import { expect, test, type Page } from "@playwright/test";
import { api, authHeaders, token } from "./stack";

const SYMBOL = "ZZE2E";
const GROUP = { slug: "e2e-probe", name: "E2E probe" };

interface Rankings {
  date: string;
  total: number;
  items: { ticker: string; display_score: number }[];
}

// The token lives in memory only, so it is entered in Settings and the app is reached through
// the navigation, never a reload.
async function signIn(page: Page): Promise<void> {
  await page.goto("/settings");
  await page.getByLabel("API token", { exact: true }).fill(token());
  await page.getByRole("button", { name: "Save token" }).click();
  await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Watchlist" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Watchlist" })).toBeVisible();
  // The add form and ticker list sit behind the "Manage lists" disclosure (S10-T02).
  await page.getByRole("button", { name: "Manage lists" }).click();
}

test.beforeAll(async () => {
  await api(`/api/v1/watchlist/items/${SYMBOL}`, { method: "DELETE", headers: authHeaders() });
  await api(`/api/v1/watchlist/groups/${GROUP.slug}`, { method: "DELETE", headers: authHeaders() });
  const created = await api("/api/v1/watchlist/groups", { method: "POST", headers: authHeaders(), body: JSON.stringify(GROUP) });
  expect(created.status).toBe(201);
});

test.afterAll(async () => {
  await api(`/api/v1/watchlist/items/${SYMBOL}`, { method: "DELETE", headers: authHeaders() });
  await api(`/api/v1/watchlist/groups/${GROUP.slug}`, { method: "DELETE", headers: authHeaders() });
});

test("e2e_us004_watchlist_add_remove_group_ticker_roundtrip", async ({ page }) => {
  await signIn(page);
  const manage = page.getByRole("list", { name: "Manage tickers" });
  await page.getByLabel("Ticker symbol").fill(SYMBOL.toLowerCase());
  await page.getByRole("button", { name: "Add" }).click();
  const row = manage.locator("li", { hasText: SYMBOL });
  await expect(row).toBeVisible();

  // Controlled checkbox: it turns checked once the PUT returns.
  await row.getByRole("button", { name: `Edit lists for ${SYMBOL}` }).click();
  const box = row.getByRole("checkbox", { name: GROUP.name });
  await box.click();
  await expect(box).toBeChecked();
  await expect
    .poll(async () => (await api<{ groups: { slug: string; symbols: string[] }[] }>("/api/v1/watchlist")).body.groups.find((g) => g.slug === GROUP.slug)?.symbols)
    .toEqual([SYMBOL]);

  // Removing asks first (ConfirmDialog, DESIGN C-46; S9 GD-023).
  await row.getByRole("button", { name: `Remove ${SYMBOL}` }).click();
  await page.getByRole("dialog", { name: `Remove ${SYMBOL}?` }).getByRole("button", { name: "Remove", exact: true }).click();
  await expect(row).toHaveCount(0);
  const after = await api<{ items: { symbol: string }[] }>("/api/v1/watchlist");
  expect(after.body.items.map((i) => i.symbol)).not.toContain(SYMBOL);
});

test("e2e_us006_watchlist_add_invalid_symbol_shows_api_message_inline", async ({ page }) => {
  await signIn(page);
  const input = page.getByLabel("Ticker symbol");
  await input.fill("N V");
  await page.getByRole("button", { name: "Add" }).click();
  await expect(input).toHaveAttribute("aria-invalid", "true");
  await expect(page.getByRole("alert").first()).toBeVisible();
});

test("e2e_us006_rankings_table_sortable_stable_with_trend_ribbon", async ({ page }) => {
  const { body } = await api<Rankings>("/api/v1/rankings");
  await page.goto("/watchlist");
  const table = page.getByRole("table", { name: `Ranking for ${body.date}` });
  const tickers = () => table.locator("tbody tr td:nth-child(2) a").allTextContents();
  // Every scored ticker, past the top 5, in published rank order.
  await expect.poll(tickers).toEqual(body.items.map((i) => i.ticker));
  expect(body.items.length).toBeGreaterThan(5);

  await page.getByRole("button", { name: /^Score/ }).click();
  // Wait for the Score header itself: until the click lands, the sorted header is Rank
  // (ascending), and reading "the sorted header" then compared rank order to an ascending sort.
  const header = table.locator("th[aria-sort]", { has: page.getByRole("button", { name: /^Score/ }) });
  await expect(header).toHaveAttribute("aria-sort", /^(ascending|descending)$/);
  await expect(table.locator("th[aria-sort]:not([aria-sort='none'])")).toHaveCount(1);
  const direction = await header.getAttribute("aria-sort");
  const scores = (await tickers()).map((t) => body.items.find((i) => i.ticker === t)?.display_score ?? Number.NaN);
  const expected = [...scores].sort((a, b) => (direction === "ascending" ? a - b : b - a));
  expect(scores).toEqual(expected);
  // Each row carries a trend ribbon and links to its ticker.
  await expect(table.locator("tbody tr").first().getByRole("img").first()).toBeVisible();
  for (const link of await table.locator("tbody tr td:nth-child(2) a").all()) {
    await expect(link).toHaveAttribute("href", /^\/ticker\/[A-Z]/);
  }
});
