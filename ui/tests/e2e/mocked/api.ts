// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { Page, Route } from "@playwright/test";
import { buildHistory, buildProblem, buildRecommendations, buildRunList, buildStatus, buildTradingStatus } from "../../../src/test/fixtures";

export type Reply = { status?: number; body: unknown; contentType?: string };
export type Routes = Record<string, Reply | ((route: Route) => Reply)>;

const defaults: Routes = {
  "GET /api/v1/recommendations/latest": { body: buildRecommendations() },
  "GET /api/v1/runs": { body: buildRunList() },
  "GET /api/v1/status": { body: buildStatus() },
  "GET /api/v1/tickers/AAPL/history": { body: buildHistory() },
  "GET /api/v1/demo": { status: 204, body: null }, // demo mode off
  "GET /api/v1/trading/status": { body: buildTradingStatus() }, // paper trading off (ADR-136)
};

/** Answer every /api request from a "METHOD /path" table; anything else is a 404 problem. */
export async function mockApi(page: Page, overrides: Routes = {}): Promise<void> {
  const table = { ...defaults, ...overrides };
  await page.route("**/api/**", async (route) => {
    const req = route.request();
    const key = `${req.method()} ${new URL(req.url()).pathname}`;
    const entry = table[key];
    const reply: Reply =
      entry === undefined
        ? { status: 404, body: buildProblem({ status: 404, title: "Not Found", detail: `No mock for ${key}` }) }
        : typeof entry === "function"
          ? entry(route)
          : entry;
    const status = reply.status ?? 200;
    if (status === 204) {
      await route.fulfill({ status });
      return;
    }
    await route.fulfill({
      status,
      contentType: reply.contentType ?? (status >= 400 ? "application/problem+json" : "application/json"),
      body: JSON.stringify(reply.body),
    });
  });
}
