// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC

/** Display names for the twelve factor ids (config/scoring.yaml). Unknown ids show as written. */
const LABELS: Readonly<Record<string, string>> = {
  supertrend: "Supertrend",
  sma: "SMA analysis",
  macd: "MACD",
  divergence: "Divergence",
  mean_reversion: "Mean reversion",
  fibonacci: "Fibonacci",
  levels: "Support and resistance",
  volatility: "Volatility",
  volume_osc: "Volume oscillator",
  flow: "Buy/sell volume (estimated)",
  fundamentals: "Fundamentals",
  ripster: "Ripster clouds",
};

export function factorLabel(id: string): string {
  return LABELS[id] ?? id.replace(/_/g, " ");
}

type Contribution = { id: string; contribution: number };

/**
 * The factors a card shows (DESIGN C-19): the two largest that support the pick's side plus the
 * largest opposing one when there is one, otherwise the next supporting factor. Up to three.
 */
export function pickCardFactors<T extends Contribution>(factors: readonly T[], side: "buy" | "sell"): T[] {
  const sign = side === "buy" ? 1 : -1;
  const byWeight = (a: T, b: T) => Math.abs(b.contribution) - Math.abs(a.contribution);
  const supporting = factors.filter((f) => f.contribution * sign > 0).sort(byWeight);
  const opposing = factors.filter((f) => f.contribution * sign < 0).sort(byWeight);
  const chosen = opposing.length > 0 ? [...supporting.slice(0, 2), opposing[0] as T] : supporting.slice(0, 3);
  return chosen.sort(byWeight);
}
