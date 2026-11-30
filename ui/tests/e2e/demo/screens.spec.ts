// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test, type APIRequestContext } from "@playwright/test";

/**
 * `make demo-verify` (scripts/demo_verify.py) runs this against the running demo
 * (DEMO_BASE_URL). Each screen: the DemoBanner and the h1 are visible, then one full-page
 * screenshot goes to <DEMO_REPORT_DIR>/screens/<name>.png and the result to <name>.json.
 */
const BANNER = "DEMO DATA: synthetic prices, not real markets";
const REPORT_DIR = process.env["DEMO_REPORT_DIR"] ?? join(process.cwd(), "demo-report");
const SHOTS = join(REPORT_DIR, "screens");

type Screen = { name: string; path: string | ((symbol: string) => string); heading: string | null };

const SCREENS: Screen[] = [
  { name: "today", path: "/", heading: "Today" },
  { name: "ticker", path: (symbol) => `/ticker/${symbol}`, heading: null },
  { name: "watchlist", path: "/watchlist", heading: "Watchlist" },
  { name: "track-record", path: "/track-record", heading: "Track record" },
  { name: "runs", path: "/runs", heading: "Runs" },
  { name: "settings", path: "/settings", heading: "Settings" },
  { name: "demo", path: "/demo", heading: "Demo tour" },
];

type Pick = { ticker: string };

/** The first pick of the latest run, else the top-ranked ticker. */
async function firstTicker(request: APIRequestContext): Promise<string> {
  const latest = (await (await request.get("/api/v1/recommendations/latest")).json()) as { buys: Pick[]; sells: Pick[] };
  const pick = [...latest.buys, ...latest.sells][0];
  if (pick !== undefined) return pick.ticker;
  const ranked = (await (await request.get("/api/v1/rankings?limit=1")).json()) as { items: Pick[] };
  return ranked.items[0]?.ticker ?? "FXL";
}

const visited = new Map<string, string>();

for (const s of SCREENS) {
  test(s.name, async ({ page, request }) => {
    const symbol = typeof s.path === "function" ? await firstTicker(request) : "";
    const path = typeof s.path === "function" ? s.path(symbol) : s.path;
    visited.set(s.name, path);
    await page.goto(path);
    await expect(page.getByRole("region", { name: "Demo mode" })).toHaveText(BANNER);
    const heading = s.heading ?? new RegExp(`^${symbol}`);
    await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible();
    await page.waitForLoadState("networkidle");
    await expect(page.locator('[aria-busy="true"]')).toHaveCount(0);
  });
}

test.afterEach(async ({ page }, info) => {
  mkdirSync(SHOTS, { recursive: true });
  await page.screenshot({ path: join(SHOTS, `${info.title}.png`), fullPage: true });
  const result = {
    name: info.title,
    path: visited.get(info.title) ?? "",
    status: info.status ?? "failed",
    error: (info.error?.message ?? "").split("\n")[0] ?? "",
  };
  writeFileSync(join(SHOTS, `${info.title}.json`), `${JSON.stringify(result, null, 2)}\n`);
});
