// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { buildStatus } from "../test/fixtures";
import { deriveStaleness } from "./staleness";

describe("deriveStaleness (GET /api/v1/status)", () => {
  it("is unknown when the status request failed", () => {
    expect(deriveStaleness({ showing: "2026-11-13", status: undefined, failed: true })).toEqual({ kind: "unknown" });
  });

  it("is pending while the status request loads", () => {
    expect(deriveStaleness({ showing: "2026-11-13", status: undefined, failed: false })).toEqual({ kind: "pending" });
  });

  it("is fresh when the payload is the last completed session", () => {
    expect(deriveStaleness({ showing: "2026-11-13", status: buildStatus(), failed: false })).toEqual({ kind: "fresh" });
  });

  it("is fresh with nothing on screen and no runs", () => {
    expect(deriveStaleness({ showing: null, status: buildStatus({ latest_run: null }), failed: false })).toEqual({ kind: "fresh" });
  });

  it("reports a run in progress with its current step", () => {
    const status = buildStatus({ active_run: { id: "run-2", state: "scoring", trade_date: "2026-11-16" } });
    expect(deriveStaleness({ showing: "2026-11-13", status, failed: false })).toEqual({
      kind: "run_in_progress",
      showing: "2026-11-13",
      step: "scoring",
    });
  });

  it("reports the latest run as failed", () => {
    const status = buildStatus({ latest_run: { id: "run-2", state: "failed", trade_date: "2026-11-16" } });
    expect(deriveStaleness({ showing: "2026-11-13", status, failed: false })).toEqual({
      kind: "run_failed",
      showing: "2026-11-13",
    });
  });

  it("reports behind when the payload is older than the last completed session", () => {
    const status = buildStatus({ last_completed_session: "2026-11-16" });
    expect(deriveStaleness({ showing: "2026-11-13", status, failed: false })).toEqual({
      kind: "behind",
      showing: "2026-11-13",
      latest: "2026-11-16",
    });
  });

  it("is not behind when the payload is newer than or equal to the last completed session", () => {
    const status = buildStatus({ last_completed_session: "2026-11-12" });
    expect(deriveStaleness({ showing: "2026-11-13", status, failed: false })).toEqual({ kind: "fresh" });
  });
});
