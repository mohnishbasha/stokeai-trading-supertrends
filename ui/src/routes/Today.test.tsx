// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { screen, waitFor, within } from "@testing-library/react";
import {
  buildPick,
  buildRankingItem,
  buildRankings,
  buildRecommendations,
  buildRunList,
  buildWatchlist,
  buildWatchlistItem,
  FIXTURE_DISCLAIMER,
} from "../test/fixtures";
import { calls, mockApi, renderApp } from "../test/render";

const runs = buildRunList();

function buy(rank: number, ticker: string) {
  return buildPick({ recommendation_id: `b${rank}`, rank, ticker, band: "Buy", display_score: 80 - rank });
}
function sell(rank: number, ticker: string) {
  return buildPick({ recommendation_id: `s${rank}`, side: "sell", rank, ticker, band: "Sell", display_score: 20 + rank });
}

const full = buildRecommendations({
  buys: [buy(1, "ORCL"), buy(2, "NVDA"), buy(3, "MSFT")],
  sells: [sell(1, "ZZZ"), sell(2, "YYY")],
});

const watchlist = buildWatchlist({
  groups: [
    { slug: "semis", name: "Semis", position: 0, symbols: ["NVDA"] },
    { slug: "fab-7", name: "Fab 7", position: 1, symbols: ["NVDA", "ORCL"] },
  ],
  items: [buildWatchlistItem({ symbol: "NVDA", name: "NVIDIA Corp", groups: ["semis", "fab-7"] }), buildWatchlistItem({ symbol: "ORCL", name: "Oracle Corp", groups: ["fab-7"] })],
});

describe("Today screen (S4-T03)", () => {
  it("TS-UI-005 shows exactly three buy cards and two sell cards", async () => {
    mockApi({ "GET /api/v1/recommendations/latest": full, "GET /api/v1/runs": runs, "GET /api/v1/watchlist": watchlist });
    renderApp("/");
    const buys = await screen.findByRole("region", { name: "Buys" });
    const sells = screen.getByRole("region", { name: "Sells" });
    expect(within(buys).getAllByRole("article")).toHaveLength(3);
    expect(within(sells).getAllByRole("article")).toHaveLength(2);
    expect(within(buys).getByRole("heading", { level: 2 })).toHaveTextContent("Top buys (3 of 3)");
    expect(within(sells).getByRole("heading", { level: 2 })).toHaveTextContent("Top sells (2 of 2)");
    expect(screen.queryByText(/No more qualifying/)).not.toBeInTheDocument();
  });

  it("TS-UI-006 one buy shows one card and the no-more-qualifying line with the nearest miss", async () => {
    mockApi({
      "GET /api/v1/recommendations/latest": buildRecommendations({
        buys: [buy(1, "ORCL")],
        sells: [sell(1, "ZZZ")],
        nearest_miss: { buy: { ticker: "XYZ", display_score: 61.2, reason: "score below the buy threshold of 65" } },
      }),
      "GET /api/v1/runs": runs,
    });
    renderApp("/");
    const buys = await screen.findByRole("region", { name: "Buys" });
    expect(within(buys).getAllByRole("article")).toHaveLength(1);
    expect(within(buys).getByText("No more qualifying buys today. Showing 1 of 3.")).toBeInTheDocument();
    expect(within(buys).getByRole("link", { name: "XYZ" })).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Sells" })).getByText("No more qualifying sells today. Showing 1 of 2.")).toBeInTheDocument();
  });

  it("TS-UI-007 an empty sell side shows the nearest-miss line", async () => {
    mockApi({
      "GET /api/v1/recommendations/latest": buildRecommendations({
        sells: [],
        nearest_miss: { sell: { ticker: "XYZ", display_score: 37.2, reason: "score above the sell threshold of 35" } },
      }),
      "GET /api/v1/runs": runs,
    });
    renderApp("/");
    const sells = await screen.findByRole("region", { name: "Sells" });
    expect(within(sells).queryAllByRole("article")).toHaveLength(0);
    expect(within(sells).getByText("No qualifying sells today.")).toBeInTheDocument();
    expect(within(sells).getByText(/score 37\.2\. Reason: score above the sell threshold of 35/)).toBeInTheDocument();
  });

  it("TS-UI-008 buy and sell differ by glyph shape and word, not only color", async () => {
    mockApi({ "GET /api/v1/recommendations/latest": full, "GET /api/v1/runs": runs });
    renderApp("/");
    const buys = await screen.findByRole("region", { name: "Buys" });
    const sells = screen.getByRole("region", { name: "Sells" });
    const buyBadge = within(buys).getAllByText("Buy")[0]?.closest(".badge");
    const sellBadge = within(sells).getAllByText("Sell")[0]?.closest(".badge");
    expect(buyBadge?.querySelector('[data-shape="up"]')).not.toBeNull();
    expect(sellBadge?.querySelector('[data-shape="down"]')).not.toBeNull();
    expect(within(buys).getByRole("heading", { level: 2 }).querySelector('[data-shape="up"]')).not.toBeNull();
    expect(within(sells).getByRole("heading", { level: 2 }).querySelector('[data-shape="down"]')).not.toBeNull();
  });

  it("shows the header band: as-of, regime, run status, freshness and excluded count", async () => {
    mockApi({
      "GET /api/v1/recommendations/latest": buildRecommendations({
        excluded: [{ ticker: "OLD", reason: "stale" }, { ticker: "NEW", reason: "insufficient_history" }],
      }),
      "GET /api/v1/runs": runs,
    });
    renderApp("/");
    const band = await screen.findByRole("region", { name: "Run summary" });
    expect(screen.getByText(/As of 2026-11-13 close/)).toBeInTheDocument();
    expect(band).toHaveTextContent("Market regime: Risk on");
    expect(band.querySelector('[data-shape="up"]')).not.toBeNull();
    expect(band).toHaveTextContent("Published 2026-11-13 22:34 UTC");
    expect(band).toHaveTextContent("Config v3 sha256:abc1234");
    expect(band).toHaveTextContent("Data through 2026-11-13");
    expect(band).toHaveTextContent("2 tickers excluded");
    expect(within(band).getByText("OLD: stale")).toBeInTheDocument();
  });

  it("says the regime is not available when the API has none", async () => {
    mockApi({ "GET /api/v1/recommendations/latest": buildRecommendations({ market_regime: null }), "GET /api/v1/runs": runs });
    renderApp("/");
    expect(await screen.findByText("Market regime: not available")).toBeInTheDocument();
  });

  it("TS-UI-010 shows group membership on each card from the watchlist", async () => {
    mockApi({ "GET /api/v1/recommendations/latest": full, "GET /api/v1/runs": runs, "GET /api/v1/watchlist": watchlist });
    renderApp("/");
    const nvda = (await screen.findByRole("link", { name: "NVDA" })).closest("article");
    expect(nvda).not.toBeNull();
    await waitFor(() => expect(within(nvda as HTMLElement).getByText("Semis")).toBeInTheDocument());
    expect(within(nvda as HTMLElement).getByText("Fab 7")).toBeInTheDocument();
    expect(within(nvda as HTMLElement).getByText("NVIDIA Corp")).toBeInTheDocument();
  });

  it("TS-UI-011 the group filter re-ranks within a group and leaves the published picks alone", async () => {
    const fetchMock = mockApi({
      "GET /api/v1/recommendations/latest": full,
      "GET /api/v1/runs": runs,
      "GET /api/v1/watchlist": watchlist,
      "GET /api/v1/rankings": buildRankings({
        items: [
          buildRankingItem({ rank: 1, ticker: "NVDA", display_score: 77, band: "Buy", picked: "buy", groups: ["semis"] }),
          buildRankingItem({ rank: 2, ticker: "AMD", display_score: 60, band: "Neutral, leaning up", picked: null, groups: ["semis"] }),
        ],
      }),
    });
    const { user } = renderApp("/");
    const select = await screen.findByRole("combobox", { name: "Group" });
    await user.selectOptions(select, "semis");
    const view = await screen.findByRole("region", { name: "Group view: Semis" });
    expect(view).toHaveTextContent("Showing a group view. Published picks for all tickers are unchanged.");
    expect(within(view).getAllByRole("listitem")).toHaveLength(2);
    expect(within(view).getByText("Published buy")).toBeInTheDocument();
    const paths = calls(fetchMock).map(([, p]) => p);
    expect(paths.some((p) => p.startsWith("/api/v1/rankings") && p.includes("group=semis") && p.includes("date=2026-11-13"))).toBe(true);
    await user.click(screen.getByRole("button", { name: "Show published picks" }));
    const buys = await screen.findByRole("region", { name: "Buys" });
    expect(within(buys).getAllByRole("article")).toHaveLength(3);
    expect(within(screen.getByRole("region", { name: "Sells" })).getAllByRole("article")).toHaveLength(2);
    expect(screen.queryByRole("region", { name: /Group view/ })).not.toBeInTheDocument();
  });

  it("hides the group filter when the watchlist cannot be loaded", async () => {
    mockApi({ "GET /api/v1/recommendations/latest": full, "GET /api/v1/runs": runs });
    renderApp("/");
    await screen.findByRole("region", { name: "Buys" });
    expect(screen.queryByRole("combobox", { name: "Group" })).not.toBeInTheDocument();
  });

  it("TS-UI-035 keeps the disclaimer visible with picks", async () => {
    mockApi({ "GET /api/v1/recommendations/latest": full, "GET /api/v1/runs": runs });
    renderApp("/");
    await screen.findByRole("region", { name: "Buys" });
    expect(screen.getByRole("region", { name: "Disclaimer" })).toHaveTextContent(FIXTURE_DISCLAIMER);
  });

  it("TS-UI-032 a past date shows the picks and the config that produced them", async () => {
    mockApi({ "GET /api/v1/recommendations": { ...full, date: "2026-11-12" }, "GET /api/v1/runs": runs });
    renderApp("/date/2026-11-12");
    expect(await screen.findByText(/Historical view: exactly what was published on 2026-11-12, with config version 3/)).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Buys" })).getAllByRole("article")).toHaveLength(3);
  });
});
