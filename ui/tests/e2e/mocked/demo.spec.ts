// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { expect, test } from "@playwright/test";
import { buildDemo, DEMO_BANNER } from "../../../src/test/demoFixture";
import { mockApi } from "./api";

const ROUTES = ["/", "/ticker/FXL", "/watchlist", "/track-record", "/runs", "/settings", "/demo"];

test("TS-UI-040 the demo banner is on every route when /api/v1/demo answers", async ({ page }) => {
  await mockApi(page, { "GET /api/v1/demo": { body: buildDemo() } });
  for (const route of ROUTES) {
    await page.goto(route);
    const banner = page.getByRole("region", { name: "Demo mode" });
    await expect(banner, route).toHaveText(DEMO_BANNER);
    await expect(banner, route).toBeInViewport();
  }
  await page.goto("/runs");
  await page.mouse.wheel(0, 2000);
  await expect(page.getByRole("region", { name: "Demo mode" })).toBeInViewport(); // sticky
});

test("TS-UI-040 no banner and no tour when /api/v1/demo is 404", async ({ page }) => {
  await mockApi(page); // every unmocked call, /api/v1/demo included, is a 404 problem
  for (const route of ROUTES) {
    const answered = page.waitForResponse((r) => r.url().endsWith("/api/v1/demo"));
    await page.goto(route);
    await answered;
    await expect(page.getByRole("heading", { level: 1 }), route).toBeVisible();
    await expect(page.getByText(DEMO_BANNER), route).toHaveCount(0);
  }
  await expect(page.getByRole("heading", { level: 1, name: "Page not found" })).toBeVisible(); // /demo
  await expect(page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Demo" })).toHaveCount(0);
});

test("TS-UI-041 the tour lists every demo-matrix function with its status and screen link", async ({ page }) => {
  const demo = buildDemo();
  await mockApi(page, { "GET /api/v1/demo": { body: demo } });
  await page.goto("/");
  await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Demo" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Demo tour" })).toBeVisible();
  const rows = page.getByRole("table", { name: "Demo matrix" }).getByRole("row");
  await expect(rows).toHaveCount(demo.functions.length + 1);
  for (const [i, fn] of demo.functions.entries()) {
    const row = rows.nth(i + 1);
    await expect(row).toContainText(fn.function);
    await expect(row).toContainText(fn.status);
    await expect(row.getByRole("link")).toHaveAttribute("href", fn.screen);
  }
  await rows.last().getByRole("link").click(); // Replayed history: /runs
  await expect(page.getByRole("heading", { level: 1, name: "Runs" })).toBeVisible();
});
