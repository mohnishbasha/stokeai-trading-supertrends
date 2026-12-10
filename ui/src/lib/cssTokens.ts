// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC

export type ThemeTokens = {
  dark: Record<string, string>;
  light: Record<string, string>;
  shared: Record<string, string>;
};

/**
 * Read the custom properties of the :root blocks in a stylesheet, split by theme. Used by the
 * token tests (TS-UI-002, TS-A11Y-003) to compare tokens.css with DESIGN.md section 2.3.
 */
export function parseThemeTokens(css: string): ThemeTokens {
  const out: ThemeTokens = { dark: {}, light: {}, shared: {} };
  const clean = css.replace(/\/\*[\s\S]*?\*\//g, "");
  for (const match of clean.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    const selector = (match[1] ?? "").trim();
    if (!selector.startsWith(":root")) continue;
    const target = selector.includes('data-theme="dark"')
      ? out.dark
      : selector.includes('data-theme="light"')
        ? out.light
        : out.shared;
    for (const decl of (match[2] ?? "").split(";")) {
      const idx = decl.indexOf(":");
      if (idx < 0) continue;
      const name = decl.slice(0, idx).trim();
      if (!name.startsWith("--")) continue;
      target[name] = decl.slice(idx + 1).trim();
    }
  }
  return out;
}
