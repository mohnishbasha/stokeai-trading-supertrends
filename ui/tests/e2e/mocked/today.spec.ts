// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { expect, test } from "@playwright/test";
import { buildProblem, buildRecommendations, buildStatus, FIXTURE_DISCLAIMER } from "../../../src/test/fixtures";
import { mockApi } from "./api";

test("Today shows the picks, the disclaimer and the footer notice (TS-UI-036)", async ({ page }) => {
  await mockApi(page);
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1, name: "Today" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Buys" }).getByText("AAA")).toBeVisible();
  await expect(page.getByRole("region", { name: "Disclaimer" })).toContainText(FIXTURE_DISCLAIMER);
  await expect(page.getByRole("contentinfo")).toContainText("Copyright Serverless Ventures LLC. Noncommercial use only.");
  await expect(page.getByRole("contentinfo").getByRole("link", { name: "License" })).toHaveAttribute("href", /LICENSE$/);
  await expect(page).toHaveTitle("Today, 2026-11-13 | Super Trends");
});

test("TS-UI-034 a 500 renders ErrorState with Retry, never a blank screen", async ({ page }) => {
  let fail = true;
  await mockApi(page, {
    "GET /api/v1/recommendations/latest": () =>
      fail
        ? { status: 500, body: buildProblem({ detail: "The ranking store is unavailable.", request_id: "req-e2e-1" }) }
        : { body: buildRecommendations() },
  });
  await page.goto("/");
  const alert = page.getByRole("alert");
  await expect(alert).toContainText("Could not load today's picks");
  await expect(alert).toContainText("The ranking store is unavailable.");
  await expect(alert).toContainText("Request ID: req-e2e-1");
  await expect(page.getByRole("region", { name: "Disclaimer" })).toBeVisible();
  fail = false;
  await alert.getByRole("button", { name: "Retry" }).click();
  await expect(page.getByRole("region", { name: "Buys" }).getByText("AAA")).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);
});

test("unknown routes render Page not found with a link to Today", async ({ page }) => {
  await mockApi(page);
  await page.goto("/no/such/page");
  await expect(page.getByRole("heading", { level: 1, name: "Page not found" })).toBeVisible();
  await page.getByRole("main").getByRole("link", { name: "Go to Today" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Today" })).toBeVisible();
});

test("TS-UI-042 the stale banner shows when the latest run is older than the last session", async ({ page }) => {
  await mockApi(page, {
    "GET /api/v1/recommendations/latest": { body: buildRecommendations({ date: "2026-11-12" }) },
    "GET /api/v1/status": { body: buildStatus({ last_completed_session: "2026-11-13" }) },
  });
  await page.goto("/");
  await expect(page.getByText("These results are not from the latest session.")).toBeVisible();
});
