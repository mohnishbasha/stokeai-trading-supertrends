// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { BarsResponse } from "../api/types";
import { formatInteger, formatPercent, formatPrice, MISSING } from "../format";
import { CLOUD_IDS, OVERLAYS, SMA_IDS, type CloudId, type OverlayId, type SmaId } from "./overlays";

/**
 * Pure mapping from GET /tickers/{symbol}/bars (ADR-076 overlay contract) to the series the chart
 * draws, the table alternative and the keyboard cursor text. No chart library here, so the
 * mapping is unit tested without a canvas. Malformed points are skipped, never drawn as zero.
 */

export type Tone = "up" | "down";
export type Candle = { time: string; open: number; high: number; low: number; close: number };
export type LinePoint = { time: string; value: number };
/** A line point, or whitespace (time only) where the line has a gap. */
export type GapPoint = LinePoint | { time: string };
export type SupertrendPoint = { time: string; value: number; dir: 1 | -1 };
export type Marker = {
  time: string;
  position: "aboveBar" | "belowBar";
  shape: "arrowUp" | "arrowDown";
  tone: Tone;
  text: string;
};
export type DivergenceMarker = Marker & { indicator: "rsi" | "macd_hist"; kind: string; type: string };
export type CloudPoint = { time: string; top: number; bot: number; tone: Tone };
export type VolumePoint = { time: string; total: number; buy: number | null; sell: number | null };
export type MacdPoint = { time: string; line: number; signal: number; hist: number; tone: Tone };
export type LevelGroup = "fibonacci" | "support" | "resistance" | "invalidation";
export type Level = { group: LevelGroup; price: number; label: string; opacity: number; dashed: boolean };

export type ChartModel = {
  ticker: string;
  tf: string;
  from: string | null;
  to: string | null;
  candles: Candle[];
  volumes: number[];
  supertrend: { points: SupertrendPoint[]; up: GapPoint[]; down: GapPoint[]; flips: Marker[] };
  sma: Record<SmaId, LinePoint[]>;
  clouds: Record<CloudId, CloudPoint[]>;
  volume: VolumePoint[];
  macd: MacdPoint[];
  rsi: LinePoint[];
  divergences: DivergenceMarker[];
  levels: Level[];
};

type Row = Record<string, number | string>;

function num(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

function time(v: unknown): string | null {
  return typeof v === "string" && v !== "" ? v : null;
}

function series(resp: BarsResponse, key: string): readonly Row[] {
  const s = resp.overlays[key];
  return Array.isArray(s) ? s : [];
}

function lines(rows: readonly Row[]): LinePoint[] {
  const out: LinePoint[] = [];
  for (const r of rows) {
    const t = time(r["t"]);
    const value = num(r["value"]);
    if (t !== null && value !== null) out.push({ time: t, value });
  }
  return out;
}

function flipMarker(t: string, dir: number): Marker {
  return dir > 0
    ? { time: t, position: "belowBar", shape: "arrowUp", tone: "up", text: "Flip up" }
    : { time: t, position: "aboveBar", shape: "arrowDown", tone: "down", text: "Flip down" };
}

const STRENGTH_OPACITY: Record<string, number> = { weak: 0.35, moderate: 0.65, strong: 1 };

function levelOpacity(row: Row): number {
  const label = typeof row["strength_label"] === "string" ? row["strength_label"] : "";
  return STRENGTH_OPACITY[label] ?? 0.65;
}

function strengthWord(row: Row): string {
  const label = row["strength_label"];
  return typeof label === "string" && label !== "" ? ` ${label}` : "";
}

export type ModelOptions = { invalidation?: number | null | undefined };

export function buildChartModel(resp: BarsResponse, options: ModelOptions = {}): ChartModel {
  const candles: Candle[] = [];
  const volumes: number[] = [];
  for (const b of resp.bars) {
    candles.push({ time: b.t, open: b.o, high: b.h, low: b.l, close: b.c });
    volumes.push(b.v);
  }

  const points: SupertrendPoint[] = [];
  for (const r of series(resp, "supertrend")) {
    const t = time(r["t"]);
    const value = num(r["value"]);
    const dir = num(r["dir"]);
    if (t !== null && value !== null && dir !== null) points.push({ time: t, value, dir: dir > 0 ? 1 : -1 });
  }
  const up = points.map((p): GapPoint => (p.dir === 1 ? { time: p.time, value: p.value } : { time: p.time }));
  const down = points.map((p): GapPoint => (p.dir === -1 ? { time: p.time, value: p.value } : { time: p.time }));
  const flips: Marker[] = [];
  for (const r of series(resp, "supertrend_flips")) {
    const t = time(r["t"]);
    const dir = num(r["dir"]);
    if (t !== null && dir !== null) flips.push(flipMarker(t, dir));
  }

  const sma = Object.fromEntries(SMA_IDS.map((id) => [id, lines(series(resp, id))])) as Record<SmaId, LinePoint[]>;

  const clouds = Object.fromEntries(
    CLOUD_IDS.map((id) => {
      const out: CloudPoint[] = [];
      for (const r of series(resp, id)) {
        const t = time(r["t"]);
        const top = num(r["top"]);
        const bot = num(r["bot"]);
        if (t === null || top === null || bot === null) continue;
        const bullish = r["state"] === "bullish" || (r["state"] === undefined && num(r["dir"]) === 1);
        out.push({ time: t, top, bot, tone: bullish ? "up" : "down" });
      }
      return [id, out];
    }),
  ) as Record<CloudId, CloudPoint[]>;

  const flow = new Map<string, { buy: number; sell: number }>();
  for (const r of series(resp, "volume_flow")) {
    const t = time(r["t"]);
    const buy = num(r["buy"]);
    const sell = num(r["sell"]);
    if (t !== null && buy !== null && sell !== null) flow.set(t, { buy, sell });
  }
  const volume = resp.bars.map((b): VolumePoint => {
    const f = flow.get(b.t);
    return { time: b.t, total: b.v, buy: f?.buy ?? null, sell: f?.sell ?? null };
  });

  const macd: MacdPoint[] = [];
  for (const r of series(resp, "macd")) {
    const t = time(r["t"]);
    const line = num(r["line"]);
    const signal = num(r["signal"]);
    const hist = num(r["hist"]);
    if (t !== null && line !== null && signal !== null && hist !== null) {
      macd.push({ time: t, line, signal, hist, tone: hist >= 0 ? "up" : "down" });
    }
  }

  const divergences: DivergenceMarker[] = [];
  for (const r of series(resp, "divergences")) {
    const t = time(r["t"]);
    const indicator = r["indicator"];
    if (t === null || (indicator !== "rsi" && indicator !== "macd_hist")) continue;
    const kind = String(r["kind"] ?? "");
    const type = String(r["type"] ?? "regular");
    const bullish = kind === "bullish";
    divergences.push({
      time: t,
      indicator,
      kind,
      type,
      position: bullish ? "belowBar" : "aboveBar",
      shape: bullish ? "arrowUp" : "arrowDown",
      tone: bullish ? "up" : "down",
      text: `${bullish ? "Bullish" : "Bearish"} divergence (${type})`,
    });
  }

  const levels: Level[] = [];
  for (const r of series(resp, "fibonacci")) {
    const ratio = num(r["ratio"]);
    const price = num(r["price"]);
    if (ratio === null || price === null) continue;
    levels.push({ group: "fibonacci", price, label: `${formatPercent(ratio * 100)}  ${formatPrice(price)}`, opacity: 1, dashed: true });
  }
  for (const group of ["support", "resistance"] as const) {
    const word = group === "support" ? "Support" : "Resistance";
    for (const r of series(resp, group)) {
      const price = num(r["price"]);
      if (price === null) continue;
      levels.push({ group, price, label: `${word} ${formatPrice(price)}${strengthWord(r)}`, opacity: levelOpacity(r), dashed: false });
    }
  }
  const inv = num(options.invalidation);
  if (inv !== null) {
    levels.push({ group: "invalidation", price: inv, label: `Invalidation ${formatPrice(inv)}`, opacity: 1, dashed: true });
  }

  return {
    ticker: resp.ticker,
    tf: resp.tf,
    from: resp.from ?? candles[0]?.time ?? null,
    to: resp.to ?? candles.at(-1)?.time ?? null,
    candles,
    volumes,
    supertrend: { points, up, down, flips },
    sma,
    clouds,
    volume,
    macd,
    rsi: lines(series(resp, "rsi")),
    divergences,
    levels,
  };
}

export function supertrendStats(model: ChartModel): { length: number; last: number | null; lastDir: 1 | -1 | null } {
  const last = model.supertrend.points.at(-1);
  return { length: model.supertrend.points.length, last: last?.value ?? null, lastDir: last?.dir ?? null };
}

const PERIOD: Partial<Record<OverlayId, number>> = {
  sma_20: 20,
  sma_50: 50,
  sma_200: 200,
  ripster_c1: 9,
  ripster_c2: 12,
  ripster_c3: 50,
  ripster_c4: 89,
  ripster_c5: 200,
};

/** Why an overlay cannot be drawn (DESIGN C-27), or null when it has data. */
export function overlayHint(model: ChartModel, id: OverlayId): string | null {
  const period = PERIOD[id];
  switch (id) {
    case "candles":
    case "volume":
      return model.candles.length > 0 ? null : "No price history for this ticker.";
    case "supertrend":
      return model.supertrend.points.length > 0 ? null : "Needs more history";
    case "sma_20":
    case "sma_50":
    case "sma_200":
      return model.sma[id].length > 0 ? null : `Needs ${String(period)} sessions of history`;
    case "ripster_c1":
    case "ripster_c2":
    case "ripster_c3":
    case "ripster_c4":
    case "ripster_c5":
      return model.clouds[id].length > 0 ? null : `Needs ${String(period)} sessions of history`;
    case "fibonacci":
      return model.levels.some((l) => l.group === "fibonacci") ? null : "No confirmed swing leg in this range";
    case "levels":
      return model.levels.some((l) => l.group === "support" || l.group === "resistance")
        ? null
        : "No support or resistance found in this range";
    case "invalidation":
      return model.levels.some((l) => l.group === "invalidation") ? null : "Shown only when this date has a pick on this ticker";
    case "macd":
      return model.macd.length > 0 ? null : "Needs more history";
    case "rsi":
      return model.rsi.length > 0 ? null : "Needs more history";
  }
}

export type Column = { key: string; label: string; numeric: boolean };

const BASE_COLUMNS: readonly Column[] = [
  { key: "date", label: "Date", numeric: false },
  { key: "open", label: "Open", numeric: true },
  { key: "high", label: "High", numeric: true },
  { key: "low", label: "Low", numeric: true },
  { key: "close", label: "Close", numeric: true },
  { key: "volume", label: "Volume", numeric: true },
];

function overlayColumns(id: OverlayId, name: string): Column[] {
  switch (id) {
    case "supertrend":
      return [
        { key: "supertrend", label: "Supertrend", numeric: true },
        { key: "direction", label: "Direction", numeric: false },
      ];
    case "volume":
      return [
        { key: "buy", label: "Est. buy volume", numeric: true },
        { key: "sell", label: "Est. sell volume", numeric: true },
      ];
    case "macd":
      return [
        { key: "macd_line", label: "MACD", numeric: true },
        { key: "macd_signal", label: "MACD signal", numeric: true },
        { key: "macd_hist", label: "MACD histogram", numeric: true },
      ];
    case "rsi":
      return [{ key: "rsi", label: "RSI", numeric: true }];
    case "sma_20":
    case "sma_50":
    case "sma_200":
    case "ripster_c1":
    case "ripster_c2":
    case "ripster_c3":
    case "ripster_c4":
    case "ripster_c5":
      return [{ key: id, label: name, numeric: true }];
    default:
      return [];
  }
}

/** The table alternative's columns: the bar fields plus each visible per-session overlay (DESIGN 6.2). */
export function tableColumns(visible: ReadonlySet<OverlayId>): Column[] {
  const cols = [...BASE_COLUMNS];
  for (const o of OVERLAYS) if (visible.has(o.id)) cols.push(...overlayColumns(o.id, o.name));
  return cols;
}

function byTime<T extends { time: string }>(points: readonly T[]): Map<string, T> {
  return new Map(points.map((p) => [p.time, p]));
}

/** Rows newest first, every cell formatted, "n/a" where a series has no value for the session. */
export function tableRows(model: ChartModel, visible: ReadonlySet<OverlayId>): Array<Record<string, string>> {
  const cols = tableColumns(visible);
  const st = byTime(model.supertrend.points);
  const sma = Object.fromEntries(SMA_IDS.map((id) => [id, byTime(model.sma[id])])) as Record<SmaId, Map<string, LinePoint>>;
  const clouds = Object.fromEntries(CLOUD_IDS.map((id) => [id, byTime(model.clouds[id])])) as Record<CloudId, Map<string, CloudPoint>>;
  const macd = byTime(model.macd);
  const rsi = byTime(model.rsi);
  const rows: Array<Record<string, string>> = [];
  model.candles.forEach((c, i) => {
    const t = c.time;
    const s = st.get(t);
    const m = macd.get(t);
    const v = model.volume[i];
    const all: Record<string, string> = {
      date: t,
      open: formatPrice(c.open),
      high: formatPrice(c.high),
      low: formatPrice(c.low),
      close: formatPrice(c.close),
      volume: formatInteger(model.volumes[i]),
      supertrend: formatPrice(s?.value),
      direction: s === undefined ? MISSING : s.dir === 1 ? "Up" : "Down",
      buy: formatInteger(v?.buy),
      sell: formatInteger(v?.sell),
      macd_line: formatPrice(m?.line),
      macd_signal: formatPrice(m?.signal),
      macd_hist: formatPrice(m?.hist),
      rsi: formatPrice(rsi.get(t)?.value),
    };
    for (const id of SMA_IDS) all[id] = formatPrice(sma[id].get(t)?.value);
    for (const id of CLOUD_IDS) {
      const p = clouds[id].get(t);
      all[id] = p === undefined ? MISSING : `${formatPrice(p.bot)} to ${formatPrice(p.top)}, ${p.tone === "up" ? "bullish" : "bearish"}`;
    }
    rows.push(Object.fromEntries(cols.map((col) => [col.key, all[col.key] ?? MISSING])));
  });
  return rows.reverse();
}

function tfWord(tf: string): string {
  return tf === "1w" ? "weekly" : "daily";
}

export function tableCaption(model: ChartModel): string {
  const head = `${model.ticker} ${tfWord(model.tf)} bars`;
  if (model.candles.length === 0) return `${head}. No rows in this range.`;
  return `${head}, ${model.from ?? MISSING} to ${model.to ?? MISSING}. End-of-day data, as of ${model.to ?? MISSING}.`;
}

/** The keyboard cursor text, mirrored into the live region (DESIGN 6.1 tooltip contents). */
export function cursorText(model: ChartModel, index: number, visible: ReadonlySet<OverlayId>): string {
  const c = model.candles[index];
  if (c === undefined) return "";
  const parts = [
    `${c.time}: open ${formatPrice(c.open)}`,
    `high ${formatPrice(c.high)}`,
    `low ${formatPrice(c.low)}`,
    `close ${formatPrice(c.close)}`,
    `volume ${formatInteger(model.volumes[index])}`,
  ];
  if (visible.has("supertrend")) {
    const s = model.supertrend.points.find((p) => p.time === c.time);
    if (s !== undefined) parts.push(`Supertrend ${formatPrice(s.value)} ${s.dir === 1 ? "up" : "down"}`);
  }
  for (const id of SMA_IDS) {
    if (!visible.has(id)) continue;
    const p = model.sma[id].find((x) => x.time === c.time);
    if (p !== undefined) parts.push(`${OVERLAYS.find((o) => o.id === id)?.name ?? id} ${formatPrice(p.value)}`);
  }
  return parts.join(", ");
}

export function chartAriaLabel(model: ChartModel): string {
  return (
    `Price chart for ${model.ticker}, ${tfWord(model.tf)}, end of day data as of ${model.to ?? MISSING}. ` +
    "Arrow keys move the cursor. Escape returns to the toolbar, which has View as table."
  );
}
