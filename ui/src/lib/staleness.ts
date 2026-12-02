// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { StatusResponse } from "./api/types";

/** StaleBanner kinds (DESIGN C-15), derived from GET /api/v1/status. */
export type Staleness =
  | { kind: "pending" }
  | { kind: "fresh" }
  | { kind: "unknown" }
  | { kind: "behind"; showing: string; latest: string }
  | { kind: "run_failed"; showing: string | null }
  | { kind: "run_in_progress"; showing: string | null; step: string };

/** Pipeline states before publish (runs/state.py RunState). */
export const ACTIVE_RUN_STATES: ReadonlySet<string> = new Set([
  "queued",
  "ingesting",
  "computing",
  "scoring",
  "selecting",
  "narrating",
]);

type Input = { showing: string | null; status: StatusResponse | undefined; failed: boolean };

/** DESIGN section 9 rules: kinds are read from GET /api/v1/status and the as-of date on screen. */
export function deriveStaleness({ showing, status, failed }: Input): Staleness {
  if (failed) return { kind: "unknown" };
  if (status === undefined) return { kind: "pending" };
  if (status.active_run !== null) {
    return { kind: "run_in_progress", showing, step: status.active_run.state };
  }
  if (status.latest_run?.state === "failed") return { kind: "run_failed", showing };
  if (showing !== null && showing < status.last_completed_session) {
    return { kind: "behind", showing, latest: status.last_completed_session };
  }
  return { kind: "fresh" };
}
