// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC

/**
 * Every number the UI renders goes through this module (DESIGN 3.3). Missing values render as
 * "n/a" so a gap is never shown as zero. Signs use the ASCII hyphen-minus so screen readers and
 * copy and paste behave the same everywhere.
 */

export const MISSING = "n/a";

type Num = number | null | undefined;

function isNumber(value: Num): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function fixed(value: number, digits: number): string {
  const text = value.toFixed(digits);
  // Avoid "-0.0" when a tiny negative rounds to zero.
  return Number(text) === 0 ? (0).toFixed(digits) : text;
}

/** Composite and factor scores: one decimal. */
export function formatScore(value: Num): string {
  return isNumber(value) ? fixed(value, 1) : MISSING;
}

/** Prices and levels: two decimals. */
export function formatPrice(value: Num): string {
  return isNumber(value) ? fixed(value, 2) : MISSING;
}

/** A signed value with an explicit plus for positives, for example "+9.1" and "-4.2". */
export function formatSigned(value: Num, digits = 1): string {
  if (!isNumber(value)) return MISSING;
  const text = fixed(value, digits);
  return Number(text) > 0 ? `+${text}` : text;
}

/** The sign spelled out for assistive technology, for example "plus 23.4". */
export function spokenSigned(value: Num, digits = 1): string {
  if (!isNumber(value)) return MISSING;
  const text = fixed(Math.abs(value), digits);
  if (Number(text) === 0) return text;
  return value > 0 ? `plus ${text}` : `minus ${text}`;
}

const integerFormat = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });

/** Counts and volumes with thousands separators. */
export function formatInteger(value: Num): string {
  return isNumber(value) ? integerFormat.format(Math.round(value)) : MISSING;
}

/** A value already in percent units, for example 61.8 becomes "61.8%". */
export function formatPercent(value: Num, digits = 1): string {
  return isNumber(value) ? `${fixed(value, digits)}%` : MISSING;
}

/** ISO dates stay ISO (DESIGN 3.3); timestamps are trimmed to the date. */
export function formatDate(value: string | null | undefined): string {
  if (value === null || value === undefined || value === "") return MISSING;
  const match = /^(\d{4}-\d{2}-\d{2})/.exec(value);
  return match?.[1] ?? value;
}

/** Durations in plain units: "42 s", "3 min 12 s", "1 h 5 min". */
export function formatDuration(seconds: Num): string {
  if (!isNumber(seconds)) return MISSING;
  const total = Math.max(0, Math.round(seconds));
  if (total < 60) return `${total} s`;
  const minutes = Math.floor(total / 60);
  if (minutes < 60) return `${minutes} min ${total % 60} s`;
  return `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

/** "1 session", "3 sessions". */
export function pluralize(count: number, word: string): string {
  return `${formatInteger(count)} ${count === 1 ? word : `${word}s`}`;
}
