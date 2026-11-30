// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { buildTrackRecordPick, buildTrackRecordStat } from "../test/fixtures";
import {
  apiQuery,
  bandStats,
  binLabel,
  binTick,
  findStat,
  formatExcess,
  formatHitRate,
  hasFilters,
  invalidRange,
  readView,
  resultAt,
  resultOf,
  shortHash,
  worstFirst,
  writeView,
} from "./trackRecord";

describe("track record view in the URL", () => {
  it("D: defaults when the query string is empty", () => {
    const view = readView(new URLSearchParams());
    expect(view).toMatchObject({ tab: "picks", horizon: 5, offset: 0, backtest: "" });
    expect(hasFilters(view.filters)).toBe(false);
    expect(writeView(view).toString()).toBe("");
  });

  it("D: round trips every field", () => {
    const text =
      "tab=backtest&horizon=20&offset=50&bt=B1&from=2026-01-01&to=2026-02-01&side=sell&band=Strong+Sell&config=sha256%3Aabc";
    const view = readView(new URLSearchParams(text));
    expect(view.tab).toBe("backtest");
    expect(view.horizon).toBe(20);
    expect(view.offset).toBe(50);
    expect(view.filters).toEqual({ from: "2026-01-01", to: "2026-02-01", side: "sell", band: "Strong Sell", config: "sha256:abc" });
    expect(readView(writeView(view))).toEqual(view);
    expect(hasFilters(view.filters)).toBe(true);
  });

  it("X: invalid values fall back to defaults", () => {
    const view = readView(new URLSearchParams("horizon=7&offset=-3&from=yesterday&side=hold&band=Maybe"));
    expect(view.horizon).toBe(5);
    expect(view.offset).toBe(0);
    expect(view.filters).toEqual({ from: "", to: "", side: "", band: "", config: "" });
  });

  it("D: the API query leaves empty filters out", () => {
    expect(apiQuery(readView(new URLSearchParams()).filters, 25, 0)).toEqual({ limit: 25, offset: 0 });
    const filters = readView(new URLSearchParams("from=2026-01-01&to=2026-02-01&side=buy&band=Buy&config=h")).filters;
    expect(apiQuery(filters, 25, 50)).toEqual({
      from: "2026-01-01",
      to: "2026-02-01",
      side: "buy",
      band: "Buy",
      config: "h",
      limit: 25,
      offset: 50,
    });
  });

  it("R: a reversed date range is invalid", () => {
    const f = readView(new URLSearchParams("from=2026-03-01&to=2026-02-01")).filters;
    expect(invalidRange(f)).toBe(true);
    expect(invalidRange({ ...f, to: "" })).toBe(false);
  });
});

describe("hit and miss", () => {
  it("D: buys hit above zero, sells below zero, zero hits neither", () => {
    expect(resultOf("buy", 0.1)).toBe("hit");
    expect(resultOf("buy", -0.1)).toBe("miss");
    expect(resultOf("buy", 0)).toBe("miss");
    expect(resultOf("sell", -0.1)).toBe("hit");
    expect(resultOf("sell", 0.1)).toBe("miss");
    expect(resultOf("sell", 0)).toBe("miss");
    expect(resultOf("buy", null)).toBe("pending");
  });

  it("D: reads the horizon of a pick, pending when not measured", () => {
    const pick = buildTrackRecordPick({ outcomes: { "1": { pick_pct: 1, benchmark_pct: 0.5, excess_pct: 0.5 }, "5": null } });
    expect(resultAt(pick, 1)).toBe("hit");
    expect(resultAt(pick, 5)).toBe("pending");
    expect(resultAt(pick, 20)).toBe("pending");
  });

  it("D: worst first puts bad buys and bad sells first and pending last", () => {
    const o = (excess: number) => ({ "5": { pick_pct: excess, benchmark_pct: 0, excess_pct: excess } });
    const picks = [
      buildTrackRecordPick({ recommendation_id: "a", side: "buy", outcomes: o(3) }),
      buildTrackRecordPick({ recommendation_id: "b", side: "sell", outcomes: o(6) }),
      buildTrackRecordPick({ recommendation_id: "c", side: "buy", outcomes: o(-4) }),
      buildTrackRecordPick({ recommendation_id: "d", side: "buy", outcomes: {} }),
      buildTrackRecordPick({ recommendation_id: "e", side: "sell", outcomes: {} }),
      buildTrackRecordPick({ recommendation_id: "f", side: "buy", outcomes: o(3) }),
    ];
    expect(worstFirst(picks, 5).map((p) => p.recommendation_id)).toEqual(["b", "c", "a", "f", "d", "e"]);
  });
});

describe("statistics helpers", () => {
  const stats = [
    buildTrackRecordStat({ side: "buy", horizon_days: 5, band: null }),
    buildTrackRecordStat({ side: "buy", horizon_days: 5, band: "Buy" }),
    buildTrackRecordStat({ side: "buy", horizon_days: 5, band: "Strong Buy" }),
    buildTrackRecordStat({ side: "sell", horizon_days: 5, band: "Sell" }),
    buildTrackRecordStat({ side: "buy", horizon_days: 1, band: "Buy" }),
  ];

  it("D: finds the overall stat and the band stats in band order", () => {
    expect(findStat(stats, "buy", 5)?.band).toBeNull();
    expect(findStat(stats, "sell", 5)).toBeUndefined();
    expect(findStat(stats, "buy", 5, "Buy")?.band).toBe("Buy");
    expect(bandStats(stats, 5).map((s) => s.band)).toEqual(["Strong Buy", "Buy", "Sell"]);
  });

  it("D: formats excess and hit rate; missing is n/a", () => {
    expect(formatExcess(0.44)).toBe("+0.4%");
    expect(formatExcess(-14.2)).toBe("-14.2%");
    expect(formatExcess(null)).toBe("n/a");
    expect(formatHitRate(0.54)).toBe("54.0%");
    expect(formatHitRate(undefined)).toBe("n/a");
  });

  it("D: labels histogram bins, open ended at both outer bins", () => {
    expect(binLabel({ from_pct: null, to_pct: -10, count: 1 })).toBe("below -10");
    expect(binLabel({ from_pct: 10, to_pct: null, count: 1 })).toBe("+10 and above");
    expect(binLabel({ from_pct: -1, to_pct: 0, count: 1 })).toBe("-1 to 0");
    expect(binLabel({ from_pct: null, to_pct: null, count: 1 })).toBe("all");
    expect(binTick({ from_pct: null, to_pct: -10, count: 1 })).toBe("<-10");
    expect(binTick({ from_pct: 10, to_pct: null, count: 1 })).toBe("+10+");
    expect(binTick({ from_pct: 0, to_pct: 1, count: 1 })).toBe("0");
  });

  it("D: shortens a config hash", () => {
    expect(shortHash("sha256:0123456789abcdef")).toBe("0123456789ab");
  });
});
