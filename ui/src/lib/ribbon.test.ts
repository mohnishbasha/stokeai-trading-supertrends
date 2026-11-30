// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { cellDescription, countFlips, describeRibbon, trailingRun } from "./ribbon";

describe("lib/ribbon (TS-A11Y-005 text alternative rules, DESIGN 5.1)", () => {
  it("finds the trailing run", () => {
    expect(trailingRun("DDUUU")).toEqual({ dir: "U", length: 3 });
    expect(trailingRun("UUD")).toEqual({ dir: "D", length: 1 });
    expect(trailingRun("")).toEqual({ dir: null, length: 0 });
  });

  it("counts flips between adjacent known sessions", () => {
    expect(countFlips("UUDDU")).toBe(2);
    expect(countFlips("UUUU")).toBe(0);
    expect(countFlips("")).toBe(0);
  });

  it("uses bars_since_flip from the API for the flip clause", () => {
    expect(describeRibbon("DDDDDDDUUU", 3)).toBe("Up 3 sessions, flipped 3 sessions ago");
  });

  it("falls back to the trailing run when bars_since_flip is missing", () => {
    expect(describeRibbon("UUUUUUUUDD", null)).toBe("Down 2 sessions, flipped 2 sessions ago");
  });

  it("uses the singular for one session", () => {
    expect(describeRibbon("UUUUUUUUUD", 1)).toBe("Down 1 session, flipped 1 session ago");
  });

  it("reports no flip within the actual window length", () => {
    expect(describeRibbon("UUUUUUUUUU", null)).toBe(
      "Up 10 sessions, no flip in the last 10 sessions",
    );
    expect(describeRibbon("U".repeat(60), 75)).toBe(
      "Up 60 sessions, no flip in the last 60 sessions",
    );
  });

  it("adds a choppiness clause at 3 or more flips", () => {
    expect(describeRibbon("UDUDUUUU", 4)).toBe(
      "Up 4 sessions, flipped 4 sessions ago, 4 flips in 8 sessions",
    );
    expect(describeRibbon("UUDDUU", 2)).toBe("Up 2 sessions, flipped 2 sessions ago");
  });

  it("describes an empty ribbon", () => {
    expect(describeRibbon("", null)).toBe("No trend history");
  });

  it("describes one cell with its date or its distance from the latest session", () => {
    expect(cellDescription("UUD", 2)).toBe("Latest session, Supertrend down");
    expect(cellDescription("UUD", 0)).toBe("2 sessions ago, Supertrend up");
    expect(cellDescription("UUD", 1, ["2026-11-03", "2026-11-04", "2026-11-05"])).toBe(
      "2026-11-04, Supertrend up",
    );
    expect(cellDescription("UxD", 1)).toBe("1 session ago, no data");
  });
});
