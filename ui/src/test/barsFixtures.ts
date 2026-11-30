// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { BarsResponse } from "../lib/api/types";

/**
 * A synthetic GET /tickers/{symbol}/bars payload in the ADR-076 overlay shape, shared by the
 * Ticker unit tests and the mocked Playwright specs. Prices are a deterministic zigzag, never
 * vendor data. Warm-up points are omitted like the API does, so series are shorter than bars.
 */
export type BarsFixtureOptions = {
  ticker?: string;
  sessions?: number;
  /** The last session (the as-of date). */
  end?: string;
  /** Index (0-based, into the Supertrend points) where the Supertrend flips up. */
  flipAt?: number;
  tf?: BarsResponse["tf"];
};

export const SUPERTREND_WARMUP = 10;

/** `count` weekday dates ending on `end`, oldest first. */
/** Narrow an indexed read in fixtures and tests; throws instead of a non-null assertion. */
export function must<T>(value: T | undefined | null): T {
  if (value === undefined || value === null) throw new Error("fixture value missing");
  return value;
}

export function sessionDates(count: number, end: string): string[] {
  const out: string[] = [];
  const day = new Date(`${end}T00:00:00Z`);
  while (out.length < count) {
    const dow = day.getUTCDay();
    if (dow !== 0 && dow !== 6) out.unshift(day.toISOString().slice(0, 10));
    day.setUTCDate(day.getUTCDate() - 1);
  }
  return out;
}

function round(value: number): number {
  return Math.round(value * 10000) / 10000;
}

export function buildBarsResponse(options: BarsFixtureOptions = {}): BarsResponse {
  const { ticker = "AAPL", sessions = 60, end = "2026-11-13", flipAt = 20, tf = "1d" } = options;
  const dates = sessionDates(sessions, end);
  const bars = dates.map((t, i) => {
    const base = 180 + i * 0.5 + (i % 5) * 0.8;
    const o = round(base);
    const c = round(base + (i % 3 === 0 ? -0.6 : 0.9));
    return { t, o, h: round(Math.max(o, c) + 1.2), l: round(Math.min(o, c) - 1.1), c, v: 1_000_000 + i * 1000 };
  });
  const after = (warmup: number) => dates.map((t, i) => ({ t, i })).filter(({ i }) => i >= warmup);
  const supertrend = after(SUPERTREND_WARMUP).map(({ t, i }, k) => {
    const dir = k >= flipAt ? 1 : -1;
    const bar = must(bars[i]);
    return { t, value: round(dir === 1 ? bar.l - 2 : bar.h + 2), dir };
  });
  const flip = supertrend[flipAt];
  const sma = (period: number) =>
    after(period - 1).map(({ t, i }) => ({
      t,
      value: round(bars.slice(i - period + 1, i + 1).reduce((s, b) => s + b.c, 0) / period),
    }));
  const cloud = (warmup: number, spread: number) =>
    after(warmup).map(({ t, i }) => {
      const mid = must(bars[i]).c - 1;
      const dir = i % 17 < 12 ? 1 : -1;
      return { t, top: round(mid + spread), bot: round(mid - spread), dir, state: dir === 1 ? "bullish" : "bearish" };
    });
  const macd = after(25).map(({ t, i }) => {
    const line = round(Math.sin(i / 6));
    const signal = round(Math.sin((i - 2) / 6));
    return { t, line, signal, hist: round(line - signal) };
  });
  const rsi = after(14).map(({ t, i }) => ({ t, value: round(50 + 25 * Math.sin(i / 5)) }));
  const last = bars[bars.length - 1];
  const lastIdx = dates.length - 1;
  return {
    ticker,
    tf,
    from: dates[0] ?? null,
    to: dates[lastIdx] ?? null,
    bars,
    overlays: {
      supertrend,
      supertrend_flips: flip === undefined ? [] : [{ t: flip.t, dir: 1, value: flip.value }],
      sma_20: sma(20),
      sma_50: sma(50),
      sma_200: sma(200),
      ripster_c1: cloud(8, 0.3),
      ripster_c2: cloud(11, 0.8),
      ripster_c3: cloud(49, 1.6),
      ripster_c4: cloud(88, 2.4),
      ripster_c5: cloud(199, 3.2),
      macd,
      rsi,
      divergences:
        lastIdx > 40
          ? [
              { t: must(dates[lastIdx - 8]), kind: "bullish", type: "regular", indicator: "rsi", confirmed_t: must(dates[lastIdx - 5]) },
              { t: must(dates[lastIdx - 12]), kind: "bearish", type: "hidden", indicator: "macd_hist", confirmed_t: must(dates[lastIdx - 9]) },
            ]
          : [],
      volume_flow: bars.map((b) => ({
        t: b.t,
        buy: round(b.v * 0.6),
        sell: round(b.v * 0.4),
        quality: "daily_estimate",
        label: "estimated",
      })),
      fibonacci:
        last === undefined
          ? []
          : [
              { ratio: 0.382, price: round(last.c - 4), kind: "retracement" },
              { ratio: 0.618, price: round(last.c - 7), kind: "retracement" },
              { ratio: 1.272, price: round(last.c + 6), kind: "extension" },
            ],
      support:
        last === undefined
          ? []
          : [{ price: round(last.c - 5), strength: 2.71, strength_label: "strong", touches: 3, kind: "cluster" }],
      resistance:
        last === undefined
          ? []
          : [{ price: round(last.c + 4), strength: 0.8, strength_label: "weak", touches: 1, kind: "high52" }],
    },
  };
}

/** The same payload with no bars and every overlay key empty (the API's no-history shape). */
export function buildEmptyBarsResponse(ticker = "AAPL"): BarsResponse {
  const keys = [
    "supertrend",
    "supertrend_flips",
    "sma_20",
    "sma_50",
    "sma_200",
    "ripster_c1",
    "ripster_c2",
    "ripster_c3",
    "ripster_c4",
    "ripster_c5",
    "macd",
    "rsi",
    "divergences",
    "volume_flow",
    "fibonacci",
    "support",
    "resistance",
  ];
  return { ticker, tf: "1d", from: null, to: null, bars: [], overlays: Object.fromEntries(keys.map((k) => [k, []])) };
}
