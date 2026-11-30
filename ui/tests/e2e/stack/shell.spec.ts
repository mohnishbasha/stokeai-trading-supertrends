// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
// Cross-cutting checks on every route of the served UI (TS-UI-035, TS-UI-036, TS-UI-045, TS-UI-048).
import { expect, test } from "@playwright/test";

const ROUTES: readonly { path: string; heading: string | RegExp; picks: boolean }[] = [
  { path: "/", heading: "Today", picks: true },
  { path: "/ticker/FXL", heading: "FXL", picks: true },
  { path: "/watchlist", heading: "Watchlist", picks: true },
  { path: "/runs", heading: "Runs", picks: false },
  { path: "/settings", heading: "Settings", picks: false },
];

for (const route of ROUTES) {
  test(`e2e_ui_${route.path === "/" ? "today" : route.path.slice(1)}_footer_disclaimer_and_clean_console`, async ({
    page,
  }) => {
    const problems: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") problems.push(msg.text());
    });
    page.on("pageerror", (error) => problems.push(error.message));

    await page.goto(route.path);
    await expect(page.getByRole("heading", { level: 1, name: route.heading })).toBeVisible();
    const footer = page.getByRole("contentinfo");
    await expect(footer).toContainText("Noncommercial use only.");
    await expect(footer.getByRole("link", { name: "License" })).toBeVisible();
    await expect(footer).toContainText(/Version \d+\.\d+\.\d+/);
    if (route.picks) {
      await expect(page.getByRole("region", { name: "Disclaimer" }).first()).toBeVisible();
    }
    // TS-UI-045: the served CSP (S4-T07) blocks nothing the UI needs.
    expect(problems.filter((text) => /Content Security Policy|Refused to/i.test(text))).toEqual([]);
    expect(problems).toEqual([]);
  });
}

test("e2e_ui_color_scheme_dark_default_light_available_and_persisted", async ({ page }) => {
  await page.goto("/settings");
  const html = page.locator("html");
  await expect(html).toHaveAttribute("data-theme", "dark");
  await page.getByRole("button", { name: /^Theme: dark\./ }).click();
  await expect(html).toHaveAttribute("data-theme", "light");
  await page.reload();
  await expect(html).toHaveAttribute("data-theme", "light");
  await page.getByRole("button", { name: /^Theme: light\./ }).click();
  await page.getByRole("button", { name: /^Theme: system\./ }).click();
  await expect(html).toHaveAttribute("data-theme", "dark");
});
