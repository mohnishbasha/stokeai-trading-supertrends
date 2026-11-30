// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import {
  formatDate,
  formatDuration,
  formatInteger,
  formatPercent,
  formatPrice,
  formatScore,
  formatSigned,
  pluralize,
  spokenSigned,
} from "./format";

describe("lib/format (every rendered number goes through here)", () => {
  it("formats scores with one decimal and n/a for missing values", () => {
    expect(formatScore(78.4)).toBe("78.4");
    expect(formatScore(80)).toBe("80.0");
    expect(formatScore(null)).toBe("n/a");
    expect(formatScore(undefined)).toBe("n/a");
    expect(formatScore(Number.NaN)).toBe("n/a");
  });

  it("formats prices with two decimals", () => {
    expect(formatPrice(212.4)).toBe("212.40");
    expect(formatPrice(0)).toBe("0.00");
    expect(formatPrice(null)).toBe("n/a");
  });

  it("prints a sign with the ASCII hyphen-minus and never -0.0", () => {
    expect(formatSigned(9.1)).toBe("+9.1");
    expect(formatSigned(-4.2)).toBe("-4.2");
    expect(formatSigned(-0.01)).toBe("0.0");
    expect(formatSigned(0)).toBe("0.0");
    expect(formatSigned(23.456, 2)).toBe("+23.46");
    expect(formatSigned(null)).toBe("n/a");
  });

  it("spells the sign for assistive technology", () => {
    expect(spokenSigned(23.4)).toBe("plus 23.4");
    expect(spokenSigned(-4.2)).toBe("minus 4.2");
    expect(spokenSigned(0)).toBe("0.0");
    expect(spokenSigned(null)).toBe("n/a");
  });

  it("groups integers and formats percent values", () => {
    expect(formatInteger(20000000)).toBe("20,000,000");
    expect(formatInteger(71.6)).toBe("72");
    expect(formatInteger(null)).toBe("n/a");
    expect(formatPercent(61.8)).toBe("61.8%");
    expect(formatPercent(50, 0)).toBe("50%");
    expect(formatPercent(undefined)).toBe("n/a");
  });

  it("keeps ISO dates and trims timestamps to the date", () => {
    expect(formatDate("2026-11-13")).toBe("2026-11-13");
    expect(formatDate("2026-11-13T22:34:00Z")).toBe("2026-11-13");
    expect(formatDate(null)).toBe("n/a");
    expect(formatDate("not a date")).toBe("not a date");
  });

  it("formats durations in plain units", () => {
    expect(formatDuration(42.4)).toBe("42 s");
    expect(formatDuration(192)).toBe("3 min 12 s");
    expect(formatDuration(3900)).toBe("1 h 5 min");
    expect(formatDuration(null)).toBe("n/a");
  });

  it("pluralizes counts", () => {
    expect(pluralize(1, "session")).toBe("1 session");
    expect(pluralize(3, "session")).toBe("3 sessions");
    expect(pluralize(0, "flip")).toBe("0 flips");
  });
});
