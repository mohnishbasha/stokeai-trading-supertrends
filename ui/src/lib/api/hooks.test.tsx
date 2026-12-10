// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { useUiStore } from "../../store/ui";
import {
  buildAnalysis,
  buildBacktestDetail,
  buildBacktestList,
  buildTrackRecord,
  buildConfig,
  buildRankings,
  buildRecommendations,
  buildRunDetail,
  buildRunList,
  buildWatchlist,
} from "../../test/fixtures";
import { calls, jsonResponse, mockApi } from "../../test/render";
import {
  queryKeys,
  useAddWatchlistGroup,
  useAddWatchlistItem,
  useBacktest,
  useBacktests,
  useTrackRecord,
  useDeleteWatchlistGroup,
  useDeleteWatchlistItem,
  useLatestRecommendations,
  useRankings,
  useRecommendations,
  useRun,
  useRuns,
  useScoringConfig,
  useSetItemGroups,
  useTickerAnalysis,
  useTickerBars,
  useTriggerRun,
  useWatchlist,
} from "./hooks";
import { createQueryClient } from "./queryClient";

function setup() {
  const client = createQueryClient();
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return { client, wrapper };
}

describe("query hooks, one per endpoint", () => {
  it("fetches each read endpoint with its parameters", async () => {
    const fetchMock = mockApi({
      "GET /api/v1/recommendations/latest": buildRecommendations(),
      "GET /api/v1/recommendations": buildRecommendations({ date: "2026-11-12" }),
      "GET /api/v1/rankings": buildRankings(),
      "GET /api/v1/tickers/:symbol/analysis": buildAnalysis(),
      "GET /api/v1/tickers/:symbol/bars": { ticker: "AAPL", tf: "1d", from: null, to: null, bars: [], overlays: {} },
      "GET /api/v1/watchlist": buildWatchlist(),
      "GET /api/v1/runs": buildRunList(),
      "GET /api/v1/runs/:id": buildRunDetail(),
      "GET /api/v1/config/scoring": buildConfig(),
    });
    const { wrapper } = setup();
    const hooks: Array<() => { isSuccess: boolean }> = [
      () => useLatestRecommendations(),
      () => useRecommendations("2026-11-12"),
      () => useRankings({ date: "2026-11-13", limit: 25 }),
      () => useTickerAnalysis("AAPL"),
      () => useTickerBars("AAPL", { tf: "1d" }),
      () => useWatchlist(),
      () => useRuns({ limit: 10 }),
      () => useRun("run-1"),
      () => useScoringConfig(),
    ];
    for (const hook of hooks) {
      const { result } = renderHook(hook, { wrapper });
      await waitFor(() => expect(result.current.isSuccess).toBe(true));
    }
    expect(calls(fetchMock).map(([m, p]) => `${m} ${p}`)).toEqual([
      "GET /api/v1/recommendations/latest",
      "GET /api/v1/recommendations?date=2026-11-12",
      "GET /api/v1/rankings?date=2026-11-13&limit=25",
      "GET /api/v1/tickers/AAPL/analysis",
      "GET /api/v1/tickers/AAPL/bars?tf=1d",
      "GET /api/v1/watchlist",
      "GET /api/v1/runs?limit=10",
      "GET /api/v1/runs/run-1",
      "GET /api/v1/config/scoring",
    ]);
  });

  it("does not fetch the ticker analysis without a symbol", () => {
    const fetchMock = mockApi({});
    const { wrapper } = setup();
    renderHook(() => useTickerAnalysis(""), { wrapper });
    renderHook(() => useRun(null), { wrapper });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("exposes stable query keys", () => {
    expect(queryKeys.latest).toEqual(["recommendations", "latest"]);
    expect(queryKeys.recommendations("2026-11-12")).toEqual(["recommendations", "2026-11-12"]);
    expect(queryKeys.watchlist).toEqual(["watchlist"]);
  });
});

describe("mutation hooks", () => {
  it("triggers a run with the bearer token and refreshes the runs list", async () => {
    const fetchMock = mockApi({
      "GET /api/v1/runs": buildRunList(),
      "POST /api/v1/runs": () => jsonResponse({ run_id: "run-2", state: "queued", trade_date: "2026-11-16" }, 202),
    });
    useUiStore.getState().setToken("tok-run");
    const { wrapper } = setup();
    const runs = renderHook(() => useRuns({ limit: 10 }), { wrapper });
    await waitFor(() => expect(runs.result.current.isSuccess).toBe(true));
    const trigger = renderHook(() => useTriggerRun(), { wrapper });
    await act(async () => {
      await trigger.result.current.mutateAsync({ date: "2026-11-16" });
    });
    const posted = calls(fetchMock).find(([m]) => m === "POST");
    expect(posted?.[2].headers.get("authorization")).toBe("Bearer tok-run");
    expect(await posted?.[2].clone().json()).toEqual({ date: "2026-11-16" });
    await waitFor(() => expect(calls(fetchMock).filter(([m, p]) => m === "GET" && p.startsWith("/api/v1/runs"))).toHaveLength(2));
  });

  it("calls each watchlist mutation endpoint", async () => {
    const fetchMock = mockApi({
      "POST /api/v1/watchlist/groups": () => jsonResponse({ slug: "tech", name: "Tech", position: 0, symbols: [] }, 201),
      "DELETE /api/v1/watchlist/groups/:slug": () => new Response(null, { status: 204 }),
      "POST /api/v1/watchlist/items": () => jsonResponse(buildWatchlist().items[0], 201),
      "DELETE /api/v1/watchlist/items/:symbol": () => new Response(null, { status: 204 }),
      "PUT /api/v1/watchlist/items/:symbol/groups": () => jsonResponse(buildWatchlist().items[0]),
      "GET /api/v1/watchlist": buildWatchlist(),
    });
    const { wrapper } = setup();
    const addGroup = renderHook(() => useAddWatchlistGroup(), { wrapper });
    const delGroup = renderHook(() => useDeleteWatchlistGroup(), { wrapper });
    const addItem = renderHook(() => useAddWatchlistItem(), { wrapper });
    const delItem = renderHook(() => useDeleteWatchlistItem(), { wrapper });
    const setGroups = renderHook(() => useSetItemGroups(), { wrapper });
    await act(async () => {
      await addGroup.result.current.mutateAsync({ slug: "tech", name: "Tech", position: 0 });
      await delGroup.result.current.mutateAsync("tech");
      await addItem.result.current.mutateAsync({ symbol: "AAPL" });
      await delItem.result.current.mutateAsync("AAPL");
      await setGroups.result.current.mutateAsync({ symbol: "AAPL", groups: ["tech"] });
    });
    expect(calls(fetchMock).map(([m, p]) => `${m} ${p}`)).toEqual([
      "POST /api/v1/watchlist/groups",
      "DELETE /api/v1/watchlist/groups/tech",
      "POST /api/v1/watchlist/items",
      "DELETE /api/v1/watchlist/items/AAPL",
      "PUT /api/v1/watchlist/items/AAPL/groups",
    ]);
  });
});

describe("track record hooks", () => {
  it("fetches the track record and backtests with their parameters", async () => {
    const fetchMock = mockApi({
      "GET /api/v1/track-record": buildTrackRecord(),
      "GET /api/v1/backtests": buildBacktestList(),
      "GET /api/v1/backtests/:id": buildBacktestDetail(),
    });
    const { wrapper } = setup();
    const hooks: Array<() => { isSuccess: boolean }> = [
      () => useTrackRecord({ side: "buy", limit: 25, offset: 50 }),
      () => useBacktests(),
      () => useBacktest("B1"),
    ];
    for (const hook of hooks) {
      const { result } = renderHook(hook, { wrapper });
      await waitFor(() => expect(result.current.isSuccess).toBe(true));
    }
    expect(calls(fetchMock).map(([m, p]) => `${m} ${p}`)).toEqual([
      "GET /api/v1/track-record?side=buy&limit=25&offset=50",
      "GET /api/v1/backtests",
      "GET /api/v1/backtests/B1",
    ]);
    expect(queryKeys.trackRecord({ limit: 1 })).toEqual(["track-record", { limit: 1 }]);
  });

  it("does not fetch a backtest without an id", () => {
    const fetchMock = mockApi({});
    const { wrapper } = setup();
    const { result } = renderHook(() => useBacktest(null), { wrapper });
    expect(result.current.fetchStatus).toBe("idle");
    expect(calls(fetchMock)).toEqual([]);
  });
});
