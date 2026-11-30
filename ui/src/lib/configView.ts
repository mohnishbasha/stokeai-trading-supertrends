// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC

/** Keys whose values are never rendered, however the config grows (NFR secrets handling). */
const SECRET_KEY = /secret|token|password|passwd|credential|api[_-]?key|private[_-]?key|authorization/i;
const SECRET_VALUE = /^(sk|ghp|gho|xox[abp])[-_][A-Za-z0-9_-]{12,}/;

export type Redacted = { text: string; hidden: number };

function strip(value: unknown, counter: { n: number }): unknown {
  if (Array.isArray(value)) return value.map((v) => strip(v, counter));
  if (typeof value === "object" && value !== null) {
    const out: Record<string, unknown> = {};
    for (const [key, inner] of Object.entries(value)) {
      if (SECRET_KEY.test(key)) {
        counter.n += 1;
        continue;
      }
      out[key] = strip(inner, counter);
    }
    return out;
  }
  if (typeof value === "string" && SECRET_VALUE.test(value)) {
    counter.n += 1;
    return "[hidden]";
  }
  return value;
}

/** The config document as plain text with secret-looking keys and values removed. */
export function redactConfig(document: unknown): Redacted {
  const counter = { n: 0 };
  const text = JSON.stringify(strip(document, counter), null, 2);
  return { text, hidden: counter.n };
}

/** Split text into alternating plain and matching parts (case-insensitive). */
export function splitMatches(text: string, query: string): Array<{ text: string; match: boolean }> {
  const needle = query.trim();
  if (needle === "") return [{ text, match: false }];
  const re = new RegExp(`(${needle.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")})`, "gi");
  return text
    .split(re)
    .filter((part) => part !== "")
    .map((part) => ({ text: part, match: part.toLowerCase() === needle.toLowerCase() }));
}
