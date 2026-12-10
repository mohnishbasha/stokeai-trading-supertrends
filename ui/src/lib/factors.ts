// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC

/** Display names for the scoring factor ids in config/scoring.yaml (weights section). */
export const FACTOR_LABELS: Readonly<Record<string, string>> = {
  supertrend: "Supertrend",
  sma: "Moving averages (SMA)",
  macd: "MACD",
  divergence: "Divergence",
  mean_reversion: "Mean reversion (RSI)",
  fibonacci: "Fibonacci",
  levels: "Support and resistance",
  volatility: "Volatility (ATR)",
  volume_osc: "Volume oscillator",
  flow: "Estimated order flow",
  fundamentals: "Fundamentals",
  ripster: "Ripster EMA clouds",
};

/** The user guide on the default branch; every factor has a stable `factor-<id>` anchor in it. */
export const USER_GUIDE_URL = "https://github.com/mohnishbasha/stokeai-trading-supertrends/blob/develop/docs/USER_GUIDE.md";

/** Link to the factor's section in docs/USER_GUIDE.md (anchors use hyphens, ids use underscores). */
export function factorGuideUrl(id: string): string {
  return `${USER_GUIDE_URL}#factor-${id.replace(/_/g, "-")}`;
}

/** "snake_case" to "Snake case", for API codes without a fixed label. */
export function humanize(code: string | null | undefined): string {
  if (code === null || code === undefined || code === "") return "";
  const words = code.replace(/[_-]+/g, " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function factorLabel(id: string): string {
  return FACTOR_LABELS[id] ?? humanize(id);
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
