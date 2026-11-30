// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
// Publishes one run for E2E_RUN_DATE before the stories run, so Today, Ticker and the rankings
// have data. The fixture provider ends at the last completed session (ADR-075).
import { publishRun, runDate } from "./stack";

export default async function globalSetup(): Promise<void> {
  const run = await publishRun(runDate());
  if (run.state !== "published") {
    throw new Error(`setup run ended ${run.state}, not published`);
  }
}
