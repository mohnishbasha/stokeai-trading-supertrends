// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import axe from "axe-core";

export type Theme = "dark" | "light";
export const THEMES: readonly Theme[] = ["dark", "light"];

/**
 * Run axe on a rendered container with the given theme on <html> and return the serious and
 * critical violations (DESIGN 11.8). jsdom does not lay out or paint, so axe cannot compute
 * color contrast here; contrast is checked on the token pairs in src/styles/tokens.test.ts
 * (TS-A11Y-003) and by @axe-core/playwright in a real browser.
 */
export async function seriousViolations(container: Element, theme: Theme) {
  document.documentElement.dataset["theme"] = theme;
  const result = await axe.run(container, {
    rules: { "color-contrast": { enabled: false } },
    resultTypes: ["violations"],
  });
  return result.violations
    .filter((v) => v.impact === "serious" || v.impact === "critical")
    .map((v) => `${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(" ")).join(", ")})`);
}
