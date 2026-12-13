// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
// US-001, US-002, US-007, US-012 on the Today and date routes. The fixture run decides how many
// picks qualify, so each story reads the published payload and checks the screen against it.
// The CI stack seeds config/watchlist.demo.yaml (group "demo-cases": DBA, DEH, DMF, DFJ, DAB) and sets
// E2E_EXPECT_DEMO_CASES=1; then US-001 is exact: 3 buys (DBA, DEH, DMF) and 2 sells (DAB, DFJ).
import { expect, test } from "@playwright/test";
import { api, runDate } from "./stack";

interface Pick {
  ticker: string;
  side: "buy" | "sell";
  rank: number;
  invalidation: { level: number; rule: string | null };
  narrative: { text: string } | null;
}
interface Recommendations {
  date: string;
  buys: Pick[];
  sells: Pick[];
  config: { version: number | null; hash: string | null };
  disclaimer: string;
}

interface Watchlist {
  groups: Array<{ slug: string }>;
}

async function latest(): Promise<Recommendations> {
  const { status, body } = await api<Recommendations>("/api/v1/recommendations/latest");
  expect(status).toBe(200);
  return body;
}

test("e2e_us001_today_shows_published_buys_and_sells_without_clicks", async ({ page }) => {
  const rec = await latest();
  const expectDemo = process.env["E2E_EXPECT_DEMO_CASES"] === "1";
  const watchlist = await api<Watchlist>("/api/v1/watchlist");
  expect(watchlist.status).toBe(200);
  const hasDemoGroup = watchlist.body.groups.some((g) => g.slug === "demo-cases");
  if (expectDemo) expect(hasDemoGroup, "E2E_EXPECT_DEMO_CASES=1 but the demo-cases group is missing").toBe(true);
  const exact = expectDemo || hasDemoGroup;
  if (exact) {
    expect(rec.buys.length).toBe(3);
    expect(rec.sells.length).toBe(2);
    expect(rec.buys.map((p) => p.ticker).sort()).toEqual(["DBA", "DEH", "DMF"]);
    expect(rec.sells.map((p) => p.ticker).sort()).toEqual(["DAB", "DFJ"]);
  }
  await page.goto("/");
  await expect(page.getByText(`As of ${rec.date} close.`)).toBeVisible();
  const sides = [
    { name: "Buys", picks: rec.buys, plural: "buys", max: 3 },
    { name: "Sells", picks: rec.sells, plural: "sells", max: 2 },
  ] as const;
  for (const side of sides) {
    const region = page.getByRole("region", { name: side.name });
    // Never padded: exactly the published picks, in rank order.
    await expect(region.getByRole("article")).toHaveCount(exact ? side.max : side.picks.length);
    for (const pick of side.picks) {
      await expect(region.getByRole("article", { name: new RegExp(`pick ${pick.rank}: ${pick.ticker}$`) })).toBeVisible();
    }
    if (side.picks.length === 0) {
      await expect(region).toContainText(`No qualifying ${side.plural} today.`);
    } else if (side.picks.length < side.max) {
      await expect(region).toContainText(`No more qualifying ${side.plural} today. Showing ${side.picks.length} of ${side.max}.`);
    }
  }
  await expect(page.getByRole("region", { name: "Disclaimer" }).first()).toContainText(rec.disclaimer.slice(0, 40));
});

test("e2e_us002_card_shows_narrative_and_factor_breakdown_in_one_view", async ({ page }) => {
  const rec = await latest();
  const pick = [...rec.buys, ...rec.sells][0];
  if (pick === undefined) {
    test.skip(true, "the fixture run published no picks");
    return;
  }
  await page.goto("/");
  const card = page.getByRole("article", { name: new RegExp(`: ${pick.ticker}$`) });
  await expect(card.getByRole("region", { name: `Why ${pick.ticker}` })).toBeVisible();
  if (pick.narrative !== null) await expect(card).toContainText(pick.narrative.text.slice(0, 40));
  await card.getByRole("button", { name: "Show all 12 factors" }).click();
  await expect(card.getByRole("list", { name: `All factors for ${pick.ticker}` }).getByRole("listitem")).toHaveCount(12);
});

test("e2e_us007_card_shows_invalidation_level", async ({ page }) => {
  const rec = await latest();
  await page.goto("/");
  for (const pick of [...rec.buys, ...rec.sells]) {
    const card = page.getByRole("article", { name: new RegExp(`: ${pick.ticker}$`) });
    // The level and its rule are separate dd elements in one key-level group (S10-T02 card).
    const row = card.locator(".pick-card__key--invalidation");
    await expect(row.locator("dt")).toHaveText("Invalidation");
    await expect(row).toContainText(pick.invalidation.level.toFixed(2));
    if (pick.invalidation.rule) await expect(row).toContainText(pick.invalidation.rule);
  }
});

test("e2e_us012_date_route_shows_that_days_picks_with_config_that_produced_them", async ({ page }) => {
  const date = runDate();
  const { status, body } = await api<Recommendations>(`/api/v1/recommendations?date=${date}`);
  expect(status).toBe(200);
  await page.goto(`/date/${date}`);
  await expect(
    page.getByText(`Historical view: exactly what was published on ${date}, with config version ${body.config.version ?? "unknown"}.`),
  ).toBeVisible();
  await expect(page.getByRole("region", { name: "Run summary" })).toContainText(`Config v${body.config.version ?? "unknown"}`);
  const picks = [...body.buys, ...body.sells];
  await expect(page.getByRole("region", { name: "Picks" }).getByRole("article")).toHaveCount(picks.length);
  await expect(page).toHaveTitle(new RegExp(date));
});
