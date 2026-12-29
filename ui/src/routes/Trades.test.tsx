// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { screen, waitFor, within } from "@testing-library/react";
import { seriousViolations, THEMES } from "../test/axe";
import { buildPaperTrade, buildTradeList, buildTradeSummary, buildTradingStatus, FIXTURE_DISCLAIMER } from "../test/fixtures";
import { calls, mockApi, problemResponse, renderApp, type Handler } from "../test/render";

function open(extra: Record<string, Handler | object> = {}, route = "/trades") {
  const fetchMock = mockApi({
    "GET /api/v1/trading/status": buildTradingStatus({ gate: "on", enabled: true, key_configured: true }),
    "GET /api/v1/trades/summary": buildTradeSummary(),
    "GET /api/v1/trades": buildTradeList(),
    ...extra,
  });
  return { fetchMock, ...renderApp(route) };
}

const table = () => screen.findByRole("table", { name: "Paper trades" });

describe("Trades screen (TS-UI-930, ADR-136)", () => {
  it("populated: shows the paper notice, guide link, statistics with n, and the trade table with links", async () => {
    open();
    expect(await screen.findByRole("heading", { level: 1, name: "Paper trades" })).toBeInTheDocument();
    expect(screen.getByText(/No real money is involved/)).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "How risk and paper trades work" })[0]).toHaveAttribute("href", "/guide/risk-and-trades");
    const stats = await screen.findByRole("region", { name: "Paper trade statistics" });
    expect(within(stats).getByText("Realized P&L (USD)")).toBeInTheDocument();
    expect(within(stats).getByText("+80.00")).toBeInTheDocument();
    expect(within(stats).getAllByText("n = 3").length).toBeGreaterThan(0);
    expect(within(stats).getAllByText("Small sample").length).toBeGreaterThan(0);
    expect(within(stats).getByText("Track record hit rate, buys at 5 days")).toBeInTheDocument();
    const reasons = within(stats).getByRole("table", { name: "Exits by reason" });
    expect(within(reasons).getByText("Catastrophic stop")).toBeInTheDocument();
    const rows = within(await table()).getAllByRole("row");
    expect(rows).toHaveLength(2);
    const row = rows[1] as HTMLElement;
    expect(within(row).getByRole("link", { name: "ABC" })).toHaveAttribute("href", "/ticker/ABC");
    expect(within(row).getByRole("link", { name: /Picks of/ })).toHaveAttribute("href", "/date/2026-11-13");
    expect(within(row).getByText("Time exit (hold limit reached)")).toBeInTheDocument();
    expect(screen.getByText(FIXTURE_DISCLAIMER)).toBeInTheDocument();
  });

  it("Entry column: an unfilled order shows its limit as a ceiling, a filled one its fill (TS-UI-973)", async () => {
    open({
      "GET /api/v1/trades": buildTradeList([
        buildPaperTrade({ id: 5, symbol: "MA", status: "submitted", filled_at: null, filled_avg_price: null, filled_shares: null, limit_price: 698.57, exit_reason: null, exit_price: null, realized_pl: null }),
        buildPaperTrade({ id: 6, symbol: "SPY", side: "sell", status: "submitted", filled_at: null, filled_avg_price: null, filled_shares: null, limit_price: 500, exit_reason: null, exit_price: null, realized_pl: null }),
      ]),
    });
    const t = await table();
    expect(within(t).getByRole("columnheader", { name: "Entry (fill or limit)" })).toBeInTheDocument();
    const rows = within(t).getAllByRole("row").slice(1);
    expect(rows[0]).toHaveTextContent("≤ 698.57 (limit, not filled)");
    expect(rows[1]).toHaveTextContent("≥ 500.00 (limit, not filled)");
  });

  it("banner: on, key missing, and off each say whether orders are placed", async () => {
    open();
    expect(await screen.findByText("Paper trading is on.")).toBeInTheDocument();
  });

  it("banner: key missing explains which server variables to set", async () => {
    open({ "GET /api/v1/trading/status": buildTradingStatus({ gate: "key_missing", enabled: true }) });
    const banner = (await screen.findByText(/Paper trading is/)).closest(".trades__banner") as HTMLElement;
    expect(banner).toHaveTextContent("the paper key pair is missing");
    expect(banner).toHaveTextContent("SUPERTRENDS_ALPACA_TRADING_KEY_ID");
  });

  it("banner: a tripped drawdown breaker names the reset command", async () => {
    open({
      "GET /api/v1/trading/status": buildTradingStatus({
        gate: "on",
        enabled: true,
        key_configured: true,
        breaker: { tripped: true, peak_equity: 100000, equity: 84000, drawdown_pct: 16, limit_pct: 15 },
      }),
    });
    const banner = (await screen.findByText(/Paper trading is/)).closest(".trades__banner") as HTMLElement;
    expect(banner).toHaveTextContent("Drawdown breaker tripped.");
    expect(banner).toHaveTextContent("supertrends trades reset-breaker --yes");
  });

  it("empty and off: explains how the owner opts in, with the guide link", async () => {
    open({
      "GET /api/v1/trading/status": buildTradingStatus(),
      "GET /api/v1/trades": buildTradeList([]),
    });
    expect(await screen.findByText("No paper trades yet")).toBeInTheDocument();
    expect(screen.getByText(/SUPERTRENDS_TRADING_ENABLED=true/)).toBeInTheDocument();
    expect(screen.getByText("Paper trading is off.")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "How risk and paper trades work" }).length).toBeGreaterThanOrEqual(2);
  });

  it("loading: shows a skeleton until the trades arrive", async () => {
    open({ "GET /api/v1/trades": () => new Promise<Response>(() => undefined) });
    expect(await screen.findByText("Loading paper trades")).toBeInTheDocument();
  });

  it("error: shows an error state with a retry", async () => {
    open({ "GET /api/v1/trades": () => problemResponse({ detail: "boom" }) });
    expect(await screen.findByText("Could not load paper trades")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Retry/ })).toBeInTheDocument();
  });

  it("filter: the run date in the URL is sent as run_date and an empty result says so", async () => {
    const { fetchMock } = open({ "GET /api/v1/trades": buildTradeList([]) }, "/trades?run_date=2026-11-13");
    expect(await screen.findByText("No paper trades on this run date")).toBeInTheDocument();
    await waitFor(() => {
      const urls = calls(fetchMock).map(([, url]) => url);
      expect(urls.some((u) => u.includes("/api/v1/trades?") && u.includes("run_date=2026-11-13"))).toBe(true);
    });
  });

  it("shows an open position's unrealized P&L when it has no realized P&L", async () => {
    open({
      "GET /api/v1/trades": buildTradeList([
        buildPaperTrade({ status: "filled", exit_reason: null, exit_price: null, realized_pl: null, unrealized_pl: -12.5 }),
      ]),
    });
    const row = within(await table()).getAllByRole("row")[1] as HTMLElement;
    expect(within(row).getByText("-12.50")).toBeInTheDocument();
  });
});

describe("Trades accessibility", () => {
  it.each(THEMES)("no serious axe violations in the %s theme", async (theme) => {
    const { container } = open();
    await table();
    expect(await seriousViolations(container, theme)).toEqual([]);
  });
});
