// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { Schemas } from "../lib/api/types";

/** A `GET /api/v1/demo` body: the demo matrix (ARCHITECTURE section 10) with live statuses. */
export type DemoResponse = Schemas["DemoResponse"];

export const DEMO_BANNER = "DEMO DATA: synthetic prices, not real markets";

const ROWS: Array<[string, number, string, "PASS" | "FAIL" | "SKIP", string]> = [
  ["Ingest and data quality flags", 3, "/runs", "PASS", "excluded: FXZ (no_data)"],
  ["All 12 factors scored, contributions sum to the composite", 3, "/ticker/FXL", "PASS", "FXL 12 factors"],
  ["Top 3 buys and top 2 sells, duplicate guard", 3, "/", "PASS", "1 buys (FXL), 2 sells (FXG, FXH)"],
  ["Supertrend line, direction, flip age", 3, "/ticker/FXL", "FAIL", "FXL has no flip age"],
  ["Today, Ticker, Watchlist, Runs, Settings screens", 4, "/", "SKIP", "checked by make demo-verify with Playwright"],
  ["Narrative with numeric guard and template fallback", 5, "/ticker/FXL", "SKIP", "check added in Sprint 5"],
  ["Dynamic weights and event risk", 5, "/", "SKIP", "check added in Sprint 5"],
  ["Track record and backtest", 6, "/track-record", "SKIP", "check added in Sprint 6"],
  ["CLI and MCP parity with the API", 7, "/", "SKIP", "check added in Sprint 7"],
  ["Watchlist groups and add / remove", 3, "/watchlist", "PASS", "1 groups, 15 symbols listed (read-only)"],
  ["Replayed history (60 trading days)", 3, "/runs", "PASS", "60 published trading days"],
];

export function buildDemo(overrides: Partial<DemoResponse> = {}): DemoResponse {
  return {
    banner: DEMO_BANNER,
    checked_at: "2026-11-16T22:00:00Z",
    functions: ROWS.map(([fn, sprint, screen, status, detail]) => ({ function: fn, sprint, screen, status, detail })),
    ...overrides,
  };
}
