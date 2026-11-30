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

/** "snake_case" to "Snake case", for API codes without a fixed label. */
export function humanize(code: string | null | undefined): string {
  if (code === null || code === undefined || code === "") return "";
  const words = code.replace(/[_-]+/g, " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function factorLabel(id: string): string {
  return FACTOR_LABELS[id] ?? humanize(id);
}
