// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { EXIT_REASON_LABEL, formatPnl, formatRate, gateBanner, GUIDE_LINK_TEXT, GUIDE_PATH, PAPER_NOTICE } from "./trades";

describe("lib/trades (TS-UI-933, ADR-136)", () => {
  it("formats P&L with a sign and two decimals, and rates as percents", () => {
    expect(formatPnl(174)).toBe("+174.00");
    expect(formatPnl(-12.5)).toBe("-12.50");
    expect(formatRate(0.5)).toMatch(/^50(\.0)?%$/);
    expect(formatRate(null)).toBe(formatPnl(null));
  });

  it("says whether orders are placed for every gate", () => {
    expect(gateBanner("on").lead).toBe("Paper trading is on.");
    expect(gateBanner("off").detail).toContain("No orders are placed");
    expect(gateBanner("key_missing").detail).toContain("No orders are placed");
  });

  it("labels every exit reason and states that trades are simulated", () => {
    expect(Object.keys(EXIT_REASON_LABEL).sort()).toEqual(["invalidated", "manual", "sell_signal", "stop", "time"]);
    expect(PAPER_NOTICE).toContain("No real money is involved");
    expect(GUIDE_PATH).toBe("/guide/risk-and-trades");
    expect(GUIDE_LINK_TEXT).toBe("How risk and paper trades work");
  });
});
