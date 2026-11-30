// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { pluralize } from "./format";

/**
 * Supertrend ribbon text rules (DESIGN 5.1, TS-A11Y-005). The API sends one character per
 * session, oldest first: "U" for up, "D" for down; any other character is a gap.
 */

export type Dir = "U" | "D";

function dirAt(ribbon: string, index: number): Dir | null {
  const c = ribbon[index];
  return c === "U" || c === "D" ? c : null;
}

export function trailingRun(ribbon: string): { dir: Dir | null; length: number } {
  const dir = dirAt(ribbon, ribbon.length - 1);
  if (dir === null) return { dir: null, length: 0 };
  let length = 0;
  for (let i = ribbon.length - 1; i >= 0 && ribbon[i] === dir; i -= 1) length += 1;
  return { dir, length };
}

export function countFlips(ribbon: string): number {
  let flips = 0;
  for (let i = 1; i < ribbon.length; i += 1) {
    const prev = dirAt(ribbon, i - 1);
    const cur = dirAt(ribbon, i);
    if (prev !== null && cur !== null && prev !== cur) flips += 1;
  }
  return flips;
}

const WORD: Record<Dir, string> = { U: "Up", D: "Down" };

/** The ribbon label, for example "Up 3 sessions, flipped 3 sessions ago". */
export function describeRibbon(ribbon: string, barsSinceFlip: number | null | undefined): string {
  const run = trailingRun(ribbon);
  if (run.dir === null) return "No trend history";
  const len = ribbon.length;
  const flips = countFlips(ribbon);
  const since = barsSinceFlip ?? null;
  const parts = [`${WORD[run.dir]} ${pluralize(run.length, "session")}`];
  if (flips === 0 && (since === null || since >= len)) {
    parts.push(`no flip in the last ${pluralize(len, "session")}`);
  } else {
    parts.push(`flipped ${pluralize(since ?? run.length, "session")} ago`);
  }
  if (flips >= 3) parts.push(`${pluralize(flips, "flip")} in ${pluralize(len, "session")}`);
  return parts.join(", ");
}

/** One cell, for the focus cursor and the hover text. */
export function cellDescription(ribbon: string, index: number, dates?: readonly string[]): string {
  const ago = ribbon.length - 1 - index;
  const when = dates?.[index] ?? (ago === 0 ? "Latest session" : `${pluralize(ago, "session")} ago`);
  const dir = dirAt(ribbon, index);
  if (dir === null) return `${when}, no data`;
  return `${when}, Supertrend ${dir === "U" ? "up" : "down"}`;
}
