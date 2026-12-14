// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import type { paths } from "../../api/schema";
import { api, unwrap } from "./client";
import type { Schemas } from "./types";

/** TanStack Query hooks, one per API endpoint. Keys live in `queryKeys`. */
type Query<P extends keyof paths> = paths[P] extends {
  get: { parameters: { query?: infer Q } };
}
  ? NonNullable<Q>
  : never;
export type RankingsParams = Query<"/api/v1/rankings">;
export type BarsParams = Query<"/api/v1/tickers/{symbol}/bars">;
export type HistoryParams = Query<"/api/v1/tickers/{symbol}/history">;
export type RunsParams = Query<"/api/v1/runs">;
export type TrackRecordParams = Query<"/api/v1/track-record">;
export type TradesParams = Query<"/api/v1/trades">;
export type JournalParams = Query<"/api/v1/trades/journal">;

export const queryKeys = {
  latest: ["recommendations", "latest"] as const,
  recommendations: (date: string) => ["recommendations", date] as const,
  rankings: (params: RankingsParams) => ["rankings", params] as const,
  analysis: (symbol: string, date?: string) =>
    ["ticker", symbol, "analysis", date ?? "latest"] as const,
  bars: (symbol: string, params: BarsParams) =>
    ["ticker", symbol, "bars", params] as const,
  history: (symbol: string, params: HistoryParams) =>
    ["ticker", symbol, "history", params] as const,
  watchlist: ["watchlist"] as const,
  status: ["status"] as const,
  runs: (params: RunsParams) => ["runs", "list", params] as const,
  run: (id: string) => ["runs", "detail", id] as const,
  config: ["config", "scoring"] as const,
  trackRecord: (params: TrackRecordParams) => ["track-record", params] as const,
  backtests: ["backtests", "list"] as const,
  backtest: (id: string) => ["backtests", "detail", id] as const,
  backtestRules: (id: string) => ["backtests", "rules", id] as const,
  trades: (params: TradesParams) => ["trades", "list", params] as const,
  tradesSummary: ["trades", "summary"] as const,
  activeTrades: ["trades", "active"] as const,
  tradeJournal: (params: JournalParams) =>
    ["trades", "journal", params] as const,
  tradingStatus: ["trading", "status"] as const,
  runReviews: (id: string) => ["reviews", "run", id] as const,
  tickerReview: (symbol: string) => ["reviews", "ticker", symbol] as const,
  scoringReview: ["reviews", "scoring"] as const,
};

const keep = { placeholderData: keepPreviousData } as const;

export function useLatestRecommendations() {
  return useQuery({
    queryKey: queryKeys.latest,
    queryFn: () => unwrap(api.GET("/api/v1/recommendations/latest")),
    ...keep,
  });
}

export function useRecommendations(date: string) {
  return useQuery({
    queryKey: queryKeys.recommendations(date),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/recommendations", { params: { query: { date } } }),
      ),
    enabled: date !== "",
    ...keep,
  });
}

export function useRankings(params: RankingsParams = {}) {
  return useQuery({
    queryKey: queryKeys.rankings(params),
    queryFn: () =>
      unwrap(api.GET("/api/v1/rankings", { params: { query: params } })),
    ...keep,
  });
}

export function useTickerAnalysis(symbol: string, date?: string) {
  return useQuery({
    queryKey: queryKeys.analysis(symbol, date),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/tickers/{symbol}/analysis", {
          params: {
            path: { symbol },
            query: date === undefined ? {} : { date },
          },
        }),
      ),
    enabled: symbol !== "",
    ...keep,
  });
}

export function useTickerBars(symbol: string, params: BarsParams = {}) {
  return useQuery({
    queryKey: queryKeys.bars(symbol, params),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/tickers/{symbol}/bars", {
          params: { path: { symbol }, query: params },
        }),
      ),
    enabled: symbol !== "",
    ...keep,
  });
}

export function useTickerHistory(symbol: string, params: HistoryParams = {}) {
  return useQuery({
    queryKey: queryKeys.history(symbol, params),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/tickers/{symbol}/history", {
          params: { path: { symbol }, query: params },
        }),
      ),
    enabled: symbol !== "",
    ...keep,
  });
}

export function useWatchlist() {
  return useQuery({
    queryKey: queryKeys.watchlist,
    queryFn: () => unwrap(api.GET("/api/v1/watchlist")),
    ...keep,
  });
}

export function useStatus() {
  return useQuery({
    queryKey: queryKeys.status,
    queryFn: () => unwrap(api.GET("/api/v1/status")),
    ...keep,
  });
}

export function useRuns(params: RunsParams = {}) {
  return useQuery({
    queryKey: queryKeys.runs(params),
    queryFn: () =>
      unwrap(api.GET("/api/v1/runs", { params: { query: params } })),
    ...keep,
  });
}

export function useRun(id: string | null) {
  return useQuery({
    queryKey: queryKeys.run(id ?? ""),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/runs/{run_id}", {
          params: { path: { run_id: id ?? "" } },
        }),
      ),
    enabled: id !== null && id !== "",
  });
}

export function useScoringConfig() {
  return useQuery({
    queryKey: queryKeys.config,
    queryFn: () => unwrap(api.GET("/api/v1/config/scoring")),
  });
}

export function useTrackRecord(params: TrackRecordParams = {}) {
  return useQuery({
    queryKey: queryKeys.trackRecord(params),
    queryFn: () =>
      unwrap(api.GET("/api/v1/track-record", { params: { query: params } })),
    ...keep,
  });
}

export function useBacktests() {
  return useQuery({
    queryKey: queryKeys.backtests,
    queryFn: () => unwrap(api.GET("/api/v1/backtests")),
  });
}

export function useBacktest(id: string | null) {
  return useQuery({
    queryKey: queryKeys.backtest(id ?? ""),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/backtests/{id}", {
          params: { path: { id: id ?? "" } },
        }),
      ),
    enabled: id !== null && id !== "",
  });
}

export function useBacktestRules(id: string | null) {
  return useQuery({
    queryKey: queryKeys.backtestRules(id ?? ""),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/backtests/{id}/rules", {
          params: { path: { id: id ?? "" } },
        }),
      ),
    enabled: id !== null && id !== "",
  });
}

export function useTriggerRun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Schemas["RunTriggerRequest"] = {}) =>
      unwrap(api.POST("/api/v1/runs", { body })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["runs"] }),
  });
}

function useWatchlistMutation<V, R>(fn: (vars: V) => Promise<R>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.watchlist }),
  });
}

export function useAddWatchlistGroup() {
  return useWatchlistMutation((body: Schemas["CreateGroupRequest"]) =>
    unwrap(api.POST("/api/v1/watchlist/groups", { body })),
  );
}

export function useDeleteWatchlistGroup() {
  return useWatchlistMutation((slug: string) =>
    unwrap(
      api.DELETE("/api/v1/watchlist/groups/{slug}", {
        params: { path: { slug } },
      }),
    ),
  );
}

export function useSeedWatchlist() {
  return useWatchlistMutation<undefined, Schemas["WatchlistResponse"]>(() =>
    unwrap(api.POST("/api/v1/watchlist/seed")),
  );
}

export function useAddWatchlistItem() {
  return useWatchlistMutation((body: Schemas["AddItemRequest"]) =>
    unwrap(api.POST("/api/v1/watchlist/items", { body })),
  );
}

export function useDeleteWatchlistItem() {
  return useWatchlistMutation((symbol: string) =>
    unwrap(
      api.DELETE("/api/v1/watchlist/items/{symbol}", {
        params: { path: { symbol } },
      }),
    ),
  );
}

export function useSetItemGroups() {
  return useWatchlistMutation(
    ({ symbol, groups }: { symbol: string; groups: string[] }) =>
      unwrap(
        api.PUT("/api/v1/watchlist/items/{symbol}/groups", {
          params: { path: { symbol } },
          body: { groups },
        }),
      ),
  );
}

/** Simulated paper trades (ADR-136). Read only; the UI never places an order or sees a key. */
export function useTrades(params: TradesParams = {}) {
  return useQuery({
    queryKey: queryKeys.trades(params),
    queryFn: () =>
      unwrap(api.GET("/api/v1/trades", { params: { query: params } })),
    ...keep,
  });
}

export function useTradesSummary() {
  return useQuery({
    queryKey: queryKeys.tradesSummary,
    queryFn: () => unwrap(api.GET("/api/v1/trades/summary")),
  });
}

export function useTradingStatus() {
  return useQuery({
    queryKey: queryKeys.tradingStatus,
    queryFn: () => unwrap(api.GET("/api/v1/trading/status")),
  });
}

/** Open paper trades and the exit the next daily run sends for each (FR-1523, FR-1524). */
export function useActiveTrades() {
  return useQuery({
    queryKey: queryKeys.activeTrades,
    queryFn: () => unwrap(api.GET("/api/v1/trades/active")),
  });
}

/** Journal of executed (filled) paper trades, newest fill first (FR-1522). */
export function useTradeJournal(params: JournalParams = {}) {
  return useQuery({
    queryKey: queryKeys.tradeJournal(params),
    queryFn: () =>
      unwrap(api.GET("/api/v1/trades/journal", { params: { query: params } })),
    ...keep,
  });
}

/** Advisory model reviews (ADR-138). Read only; they never change scores, picks or orders. */
export function useRunReviews(id: string) {
  return useQuery({
    queryKey: queryKeys.runReviews(id),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/reviews/runs/{run_id}", {
          params: { path: { run_id: id } },
        }),
      ),
  });
}

export function useTickerReview(symbol: string) {
  return useQuery({
    queryKey: queryKeys.tickerReview(symbol),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/reviews/tickers/{symbol}", {
          params: { path: { symbol } },
        }),
      ),
  });
}

export function useScoringReview() {
  return useQuery({
    queryKey: queryKeys.scoringReview,
    queryFn: () => unwrap(api.GET("/api/v1/reviews/scoring")),
  });
}
