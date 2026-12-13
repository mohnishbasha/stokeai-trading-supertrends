// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { fireEvent, screen, within } from "@testing-library/react";
import { vi } from "vitest";
import type { AnalysisResponse } from "../lib/api/types";
import type { ChartModel } from "../lib/chart/model";
import type { OverlayId } from "../lib/chart/overlays";
import { UI_STORAGE_KEY, useUiStore } from "../store/ui";
import { seriousViolations, THEMES } from "../test/axe";
import { buildBarsResponse, buildEmptyBarsResponse, must } from "../test/barsFixtures";
import { buildAnalysis, buildHistory, buildPick, buildRecommendations, buildRunList, FIXTURE_DISCLAIMER } from "../test/fixtures";
import { calls, jsonResponse, mockApi, problemResponse, renderApp, type Handler } from "../test/render";

/** The canvas chart is replaced by a recorder: jsdom cannot draw (see lib/chart/engine.test.ts). */
const engine = vi.hoisted(() => ({
  renders: [] as Array<{ model: ChartModel; visible: ReadonlySet<OverlayId> }>,
  cursor: [] as Array<number | null>,
  zoom: [] as number[],
  pan: [] as number[],
  disposed: 0,
}));

vi.mock("../lib/chart/engine", async (importOriginal) => {
  const real = await importOriginal<typeof import("../lib/chart/engine")>();
  return {
    ...real,
    createPriceChart: () => ({
      render: (model: ChartModel, visible: ReadonlySet<OverlayId>) => engine.renders.push({ model, visible: new Set(visible) }),
      setCursor: (i: number | null) => engine.cursor.push(i),
      zoom: (d: number) => engine.zoom.push(d),
      pan: (n: number) => engine.pan.push(n),
      onHover: () => undefined,
      setPalette: () => undefined,
      dispose: () => {
        engine.disposed += 1;
      },
    }),
  };
});

const bars = buildBarsResponse({ sessions: 60 });
const runs = buildRunList();

function analysis(overrides: Partial<AnalysisResponse> = {}): AnalysisResponse {
  return buildAnalysis({
    band: "Buy",
    display_score: 78.4,
    confidence: 71,
    composite: 56.8,
    regime: "trending",
    market_regime: "risk_on",
    adjustments: ["trending regime", "earnings in 3 days"],
    factors: [
      { id: "supertrend", score: 100, weight: 23.4, base_weight: 20, contribution: 23.4, quality: "ok", reasons: ["Daily Supertrend flipped up 3 bars ago"] },
      { id: "macd", score: 81, weight: 11.2, base_weight: 8, contribution: 9.1, quality: "ok", reasons: ["MACD above signal"] },
      { id: "mean_reversion", score: -40, weight: 3.5, base_weight: 7, contribution: -1.4, quality: "ok", reasons: [] },
      { id: "fundamentals", score: null, weight: 0, base_weight: 8, contribution: 0, quality: "missing", reasons: ["No fundamentals source"] },
    ],
    ...overrides,
  });
}

type Routes = Record<string, Handler | object>;

function setup(route = "/ticker/AAPL", overrides: Routes = {}) {
  const fetchMock = mockApi({
    "GET /api/v1/tickers/:symbol/analysis": analysis(),
    "GET /api/v1/tickers/:symbol/bars": bars,
    "GET /api/v1/tickers/:symbol/history": buildHistory(),
    "GET /api/v1/runs": runs,
    ...overrides,
  });
  return { ...renderApp(route), fetchMock };
}

async function chartRegion() {
  return screen.findByRole("application", { name: /^Price chart for AAPL/ });
}

beforeEach(() => {
  engine.renders = [];
  engine.cursor = [];
  engine.zoom = [];
  engine.pan = [];
  engine.disposed = 0;
});

describe("Ticker header and chart (TS-UI-013, TS-UI-015, TS-UI-016)", () => {
  it("shows the company name and the listing exchange (TS-UI-946)", async () => {
    setup("/ticker/FXI", { "GET /api/v1/tickers/:symbol/analysis": analysis({ name: "iShares China Large-Cap ETF", exchange: "NYSE Arca" }) });
    const header = await screen.findByRole("region", { name: "Summary" });
    expect(within(header).getByText("iShares China Large-Cap ETF", { exact: false })).toHaveTextContent(
      "iShares China Large-Cap ETF · Listed on NYSE Arca",
    );
  });

  it("shows the exchange alone when the name is not known yet (TS-UI-946)", async () => {
    setup("/ticker/FXI", { "GET /api/v1/tickers/:symbol/analysis": analysis({ name: null, exchange: "NYSE Arca" }) });
    const header = await screen.findByRole("region", { name: "Summary" });
    expect(within(header).getByText("Listed on NYSE Arca")).toBeInTheDocument();
  });

  it("shows the header, the ribbon, the chart and the disclaimer", async () => {
    setup();
    const header = await screen.findByRole("region", { name: "Summary" });
    expect(within(header).getByText("Example Corp")).toBeInTheDocument();
    expect(within(header).getByText("78.4")).toBeInTheDocument();
    expect(within(header).getByText("Not a published pick on this date.")).toBeInTheDocument();
    expect(within(header).getByText(/Supertrend: Up daily, Up weekly, flipped 4 bars ago/)).toBeInTheDocument();
    expect(within(header).getByRole("img", { name: /sessions/ })).toBeInTheDocument();
    const region = await chartRegion();
    expect(region).toHaveAttribute("tabindex", "0");
    expect(screen.getByText(`End-of-day data, as of ${bars.to}`)).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Disclaimer" })).toHaveTextContent(FIXTURE_DISCLAIMER);
  });

  it("exposes the Supertrend length and last value from the payload", async () => {
    setup();
    await chartRegion();
    const st = must(bars.overlays["supertrend"]);
    const chart = screen.getByRole("region", { name: "Chart" });
    expect(chart).toHaveAttribute("data-supertrend-length", String(st.length));
    expect(chart).toHaveAttribute("data-supertrend-last", String(must(st.at(-1))["value"]));
    expect(must(engine.renders.at(-1)).model.supertrend.points).toHaveLength(st.length);
  });

  it("requests daily bars and switches to weekly", async () => {
    const { user, fetchMock } = setup();
    await chartRegion();
    expect(calls(fetchMock).map(([, p]) => p)).toContain("/api/v1/tickers/AAPL/bars?tf=1d");
    await user.click(screen.getByRole("radio", { name: "1w" }));
    expect(calls(fetchMock).map(([, p]) => p)).toContain("/api/v1/tickers/AAPL/bars?tf=1w");
    expect(screen.getByRole("radio", { name: "1w" })).toBeChecked();
  });

  it("follows ?date= for the analysis and the last bar", async () => {
    const { fetchMock } = setup("/ticker/AAPL?date=2026-11-12");
    await chartRegion();
    const paths = calls(fetchMock).map(([, p]) => p);
    expect(paths).toContain("/api/v1/tickers/AAPL/analysis?date=2026-11-12");
    expect(paths).toContain("/api/v1/tickers/AAPL/bars?tf=1d&to=2026-11-12");
  });
});

describe("research links (TS-UI-926)", () => {
  it("links out to Yahoo Finance and Morningstar in a new tab with a third-party note", async () => {
    setup("/ticker/NVDA");
    const region = await screen.findByRole("region", { name: "Research elsewhere" });
    const yahoo = within(region).getByRole("link", { name: "Yahoo Finance: NVDA (opens in a new tab)" });
    expect(yahoo).toHaveAttribute("href", "https://finance.yahoo.com/quote/NVDA");
    expect(yahoo).toHaveAttribute("target", "_blank");
    expect(yahoo).toHaveAttribute("rel", "noopener noreferrer");
    const morningstar = within(region).getByRole("link", { name: "Morningstar: NVDA (opens in a new tab)" });
    expect(morningstar).toHaveAttribute("href", "https://www.morningstar.com/search?query=NVDA");
    expect(morningstar).toHaveAttribute("target", "_blank");
    expect(morningstar).toHaveAttribute("rel", "noopener noreferrer");
    expect(within(region).getByText("Third-party sites. Super Trends does not control their content or data.")).toBeInTheDocument();
    expect(region.querySelector("iframe, embed, object")).toBeNull();
  });
});

describe("overlay toggles (TS-UI-017)", () => {
  it("shows the defaults pressed and persists a toggle per browser", async () => {
    const { user } = setup();
    await chartRegion();
    const toolbar = screen.getByRole("toolbar", { name: "Chart overlays" });
    expect(within(toolbar).getByRole("button", { name: "Supertrend" })).toHaveAttribute("aria-pressed", "true");
    expect(within(toolbar).getByRole("button", { name: "Cloud 5/12" })).toHaveAttribute("aria-pressed", "true");
    const sma20 = within(toolbar).getByRole("button", { name: "SMA 20" });
    expect(sma20).toHaveAttribute("aria-pressed", "false");
    await user.click(sma20);
    expect(sma20).toHaveAttribute("aria-pressed", "true");
    expect(useUiStore.getState().overlays["sma_20"]).toBe(true);
    expect(localStorage.getItem(UI_STORAGE_KEY)).toContain('"sma_20":true');
    expect(must(engine.renders.at(-1)).visible.has("sma_20")).toBe(true);
  });

  it("restores the defaults with Reset overlays", async () => {
    const { user } = setup();
    await chartRegion();
    await user.click(screen.getByRole("button", { name: "SMA 50" }));
    await user.click(screen.getByRole("button", { name: "Supertrend" }));
    await user.click(screen.getByRole("button", { name: "Reset overlays" }));
    expect(screen.getByRole("button", { name: "SMA 50" })).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByRole("button", { name: "Supertrend" })).toHaveAttribute("aria-pressed", "true");
  });

  it("disables an overlay with no data and says why", async () => {
    const { user } = setup();
    await chartRegion();
    const sma200 = screen.getByRole("button", { name: "SMA 200" });
    expect(sma200).toHaveAttribute("aria-disabled", "true");
    expect(sma200).toHaveAccessibleDescription("Needs 200 sessions of history");
    await user.click(sma200);
    expect(useUiStore.getState().overlays["sma_200"]).toBeUndefined();
  });

  it("restores stored toggles on load", async () => {
    useUiStore.getState().setOverlay("macd", true);
    setup();
    await chartRegion();
    expect(screen.getByRole("button", { name: "MACD" })).toHaveAttribute("aria-pressed", "true");
    expect(must(engine.renders.at(-1)).visible.has("macd")).toBe(true);
  });
});

describe("chart keyboard path and the table alternative (TS-UI-018)", () => {
  it("moves the cursor with the arrow keys and mirrors it in a live region", async () => {
    setup();
    const region = await chartRegion();
    region.focus();
    fireEvent.keyDown(region, { key: "End" });
    expect(engine.cursor.at(-1)).toBe(59);
    const live = screen.getByTestId("chart-live");
    expect(live).toHaveAttribute("aria-live", "polite");
    expect(live).toHaveTextContent(`${must(bars.bars[59]).t}: open`);
    fireEvent.keyDown(region, { key: "ArrowLeft" });
    expect(engine.cursor.at(-1)).toBe(58);
    fireEvent.keyDown(region, { key: "ArrowLeft", shiftKey: true });
    expect(engine.cursor.at(-1)).toBe(53);
    fireEvent.keyDown(region, { key: "ArrowRight", shiftKey: true });
    fireEvent.keyDown(region, { key: "ArrowRight" });
    expect(engine.cursor.at(-1)).toBe(59);
    fireEvent.keyDown(region, { key: "Home" });
    expect(engine.cursor.at(-1)).toBe(0);
    fireEvent.keyDown(region, { key: "ArrowLeft" });
    expect(engine.cursor.at(-1)).toBe(0);
    fireEvent.keyDown(region, { key: "Escape" });
    expect(engine.cursor.at(-1)).toBeNull();
    expect(screen.getByRole("toolbar", { name: "Chart controls" })).toHaveFocus();
  });

  it("starts the arrow-key cursor at the last session", async () => {
    setup();
    const region = await chartRegion();
    fireEvent.keyDown(region, { key: "ArrowLeft" });
    expect(engine.cursor.at(-1)).toBe(59);
    fireEvent.keyDown(region, { key: "a" });
    expect(engine.cursor).toHaveLength(1);
  });

  it("offers zoom and pan buttons so dragging is never required", async () => {
    const { user } = setup();
    await chartRegion();
    await user.click(screen.getByRole("button", { name: "Zoom in" }));
    await user.click(screen.getByRole("button", { name: "Zoom out" }));
    await user.click(screen.getByRole("button", { name: "Earlier" }));
    await user.click(screen.getByRole("button", { name: "Later" }));
    expect(engine.zoom).toEqual([1, -1]);
    expect(engine.pan).toEqual([-10, 10]);
  });

  it("swaps the chart for a data table and back, keeping focus on the toggle", async () => {
    const { user } = setup();
    await chartRegion();
    const toggle = screen.getByRole("button", { name: "View as table" });
    await user.click(toggle);
    const table = screen.getByRole("table", { name: /AAPL daily bars/ });
    expect(within(table).getAllByRole("row")).toHaveLength(61);
    expect(within(table).getByRole("columnheader", { name: "Supertrend" })).toBeInTheDocument();
    const firstRow = must(within(table).getAllByRole("row")[1]);
    expect(within(firstRow).getByRole("rowheader")).toHaveTextContent(must(bars.bars[59]).t);
    expect(screen.queryByRole("application")).toBeNull();
    expect(engine.disposed).toBe(1);
    const back = screen.getByRole("button", { name: "View as chart" });
    expect(back).toHaveFocus();
    await user.click(back);
    expect(await chartRegion()).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Chart" })).toHaveAttribute("data-supertrend-length");
  });

  it("lists the chart levels in the Key levels section", async () => {
    setup();
    const levels = await screen.findByRole("region", { name: "Key levels" });
    expect(await within(levels).findByText("Support")).toBeInTheDocument();
    expect(within(levels).getByText("Resistance")).toBeInTheDocument();
    expect(within(levels).getByText("Fib 61.8%")).toBeInTheDocument();
  });
});

describe("sub-panels (TS-UI-019)", () => {
  it("labels the volume estimate and passes MACD and RSI to the chart when on", async () => {
    const { user } = setup();
    await chartRegion();
    expect(screen.getByText("Estimated order flow: daily estimate")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "MACD" }));
    await user.click(screen.getByRole("button", { name: "RSI" }));
    const visible = must(engine.renders.at(-1)).visible;
    expect(visible.has("macd") && visible.has("rsi") && visible.has("volume")).toBe(true);
    expect(must(engine.renders.at(-1)).model.divergences.length).toBeGreaterThan(0);
  });
});

describe("invalidation level (TS-UI-023)", () => {
  it("shows the pick side, days on list and the invalidation level for a picked ticker", async () => {
    const pick = buildPick({ ticker: "AAPL", recommendation_id: "rec-9", days_on_list: 2, invalidation: { level: 188.25, rule: "daily close below the Supertrend line" } });
    const { fetchMock } = setup("/ticker/AAPL", {
      "GET /api/v1/tickers/:symbol/analysis": analysis({ picked: { side: "buy", rank: 1, recommendation_id: "rec-9" } }),
      "GET /api/v1/recommendations": buildRecommendations({ buys: [pick] }),
    });
    const header = await screen.findByRole("region", { name: "Summary" });
    expect(await within(header).findByText("Buy (day 2 on the list)")).toBeInTheDocument();
    const levels = screen.getByRole("region", { name: "Key levels" });
    expect(await within(levels).findByText("188.25: daily close below the Supertrend line")).toBeInTheDocument();
    expect(calls(fetchMock).map(([, p]) => p)).toContain("/api/v1/recommendations?date=2026-11-13");
    expect(must(engine.renders.at(-1)).model.levels.find((l) => l.group === "invalidation")?.price).toBe(188.25);
  });
});

describe("right rail", () => {
  it("lists every factor with score, weight, contribution, quality and reasons", async () => {
    const { user } = setup();
    const table = await screen.findByRole("table", { name: /Factors/ });
    const rows = within(table).getAllByRole("row");
    expect(rows).toHaveLength(1 + 4 + 2);
    const st = within(table).getByRole("row", { name: /^Supertrend / });
    expect(within(st).getByText("100.0")).toBeInTheDocument();
    expect(within(st).getByText("+23.4")).toBeInTheDocument();
    const missing = within(table).getByRole("row", { name: /Fundamentals/ });
    expect(within(missing).getByText("Not available")).toBeInTheDocument();
    expect(within(table).getByText("-1.4")).toBeInTheDocument();
    expect(within(table).getByText("minus 1.4")).toHaveClass("sr-only");
    const reasons = within(st).getByRole("button", { name: "Reasons for Supertrend" });
    expect(reasons).toHaveAttribute("aria-expanded", "false");
    await user.click(reasons);
    expect(reasons).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("Daily Supertrend flipped up 3 bars ago")).toBeInTheDocument();
    expect(within(table).getByText("+56.8")).toBeInTheDocument();
    expect(within(table).getByText("78.4 of 100")).toBeInTheDocument();
  });

  it("shows the regime, the market regime and the adjustments", async () => {
    const { user } = setup();
    const regime = await screen.findByRole("region", { name: "Regime" });
    expect(within(regime).getByText(/Trending/)).toBeInTheDocument();
    expect(within(regime).getByText(/Risk on/)).toBeInTheDocument();
    expect(within(regime).getByText("Weights adjusted: trending regime, earnings in 3 days.")).toBeInTheDocument();
    await user.click(within(regime).getByRole("button", { name: "Show base vs adjusted weights" }));
    const weights = within(regime).getByRole("table", { name: "Base and adjusted weights" });
    expect(within(weights).getByRole("row", { name: /Supertrend 20.0 23.4/ })).toBeInTheDocument();
  });

  it("says when no adjustment fired and when the regime is unknown", async () => {
    setup("/ticker/AAPL", {
      "GET /api/v1/tickers/:symbol/analysis": analysis({ adjustments: [], regime: null, market_regime: null }),
    });
    const regime = await screen.findByRole("region", { name: "Regime" });
    expect(within(regime).getByText("No weight adjustments fired.")).toBeInTheDocument();
    expect(within(regime).getByText("No regime data for this date")).toBeInTheDocument();
  });

  it("shows the fundamentals unavailable copy when the factor is missing", async () => {
    setup();
    const f = await screen.findByRole("region", { name: "Fundamentals" });
    expect(f).toHaveTextContent("No fundamentals for this ticker. Its weight was redistributed across the other factors.");
  });

  it("summarizes fundamentals from the factor when it has data", async () => {
    const a = analysis();
    a.factors[3] = { id: "fundamentals", score: 42, weight: 8, base_weight: 8, contribution: 3.4, quality: "ok", reasons: ["Revenue growth above peers"] };
    setup("/ticker/AAPL", { "GET /api/v1/tickers/:symbol/analysis": a });
    const f = await screen.findByRole("region", { name: "Fundamentals" });
    expect(f).toHaveTextContent("Fundamentals score 42.0, quality ok");
    expect(f).toHaveTextContent("Revenue growth above peers");
  });

  it("shows the regime badge, the earnings countdown, the event risk flag and the narrative source (S5-T06)", async () => {
    const a = analysis({
      event_risk: true,
      days_to_earnings: 3,
      flags: ["event_risk"],
      narrative: { text: "Trend is up.", source: "llm", model: "mock-model-1" },
    });
    a.factors[3] = { id: "fundamentals", score: 42, weight: 8, base_weight: 8, contribution: 3.4, quality: "ok", reasons: [] };
    a.fundamentals = { score: 42, quality: "ok", items: [{ name: "revenue_growth_score", value: 12, unit: "points", reason: "Revenue growth above peers" }] };
    setup("/ticker/AAPL", { "GET /api/v1/tickers/:symbol/analysis": a });
    const summary = await screen.findByRole("region", { name: "Summary" });
    expect(within(summary).getByText("Trending")).toBeInTheDocument();
    expect(within(summary).getByText("Event risk: earnings in 3 trading days")).toBeInTheDocument();
    expect(within(summary).getByText("Trend is up.")).toBeInTheDocument();
    expect(within(summary).getByText(/Written by a language model \(mock-model-1\)/)).toBeInTheDocument();
    const f = screen.getByRole("region", { name: "Fundamentals" });
    expect(f).toHaveTextContent("Earnings in 3 trading days");
    expect(f).toHaveTextContent("Revenue growth above peers");
    expect(screen.getByRole("region", { name: "Disclaimer" })).toHaveTextContent(FIXTURE_DISCLAIMER);
  });

  it("tags a template narrative and shows no event flag when none fired", async () => {
    setup("/ticker/AAPL", {
      "GET /api/v1/tickers/:symbol/analysis": analysis({ narrative: { text: "Template words.", source: "template", model: null } }),
    });
    const summary = await screen.findByRole("region", { name: "Summary" });
    expect(within(summary).getByText(/Template text/)).toBeInTheDocument();
    expect(within(summary).queryByText(/Event risk/)).toBeNull();
  });

  it("shows the score history table fed by the history endpoint", async () => {
    const { fetchMock } = setup();
    const h = await screen.findByRole("region", { name: "Score history" });
    expect(await within(h).findByRole("table", { name: /Score history for AAPL/ })).toBeInTheDocument();
    expect(calls(fetchMock).map(([, p]) => p)).toContain("/api/v1/tickers/AAPL/history");
  });
});

describe("states (TS-UI-033)", () => {
  it("shows skeletons at final size while loading", () => {
    setup("/ticker/AAPL", {
      "GET /api/v1/tickers/:symbol/analysis": () => new Promise<Response>(() => undefined),
      "GET /api/v1/tickers/:symbol/bars": () => new Promise<Response>(() => undefined),
    });
    expect(screen.getByRole("region", { name: "Chart" })).toHaveAttribute("aria-busy", "true");
    expect(screen.getByRole("region", { name: "Disclaimer" })).toBeInTheDocument();
  });

  it("keeps the factor table when the bars fail and retries in the chart region", async () => {
    let fail = true;
    const { user } = setup("/ticker/AAPL", {
      "GET /api/v1/tickers/:symbol/bars": () => (fail ? problemResponse({ detail: "bars store down" }) : jsonResponse(bars)),
    });
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Could not load price bars for AAPL");
    expect(alert).toHaveTextContent("bars store down");
    expect(await screen.findByRole("table", { name: /Factors/ })).toBeInTheDocument();
    fail = false;
    await user.click(within(alert).getByRole("button", { name: "Retry" }));
    expect(await chartRegion()).toBeInTheDocument();
  });

  it("shows the no-history copy when there are no bars", async () => {
    setup("/ticker/AAPL", { "GET /api/v1/tickers/:symbol/bars": buildEmptyBarsResponse() });
    expect(await screen.findByText("No price history for this ticker.")).toBeInTheDocument();
  });

  it("keeps the chart for an excluded ticker", async () => {
    setup("/ticker/AAPL", {
      "GET /api/v1/tickers/:symbol/analysis": analysis({ status: "excluded", exclusion_reason: "stale_data", display_score: null, factors: [] }),
    });
    expect(await screen.findByText("Excluded: stale data.")).toBeInTheDocument();
    expect(await chartRegion()).toBeInTheDocument();
  });

  it("rejects an invalid symbol with the not-found state", () => {
    const { fetchMock } = setup("/ticker/BAD$SYM");
    expect(screen.getByText("Ticker not found")).toBeInTheDocument();
    expect(screen.getByText("BAD$SYM is not on the watchlist and has no stored analysis.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to Watchlist" })).toHaveAttribute("href", "/watchlist");
    expect(calls(fetchMock).some(([, p]) => p.includes("/tickers/"))).toBe(false);
  });
});

describe("accessibility", () => {
  it.each(THEMES)("has no serious or critical axe violations (%s)", async (theme) => {
    const { container } = setup();
    await chartRegion();
    await screen.findByRole("table", { name: /Factors/ });
    expect(await seriousViolations(container, theme)).toEqual([]);
  });
});
