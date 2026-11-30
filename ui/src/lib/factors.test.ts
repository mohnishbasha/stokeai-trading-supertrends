// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { factorLabel, humanize } from "./factors";

describe("factor labels", () => {
  it("names the configured factors and humanizes unknown ids", () => {
    expect(factorLabel("mean_reversion")).toBe("Mean reversion (RSI)");
    expect(factorLabel("new_factor")).toBe("New factor");
  });

  it("humanizes API codes and leaves gaps empty", () => {
    expect(humanize("risk_on")).toBe("Risk on");
    expect(humanize("stale-data")).toBe("Stale data");
    expect(humanize(null)).toBe("");
    expect(humanize("")).toBe("");
  });
});
