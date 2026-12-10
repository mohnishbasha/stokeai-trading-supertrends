// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { buildRankingItem } from "../test/fixtures";
import { nextSort, sortRankings } from "./sort";

const row = (ticker: string, display_score: number, rank: number, extra = {}) =>
  buildRankingItem({ ticker, display_score, rank, ...extra });

const tickers = (rows: Array<{ ticker: string }>) => rows.map((r) => r.ticker);

describe("sortRankings", () => {
  const rows = [row("A", 70, 1), row("B", 80, 2), row("C", 70, 3), row("D", 80, 4), row("E", 60, 5)];

  it("keeps equal keys in their original order when descending", () => {
    expect(tickers(sortRankings(rows, { key: "score", dir: "desc" }))).toEqual(["B", "D", "A", "C", "E"]);
  });

  it("keeps equal keys in their original order when ascending", () => {
    expect(tickers(sortRankings(rows, { key: "score", dir: "asc" }))).toEqual(["E", "A", "C", "B", "D"]);
  });

  it("is repeatable and does not mutate the input", () => {
    const copy = [...rows];
    const once = sortRankings(rows, { key: "score", dir: "desc" });
    expect(sortRankings(once, { key: "score", dir: "desc" })).toEqual(once);
    expect(rows).toEqual(copy);
  });

  it("sorts by rank by default order", () => {
    const shuffled = [row("C", 70, 3), row("A", 70, 1), row("B", 80, 2)];
    expect(tickers(sortRankings(shuffled, { key: "rank", dir: "asc" }))).toEqual(["A", "B", "C"]);
  });

  it("sorts tickers alphabetically", () => {
    expect(tickers(sortRankings([row("MSFT", 1, 1), row("AAPL", 1, 2)], { key: "ticker", dir: "asc" }))).toEqual([
      "AAPL",
      "MSFT",
    ]);
  });

  it("puts missing values last in both directions", () => {
    const withGap = [row("A", 50, 1, { st_dir_d: null }), row("B", 50, 2, { st_dir_d: -1 }), row("C", 50, 3, { st_dir_d: 1 })];
    expect(tickers(sortRankings(withGap, { key: "direction", dir: "desc" }))).toEqual(["C", "B", "A"]);
    expect(tickers(sortRankings(withGap, { key: "direction", dir: "asc" }))).toEqual(["B", "C", "A"]);
  });

  it("orders bands from strongest buy to strongest sell", () => {
    const bands = [row("S", 1, 1, { band: "Sell" }), row("B", 1, 2, { band: "Strong Buy" }), row("N", 1, 3, { band: "Neutral, leaning up" })];
    expect(tickers(sortRankings(bands, { key: "band", dir: "desc" }))).toEqual(["B", "N", "S"]);
  });
});

describe("nextSort", () => {
  it("starts numeric columns descending and text columns ascending", () => {
    expect(nextSort({ key: "rank", dir: "asc" }, "score")).toEqual({ key: "score", dir: "desc" });
    expect(nextSort({ key: "rank", dir: "asc" }, "ticker")).toEqual({ key: "ticker", dir: "asc" });
  });

  it("flips direction on the active column", () => {
    expect(nextSort({ key: "score", dir: "desc" }, "score")).toEqual({ key: "score", dir: "asc" });
    expect(nextSort({ key: "score", dir: "asc" }, "score")).toEqual({ key: "score", dir: "desc" });
  });
});

describe("relvol sort and URL parsing", () => {
  it("sorts relative volume descending first, with missing values last", () => {
    const rows = [row("A", 1, 1, { relative_volume: 0.8 }), row("B", 1, 2, { relative_volume: null }), row("C", 1, 3, { relative_volume: 2.1 })];
    expect(tickers(sortRankings(rows, nextSort({ key: "rank", dir: "asc" }, "relvol")))).toEqual(["C", "A", "B"]);
  });

  it("parseSort falls back to the default for unknown values", async () => {
    const { parseSort, DEFAULT_SORT } = await import("./sort");
    expect(parseSort(null, null)).toEqual(DEFAULT_SORT);
    expect(parseSort("bogus", "desc")).toEqual(DEFAULT_SORT);
    expect(parseSort("score", "asc")).toEqual({ key: "score", dir: "asc" });
    expect(parseSort("score", null)).toEqual({ key: "score", dir: "desc" });
  });
});
