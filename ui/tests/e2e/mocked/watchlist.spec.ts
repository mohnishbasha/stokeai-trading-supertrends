// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { expect, test } from "@playwright/test";
import { buildProblem, buildRankingItem, buildRankings, buildWatchlist, buildWatchlistItem } from "../../../src/test/fixtures";
import { mockApi } from "./api";

const watchlist = buildWatchlist({
  count: 3,
  groups: [
    { slug: "semis-datacenters", name: "Semis & Datacenters", position: 1, symbols: ["NVDA", "ORCL"] },
    { slug: "mega-cap-ai", name: "Mega-cap & AI", position: 2, symbols: ["MSFT"] },
  ],
  items: [
    buildWatchlistItem({ symbol: "NVDA", name: "Nvidia", groups: ["semis-datacenters"] }),
    buildWatchlistItem({ symbol: "ORCL", name: "Oracle", groups: ["semis-datacenters"] }),
    buildWatchlistItem({ symbol: "MSFT", name: "Microsoft", groups: ["mega-cap-ai"] }),
  ],
});

const rankings = buildRankings({
  total: 3,
  items: [
    buildRankingItem({ rank: 1, ticker: "NVDA", display_score: 84, band: "Strong Buy", ribbon: "UUUU" }),
    buildRankingItem({ rank: 2, ticker: "ORCL", name: "Oracle", display_score: 70.2, band: "Buy", ribbon: "DUUU" }),
    buildRankingItem({ rank: 3, ticker: "MSFT", display_score: 70.2, band: "Buy", ribbon: "UUDD", st_dir_d: -1 }),
  ],
  excluded: [{ ticker: "ABC", reason: "stale" }, { ticker: "DEF", reason: "insufficient_history" }],
});

const base = { "GET /api/v1/watchlist": { body: watchlist }, "GET /api/v1/rankings": { body: rankings } };

async function order(page: import("@playwright/test").Page): Promise<string[]> {
  return page.getByRole("table", { name: /Ranking/ }).locator("tbody tr td:nth-child(2) a").allTextContents();
}

test("TS-UI-020 the ranking table sorts stably and shows a ribbon per row", async ({ page }) => {
  await mockApi(page, base);
  await page.goto("/watchlist");
  const table = page.getByRole("table", { name: /Ranking/ });
  await expect(table.getByRole("link", { name: "NVDA" })).toHaveAttribute("href", "/ticker/NVDA");
  await expect(table.locator(".ribbon__track")).toHaveCount(3);
  await page.getByRole("button", { name: /^Score/ }).click();
  await expect.poll(() => order(page)).toEqual(["NVDA", "ORCL", "MSFT"]);
  await page.getByRole("button", { name: /^Score/ }).click();
  await expect.poll(() => order(page)).toEqual(["ORCL", "MSFT", "NVDA"]);
  await page.getByRole("button", { name: /^Score/ }).click();
  await expect.poll(() => order(page)).toEqual(["NVDA", "ORCL", "MSFT"]);
});

test("TS-UI-021 excluded tickers are listed with their reason", async ({ page }) => {
  await mockApi(page, base);
  await page.goto("/watchlist");
  await page.getByRole("button", { name: /^Not ranked today/ }).click();
  const excluded = page.getByRole("region", { name: /Not ranked today/ });
  await expect(excluded).toContainText("ABC");
  await expect(excluded).toContainText("stale");
  await expect(excluded).toContainText("DEF");
  await expect(excluded).toContainText("insufficient history");
});

test("TS-UI-022 an invalid symbol shows the API message inline next to the input", async ({ page }) => {
  await mockApi(page, {
    ...base,
    "POST /api/v1/watchlist/items": {
      status: 422,
      body: buildProblem({ status: 422, detail: "symbol 'N V' is not a valid ticker symbol" }),
    },
  });
  await page.goto("/watchlist");
  await page.getByRole("button", { name: "Manage lists" }).click();
  const input = page.getByLabel("Ticker symbol");
  await input.fill("N V");
  await page.getByRole("button", { name: "Add" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "is not a valid ticker symbol" })).toBeVisible();
  await expect(input).toHaveAttribute("aria-invalid", "true");
});

test("TS-UI-014 add, group and remove a ticker round trip", async ({ page }) => {
  const posted: unknown[] = [];
  const deleted: string[] = [];
  const grouped: unknown[] = [];
  await mockApi(page, {
    ...base,
    "POST /api/v1/watchlist/items": (route) => {
      posted.push(route.request().postDataJSON());
      return { status: 201, body: buildWatchlistItem({ symbol: "AMD" }) };
    },
    "DELETE /api/v1/watchlist/items/ORCL": () => {
      deleted.push("ORCL");
      return { status: 200, body: {} };
    },
    "PUT /api/v1/watchlist/items/ORCL/groups": (route) => {
      grouped.push(route.request().postDataJSON());
      return { body: buildWatchlistItem({ symbol: "ORCL", groups: ["semis-datacenters", "mega-cap-ai"] }) };
    },
  });
  await page.goto("/watchlist");
  await page.getByRole("button", { name: "Manage lists" }).click();
  await page.getByLabel("Ticker symbol").fill("amd");
  await page.getByLabel("Add to list").selectOption("semis-datacenters");
  await page.getByRole("button", { name: "Add" }).click();
  await expect.poll(() => posted).toEqual([{ symbol: "AMD", groups: ["semis-datacenters"] }]);
  await expect(page.getByLabel("Ticker symbol")).toHaveValue("");
  const row = page.getByRole("list", { name: "Manage tickers" }).locator("li", { hasText: "ORCL" });
  await row.getByRole("button", { name: "Edit lists for ORCL" }).click();
  await row.getByRole("checkbox", { name: "Mega-cap & AI" }).click();
  await expect.poll(() => grouped).toEqual([{ groups: ["semis-datacenters", "mega-cap-ai"] }]);
  await row.getByRole("button", { name: "Remove ORCL" }).click();
  await page.getByRole("dialog", { name: "Remove ORCL?" }).getByRole("button", { name: "Remove", exact: true }).click();
  await expect.poll(() => deleted).toEqual(["ORCL"]);
});

test("TS-UI-922 a list chip asks the API for that list and keeps it in the URL", async ({ page }) => {
  const groups: Array<string | null> = [];
  await mockApi(page, {
    ...base,
    "GET /api/v1/rankings": (route) => {
      groups.push(new URL(route.request().url()).searchParams.get("group"));
      return { body: rankings };
    },
  });
  await page.goto("/watchlist");
  await page.getByRole("group", { name: "Filter by watchlist" }).getByRole("button", { name: "Semis & Datacenters (2)" }).click();
  await expect.poll(() => groups).toContain("semis-datacenters");
  await expect(page).toHaveURL(/group=semis-datacenters/);
  await page.getByLabel("Search tickers").fill("orac");
  await expect(page.getByRole("table", { name: /ranking/i }).getByRole("link", { name: "ORCL" })).toBeVisible();
});
