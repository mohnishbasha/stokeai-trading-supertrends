// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { RunListItem } from "./api/types";

/**
 * StaleBanner kinds (DESIGN C-15). DESIGN derives these from GET /api/v1/status, which the
 * API does not serve yet; until it does, this derives the same kinds from the runs list
 * (newest first): the newest run that is in progress or failed, and the greatest published
 * trade date standing in for `last_completed_session`.
 */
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

type Input = { showing: string | null; runs: readonly RunListItem[] | undefined; failed: boolean };

export function deriveStaleness({ showing, runs, failed }: Input): Staleness {
  if (failed) return { kind: "unknown" };
  if (runs === undefined) return { kind: "pending" };
  const relevant = runs.filter((r) => r.state === "published" || r.state === "failed" || ACTIVE_RUN_STATES.has(r.state));
  const latest = relevant[0];
  if (latest !== undefined && ACTIVE_RUN_STATES.has(latest.state)) {
    return { kind: "run_in_progress", showing, step: latest.state };
  }
  if (latest?.state === "failed") return { kind: "run_failed", showing };
  // Greatest published trade date: a backfill run for an older date can be the newest run.
  const latestSession = relevant
    .filter((r) => r.state === "published")
    .reduce<string | null>((max, r) => (max === null || r.trade_date > max ? r.trade_date : max), null);
  if (showing !== null && latestSession !== null && latestSession > showing) {
    return { kind: "behind", showing, latest: latestSession };
  }
  return { kind: "fresh" };
}
