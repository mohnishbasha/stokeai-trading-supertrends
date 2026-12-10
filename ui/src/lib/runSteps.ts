// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC

/** Pipeline steps in order (runs/state.py RunState), ending at the terminal published state. */
export const RUN_STEPS: readonly string[] = ["queued", "ingesting", "computing", "scoring", "selecting", "narrating", "published"];

/** How often the active run is polled (DESIGN 9.5: every 2 seconds). */
export const RUN_POLL_MS = 2000;

/** "2026-11-13T22:30:00Z" as "22:30 UTC"; with seconds as "22:30:01 UTC". */
export function formatClock(value: string | null | undefined, seconds = false): string {
  const match = /T(\d{2}:\d{2})(:\d{2})?/.exec(value ?? "");
  if (match?.[1] === undefined) return "n/a";
  return `${match[1]}${seconds ? (match[2] ?? "") : ""} UTC`;
}
