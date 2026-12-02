// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { AnalysisResponse } from "./api/types";
import { humanize } from "./factors";
import { pluralize } from "./format";

const REGIME_WORD: Readonly<Record<string, string>> = { trending: "Trending", ranging: "Ranging", transitional: "Transitional" };

/** "trending" reads "Trending"; an unknown code is humanized; none gives "". */
export function regimeLabel(regime: string | null | undefined): string {
  if (regime === null || regime === undefined || regime === "") return "";
  return REGIME_WORD[regime] ?? humanize(regime);
}

/** "Event risk: earnings in 3 trading days" (DESIGN C-21); the distance is optional. */
export function eventRiskText(days: number | null | undefined): string {
  if (days === null || days === undefined) return "Event risk";
  if (days === 0) return "Event risk: earnings today";
  return `Event risk: earnings in ${pluralize(days, "trading day")}`;
}

/** The earnings countdown line, or null when no earnings date is stored for the ticker. */
export function earningsCountdownText(days: number | null | undefined): string | null {
  if (days === null || days === undefined) return null;
  if (days === 0) return "Earnings today";
  return `Earnings in ${pluralize(days, "trading day")}`;
}

/** "Earnings 2026-12-03 (2 sessions)"; null when the pick carries no earnings date. */
export function earningsDateText(date: string | null | undefined, days: number | null | undefined): string | null {
  if (date === null || date === undefined || date === "") return null;
  if (days === null || days === undefined) return `Earnings ${date}`;
  return `Earnings ${date} (${days === 0 ? "today" : pluralize(days, "session")})`;
}

export type WeightRow = { id: string; base: number; adjusted: number; changed: boolean };

/** Before and after weights of every factor that carries both; `changed` marks a real shift. */
export function weightRows(factors: AnalysisResponse["factors"]): WeightRow[] {
  const rows: WeightRow[] = [];
  for (const f of factors) {
    if (f.base_weight === null || f.base_weight === undefined || f.weight === null || f.weight === undefined) continue;
    rows.push({ id: f.id, base: f.base_weight, adjusted: f.weight, changed: Math.abs(f.weight - f.base_weight) >= 0.05 });
  }
  return rows;
}
