// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { vi } from "vitest";
import { buildBarsResponse, must } from "../../test/barsFixtures";
import { buildChartModel } from "./model";
import { DEFAULT_VISIBLE, type OverlayId } from "./overlays";

/**
 * lightweight-charts draws on canvas, which jsdom lacks, so the library is replaced by a fake
 * that records what the wrapper asks for. The pure mapping is tested in model.test.ts.
 */
type FakeSeries = {
  kind: string;
  options: Record<string, unknown>;
  pane: number;
  data: unknown[];
  priceLines: Array<Record<string, unknown>>;
  setData: (d: unknown[]) => void;
  createPriceLine: (o: Record<string, unknown>) => void;
  applyOptions: (o: Record<string, unknown>) => void;
};

const h = vi.hoisted(() => {
  const state = {
    chartOptions: [] as Array<Record<string, unknown>>,
    series: [] as FakeSeries[],
    removed: [] as FakeSeries[],
    markers: [] as Array<{ series: FakeSeries; markers: unknown[] }>,
    crosshair: [] as unknown[],
    cleared: 0,
    range: { from: 0, to: 59 } as { from: number; to: number } | null,
    setRange: [] as unknown[],
    removedChart: 0,
    hover: null as null | ((p: { logical?: number }) => void),
    customViews: [] as unknown[],
  };
  const makeSeries = (kind: string, options: Record<string, unknown> = {}, pane = 0): FakeSeries => {
    const s: FakeSeries = {
      kind,
      options,
      pane,
      data: [],
      priceLines: [],
      setData: (d) => {
        s.data = d;
      },
      createPriceLine: (o) => {
        s.priceLines.push(o);
      },
      applyOptions: (o) => {
        s.options = { ...s.options, ...o };
      },
    };
    state.series.push(s);
    return s;
  };
  const chart = {
    addSeries: (def: { kind: string }, options: Record<string, unknown>, pane = 0) => makeSeries(def.kind, options, pane),
    addCustomSeries: (view: unknown, options: Record<string, unknown>, pane = 0) => {
      state.customViews.push(view);
      return makeSeries("Custom", options, pane);
    },
    removeSeries: (s: FakeSeries) => {
      state.removed.push(s);
      state.series = state.series.filter((x) => x !== s);
    },
    applyOptions: (o: Record<string, unknown>) => state.chartOptions.push(o),
    timeScale: () => ({
      getVisibleLogicalRange: () => state.range,
      setVisibleLogicalRange: (r: unknown) => state.setRange.push(r),
      fitContent: () => undefined,
    }),
    setCrosshairPosition: (...args: unknown[]) => state.crosshair.push(args),
    clearCrosshairPosition: () => {
      state.cleared += 1;
    },
    subscribeCrosshairMove: (fn: (p: { logical?: number }) => void) => {
      state.hover = fn;
    },
    unsubscribeCrosshairMove: () => {
      state.hover = null;
    },
    panes: () => [{ setStretchFactor: () => undefined }, { setStretchFactor: () => undefined }],
    remove: () => {
      state.removedChart += 1;
    },
  };
  return { state, chart };
});

vi.mock("lightweight-charts", () => ({
  createChart: (_el: HTMLElement, options: Record<string, unknown>) => {
    h.state.chartOptions.push(options);
    return h.chart;
  },
  createSeriesMarkers: (series: FakeSeries, markers: unknown[]) => {
    h.state.markers.push({ series, markers });
    return { setMarkers: () => undefined, detach: () => undefined };
  },
  CandlestickSeries: { kind: "Candlestick" },
  LineSeries: { kind: "Line" },
  HistogramSeries: { kind: "Histogram" },
  LineStyle: { Solid: 0, Dotted: 1, Dashed: 2 },
  CrosshairMode: { Normal: 0 },
}));

const { createPriceChart, DARK_PALETTE, readPalette, withAlpha, CloudView } = await import("./engine");

const model = buildChartModel(buildBarsResponse({ sessions: 60 }), { invalidation: 185 });

beforeEach(() => {
  h.state.chartOptions = [];
  h.state.series = [];
  h.state.removed = [];
  h.state.markers = [];
  h.state.crosshair = [];
  h.state.cleared = 0;
  h.state.setRange = [];
  h.state.removedChart = 0;
  h.state.customViews = [];
  h.state.range = { from: 0, to: 59 };
});

function mount() {
  const el = document.createElement("div");
  return createPriceChart(el, DARK_PALETTE);
}

describe("createPriceChart", () => {
  it("creates the chart without the attribution logo (it injects a <style> the CSP blocks)", () => {
    mount();
    const options = h.state.chartOptions[0] as { layout: Record<string, unknown>; grid: { vertLines: { color: string } } };
    expect(options.layout["attributionLogo"]).toBe(false);
    expect(options.layout["textColor"]).toBe(DARK_PALETTE.text2);
    expect(options.grid.vertLines.color).toBe(DARK_PALETTE.line);
  });

  it("draws the default overlays: candles, Supertrend, two clouds, invalidation and volume", () => {
    const chart = mount();
    chart.render(model, DEFAULT_VISIBLE);
    const kinds = h.state.series.map((s) => `${s.kind}@${s.pane}`);
    expect(kinds.filter((k) => k === "Candlestick@0")).toHaveLength(1);
    expect(kinds.filter((k) => k === "Line@0")).toHaveLength(2);
    expect(kinds.filter((k) => k === "Custom@0")).toHaveLength(2);
    expect(kinds.filter((k) => k === "Histogram@1")).toHaveLength(2);
    expect(kinds.some((k) => k.endsWith("@2"))).toBe(false);
    const candles = must(h.state.series.find((s) => s.kind === "Candlestick"));
    expect(candles.options).toMatchObject({ upColor: DARK_PALETTE.up, downColor: DARK_PALETTE.down, wickUpColor: DARK_PALETTE.up });
    expect(candles.data).toHaveLength(60);
    expect(candles.priceLines).toEqual([expect.objectContaining({ price: 185, title: "Invalidation 185.00", lineStyle: 2 })]);
    const [up, down] = h.state.series.filter((s) => s.kind === "Line");
    expect(must(up).options["color"]).toBe(DARK_PALETTE.up);
    expect(must(down).options["color"]).toBe(DARK_PALETTE.down);
    expect(must(up).options["lineWidth"]).toBe(2);
    expect(must(h.state.markers[0]).markers).toEqual([
      expect.objectContaining({ shape: "arrowUp", color: DARK_PALETTE.up, text: "Flip up", size: 1 }),
    ]);
  });

  it("puts MACD and RSI in their own panes after volume, with divergence markers", () => {
    const chart = mount();
    chart.render(model, new Set<OverlayId>(["candles", "macd", "rsi"]));
    const panes = h.state.series.map((s) => `${s.kind}@${s.pane}`);
    expect(panes).toEqual(["Candlestick@0", "Histogram@1", "Line@1", "Line@1", "Line@2"]);
    const rsi = must(h.state.series.at(-1));
    expect(rsi.priceLines.map((p) => p["price"])).toEqual([30, 70]);
    const rsiMarkers = must(h.state.markers.find((m) => m.series === rsi));
    expect(rsiMarkers.markers).toEqual([expect.objectContaining({ text: "Bullish divergence (regular)" })]);
    const hist = must(h.state.series.find((s) => s.kind === "Histogram"));
    expect((hist.data as Array<{ color: string; value: number }>).every((d) => d.color === (d.value >= 0 ? DARK_PALETTE.up : DARK_PALETTE.down))).toBe(true);
  });

  it("draws SMAs, Fibonacci and support and resistance lines when toggled on", () => {
    const chart = mount();
    chart.render(model, new Set<OverlayId>(["candles", "sma_20", "sma_50", "sma_200", "fibonacci", "levels"]));
    const lines = h.state.series.filter((s) => s.kind === "Line");
    expect(lines.map((s) => s.options["color"])).toEqual([DARK_PALETTE.info, DARK_PALETTE.text1, DARK_PALETTE.accent]);
    const candles = must(h.state.series.find((s) => s.kind === "Candlestick"));
    const titles = candles.priceLines.map((p) => p["title"]);
    expect(titles).toEqual(expect.arrayContaining([expect.stringMatching(/^61\.8%/), expect.stringMatching(/^Support .* strong$/)]));
    const support = must(candles.priceLines.find((p) => String(p["title"]).startsWith("Support")));
    expect(String(support["color"])).toMatch(/^rgba\(/);
  });

  it("replaces series in place and keeps the visible range on re-render", () => {
    const chart = mount();
    chart.render(model, DEFAULT_VISIBLE);
    const first = h.state.series.length;
    chart.render(model, new Set<OverlayId>(["candles"]));
    expect(h.state.removed).toHaveLength(first);
    expect(h.state.series).toHaveLength(1);
    expect(h.state.setRange.at(-1)).toEqual({ from: 0, to: 59 });
  });

  it("moves the crosshair to a session for the keyboard cursor and clears it", () => {
    const chart = mount();
    chart.render(model, DEFAULT_VISIBLE);
    chart.setCursor(59);
    const candles = h.state.series.find((s) => s.kind === "Candlestick");
    expect(h.state.crosshair[0]).toEqual([must(model.candles[59]).close, must(model.candles[59]).time, candles]);
    chart.setCursor(null);
    chart.setCursor(999);
    expect(h.state.cleared).toBe(2);
  });

  it("zooms and pans through the logical range for the button alternatives", () => {
    const chart = mount();
    chart.render(model, DEFAULT_VISIBLE);
    h.state.setRange = [];
    chart.zoom(1);
    chart.zoom(-1);
    chart.pan(-5);
    expect(h.state.setRange).toEqual([
      { from: 15, to: 59 },
      { from: -30, to: 59 },
      { from: -5, to: 54 },
    ]);
    h.state.range = null;
    chart.zoom(1);
    chart.pan(5);
    expect(h.state.setRange).toHaveLength(3);
  });

  it("reports the hovered session and stops on dispose", () => {
    const chart = mount();
    const seen: Array<number | null> = [];
    chart.onHover((i) => seen.push(i));
    h.state.hover?.({ logical: 3 });
    h.state.hover?.({});
    expect(seen).toEqual([3, null]);
    chart.dispose();
    expect(h.state.removedChart).toBe(1);
    expect(h.state.hover).toBeNull();
  });

  it("applies a new palette to the chart", () => {
    const chart = mount();
    chart.render(model, DEFAULT_VISIBLE);
    chart.setPalette({ ...DARK_PALETTE, up: "#000001" });
    const candles = must(h.state.series.find((s) => s.kind === "Candlestick"));
    expect(candles.options["upColor"]).toBe("#000001");
  });
});

describe("palette and colors", () => {
  it("reads token values from CSS custom properties and falls back to the dark tokens", () => {
    const el = document.createElement("div");
    el.style.setProperty("--up", " #112233 ");
    expect(readPalette(el).up).toBe("#112233");
    expect(readPalette(el).down).toBe(DARK_PALETTE.down);
  });

  it("converts a hex token to rgba", () => {
    expect(withAlpha("#2FBF8F", 0.15)).toBe("rgba(47, 191, 143, 0.15)");
    expect(withAlpha("#abc", 1)).toBe("rgba(170, 187, 204, 1)");
    expect(withAlpha("rgb(1, 2, 3)", 0.5)).toBe("rgb(1, 2, 3)");
  });
});

describe("CloudView (custom series that fills between two EMAs)", () => {
  it("fills each segment with the soft tone at 15 percent and draws no edge lines", () => {
    const view = new CloudView();
    view.update(
      {
        bars: [
          { x: 0, originalData: { time: "a", top: 2, bot: 1, tone: "up" } },
          { x: 10, originalData: { time: "b", top: 3, bot: 2, tone: "up" } },
          { x: 20, originalData: { time: "c", top: 3, bot: 1, tone: "down" } },
        ],
        barSpacing: 10,
        visibleRange: { from: 0, to: 3 },
        conflationFactor: 1,
      } as never,
      { ...view.defaultOptions(), upColor: "#2FBF8F", downColor: "#F16773" } as never,
    );
    const fills: string[] = [];
    const ctx = {
      fillStyle: "",
      beginPath: vi.fn(),
      moveTo: vi.fn(),
      lineTo: vi.fn(),
      closePath: vi.fn(),
      fill: vi.fn(function (this: { fillStyle: string }) {
        fills.push(this.fillStyle);
      }),
      stroke: vi.fn(),
    };
    const target = {
      useBitmapCoordinateSpace: (cb: (s: { context: typeof ctx; horizontalPixelRatio: number; verticalPixelRatio: number }) => void) =>
        cb({ context: ctx, horizontalPixelRatio: 1, verticalPixelRatio: 1 }),
    };
    view.renderer().draw(target as never, ((p: number) => p * 10) as never, false);
    expect(fills).toEqual(["rgba(47, 191, 143, 0.15)", "rgba(241, 103, 115, 0.15)"]);
    expect(ctx.stroke).not.toHaveBeenCalled();
    expect(view.priceValueBuilder({ time: "a", top: 2, bot: 1, tone: "up" } as never)).toEqual([1, 2, 2]);
    expect(view.isWhitespace({ time: "a" } as never)).toBe(true);
  });
});
