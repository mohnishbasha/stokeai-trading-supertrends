// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC

export type OrderFlowLevel = "intraday" | "daily_estimate" | "trades";
export type BarsLevel = "ok" | "degraded" | "stale" | "insufficient_history" | "inconsistent";

/** The order flow level implied by the pick flags; null when the pick carries no flow flag. */
export function orderFlowLevelFromFlags(flags: readonly string[]): OrderFlowLevel | null {
  return flags.includes("daily_estimate_flow") ? "daily_estimate" : null;
}
