// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { TrackRecordDistribution, TrackRecordPick, TrackRecordStat } from "./api/types";
import { formatPercent, formatSigned } from "./format";

/** Pure helpers for the Track Record screen (DESIGN 9.4, ADR-101). */
export const HORIZONS = [1, 5, 10, 20] as const;
export type Horizon = (typeof HORIZONS)[number];
export const DEFAULT_HORIZON: Horizon = 5;
export const PAGE_SIZE = 25;
export const CONFIG_OPTION_LIMIT = 500;

export const BANDS = ["Strong Buy", "Buy", "Neutral, leaning up", "Neutral, leaning down", "Sell", "Strong Sell"] as const;
export type BandName = (typeof BANDS)[number];
export type SideName = "buy" | "sell";

export const HYPOTHETICAL_TEXT =
  "Hypothetical: backtested, not real trading. Entries at the next open, no costs or slippage.";
export const HIT_DEFINITION =
  "A buy counts as a hit when it beat SPY over the horizon. A sell counts as a hit when it trailed SPY.";

export type Tab = "picks" | "backtest";

export type Filters = {
  from: string;
  to: string;
  side: SideName | "";
  band: BandName | "";
  config: string;
};

export type View = { tab: Tab; horizon: Horizon; offset: number; backtest: string; filters: Filters };

const ISO = /^\d{4}-\d{2}-\d{2}$/;

function pick<T extends string>(value: string | null, allowed: readonly T[]): T | "" {
  return allowed.find((a) => a === value) ?? "";
}

/** Read the view from the URL query string; anything invalid falls back to its default. */
export function readView(params: URLSearchParams): View {
  const horizon = Number(params.get("horizon"));
  const offset = Number(params.get("offset"));
  const from = params.get("from") ?? "";
  const to = params.get("to") ?? "";
  return {
    tab: params.get("tab") === "backtest" ? "backtest" : "picks",
    horizon: HORIZONS.find((h) => h === horizon) ?? DEFAULT_HORIZON,
    offset: Number.isInteger(offset) && offset > 0 ? offset : 0,
    backtest: params.get("bt") ?? "",
    filters: {
      from: ISO.test(from) ? from : "",
      to: ISO.test(to) ? to : "",
      side: pick(params.get("side"), ["buy", "sell"] as const),
      band: pick(params.get("band"), BANDS),
      config: params.get("config") ?? "",
    },
  };
}

/** Write only non-default values so the URL stays short and shareable. */
export function writeView(view: View): URLSearchParams {
  const out = new URLSearchParams();
  if (view.tab === "backtest") out.set("tab", "backtest");
  if (view.horizon !== DEFAULT_HORIZON) out.set("horizon", String(view.horizon));
  if (view.offset > 0) out.set("offset", String(view.offset));
  if (view.backtest !== "") out.set("bt", view.backtest);
  for (const key of ["from", "to", "side", "band", "config"] as const) {
    if (view.filters[key] !== "") out.set(key, view.filters[key]);
  }
  return out;
}

export function hasFilters(filters: Filters): boolean {
  return Object.values(filters).some((v) => v !== "");
}

/** The query sent to the API: empty filters are left out. */
export function apiQuery(filters: Filters, limit: number, offset: number) {
  const query: {
    from?: string;
    to?: string;
    side?: SideName;
    band?: BandName;
    config?: string;
    limit: number;
    offset: number;
  } = { limit, offset };
  if (filters.from !== "") query.from = filters.from;
  if (filters.to !== "") query.to = filters.to;
  if (filters.side !== "") query.side = filters.side;
  if (filters.band !== "") query.band = filters.band;
  if (filters.config !== "") query.config = filters.config;
  return query;
}

export function invalidRange(filters: Filters): boolean {
  return filters.from !== "" && filters.to !== "" && filters.from > filters.to;
}

export type Result = "hit" | "miss" | "pending";

/** ADR-101: a buy hits above zero excess, a sell below; exactly zero is a hit on neither side. */
export function resultOf(side: SideName, excess: number | null | undefined): Result {
  if (excess === null || excess === undefined) return "pending";
  return (side === "buy" ? excess > 0 : excess < 0) ? "hit" : "miss";
}

export function excessAt(pick: TrackRecordPick, horizon: number): number | null {
  return pick.outcomes[String(horizon)]?.excess_pct ?? null;
}

export function resultAt(pick: TrackRecordPick, horizon: number): Result {
  return resultOf(pick.side, excessAt(pick, horizon));
}

/** How well the pick did for its own side: higher is better. Pending is null. */
function goodness(pick: TrackRecordPick, horizon: number): number | null {
  const excess = excessAt(pick, horizon);
  if (excess === null) return null;
  return pick.side === "buy" ? excess : -excess;
}

/** The "Worst picks" shortcut: worst first, pending last, stable for ties. */
export function worstFirst(picks: readonly TrackRecordPick[], horizon: number): TrackRecordPick[] {
  return picks
    .map((p, i) => ({ p, i, g: goodness(p, horizon) }))
    .sort((a, b) => {
      if (a.g === null && b.g === null) return a.i - b.i;
      if (a.g === null) return 1;
      if (b.g === null) return -1;
      return a.g - b.g || a.i - b.i;
    })
    .map((x) => x.p);
}

export function findStat(
  stats: readonly TrackRecordStat[],
  side: SideName,
  horizon: number,
  band: string | null = null,
): TrackRecordStat | undefined {
  return stats.find((s) => s.side === side && s.horizon_days === horizon && s.band === band);
}

export function bandStats(stats: readonly TrackRecordStat[], horizon: number): TrackRecordStat[] {
  const order = (band: string | null) => BANDS.findIndex((b) => b === band);
  return stats.filter((s) => s.horizon_days === horizon && s.band !== null).sort((a, b) => order(a.band) - order(b.band));
}

/** "+0.4%" for an excess return in percent units; n/a stays n/a. */
export function formatExcess(value: number | null | undefined): string {
  const text = formatSigned(value, 1);
  return text === "n/a" ? text : `${text}%`;
}

/** The hit rate is a fraction in the API. */
export function formatHitRate(fraction: number | null | undefined): string {
  return fraction === null || fraction === undefined ? "n/a" : formatPercent(fraction * 100, 1);
}

/** Label of one histogram bin; the outer bins are open ended. */
export function binLabel(bin: TrackRecordDistribution["bins"][number]): string {
  const { from_pct: from, to_pct: to } = bin;
  if (from === null && to !== null) return `below ${formatSigned(to, 0)}`;
  if (to === null && from !== null) return `${formatSigned(from, 0)} and above`;
  if (from === null || to === null) return "all";
  return `${formatSigned(from, 0)} to ${formatSigned(to, 0)}`;
}

/** Short form used under the bars. */
export function binTick(bin: TrackRecordDistribution["bins"][number]): string {
  const { from_pct: from, to_pct: to } = bin;
  if (from === null) return `<${formatSigned(to, 0)}`;
  if (to === null) return `${formatSigned(from, 0)}+`;
  return formatSigned(from, 0);
}

export function shortHash(hash: string): string {
  return hash.replace(/^sha256:/, "").slice(0, 12);
}
