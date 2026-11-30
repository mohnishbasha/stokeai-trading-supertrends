// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
// US-011: trigger a run manually and watch its progress (TS-UI-029, TS-UI-030, TS-UI-031).
import { expect, test, type Page } from "@playwright/test";
import { runDate, token } from "./stack";

// The Run now button posts without a date. On a weekend, a holiday, or a session day before the
// close the API answers market_closed or 409, so the stories pin the date to the last completed
// session. The request still reaches the real API and worker.
async function pinRunDate(page: Page): Promise<void> {
  await page.route("**/api/v1/runs", async (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    await route.continue({ postData: JSON.stringify({ date: runDate() }) });
  });
}

test("e2e_us011_run_now_without_token_prompts_for_token", async ({ page }) => {
  await page.goto("/runs");
  await expect(page.getByRole("heading", { level: 1, name: "Runs" })).toBeVisible();
  await page.getByRole("button", { name: "Run now" }).click();
  const prompt = page.getByRole("region", { name: "API token needed" });
  await expect(prompt).toBeVisible();
  await expect(prompt.getByLabel("API token")).toHaveAttribute("type", "password");
});

test("e2e_us011_run_now_shows_live_progress_by_polling_until_published", async ({ page }) => {
  await pinRunDate(page);
  await page.goto("/runs");
  await page.getByRole("button", { name: "Run now" }).click();
  await page.getByRole("region", { name: "API token needed" }).getByLabel("API token").fill(token());
  await page.getByRole("button", { name: "Save and run" }).click();

  // TS-UI-031: while the run is active, Run now is disabled and the stepper shows progress.
  await expect(page.getByRole("region", { name: "Active run" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Run now" })).toBeDisabled();

  await expect(page.getByText(`Run published for ${runDate()}`)).toBeVisible({ timeout: 240_000 });
  await expect(page.getByRole("button", { name: "Run now" })).toBeEnabled();
  await expect(page.getByRole("table", { name: "Runs" })).toContainText(runDate());
  // The token never appears on screen.
  await expect(page.locator("body")).not.toContainText(token());
});
