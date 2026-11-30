// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import {
  CandlestickSeries,
  createChart,
  createSeriesMarkers,
  CrosshairMode,
  HistogramSeries,
  LineSeries,
  LineStyle,
  type CustomData,
  type CustomSeriesOptions,
  type CustomSeriesPricePlotValues,
  type CustomSeriesWhitespaceData,
  type DeepPartial,
  type IChartApi,
  type ICustomSeriesPaneRenderer,
  type ICustomSeriesPaneView,
  type ISeriesApi,
  type ISeriesMarkersPluginApi,
  type ChartOptions,
  type MouseEventParams,
  type PaneRendererCustomData,
  type PriceToCoordinateConverter,
  type SeriesMarker,
  type SeriesType,
  type Time,
} from "lightweight-charts";
import type { ChartModel, CloudPoint, Marker, Tone } from "./model";
import { CLOUD_IDS, SMA_IDS, type OverlayId } from "./overlays";

/**
 * The only module that touches lightweight-charts (ADR-081). Screens get a small imperative
 * handle, so jsdom tests mock this module and the mapping stays in model.ts. Colors come from the
 * design tokens at runtime, so the chart follows the theme.
 *
 * CSP: `layout.attributionLogo` is off because the logo injects a <style> element that
 * `style-src 'self'` blocks. The Ticker screen shows a visible TradingView attribution link instead.
 */

export type Palette = {
  up: string;
  down: string;
  upSoft: string;
  downSoft: string;
  neutral: string;
  accent: string;
  info: string;
  text0: string;
  text1: string;
  text2: string;
  line: string;
  bg1: string;
};

/** The dark theme tokens (styles/tokens.css), the fallback when a token cannot be read. */
export const DARK_PALETTE: Palette = {
  up: "#2FBF8F",
  down: "#F16773",
  upSoft: "#153A30",
  downSoft: "#45202A",
  neutral: "#8A94A8",
  accent: "#E0A93B",
  info: "#5B9BF0",
  text0: "#E8ECF3",
  text1: "#A9B3C6",
  text2: "#818CA2",
  line: "#2A3347",
  bg1: "#121722",
};

const TOKENS: Record<keyof Palette, string> = {
  up: "--up",
  down: "--down",
  upSoft: "--up-soft",
  downSoft: "--down-soft",
  neutral: "--neutral",
  accent: "--accent",
  info: "--info",
  text0: "--text-0",
  text1: "--text-1",
  text2: "--text-2",
  line: "--line",
  bg1: "--bg-1",
};

export function readPalette(el: Element): Palette {
  const style = getComputedStyle(el);
  const out = { ...DARK_PALETTE };
  for (const key of Object.keys(TOKENS) as Array<keyof Palette>) {
    const inline = el instanceof HTMLElement ? el.style.getPropertyValue(TOKENS[key]) : "";
    const value = (inline.trim() !== "" ? inline : style.getPropertyValue(TOKENS[key])).trim();
    if (value !== "") out[key] = value;
  }
  return out;
}

/** "#RRGGBB" or "#RGB" to "rgba(r, g, b, a)"; anything else is returned unchanged. */
export function withAlpha(color: string, alpha: number): string {
  const m = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(color.trim());
  if (m === null) return color;
  let hex = m[1] ?? "";
  if (hex.length === 3) hex = [...hex].map((c) => c + c).join("");
  const n = Number.parseInt(hex, 16);
  return `rgba(${String((n >> 16) & 255)}, ${String((n >> 8) & 255)}, ${String(n & 255)}, ${String(alpha)})`;
}

/** Ripster clouds fill at 15 percent opacity (DESIGN 6.1). */
export const CLOUD_ALPHA = 0.15;

export type CloudData = CustomData<Time> & { top: number; bot: number; tone: Tone };
export type CloudOptions = CustomSeriesOptions & { upColor: string; downColor: string };
type DrawTarget = Parameters<ICustomSeriesPaneRenderer["draw"]>[0];

class CloudRenderer implements ICustomSeriesPaneRenderer {
  data: PaneRendererCustomData<Time, CloudData> | null = null;
  options: CloudOptions | null = null;

  draw(target: DrawTarget, toY: PriceToCoordinateConverter): void {
    const data = this.data;
    const options = this.options;
    if (data === null || options === null) return;
    const range = data.visibleRange;
    const from = range === null ? 0 : Math.max(0, range.from - 1);
    const to = range === null ? data.bars.length : Math.min(data.bars.length, range.to + 1);
    const bars = data.bars.slice(from, to);
    target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr }) => {
      let start = 0;
      while (start < bars.length) {
        const tone = bars[start]?.originalData.tone;
        let end = start;
        while (end + 1 < bars.length && bars[end + 1]?.originalData.tone === tone) end += 1;
        // Join each run to the first bar of the next run so the fill has no gaps.
        const run = bars.slice(start, Math.min(bars.length, end + 2));
        const pts = [];
        for (const b of run) {
          const top = toY(b.originalData.top);
          const bot = toY(b.originalData.bot);
          if (top !== null && bot !== null) pts.push({ x: b.x * hr, top: top * vr, bot: bot * vr });
        }
        const head = pts[0];
        if (head !== undefined) {
          ctx.beginPath();
          ctx.moveTo(head.x, head.top);
          for (const p of pts.slice(1)) ctx.lineTo(p.x, p.top);
          for (const p of [...pts].reverse()) ctx.lineTo(p.x, p.bot);
          ctx.closePath();
          ctx.fillStyle = withAlpha(tone === "up" ? options.upColor : options.downColor, CLOUD_ALPHA);
          ctx.fill();
        }
        start = end + 1;
      }
    });
  }
}

/** A custom series that fills between the two EMAs of a Ripster cloud, with no edge lines. */
export class CloudView implements ICustomSeriesPaneView<Time, CloudData, CloudOptions> {
  private readonly view = new CloudRenderer();

  renderer(): ICustomSeriesPaneRenderer {
    return this.view;
  }

  update(data: PaneRendererCustomData<Time, CloudData>, options: CloudOptions): void {
    this.view.data = data;
    this.view.options = options;
  }

  priceValueBuilder(row: CloudData): CustomSeriesPricePlotValues {
    return [row.bot, row.top, row.top];
  }

  isWhitespace(row: CloudData | CustomSeriesWhitespaceData<Time>): row is CustomSeriesWhitespaceData<Time> {
    const r = row as Partial<CloudData>;
    return typeof r.top !== "number" || typeof r.bot !== "number";
  }

  defaultOptions(): CloudOptions {
    // The library merges its own custom series defaults under these.
    return { upColor: DARK_PALETTE.up, downColor: DARK_PALETTE.down } as CloudOptions;
  }
}

export type PriceChart = {
  render: (model: ChartModel, visible: ReadonlySet<OverlayId>) => void;
  /** Move the crosshair to a session index for the keyboard cursor; null clears it. */
  setCursor: (index: number | null) => void;
  /** 1 zooms in, -1 zooms out, keeping the right edge. */
  zoom: (direction: number) => void;
  /** Shift the visible range by a number of sessions (negative is earlier). */
  pan: (sessions: number) => void;
  onHover: (cb: (index: number | null) => void) => void;
  setPalette: (palette: Palette) => void;
  dispose: () => void;
};

function chartOptions(p: Palette): DeepPartial<ChartOptions> {
  return {
    autoSize: true,
    layout: {
      background: { color: p.bg1 },
      textColor: p.text2,
      fontFamily: '"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
      fontSize: 12,
      attributionLogo: false,
      panes: { separatorColor: p.line, separatorHoverColor: p.line },
    },
    grid: { vertLines: { color: p.line }, horzLines: { color: p.line } },
    crosshair: {
      mode: CrosshairMode.Normal,
      vertLine: { color: p.text1, style: LineStyle.Dashed, labelBackgroundColor: p.bg1 },
      horzLine: { color: p.text1, style: LineStyle.Dashed, labelBackgroundColor: p.bg1 },
    },
    rightPriceScale: { borderColor: p.line },
    timeScale: { borderColor: p.line },
  };
}

type AnySeries = ISeriesApi<SeriesType, Time>;

export function createPriceChart(el: HTMLElement, initial: Palette): PriceChart {
  const chart: IChartApi = createChart(el, chartOptions(initial));
  let palette = initial;
  let series: AnySeries[] = [];
  let markers: Array<ISeriesMarkersPluginApi<Time>> = [];
  let candleSeries: AnySeries | null = null;
  let last: { model: ChartModel; visible: ReadonlySet<OverlayId> } | null = null;
  let hover: ((p: MouseEventParams<Time>) => void) | null = null;

  const tone = (t: Tone) => (t === "up" ? palette.up : palette.down);
  const toMarkers = (list: readonly Marker[]): Array<SeriesMarker<Time>> =>
    list.map((m) => ({ time: m.time, position: m.position, shape: m.shape, color: tone(m.tone), text: m.text, size: 1 }));
  const quiet = { lastValueVisible: false, priceLineVisible: false } as const;

  function clear() {
    for (const m of markers) m.detach();
    for (const s of series) chart.removeSeries(s);
    markers = [];
    series = [];
    candleSeries = null;
  }

  function render(model: ChartModel, visible: ReadonlySet<OverlayId>) {
    const ts = chart.timeScale();
    const same =
      last !== null && last.model.ticker === model.ticker && last.model.tf === model.tf && last.model.candles.length === model.candles.length;
    const saved = same ? ts.getVisibleLogicalRange() : null;
    clear();
    const p = palette;

    const candles = chart.addSeries(
      CandlestickSeries,
      {
        upColor: p.up,
        downColor: p.down,
        borderUpColor: p.up,
        borderDownColor: p.down,
        wickUpColor: p.up,
        wickDownColor: p.down,
        visible: visible.has("candles"),
      },
      0,
    );
    candles.setData(model.candles);
    series.push(candles);
    candleSeries = candles;

    for (const level of model.levels) {
      const on =
        (level.group === "fibonacci" && visible.has("fibonacci")) ||
        ((level.group === "support" || level.group === "resistance") && visible.has("levels")) ||
        (level.group === "invalidation" && visible.has("invalidation"));
      if (!on) continue;
      const color =
        level.group === "fibonacci" ? p.text2 : level.group === "invalidation" ? p.text0 : withAlpha(p.neutral, level.opacity);
      candles.createPriceLine({
        price: level.price,
        color,
        lineWidth: 1,
        lineStyle: level.dashed ? LineStyle.Dashed : LineStyle.Solid,
        axisLabelVisible: true,
        title: level.label,
      });
    }

    for (const id of CLOUD_IDS) {
      if (!visible.has(id)) continue;
      const cloud = chart.addCustomSeries(new CloudView(), { ...quiet, upColor: p.up, downColor: p.down }, 0);
      cloud.setData(model.clouds[id].map((c: CloudPoint) => ({ ...c })));
      series.push(cloud as unknown as AnySeries);
    }

    const smaColors = { sma_20: p.info, sma_50: p.text1, sma_200: p.accent } as const;
    for (const id of SMA_IDS) {
      if (!visible.has(id)) continue;
      const line = chart.addSeries(LineSeries, { ...quiet, color: smaColors[id], lineWidth: 1 }, 0);
      line.setData(model.sma[id]);
      series.push(line);
    }

    if (visible.has("supertrend")) {
      const up = chart.addSeries(LineSeries, { ...quiet, color: p.up, lineWidth: 2 }, 0);
      const down = chart.addSeries(LineSeries, { ...quiet, color: p.down, lineWidth: 2 }, 0);
      up.setData(model.supertrend.up);
      down.setData(model.supertrend.down);
      series.push(up, down);
      if (model.supertrend.flips.length > 0) markers.push(createSeriesMarkers(candles, toMarkers(model.supertrend.flips)));
    }

    let pane = 1;
    if (visible.has("volume")) {
      const fmt = { priceFormat: { type: "volume" as const } };
      const total = chart.addSeries(HistogramSeries, { ...quiet, ...fmt, color: p.down }, pane);
      const buy = chart.addSeries(HistogramSeries, { ...quiet, ...fmt, color: p.up }, pane);
      total.setData(model.volume.map((v) => ({ time: v.time, value: v.total, color: v.buy === null ? p.neutral : p.down })));
      buy.setData(model.volume.map((v) => (v.buy === null ? { time: v.time } : { time: v.time, value: v.buy })));
      series.push(total, buy);
      pane += 1;
    }

    if (visible.has("macd")) {
      const hist = chart.addSeries(HistogramSeries, { ...quiet }, pane);
      const line = chart.addSeries(LineSeries, { ...quiet, color: p.text0, lineWidth: 1 }, pane);
      const signal = chart.addSeries(LineSeries, { ...quiet, color: p.text1, lineWidth: 1 }, pane);
      hist.setData(model.macd.map((m) => ({ time: m.time, value: m.hist, color: tone(m.tone) })));
      line.setData(model.macd.map((m) => ({ time: m.time, value: m.line })));
      signal.setData(model.macd.map((m) => ({ time: m.time, value: m.signal })));
      series.push(hist, line, signal);
      const div = model.divergences.filter((d) => d.indicator === "macd_hist");
      if (div.length > 0) markers.push(createSeriesMarkers(hist, toMarkers(div)));
      pane += 1;
    }

    if (visible.has("rsi")) {
      const rsi = chart.addSeries(LineSeries, { ...quiet, color: p.text0, lineWidth: 1 }, pane);
      rsi.setData(model.rsi);
      for (const price of [30, 70]) {
        rsi.createPriceLine({ price, color: p.text2, lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: false, title: String(price) });
      }
      series.push(rsi);
      const div = model.divergences.filter((d) => d.indicator === "rsi");
      if (div.length > 0) markers.push(createSeriesMarkers(rsi, toMarkers(div)));
    }

    const panes = chart.panes();
    panes.forEach((pn, i) => pn.setStretchFactor(i === 0 ? 3 : 1));

    if (saved !== null) ts.setVisibleLogicalRange(saved);
    else ts.fitContent();
    last = { model, visible };
  }

  function setCursor(index: number | null) {
    const c = index === null ? undefined : last?.model.candles[index];
    if (index === null || c === undefined || candleSeries === null) {
      chart.clearCrosshairPosition();
      return;
    }
    const ts = chart.timeScale();
    const range = ts.getVisibleLogicalRange();
    if (range !== null && (index < range.from || index > range.to)) {
      const width = range.to - range.from;
      const from = index < range.from ? index : index - width;
      ts.setVisibleLogicalRange({ from, to: from + width });
    }
    chart.setCrosshairPosition(c.close, c.time, candleSeries);
  }

  function zoom(direction: number) {
    const ts = chart.timeScale();
    const r = ts.getVisibleLogicalRange();
    if (r === null) return;
    const width = Math.max(5, Math.round((r.to - r.from) * (direction > 0 ? 0.75 : 1.5)));
    ts.setVisibleLogicalRange({ from: r.to - width, to: r.to });
  }

  function pan(sessions: number) {
    const ts = chart.timeScale();
    const r = ts.getVisibleLogicalRange();
    if (r === null) return;
    ts.setVisibleLogicalRange({ from: r.from + sessions, to: r.to + sessions });
  }

  return {
    render,
    setCursor,
    zoom,
    pan,
    onHover(cb) {
      if (hover !== null) chart.unsubscribeCrosshairMove(hover);
      hover = (param) => cb(typeof param.logical === "number" ? Math.round(param.logical) : null);
      chart.subscribeCrosshairMove(hover);
    },
    setPalette(next) {
      palette = next;
      chart.applyOptions(chartOptions(next));
      if (last !== null) render(last.model, last.visible);
    },
    dispose() {
      if (hover !== null) chart.unsubscribeCrosshairMove(hover);
      hover = null;
      chart.remove();
    },
  };
}
