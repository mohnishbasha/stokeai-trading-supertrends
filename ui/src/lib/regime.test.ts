// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { describe, expect, it } from "vitest";
import { earningsCountdownText, eventRiskText, regimeLabel, weightRows } from "./regime";

describe("regime helpers", () => {
  it("labels the three regimes and humanizes unknown codes", () => {
    expect(regimeLabel("trending")).toBe("Trending");
    expect(regimeLabel("ranging")).toBe("Ranging");
    expect(regimeLabel("transitional")).toBe("Transitional");
    expect(regimeLabel("choppy_up")).toBe("Choppy up");
    expect(regimeLabel(null)).toBe("");
  });

  it("words the earnings countdown and the event risk flag", () => {
    expect(earningsCountdownText(3)).toBe("Earnings in 3 trading days");
    expect(earningsCountdownText(1)).toBe("Earnings in 1 trading day");
    expect(earningsCountdownText(0)).toBe("Earnings today");
    expect(earningsCountdownText(null)).toBeNull();
    expect(eventRiskText(3)).toBe("Event risk: earnings in 3 trading days");
    expect(eventRiskText(null)).toBe("Event risk");
  });

  it("marks only the factors whose weight moved", () => {
    const rows = weightRows([
      { id: "supertrend", score: 1, base_weight: 20, weight: 23.4, contribution: 1, quality: "ok", reasons: [] },
      { id: "sma", score: 1, base_weight: 8, weight: 8, contribution: 1, quality: "ok", reasons: [] },
      { id: "flow", score: null, base_weight: null, weight: null, contribution: 0, quality: "missing", reasons: [] },
    ]);
    expect(rows).toEqual([
      { id: "supertrend", base: 20, adjusted: 23.4, changed: true },
      { id: "sma", base: 8, adjusted: 8, changed: false },
    ]);
  });
});
