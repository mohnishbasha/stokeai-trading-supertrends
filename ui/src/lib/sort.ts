// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { RankingItem } from "./api/types";

export type SortKey = "rank" | "ticker" | "score" | "band" | "confidence" | "direction" | "regime" | "relvol";
export type SortDir = "asc" | "desc";
export type Sort = { key: SortKey; dir: SortDir };

const BAND_ORDER = ["Strong Sell", "Sell", "Neutral, leaning down", "Neutral, leaning up", "Buy", "Strong Buy"];

/** Columns that read best strongest first on the first click. */
const DESC_FIRST: ReadonlySet<SortKey> = new Set(["score", "band", "confidence", "direction", "relvol"]);

type Value = number | string | null;

function valueOf(row: RankingItem, key: SortKey): Value {
  switch (key) {
    case "rank":
      return row.rank;
    case "ticker":
      return row.ticker;
    case "score":
      return row.display_score;
    case "band": {
      const at = BAND_ORDER.indexOf(row.band);
      return at < 0 ? null : at;
    }
    case "confidence":
      return row.confidence;
    case "direction":
      return row.st_dir_d;
    case "regime":
      return row.regime;
    case "relvol":
      return row.relative_volume ?? null;
  }
}

function compare(a: Value, b: Value): number {
  if (typeof a === "string" && typeof b === "string") return a.localeCompare(b, "en");
  return Number(a) - Number(b);
}

/**
 * Stable sort of ranking rows. Equal keys keep their incoming order in both directions and
 * missing values always sort last. The input is not mutated.
 */
export function sortRankings(rows: readonly RankingItem[], { key, dir }: Sort): RankingItem[] {
  const sign = dir === "asc" ? 1 : -1;
  return rows
    .map((row, index) => ({ row, index, value: valueOf(row, key) }))
    .sort((x, y) => {
      const xMissing = x.value === null;
      const yMissing = y.value === null;
      if (xMissing || yMissing) return xMissing === yMissing ? x.index - y.index : xMissing ? 1 : -1;
      return sign * compare(x.value, y.value) || x.index - y.index;
    })
    .map((entry) => entry.row);
}

/** The sort after a click on a column header: flip the active column, else start a new one. */
export function nextSort(current: Sort, key: SortKey): Sort {
  if (current.key === key) return { key, dir: current.dir === "asc" ? "desc" : "asc" };
  return { key, dir: DESC_FIRST.has(key) ? "desc" : "asc" };
}

const SORT_KEYS: ReadonlySet<string> = new Set(["rank", "ticker", "score", "band", "confidence", "direction", "regime", "relvol"]);
export const DEFAULT_SORT: Sort = { key: "rank", dir: "asc" };

/** Read a sort from the URL query (`sort`, `dir`); anything unknown falls back to the default. */
export function parseSort(sort: string | null, dir: string | null): Sort {
  if (sort === null || !SORT_KEYS.has(sort)) return DEFAULT_SORT;
  return { key: sort as SortKey, dir: dir === "desc" ? "desc" : dir === "asc" ? "asc" : nextSort({ key: "rank", dir: "asc" }, sort as SortKey).dir };
}
