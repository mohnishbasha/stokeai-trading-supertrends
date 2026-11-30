// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { buildBarsResponse, buildEmptyBarsResponse, SUPERTREND_WARMUP, must } from "../../test/barsFixtures";
import {
  buildChartModel,
  chartAriaLabel,
  cursorText,
  overlayHint,
  supertrendStats,
  tableCaption,
  tableColumns,
  tableRows,
} from "./model";
import { DEFAULT_VISIBLE, OVERLAYS, visibleOverlays, type OverlayId } from "./overlays";

const resp = buildBarsResponse({ sessions: 60, flipAt: 20 });

describe("overlay registry (DESIGN 6.1)", () => {
  it("turns on only the first-load defaults", () => {
    expect([...visibleOverlays({})].sort()).toEqual(
      ["candles", "invalidation", "ripster_c2", "ripster_c3", "supertrend", "volume"].sort(),
    );
    expect([...DEFAULT_VISIBLE].sort()).toEqual([...visibleOverlays({})].sort());
  });

  it("applies stored toggles over the defaults and ignores unknown ids", () => {
    const visible = visibleOverlays({ sma_20: true, ripster_c2: false, bogus: true });
    expect(visible.has("sma_20")).toBe(true);
    expect(visible.has("ripster_c2")).toBe(false);
    expect(visible.has("bogus" as OverlayId)).toBe(false);
  });

  it("lists every overlay once with a name and a token", () => {
    const ids = OVERLAYS.map((o) => o.id);
    expect(new Set(ids).size).toBe(ids.length);
    for (const o of OVERLAYS) {
      expect(o.name).not.toBe("");
      expect(o.token).toMatch(/^--/);
    }
    expect(OVERLAYS.find((o) => o.id === "ripster_c2")?.name).toBe("Cloud 5/12");
    expect(OVERLAYS.find((o) => o.id === "ripster_c3")?.name).toBe("Cloud 34/50");
  });
});

describe("buildChartModel maps API series to chart series", () => {
  const model = buildChartModel(resp, { invalidation: 190.5 });

  it("maps bars to candles with the bar date as the time", () => {
    expect(model.candles).toHaveLength(60);
    const bar = must(resp.bars[59]);
    expect(model.candles[59]).toEqual({ time: bar.t, open: bar.o, high: bar.h, low: bar.l, close: bar.c });
  });

  it("keeps the Supertrend length and last value equal to the payload", () => {
    const st = must(resp.overlays["supertrend"]);
    expect(supertrendStats(model)).toEqual({ length: st.length, last: must(st[st.length - 1])["value"], lastDir: 1 });
    expect(model.supertrend.points).toHaveLength(60 - SUPERTREND_WARMUP);
  });

  it("splits the Supertrend into an up and a down line with gaps at the other direction", () => {
    const st = must(resp.overlays["supertrend"]);
    expect(model.supertrend.up).toHaveLength(st.length);
    expect(model.supertrend.down).toHaveLength(st.length);
    expect(model.supertrend.down[0]).toEqual({ time: must(st[0])["t"], value: must(st[0])["value"] });
    expect(model.supertrend.up[0]).toEqual({ time: must(st[0])["t"] });
    expect(model.supertrend.up[20]).toEqual({ time: must(st[20])["t"], value: must(st[20])["value"] });
    expect(model.supertrend.down[20]).toEqual({ time: must(st[20])["t"] });
  });

  it("marks each flip with a triangle-like arrow and words, not color alone", () => {
    expect(model.supertrend.flips).toEqual([
      { time: must(must(resp.overlays["supertrend"])[20])["t"], position: "belowBar", shape: "arrowUp", tone: "up", text: "Flip up" },
    ]);
  });

  it("maps SMAs and leaves SMA 200 empty with fewer than 200 sessions", () => {
    expect(model.sma.sma_20).toHaveLength(41);
    expect(model.sma.sma_50).toHaveLength(11);
    expect(model.sma.sma_200).toEqual([]);
    expect(model.sma.sma_20[0]).toEqual({ time: must(must(resp.overlays["sma_20"])[0])["t"], value: must(must(resp.overlays["sma_20"])[0])["value"] });
  });

  it("maps clouds with a tone from the cloud state", () => {
    const c2 = must(resp.overlays["ripster_c2"]);
    expect(model.clouds.ripster_c2).toHaveLength(c2.length);
    const p = must(c2[0]);
    expect(model.clouds.ripster_c2[0]).toEqual({
      time: p["t"],
      top: p["top"],
      bot: p["bot"],
      tone: p["state"] === "bullish" ? "up" : "down",
    });
  });

  it("maps volume with the estimated buy and sell split", () => {
    const bar = must(resp.bars[5]);
    expect(model.volume[5]).toEqual({ time: bar.t, total: bar.v, buy: bar.v * 0.6, sell: bar.v * 0.4 });
  });

  it("maps MACD with the histogram tone by sign", () => {
    for (const p of model.macd) expect(p.tone).toBe(p.hist >= 0 ? "up" : "down");
    expect(model.macd).toHaveLength(must(resp.overlays["macd"]).length);
  });

  it("maps RSI and divergence markers with a text label per indicator", () => {
    expect(model.rsi).toHaveLength(must(resp.overlays["rsi"]).length);
    expect(model.divergences).toEqual([
      expect.objectContaining({ indicator: "rsi", shape: "arrowUp", position: "belowBar", tone: "up", text: "Bullish divergence (regular)" }),
      expect.objectContaining({ indicator: "macd_hist", shape: "arrowDown", position: "aboveBar", tone: "down", text: "Bearish divergence (hidden)" }),
    ]);
  });

  it("builds price levels: Fibonacci, support, resistance with strength, invalidation", () => {
    const last = must(resp.bars[59]).c;
    const fib = model.levels.filter((l) => l.group === "fibonacci");
    expect(fib.map((l) => l.label)).toEqual([
      `38.2%  ${(last - 4).toFixed(2)}`,
      `61.8%  ${(last - 7).toFixed(2)}`,
      `127.2%  ${(last + 6).toFixed(2)}`,
    ]);
    expect(fib.every((l) => l.dashed)).toBe(true);
    const support = model.levels.find((l) => l.group === "support");
    expect(support).toMatchObject({ label: `Support ${(last - 5).toFixed(2)} strong`, dashed: false });
    const resistance = model.levels.find((l) => l.group === "resistance");
    expect(resistance).toMatchObject({ label: `Resistance ${(last + 4).toFixed(2)} weak` });
    expect(must(support).opacity).toBeGreaterThan(must(resistance).opacity);
    expect(must(resistance).opacity).toBeGreaterThanOrEqual(0.35);
    expect(must(support).opacity).toBeLessThanOrEqual(1);
    expect(model.levels.find((l) => l.group === "invalidation")).toMatchObject({ price: 190.5, label: "Invalidation 190.50", dashed: true });
  });

  it("skips malformed points instead of drawing zeros", () => {
    const bad = buildBarsResponse({ sessions: 30 });
    bad.overlays["supertrend"] = [{ t: "2026-11-13", value: "x", dir: 1 }, { value: 3, dir: 1 }];
    bad.overlays["sma_20"] = [{ t: "2026-11-13" }];
    const m = buildChartModel(bad);
    expect(m.supertrend.points).toEqual([]);
    expect(m.sma.sma_20).toEqual([]);
    expect(m.levels.some((l) => l.group === "invalidation")).toBe(false);
  });

  it("handles the empty payload and missing overlay keys", () => {
    const empty = buildChartModel(buildEmptyBarsResponse());
    expect(empty.candles).toEqual([]);
    expect(supertrendStats(empty)).toEqual({ length: 0, last: null, lastDir: null });
    const noKeys = buildChartModel({ ...resp, overlays: {} });
    expect(noKeys.supertrend.points).toEqual([]);
    expect(noKeys.volume[0]).toEqual({ time: must(resp.bars[0]).t, total: must(resp.bars[0]).v, buy: null, sell: null });
  });
});

describe("overlay availability hints (DESIGN C-27)", () => {
  const model = buildChartModel(resp);

  it("explains an overlay with no data", () => {
    expect(overlayHint(model, "sma_200")).toBe("Needs 200 sessions of history");
    expect(overlayHint(model, "ripster_c5")).toBe("Needs 200 sessions of history");
    expect(overlayHint(model, "invalidation")).toBe("Shown only when this date has a pick on this ticker");
  });

  it("returns null when the overlay has data", () => {
    expect(overlayHint(model, "supertrend")).toBeNull();
    expect(overlayHint(model, "candles")).toBeNull();
    expect(overlayHint(model, "fibonacci")).toBeNull();
  });

  it("explains empty level and panel overlays", () => {
    const empty = buildChartModel(buildEmptyBarsResponse());
    expect(overlayHint(empty, "fibonacci")).toBe("No confirmed swing leg in this range");
    expect(overlayHint(empty, "levels")).toBe("No support or resistance found in this range");
    expect(overlayHint(empty, "macd")).toBe("Needs more history");
  });
});

describe("data table alternative (DESIGN 6.2)", () => {
  const model = buildChartModel(resp);

  it("lists the base columns plus each visible overlay", () => {
    const visible = new Set<OverlayId>(["candles", "supertrend", "sma_20", "volume", "rsi"]);
    expect(tableColumns(visible).map((c) => c.label)).toEqual([
      "Date",
      "Open",
      "High",
      "Low",
      "Close",
      "Volume",
      "Supertrend",
      "Direction",
      "SMA 20",
      "Est. buy volume",
      "Est. sell volume",
      "RSI",
    ]);
  });

  it("renders rows newest first with formatted values and n/a gaps", () => {
    const visible = new Set<OverlayId>(["candles", "supertrend", "sma_20", "macd", "ripster_c2"]);
    const rows = tableRows(model, visible);
    expect(rows).toHaveLength(60);
    const newest = must(rows[0]);
    const bar = must(resp.bars[59]);
    const st = must(must(resp.overlays["supertrend"]).at(-1));
    expect(newest["date"]).toBe(bar.t);
    expect(newest["close"]).toBe(bar.c.toFixed(2));
    expect(newest["supertrend"]).toBe((st["value"] as number).toFixed(2));
    expect(newest["direction"]).toBe("Up");
    const oldest = must(rows[59]);
    expect(oldest["supertrend"]).toBe("n/a");
    expect(oldest["direction"]).toBe("n/a");
    expect(oldest["sma_20"]).toBe("n/a");
    expect(Object.keys(newest)).toEqual(expect.arrayContaining(["macd_line", "macd_signal", "macd_hist", "ripster_c2"]));
  });

  it("states the range and the as-of date in the caption", () => {
    expect(tableCaption(model)).toBe(`AAPL daily bars, ${resp.from} to ${resp.to}. End-of-day data, as of ${resp.to}.`);
    expect(tableCaption(buildChartModel(buildEmptyBarsResponse()))).toBe("AAPL daily bars. No rows in this range.");
    expect(tableCaption(buildChartModel(buildBarsResponse({ tf: "1w" })))).toMatch(/^AAPL weekly bars/);
  });
});

describe("keyboard cursor text and chart label (DESIGN C-26, 11.5)", () => {
  const model = buildChartModel(resp);

  it("describes the bar under the cursor with each visible SMA", () => {
    const bar = must(resp.bars[59]);
    const st = must(must(resp.overlays["supertrend"]).at(-1));
    const sma = must(must(resp.overlays["sma_20"]).at(-1));
    const text = cursorText(model, 59, new Set<OverlayId>(["supertrend", "sma_20"]));
    expect(text).toBe(
      `${bar.t}: open ${bar.o.toFixed(2)}, high ${bar.h.toFixed(2)}, low ${bar.l.toFixed(2)}, close ${bar.c.toFixed(2)}, ` +
        `volume ${new Intl.NumberFormat("en-US").format(bar.v)}, Supertrend ${(st["value"] as number).toFixed(2)} up, ` +
        `SMA 20 ${(sma["value"] as number).toFixed(2)}`,
    );
  });

  it("omits Supertrend before warm-up and handles an out-of-range index", () => {
    expect(cursorText(model, 0, new Set<OverlayId>(["supertrend"]))).not.toContain("Supertrend");
    expect(cursorText(model, 500, new Set())).toBe("");
  });

  it("labels the chart region", () => {
    expect(chartAriaLabel(model)).toBe(
      `Price chart for AAPL, daily, end of day data as of ${resp.to}. Arrow keys move the cursor. Escape returns to the toolbar, which has View as table.`,
    );
  });
});
