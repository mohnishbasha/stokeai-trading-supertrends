// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { Theme } from "../store/ui";

const ORDER: readonly Theme[] = ["light", "dark", "system"];

/** The theme the toggle switches to next: light, dark, system, then light again. */
export function nextTheme(theme: Theme): Theme {
  return ORDER[(ORDER.indexOf(theme) + 1) % ORDER.length] ?? "light";
}

/** The concrete theme for `data-theme`; "system" follows prefers-color-scheme. */
export function resolveTheme(theme: Theme, prefersLight: boolean): "dark" | "light" {
  if (theme === "system") return prefersLight ? "light" : "dark";
  return theme;
}

export function themeToggleLabel(theme: Theme): string {
  return `Theme: ${theme}. Activate to switch to ${nextTheme(theme)}.`;
}

export function prefersLightScheme(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-color-scheme: light)").matches;
}
