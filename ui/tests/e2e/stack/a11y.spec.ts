// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
// axe on every route in both themes: zero serious or critical violations (Sprint 4 checklist,
// TEST_PLAN section 4 accessibility row). axe-core is injected, so this spec alone bypasses the CSP.
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";
import { runDate } from "./stack";

const AXE_SOURCE = readFileSync(createRequire(import.meta.url).resolve("axe-core/axe.min.js"), "utf8");

interface AxeViolation {
  id: string;
  impact: string | null;
  nodes: { target: string[] }[];
}

const ROUTES = ["/", `/date/${runDate()}`, "/ticker/FXL", "/watchlist", "/track-record", "/runs", "/settings", "/no/such/page"];

test.use({ bypassCSP: true });

for (const theme of ["dark", "light"] as const) {
  for (const path of ROUTES) {
    test(`e2e_ui_axe_${theme}_${path}_no_serious_or_critical`, async ({ page }) => {
      await page.addInitScript((t) => {
        window.localStorage.setItem("supertrends.ui", JSON.stringify({ state: { theme: t }, version: 0 }));
      }, theme);
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await expect(page.locator("[aria-busy='true']")).toHaveCount(0);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await page.addScriptTag({ content: AXE_SOURCE });
      const violations = await page.evaluate(async () => {
        const axe = (window as unknown as { axe: { run: (ctx: Document) => Promise<{ violations: AxeViolation[] }> } }).axe;
        return (await axe.run(document)).violations;
      });
      const blocking = violations
        .filter((v) => v.impact === "serious" || v.impact === "critical")
        .map((v) => `${v.id} (${v.impact}): ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`);
      expect(blocking).toEqual([]);
    });
  }
}
