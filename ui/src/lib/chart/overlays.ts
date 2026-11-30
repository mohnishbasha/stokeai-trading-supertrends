// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC

/** Every chart overlay the Ticker screen can toggle (DESIGN 6.1), in toolbar order. */
export type OverlayId =
  | "candles"
  | "supertrend"
  | "sma_20"
  | "sma_50"
  | "sma_200"
  | "ripster_c1"
  | "ripster_c2"
  | "ripster_c3"
  | "ripster_c4"
  | "ripster_c5"
  | "fibonacci"
  | "levels"
  | "invalidation"
  | "volume"
  | "macd"
  | "rsi";

export type CloudId = "ripster_c1" | "ripster_c2" | "ripster_c3" | "ripster_c4" | "ripster_c5";
export type SmaId = "sma_20" | "sma_50" | "sma_200";

export type OverlayDef = {
  id: OverlayId;
  name: string;
  /** The design token that colors the toggle swatch. */
  token: string;
  /** Dashed lines show a dashed swatch so the legend does not rely on color. */
  dashed?: boolean;
  defaultOn: boolean;
};

export const OVERLAYS: readonly OverlayDef[] = [
  { id: "candles", name: "Candles", token: "--up", defaultOn: true },
  { id: "supertrend", name: "Supertrend", token: "--up", defaultOn: true },
  { id: "sma_20", name: "SMA 20", token: "--info", defaultOn: false },
  { id: "sma_50", name: "SMA 50", token: "--text-1", defaultOn: false },
  { id: "sma_200", name: "SMA 200", token: "--accent", defaultOn: false },
  { id: "ripster_c1", name: "Cloud 8/9", token: "--up-soft", defaultOn: false },
  { id: "ripster_c2", name: "Cloud 5/12", token: "--up-soft", defaultOn: true },
  { id: "ripster_c3", name: "Cloud 34/50", token: "--up-soft", defaultOn: true },
  { id: "ripster_c4", name: "Cloud 72/89", token: "--up-soft", defaultOn: false },
  { id: "ripster_c5", name: "Cloud 180/200", token: "--up-soft", defaultOn: false },
  { id: "fibonacci", name: "Fibonacci", token: "--text-2", dashed: true, defaultOn: false },
  { id: "levels", name: "Support and resistance", token: "--neutral", defaultOn: false },
  { id: "invalidation", name: "Invalidation", token: "--text-0", dashed: true, defaultOn: true },
  { id: "volume", name: "Volume", token: "--up", defaultOn: true },
  { id: "macd", name: "MACD", token: "--text-0", defaultOn: false },
  { id: "rsi", name: "RSI", token: "--text-0", defaultOn: false },
];

export const CLOUD_IDS: readonly CloudId[] = ["ripster_c1", "ripster_c2", "ripster_c3", "ripster_c4", "ripster_c5"];
export const SMA_IDS: readonly SmaId[] = ["sma_20", "sma_50", "sma_200"];

const KNOWN: ReadonlySet<string> = new Set(OVERLAYS.map((o) => o.id));

export function isOverlayId(id: string): id is OverlayId {
  return KNOWN.has(id);
}

/** The visible set: the first-load defaults with the stored per-browser toggles applied. */
export function visibleOverlays(stored: Readonly<Record<string, boolean>>): ReadonlySet<OverlayId> {
  const out = new Set<OverlayId>();
  for (const o of OVERLAYS) {
    const on = stored[o.id];
    if (on ?? o.defaultOn) out.add(o.id);
  }
  return out;
}

export const DEFAULT_VISIBLE: ReadonlySet<OverlayId> = visibleOverlays({});

export function overlayName(id: OverlayId): string {
  return OVERLAYS.find((o) => o.id === id)?.name ?? id;
}
