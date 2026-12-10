// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { Result } from "../lib/trackRecord";
import { Glyph } from "./Glyph";

const WORD: Record<Result, string> = { hit: "Hit", miss: "Miss", pending: "Pending" };

/**
 * Hit with a check, Miss with a cross, in words (DESIGN 11.3). Hits and misses share one class
 * and one weight: a miss is never dimmed or smaller than a hit.
 */
export function OutcomeBadge({ result }: { result: Result }) {
  return (
    <span className="outcome" data-result={result}>
      {result === "pending" ? <Glyph shape="bar" /> : <Glyph shape={result === "hit" ? "check" : "cross"} />}
      <span>{WORD[result]}</span>
    </span>
  );
}
