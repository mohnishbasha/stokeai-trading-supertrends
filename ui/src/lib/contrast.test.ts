// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { contrastRatio, parseHex, relativeLuminance } from "./contrast";

describe("lib/contrast (WCAG 2.2 relative luminance)", () => {
  it("parses 3 and 6 digit hex colors", () => {
    expect(parseHex("#FFFFFF")).toEqual([255, 255, 255]);
    expect(parseHex("#0b0e13")).toEqual([11, 14, 19]);
    expect(parseHex("#fff")).toEqual([255, 255, 255]);
  });

  it("rejects values that are not hex colors", () => {
    expect(() => parseHex("red")).toThrow(/not a hex color/);
    expect(() => parseHex("#12345")).toThrow(/not a hex color/);
  });

  it("computes luminance at the extremes", () => {
    expect(relativeLuminance("#000000")).toBe(0);
    expect(relativeLuminance("#FFFFFF")).toBe(1);
  });

  it("computes the 21:1 maximum and is symmetric", () => {
    expect(contrastRatio("#000000", "#FFFFFF")).toBeCloseTo(21, 5);
    expect(contrastRatio("#FFFFFF", "#000000")).toBeCloseTo(21, 5);
  });

  it("matches the ratios recorded in DESIGN.md section 2", () => {
    // dark --text-0 on --bg-0 is recorded as 16.31, light --text-2 on --bg-0 as 5.24
    expect(contrastRatio("#E8ECF3", "#0B0E13")).toBeCloseTo(16.31, 1);
    expect(contrastRatio("#5E687B", "#F6F7F9")).toBeCloseTo(5.24, 1);
  });
});
