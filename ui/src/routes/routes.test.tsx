// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { screen, within } from "@testing-library/react";
import { DISCLAIMER_SHORT } from "../components/Disclaimer";
import { formatInteger, formatScore } from "../lib/format";
import {
  buildAnalysis,
  buildConfig,
  buildRecommendations,
  buildRunList,
  buildStatus,
  buildTrackRecord,
  buildWatchlist,
  FIXTURE_DISCLAIMER,
} from "../test/fixtures";
import { calls, jsonResponse, mockApi, problemResponse, renderApp, type Handler } from "../test/render";

const runs = buildRunList();

function disclaimer() {
  return screen.getByRole("region", { name: "Disclaimer" });
}

describe("Today (/ and /date/:yyyy-mm-dd)", () => {
  it("renders the picks, the payload disclaimer and the document title", async () => {
    mockApi({ "GET /api/v1/recommendations/latest": buildRecommendations(), "GET /api/v1/runs": runs });
    renderApp("/");
    expect(screen.getByRole("heading", { level: 1, name: "Today" })).toBeInTheDocument();
    const buys = await screen.findByRole("region", { name: "Buys" });
    expect(within(buys).getByText("AAA")).toBeInTheDocument();
    expect(within(buys).getByText(formatScore(82))).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Sells" })).getByText("ZZZ")).toBeInTheDocument();
    expect(disclaimer()).toHaveTextContent(FIXTURE_DISCLAIMER);
    expect(screen.getByText(/As of 2026-11-13 close/)).toBeInTheDocument();
  });

  it("shows a loading state first", () => {
    mockApi({ "GET /api/v1/recommendations/latest": () => new Promise<Response>(() => undefined), "GET /api/v1/runs": runs });
    renderApp("/");
    expect(screen.getByRole("region", { name: "Picks" })).toHaveAttribute("aria-busy", "true");
    expect(disclaimer()).toBeInTheDocument();
  });

  it("TS-UI-034 a 500 renders ErrorState with title, detail, request id and a working Retry", async () => {
    let fail = true;
    const latest: Handler = () =>
      fail ? problemResponse({ detail: "The ranking store is unavailable.", request_id: "req-500-abc" }) : jsonResponse(buildRecommendations());
    mockApi({ "GET /api/v1/recommendations/latest": latest, "GET /api/v1/runs": runs });
    const { user } = renderApp("/");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Could not load today's picks");
    expect(alert).toHaveTextContent("The ranking store is unavailable.");
    expect(alert).toHaveTextContent("Request ID: req-500-abc");
    expect(disclaimer()).toBeInTheDocument();
    fail = false;
    await user.click(within(alert).getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("region", { name: "Buys" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows an empty state when no run has been published", async () => {
    mockApi({
      "GET /api/v1/recommendations/latest": () => problemResponse({ status: 404, title: "Not Found", detail: "No published run." }),
      "GET /api/v1/runs": buildRunList([]),
    });
    renderApp("/");
    expect(await screen.findByText("No published run yet")).toBeInTheDocument();
  });

  it("shows an empty state when the run published no picks", async () => {
    mockApi({ "GET /api/v1/recommendations/latest": buildRecommendations({ buys: [], sells: [] }), "GET /api/v1/runs": runs });
    renderApp("/");
    expect(await screen.findByText("No picks for 2026-11-13")).toBeInTheDocument();
  });

  it("shows the stale banner when a later session was published", async () => {
    mockApi({
      "GET /api/v1/recommendations/latest": buildRecommendations({ date: "2026-11-12" }),
      "GET /api/v1/status": buildStatus({ last_completed_session: "2026-11-13" }),
    });
    renderApp("/");
    expect(await screen.findByText("These results are not from the latest session.")).toBeInTheDocument();
  });

  it("shows the stale banner when the latest run failed", async () => {
    mockApi({
      "GET /api/v1/recommendations/latest": buildRecommendations(),
      "GET /api/v1/status": buildStatus({ latest_run: { id: "run-2", trade_date: "2026-11-16", state: "failed" } }),
    });
    renderApp("/");
    expect(await screen.findByText("The latest run failed.")).toBeInTheDocument();
  });

  it("loads a past date from the date route and labels it historical", async () => {
    const fetchMock = mockApi({
      "GET /api/v1/recommendations": buildRecommendations({ date: "2026-11-12" }),
      "GET /api/v1/runs": runs,
    });
    renderApp("/date/2026-11-12");
    expect(await screen.findByText(/Historical view: exactly what was published on 2026-11-12, with config version 3/)).toBeInTheDocument();
    expect(calls(fetchMock).map(([, p]) => p)).toContain("/api/v1/recommendations?date=2026-11-12");
    expect(document.title).toBe("Today, 2026-11-12 | Super Trends");
  });

  it("rejects a malformed date with the not-found screen", () => {
    mockApi({});
    renderApp("/date/yesterday");
    expect(screen.getByRole("heading", { level: 1, name: "Page not found" })).toBeInTheDocument();
  });
});

describe("Ticker (/ticker/:symbol)", () => {
  it("renders the analysis for the upper-cased symbol with the disclaimer", async () => {
    const fetchMock = mockApi({ "GET /api/v1/tickers/:symbol/analysis": buildAnalysis(), "GET /api/v1/runs": runs });
    renderApp("/ticker/aapl");
    expect(screen.getByRole("heading", { level: 1, name: "AAPL" })).toBeInTheDocument();
    expect(await screen.findByText(formatScore(68.4))).toBeInTheDocument();
    expect(calls(fetchMock).map(([, p]) => p)).toContain("/api/v1/tickers/AAPL/analysis");
    expect(disclaimer()).toHaveTextContent(FIXTURE_DISCLAIMER);
    expect(document.title).toBe("AAPL, 2026-11-13 | Super Trends");
  });

  it("names the failed request in the error title", async () => {
    mockApi({
      "GET /api/v1/tickers/:symbol/analysis": () => problemResponse({ status: 404, title: "Not Found", detail: "Unknown ticker QQQX." }),
      "GET /api/v1/runs": runs,
    });
    renderApp("/ticker/QQQX");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Could not load the analysis for QQQX");
    expect(alert).toHaveTextContent("Unknown ticker QQQX.");
  });

  it("explains an excluded ticker", async () => {
    mockApi({
      "GET /api/v1/tickers/:symbol/analysis": buildAnalysis({ status: "excluded", exclusion_reason: "insufficient_history", display_score: null }),
      "GET /api/v1/runs": runs,
    });
    renderApp("/ticker/AAPL");
    expect(await screen.findByText("Not scored for 2026-11-13")).toBeInTheDocument();
  });
});

describe("Watchlist", () => {
  it("lists the items with the count and the disclaimer", async () => {
    mockApi({ "GET /api/v1/watchlist": buildWatchlist() });
    const { user } = renderApp("/watchlist");
    expect(screen.getByRole("heading", { level: 1, name: "Watchlist" })).toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: "Manage lists" }));
    expect(await screen.findByRole("link", { name: "AAPL" })).toHaveAttribute("href", "/ticker/AAPL");
    expect(screen.getByText(`${formatInteger(2)} of ${formatInteger(100)} tickers in all lists`)).toBeInTheDocument();
    expect(disclaimer()).toBeInTheDocument();
  });

  it("shows an empty state", async () => {
    mockApi({ "GET /api/v1/watchlist": buildWatchlist({ items: [], count: 0 }) });
    renderApp("/watchlist");
    expect(await screen.findByText("Your watchlist is empty")).toBeInTheDocument();
  });

  it("shows an error state", async () => {
    mockApi({ "GET /api/v1/watchlist": () => problemResponse({ detail: "boom" }) });
    renderApp("/watchlist");
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load the watchlist");
  });
});

describe("Track record", () => {
  it("shows the screen with the full disclaimer (details in TrackRecord.test.tsx)", async () => {
    mockApi({ "GET /api/v1/track-record": buildTrackRecord() });
    renderApp("/track-record");
    expect(screen.getByRole("heading", { level: 1, name: "Track record" })).toBeInTheDocument();
    expect(await screen.findByRole("table", { name: "Past picks and outcomes" })).toBeInTheDocument();
    expect(disclaimer()).toHaveTextContent("It is not investment advice");
  });
});

describe("Runs", () => {
  it("lists runs with the short disclaimer", async () => {
    mockApi({ "GET /api/v1/runs": runs });
    renderApp("/runs");
    const table = await screen.findByRole("table", { name: "Runs" });
    expect(within(table).getByText("2026-11-13")).toBeInTheDocument();
    expect(within(table).getByText("published")).toBeInTheDocument();
    expect(disclaimer()).toHaveTextContent(DISCLAIMER_SHORT);
  });

  it("shows an empty state", async () => {
    mockApi({ "GET /api/v1/runs": buildRunList([]) });
    renderApp("/runs");
    expect(await screen.findByText("No runs yet")).toBeInTheDocument();
  });

  it("shows an error state with Retry", async () => {
    mockApi({ "GET /api/v1/runs": () => problemResponse({ detail: "boom" }) });
    renderApp("/runs");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Could not load run history");
    expect(within(alert).getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("keeps Run now enabled without a token so pressing it can prompt for one", async () => {
    mockApi({ "GET /api/v1/runs": runs });
    renderApp("/runs");
    await screen.findByRole("table", { name: "Runs" });
    expect(screen.getByRole("button", { name: "Run now" })).not.toHaveAttribute("aria-disabled");
  });
});

describe("Settings", () => {
  it("shows the about section with the config version and the short disclaimer", async () => {
    mockApi({ "GET /api/v1/config/scoring": buildConfig() });
    renderApp("/settings");
    const about = screen.getByRole("region", { name: "About" });
    expect(await within(about).findByText(/Scoring config version 3/)).toBeInTheDocument();
    expect(within(about).getByRole("region", { name: "Disclaimer" })).toHaveTextContent(DISCLAIMER_SHORT);
  });
});

describe("Not found", () => {
  it("renders the not-found ErrorState with a link to Today", () => {
    mockApi({});
    renderApp("/no/such/page");
    expect(screen.getByRole("heading", { level: 1, name: "Page not found" })).toBeInTheDocument();
    expect(screen.getByText("That address does not match a Super Trends screen.")).toBeInTheDocument();
    expect(within(screen.getByRole("main")).getByRole("link", { name: "Go to Today" })).toHaveAttribute("href", "/");
    expect(document.title).toBe("Page not found | Super Trends");
  });
});
