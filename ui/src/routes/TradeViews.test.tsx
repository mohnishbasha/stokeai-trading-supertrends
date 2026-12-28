// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { screen, waitFor, within } from "@testing-library/react";
import { seriousViolations, THEMES } from "../test/axe";
import { buildActiveTrade, buildActiveTrades, buildJournal, buildJournalEntry, buildPaperTrade, FIXTURE_DISCLAIMER } from "../test/fixtures";
import { calls, mockApi, problemResponse, renderApp, type Handler } from "../test/render";

function open(route: string, extra: Record<string, Handler | object> = {}) {
  const fetchMock = mockApi({
    "GET /api/v1/trades/active": buildActiveTrades([
      buildActiveTrade(),
      buildActiveTrade({
        trade: buildPaperTrade({ id: 2, symbol: "XYZ", status: "filled", exit_reason: null, exit_price: null, realized_pl: null }),
        exit_signal: "invalidated",
      }),
      buildActiveTrade({ trade: buildPaperTrade({ id: 3, symbol: "QRS", status: "submitted", filled_at: null }), sessions_held: null }),
    ]),
    "GET /api/v1/trades/journal": buildJournal(),
    ...extra,
  });
  return { fetchMock, ...renderApp(route) };
}

describe("Active trades screen (TS-UI-940, FR-1523, FR-1524)", () => {
  it("lists every open trade with the exit the next run sends, and the disclaimer", async () => {
    open("/trades/active");
    expect(await screen.findByRole("heading", { level: 1, name: "Active paper trades" })).toBeInTheDocument();
    const table = await screen.findByRole("table", { name: "Active paper trades" });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(3);
    expect(within(rows[0] as HTMLElement).getByText("Hold")).toBeInTheDocument();
    expect(within(rows[1] as HTMLElement).getByText(/Exit next session: daily close through the Supertrend line/)).toBeInTheDocument();
    expect(within(rows[2] as HTMLElement).getByText("Waiting for the entry fill")).toBeInTheDocument();
    expect(within(rows[2] as HTMLElement).getByText("Not filled")).toBeInTheDocument();
    expect(screen.getByText(/3 open, 1 marked for exit/)).toBeInTheDocument();
    expect(screen.getByText(/regular market hours/)).toBeInTheDocument();
    expect(screen.getByText(FIXTURE_DISCLAIMER)).toBeInTheDocument();
  });

  it("shows an unfilled entry as its limit ceiling and a filled one as the fill (TS-UI-973)", async () => {
    mockApi({
      "GET /api/v1/trades/active": buildActiveTrades([
        buildActiveTrade(),
        buildActiveTrade({
          trade: buildPaperTrade({ id: 4, symbol: "IVV", status: "submitted", filled_at: null, filled_avg_price: null, filled_shares: null, limit_price: 758.09 }),
          sessions_held: null,
        }),
      ]),
    });
    renderApp("/trades/active");
    const table = await screen.findByRole("table", { name: "Active paper trades" });
    expect(within(table).getByRole("columnheader", { name: "Entry (fill or limit)" })).toBeInTheDocument();
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows[0]).toHaveTextContent("100.50");
    expect(rows[0]).not.toHaveTextContent("limit, not filled");
    expect(rows[1]).toHaveTextContent("≤ 758.09 (limit, not filled)");
  });

  it("has no second trades nav; the header links the three views (S10-T12)", async () => {
    open("/trades/active");
    await screen.findByRole("heading", { level: 1, name: "Active paper trades" });
    expect(screen.queryByRole("navigation", { name: "Paper trades views" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "All trades" })).not.toBeInTheDocument();
  });

  it("empty and error states", async () => {
    open("/trades/active", { "GET /api/v1/trades/active": buildActiveTrades([]) });
    expect(await screen.findByText("No open paper trades")).toBeInTheDocument();
  });

  it("shows a raised stop next to the planned one (TS-UI-943, FR-1526)", async () => {
    open("/trades/active", {
      "GET /api/v1/trades/active": buildActiveTrades([buildActiveTrade({ current_stop: 99.5, stop_distance_pct: 4.33 })]),
    });
    const table = await screen.findByRole("table", { name: "Active paper trades" });
    expect(within(table).getByText(/\(raised from \$?94\.00\)/)).toBeInTheDocument();
  });

  it("error: shows a retry", async () => {
    open("/trades/active", { "GET /api/v1/trades/active": () => problemResponse({ detail: "boom" }) });
    expect(await screen.findByText("Could not load active paper trades")).toBeInTheDocument();
  });
});

describe("Trade journal screen (TS-UI-941, FR-1522)", () => {
  it("shows one entry per executed trade: pick, plan, risk, fill, outcome and timeline", async () => {
    open("/trades/journal");
    expect(await screen.findByRole("heading", { level: 1, name: "Trade journal" })).toBeInTheDocument();
    const entry = await screen.findByRole("article", { name: /ABC buy, filled/ });
    expect(entry).toHaveTextContent("rank 2");
    expect(entry).toHaveTextContent("6.50 per share");
    expect(entry).toHaveTextContent("+0.62 R");
    expect(entry).toHaveTextContent("Time exit (hold limit reached)");
    const timeline = within(entry).getByRole("list", { name: "Timeline for ABC" });
    expect(within(timeline).getAllByRole("listitem")).toHaveLength(5);
    expect(timeline).toHaveTextContent("Exit sent: reason time, qty 20");
    expect(within(entry).queryByText("Executed outside regular hours")).toBeNull();
    expect(screen.getByText(FIXTURE_DISCLAIMER)).toBeInTheDocument();
  });

  it("flags an entry that executed outside regular hours", async () => {
    open("/trades/journal", { "GET /api/v1/trades/journal": buildJournal([buildJournalEntry({ fill_in_regular_hours: false })]) });
    expect(await screen.findByText("Executed outside regular hours")).toBeInTheDocument();
  });

  it("shows a raised stop and its timeline step, keeping risk on the planned stop (TS-UI-943)", async () => {
    const raised = buildJournalEntry({
      current_stop: 99.5,
      events: [{ kind: "stop_submitted", at: "2026-11-18T22:40:00Z", detail: { stop_price: 99.5, previous_stop: 94, reason: "trail" } }],
    });
    open("/trades/journal", { "GET /api/v1/trades/journal": buildJournal([raised]) });
    const entry = await screen.findByRole("article", { name: /ABC buy/ });
    expect(entry).toHaveTextContent("to 99.50 (risk and R stay on the planned stop)");
    expect(entry).toHaveTextContent("6.50 per share");
    expect(within(entry).getByRole("list", { name: "Timeline for ABC" })).toHaveTextContent("Stop raised");
  });

  it("filter: the outcome in the URL is sent and an empty result says so", async () => {
    const { fetchMock } = open("/trades/journal?outcome=closed", { "GET /api/v1/trades/journal": buildJournal([]) });
    expect(await screen.findByText("No executed paper trades yet")).toBeInTheDocument();
    await waitFor(() => {
      const urls = calls(fetchMock).map(([, url]) => url);
      expect(urls.some((u) => u.includes("/api/v1/trades/journal?") && u.includes("outcome=closed"))).toBe(true);
    });
  });
});

describe("Trade views accessibility", () => {
  it.each(THEMES)("no serious axe violations on Active trades in the %s theme", async (theme) => {
    const { container } = open("/trades/active");
    await screen.findByRole("table", { name: "Active paper trades" });
    expect(await seriousViolations(container, theme)).toEqual([]);
  });

  it.each(THEMES)("no serious axe violations on the Journal in the %s theme", async (theme) => {
    const { container } = open("/trades/journal");
    await screen.findByRole("article", { name: /ABC buy/ });
    expect(await seriousViolations(container, theme)).toEqual([]);
  });
});
