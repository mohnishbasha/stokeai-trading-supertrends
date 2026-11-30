// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { buildRun } from "../test/fixtures";
import { deriveStaleness } from "./staleness";

describe("deriveStaleness (runs-list fallback until GET /api/v1/status exists)", () => {
  it("is unknown when the runs request failed", () => {
    expect(deriveStaleness({ showing: "2026-11-13", runs: undefined, failed: true })).toEqual({ kind: "unknown" });
  });

  it("is pending while the runs request loads", () => {
    expect(deriveStaleness({ showing: "2026-11-13", runs: undefined, failed: false })).toEqual({ kind: "pending" });
  });

  it("is fresh when the payload matches the latest published session", () => {
    expect(deriveStaleness({ showing: "2026-11-13", runs: [buildRun()], failed: false })).toEqual({ kind: "fresh" });
  });

  it("is fresh with no runs at all", () => {
    expect(deriveStaleness({ showing: null, runs: [], failed: false })).toEqual({ kind: "fresh" });
  });

  it("reports a run in progress with its current step", () => {
    const runs = [buildRun({ id: "run-2", trade_date: "2026-11-16", state: "scoring", published_at: null }), buildRun()];
    expect(deriveStaleness({ showing: "2026-11-13", runs, failed: false })).toEqual({
      kind: "run_in_progress",
      showing: "2026-11-13",
      step: "scoring",
    });
  });

  it("reports the latest run as failed", () => {
    const runs = [buildRun({ id: "run-2", trade_date: "2026-11-16", state: "failed", published_at: null }), buildRun()];
    expect(deriveStaleness({ showing: "2026-11-13", runs, failed: false })).toEqual({
      kind: "run_failed",
      showing: "2026-11-13",
    });
  });

  it("reports behind when a later session was published than the one on screen", () => {
    const runs = [buildRun({ id: "run-2", trade_date: "2026-11-16" }), buildRun()];
    expect(deriveStaleness({ showing: "2026-11-13", runs, failed: false })).toEqual({
      kind: "behind",
      showing: "2026-11-13",
      latest: "2026-11-16",
    });
  });

  it("ignores market-closed and superseded runs when finding the latest run", () => {
    const runs = [buildRun({ id: "run-3", state: "market_closed", trade_date: "2026-11-15" }), buildRun()];
    expect(deriveStaleness({ showing: "2026-11-13", runs, failed: false })).toEqual({ kind: "fresh" });
  });
});
