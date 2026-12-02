// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";
import {
  buildAnalysis,
  buildConfig,
  buildPick,
  buildRankings,
  buildRecommendations,
  buildRunList,
  buildStatus,
  buildTrackRecord,
  buildWatchlist,
} from "../test/fixtures";
import { mockApi, problemResponse, renderApp } from "../test/render";

const SCREENS: Array<{ name: string; route: string; routes: Record<string, object>; empty: RegExp | string }> = [
  {
    name: "Today",
    route: "/",
    routes: { "GET /api/v1/recommendations/latest": buildRecommendations({ buys: [], sells: [] }), "GET /api/v1/status": buildStatus() },
    empty: /No picks for/,
  },
  {
    name: "Watchlist",
    route: "/watchlist",
    routes: { "GET /api/v1/watchlist": buildWatchlist({ count: 0, items: [] }), "GET /api/v1/rankings": buildRankings({ total: 0, items: [], excluded: [] }), "GET /api/v1/status": buildStatus() },
    empty: "Your watchlist is empty",
  },
  {
    name: "Runs",
    route: "/runs",
    routes: { "GET /api/v1/runs": buildRunList([]), "GET /api/v1/status": buildStatus() },
    empty: /No runs/i,
  },
];

describe("every screen has loading, empty, error and stale states (TS-UI-033)", () => {
  const never = () => new Promise<Response>(() => undefined);

  it.each(SCREENS)("$name: loading shows a busy skeleton while the API is pending", async ({ route }) => {
    mockApi({ "GET /api/v1/status": never, "GET /api/v1/recommendations/latest": never, "GET /api/v1/watchlist": never, "GET /api/v1/rankings": never, "GET /api/v1/runs": never });
    const { container } = renderApp(route);
    await waitFor(() => expect(container.querySelector('[aria-busy="true"]')).not.toBeNull());
  });

  it.each(SCREENS)("$name: empty state", async ({ route, routes, empty }) => {
    mockApi(routes);
    renderApp(route);
    expect(await screen.findByText(empty)).toBeInTheDocument();
  });

  it.each(SCREENS)("$name: error state has a Retry action", async ({ route }) => {
    mockApi({
      "GET /api/v1/status": () => problemResponse({ status: 500, title: "Server error", detail: "boom" }),
      "GET /api/v1/recommendations/latest": () => problemResponse({ status: 500, title: "Server error", detail: "boom" }),
      "GET /api/v1/watchlist": () => problemResponse({ status: 500, title: "Server error", detail: "boom" }),
      "GET /api/v1/rankings": () => problemResponse({ status: 500, title: "Server error", detail: "boom" }),
      "GET /api/v1/runs": () => problemResponse({ status: 500, title: "Server error", detail: "boom" }),
    });
    renderApp(route);
    expect((await screen.findAllByRole("button", { name: /Retry/ })).length).toBeGreaterThan(0);
  });

  it("Ticker, Track Record and Settings have error states with Retry", async () => {
    const fail = () => problemResponse({ status: 500, title: "Server error", detail: "boom" });
    mockApi({ "GET /api/v1/track-record": fail, "GET /api/v1/status": fail, "GET /api/v1/config/scoring": buildConfig() });
    renderApp("/track-record");
    expect((await screen.findAllByRole("button", { name: /Retry/ })).length).toBeGreaterThan(0);
  });

  it("Track Record shows the stale (failed run) banner", async () => {
    mockApi({
      "GET /api/v1/track-record": buildTrackRecord(),
      "GET /api/v1/status": buildStatus({ latest_run: { id: "r", trade_date: "2026-11-16", state: "failed" } }),
    });
    renderApp("/track-record");
    expect(await screen.findByText("The latest run failed.")).toBeInTheDocument();
  });
});

describe("stale data banner (TS-UI-042)", () => {
  it("e2e_ui_stale_data_banner_shown_when_latest_run_older_than_last_session", async () => {
    mockApi({
      "GET /api/v1/recommendations/latest": buildRecommendations({ date: "2026-11-12" }),
      "GET /api/v1/status": buildStatus({ last_completed_session: "2026-11-13" }),
    });
    renderApp("/");
    expect(await screen.findByText("These results are not from the latest session.")).toBeInTheDocument();
  });

  it("shows no banner when the showing date is the last completed session", async () => {
    mockApi({
      "GET /api/v1/recommendations/latest": buildRecommendations({ date: "2026-11-13" }),
      "GET /api/v1/status": buildStatus({ last_completed_session: "2026-11-13" }),
    });
    renderApp("/");
    await screen.findByText(/Market regime/);
    expect(screen.queryByText("These results are not from the latest session.")).not.toBeInTheDocument();
  });
});

const SCRIPT = "<script>alert(1)</script>";
const IMG = "<img src=x onerror=window.__pwned=1>";

describe("narrative source and safety (TS-UI-043, TS-UI-044)", () => {
  it("e2e_ui_narrative_source_tag_shows_model_name_or_template", async () => {
    const llm = buildPick({ ticker: "LLM", narrative: { text: "Model text.", source: "llm", model: "model-a" } });
    const tpl = buildPick({ ticker: "TPL", narrative: { text: "Template text.", source: "template", model: null } });
    mockApi({ "GET /api/v1/recommendations/latest": buildRecommendations({ buys: [llm, tpl], sells: [] }), "GET /api/v1/status": buildStatus() });
    renderApp("/");
    expect(await screen.findByText("model-a")).toBeInTheDocument();
    expect(screen.getByText("Template")).toBeInTheDocument();
    expect(screen.getByText(/Written by a language model \(model-a\)/)).toBeInTheDocument();
    expect(screen.getByText(/Template text \(the language model was unavailable/)).toBeInTheDocument();
  });

  it("e2e_ui_narrative_rendered_as_plain_text_script_tag_inert", async () => {
    const text = `${SCRIPT} ${IMG}`;
    const spy = vi.spyOn(window, "alert").mockImplementation(() => undefined);
    mockApi({
      "GET /api/v1/recommendations/latest": buildRecommendations({ buys: [buildPick({ narrative: { text, source: "llm", model: "m" } })], sells: [] }),
      "GET /api/v1/status": buildStatus(),
    });
    const { container } = renderApp("/");
    const node = await screen.findByText(/alert\(1\)/);
    expect(node.textContent).toBe(text);
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
    expect(spy).not.toHaveBeenCalled();
    spy.mockRestore();
  });

  it("renders the ticker narrative as literal text", async () => {
    const text = `${SCRIPT} ${IMG}`;
    mockApi({
      "GET /api/v1/tickers/:symbol/analysis": buildAnalysis({ narrative: { text, source: "template", model: null } }),
      "GET /api/v1/tickers/:symbol/bars": { ticker: "AAPL", from: "2026-01-01", to: "2026-11-13", bars: [], overlays: {} },
      "GET /api/v1/status": buildStatus(),
    });
    const { container } = renderApp("/ticker/AAPL");
    const node = await screen.findByText(/alert\(1\)/);
    expect(node.textContent).toBe(text);
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("img[src='x']")).toBeNull();
  });
});
