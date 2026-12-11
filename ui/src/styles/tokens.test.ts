// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { AA_TEXT, AA_UI, contrastRatio } from "../lib/contrast";
import { parseThemeTokens } from "../lib/cssTokens";

const root = resolve(__dirname, "../../..");
const tokensCss = readFileSync(resolve(root, "ui/src/styles/tokens.css"), "utf-8");
const componentsCss = readFileSync(resolve(root, "ui/src/styles/components.css"), "utf-8");
const design = readFileSync(resolve(root, "docs/DESIGN.md"), "utf-8");

// The CSS block in DESIGN.md section 2.3 is the source of truth for color values.
function designTokens() {
  const block = design.split("### 2.3 Token reference as CSS")[1]?.split("```css")[1]?.split("```")[0];
  if (block === undefined) throw new Error("DESIGN.md section 2.3 CSS block not found");
  return parseThemeTokens(block);
}

const ours = parseThemeTokens(tokensCss);
const spec = designTokens();
const THEMES = ["dark", "light"] as const;

describe("TS-UI-002 unit_ui_tokens_light_and_dark_themes_define_all_css_custom_properties", () => {
  it("DESIGN.md section 2.3 defines the full token set", () => {
    expect(Object.keys(spec.dark)).toHaveLength(19);
    expect(Object.keys(spec.light).sort()).toEqual(Object.keys(spec.dark).sort());
  });

  it.each(THEMES)("the %s theme defines every DESIGN token with the DESIGN value", (theme) => {
    for (const [name, value] of Object.entries(spec[theme])) {
      expect(ours[theme][name]?.toUpperCase(), `${theme} ${name}`).toBe(value.toUpperCase());
    }
  });

  it("both themes define the same custom properties", () => {
    expect(Object.keys(ours.light).sort()).toEqual(Object.keys(ours.dark).sort());
  });

  it("light is the default: it also applies to :root without data-theme", () => {
    expect(tokensCss).toMatch(/:root,\s*:root\[data-theme="light"\]\s*\{/);
    expect(tokensCss).not.toMatch(/:root,\s*:root\[data-theme="dark"\]/);
  });

  it("defines the typography scale, weights and both faces (DESIGN section 3)", () => {
    for (const px of [12, 13, 14, 16, 20, 28, 40]) {
      expect(ours.shared[`--fs-${px}`]).toBe(`${px / 16}rem`);
    }
    expect(Object.keys(ours.shared).filter((k) => k.startsWith("--fw-")).sort()).toEqual([
      "--fw-400",
      "--fw-500",
      "--fw-600",
    ]);
    expect(ours.shared["--font-ui"]).toMatch(/^Inter, ui-sans-serif/);
    expect(ours.shared["--font-mono"]).toMatch(/^"JetBrains Mono"/);
  });

  it("defines exactly the 4 px spacing scale (DESIGN section 4.1)", () => {
    const spacing = Object.entries(ours.shared).filter(([k]) => /^--s-\d$/.test(k));
    expect(spacing.map(([, v]) => Number.parseFloat(v) * 16)).toEqual([4, 8, 12, 16, 24, 32, 48]);
  });

  it("never loads a font or asset from an external origin", () => {
    expect(tokensCss + componentsCss).not.toMatch(/url\(\s*["']?https?:/);
    expect(tokensCss + componentsCss).not.toMatch(/@import\s+["']?https?:/);
  });

  it("respects prefers-reduced-motion for the needle and the skeleton pulse", () => {
    const reduced = componentsCss.split("@media (prefers-reduced-motion: reduce)")[1] ?? "";
    expect(reduced).toMatch(/\.skeleton[^{]*\{[^}]*animation:\s*none/);
    expect(reduced).toMatch(/\.dial__needle[^{]*\{[^}]*transition:\s*none/);
  });

  it("never removes the focus outline without the 2 px focus ring", () => {
    expect(componentsCss).toMatch(/:focus-visible\s*\{[^}]*outline:\s*var\(--focus-ring\)/);
  });
});

type Pair = { fg: string; bg: string; min: number; themes?: readonly ("dark" | "light")[] };

// Pairs allowed by DESIGN.md sections 2.1, 2.2, 2.5 and 10.2.
const SURFACES = ["--bg-0", "--bg-1", "--bg-2", "--bg-3"];
const PAIRS: Pair[] = [
  ...["--text-0", "--text-1", "--up", "--down", "--neutral", "--accent", "--warn", "--info"].flatMap(
    (fg) => SURFACES.map((bg) => ({ fg, bg, min: AA_TEXT })),
  ),
  // --text-2 is not allowed on --bg-3 in the dark theme (DESIGN 2.5).
  ...["--bg-0", "--bg-1", "--bg-2"].map((bg) => ({ fg: "--text-2", bg, min: AA_TEXT })),
  { fg: "--text-2", bg: "--bg-3", min: AA_TEXT, themes: ["light"] },
  // Control borders use --text-2 and need 3:1 on the input surface (DESIGN 2.5, WCAG 1.4.11).
  { fg: "--text-2", bg: "--bg-3", min: AA_UI },
  // Soft fills: the strong token and --text-0 on each tint.
  ...(["up", "down", "accent"] as const).flatMap((k) => [
    { fg: `--${k}`, bg: `--${k}-soft`, min: AA_TEXT },
    { fg: "--text-0", bg: `--${k}-soft`, min: AA_TEXT },
  ]),
  // Focus ring needs 3:1 on every surface it can sit on.
  ...["--bg-0", "--bg-1", "--bg-2"].map((bg) => ({ fg: "--focus", bg, min: AA_UI })),
  // Primary button label on the accent fill (C-01).
  { fg: "--on-accent", bg: "--accent", min: AA_TEXT },
];

describe("TS-A11Y-003 unit_a11y_contrast_tokens_meet_wcag_2_2_aa_in_both_themes", () => {
  const cases = THEMES.flatMap((theme) =>
    PAIRS.filter((p) => p.themes === undefined || p.themes.includes(theme)).map(
      (p) => [theme, p.fg, p.bg, p.min] as const,
    ),
  );

  it.each(cases)("%s: %s on %s meets %s:1", (theme, fg, bg, min) => {
    const fgValue = ours[theme][fg];
    const bgValue = ours[theme][bg];
    expect(fgValue, `${theme} ${fg}`).toBeDefined();
    expect(bgValue, `${theme} ${bg}`).toBeDefined();
    expect(contrastRatio(fgValue ?? "", bgValue ?? "")).toBeGreaterThanOrEqual(min);
  });

  it("the judge can fail: the rejected seed --text-2 fails AA on dark --bg-1", () => {
    expect(contrastRatio("#6E7A91", "#121722")).toBeLessThan(AA_TEXT);
  });
});
