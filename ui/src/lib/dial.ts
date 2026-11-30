// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC

/** ScoreDial needle rotation in degrees: -90 at 0, 0 at 50, 90 at 100, clamped (DESIGN 5.2). */
export function needleAngle(score: number): number {
  const clamped = Math.min(100, Math.max(0, score));
  return -90 + clamped * 1.8;
}
