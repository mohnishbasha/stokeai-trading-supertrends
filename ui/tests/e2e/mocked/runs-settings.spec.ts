// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { expect, test } from "@playwright/test";
import { buildConfig, buildProblem, buildRun, buildRunDetail, buildRunList } from "../../../src/test/fixtures";
import { mockApi } from "./api";

const SECRET = "tok-e2e-s3cret";
const queued = { run_id: "run-2", state: "queued", trade_date: "2026-11-14" };

test("TS-UI-029 Run now without a token prompts for it and sends the token as a bearer header", async ({ page }) => {
  let auth: string | null = null;
  await mockApi(page, {
    "POST /api/v1/runs": (route) => {
      auth = route.request().headers()["authorization"] ?? null;
      return { status: 202, body: queued };
    },
    "GET /api/v1/runs/run-2": { body: buildRunDetail({ id: "run-2", state: "computing", trade_date: "2026-11-14" }) },
  });
  await page.goto("/runs");
  await page.getByRole("button", { name: "Run now" }).click();
  const prompt = page.getByRole("region", { name: "API token needed" });
  await expect(prompt.getByRole("link", { name: "Open Settings" })).toHaveAttribute("href", "/settings");
  await prompt.getByLabel("API token", { exact: true }).fill(SECRET);
  await prompt.getByRole("button", { name: "Save and run" }).click();
  await expect(page.getByRole("region", { name: "Active run" })).toContainText("computing");
  expect(auth).toBe(`Bearer ${SECRET}`);
  expect(await page.content()).not.toContain(SECRET);
});

test("TS-UI-030 progress is polled until the run is published", async ({ page }) => {
  let polls = 0;
  await mockApi(page, {
    "POST /api/v1/runs": { status: 202, body: queued },
    "GET /api/v1/runs/run-2": () => {
      polls += 1;
      return { body: buildRunDetail({ id: "run-2", state: polls < 2 ? "scoring" : "published", trade_date: "2026-11-14" }) };
    },
  });
  await page.goto("/settings");
  await page.getByLabel("API token", { exact: true }).fill(SECRET);
  await page.getByRole("button", { name: "Save token" }).click();
  await page.getByRole("link", { name: "Runs" }).first().click();
  await page.getByRole("button", { name: "Run now" }).click();
  await expect(page.getByRole("region", { name: "Active run" })).toContainText("scoring");
  await expect(page.getByRole("status").filter({ hasText: "Run published for 2026-11-14" })).toBeVisible({ timeout: 10_000 });
  await expect(page.getByRole("region", { name: "Active run" })).toHaveCount(0);
});

test("TS-UI-031 a run in progress disables Run now with a visible reason", async ({ page }) => {
  await mockApi(page, {
    "GET /api/v1/runs": { body: buildRunList([buildRun({ id: "run-5", state: "ingesting" }), buildRun()]) },
    "GET /api/v1/runs/run-5": { body: buildRunDetail({ id: "run-5", state: "ingesting" }) },
  });
  await page.goto("/runs");
  const button = page.getByRole("button", { name: "Run now" });
  await expect(button).toHaveAttribute("aria-disabled", "true");
  await expect(page.getByText("A run is already in progress")).toBeVisible();
  await expect(page.getByRole("region", { name: "Active run" })).toContainText("ingesting");
});

test("TS-UI-037 Settings never renders the token or secret-looking config keys", async ({ page }) => {
  await mockApi(page, {
    "GET /api/v1/config/scoring": {
      body: buildConfig({ hash: "sha256:3f9a", document: { scoring: { version: 3 }, llm: { api_key: "sk-LEAK-E2E", model: "m" } } }),
    },
  });
  await page.goto("/settings");
  const region = page.getByRole("region", { name: "Scoring config (read only)" });
  await expect(region).toContainText("sha256:3f9a");
  await page.getByLabel("API token", { exact: true }).fill(SECRET);
  await page.getByRole("button", { name: "Save token" }).click();
  await expect(page.getByText("Token set (memory only)")).toBeVisible();
  const html = await page.content();
  expect(html).not.toContain(SECRET);
  expect(html).not.toContain("LEAK-E2E");
  expect(await region.innerHTML()).not.toContain("api_key");
  expect(await page.evaluate(() => Object.keys(localStorage).join(","))).not.toContain("token");
});

test("TS-UI-038 the token is stored in the browser only after the warning is shown and the box ticked", async ({ page }) => {
  await mockApi(page, { "GET /api/v1/config/scoring": { body: buildConfig() } });
  await page.goto("/settings");
  await expect(page.getByText(/Stored tokens persist in this browser's local storage/)).toBeVisible();
  await page.getByRole("checkbox", { name: "Remember this token in this browser" }).check();
  await page.getByLabel("API token", { exact: true }).fill(SECRET);
  await page.getByRole("button", { name: "Save token" }).click();
  await expect(page.getByText("Token set (stored in this browser)")).toBeVisible();
  expect(await page.evaluate(() => localStorage.getItem("supertrends.token"))).toBe(SECRET);
  await expect(page.locator("body")).not.toContainText(SECRET);
});

test("TS-UI-033 Runs and Settings show error states with Retry", async ({ page }) => {
  await mockApi(page, {
    "GET /api/v1/runs": { status: 500, body: buildProblem({ detail: "boom" }) },
    "GET /api/v1/config/scoring": { status: 500, body: buildProblem({ detail: "no config" }) },
    "GET /api/v1/status": { status: 500, body: buildProblem({ detail: "no status" }) },
  });
  await page.goto("/runs");
  await expect(page.getByRole("alert")).toContainText("Could not load run history");
  await expect(page.getByRole("button", { name: "Run now" })).toHaveAttribute("aria-disabled", "true");
  await page.getByRole("link", { name: "Settings" }).first().click();
  await expect(page.getByRole("alert")).toContainText("Could not load the scoring config");
  await expect(page.getByRole("region", { name: "Providers and language model" })).toContainText("Status unavailable");
});
