// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC

/** Which side a band belongs to (DESIGN section 7). Unknown bands are treated as neutral. */
export type Side = "buy" | "sell" | "neutral";
export type Lean = "up" | "down";

export function bandSide(band: string | null | undefined): { side: Side; lean: Lean | undefined } {
  switch (band) {
    case "Strong Buy":
    case "Buy":
      return { side: "buy", lean: undefined };
    case "Strong Sell":
    case "Sell":
      return { side: "sell", lean: undefined };
    case "Neutral, leaning up":
      return { side: "neutral", lean: "up" };
    case "Neutral, leaning down":
      return { side: "neutral", lean: "down" };
    default:
      return { side: "neutral", lean: undefined };
  }
}
