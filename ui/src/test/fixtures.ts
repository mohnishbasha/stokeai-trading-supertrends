// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type {
  AnalysisResponse,
  ConfigResponse,
  Pick,
  RankingItem,
  RankingsResponse,
  RecommendationsResponse,
  RunDetail,
  RunListItem,
  RunListResponse,
  WatchlistItem,
  WatchlistResponse,
} from "../lib/api/types";

/**
 * Builders for API payloads. Each returns a complete, schema-valid object; pass a
 * partial to override fields. Values are synthetic and never vendor data.
 */
export const FIXTURE_DATE = "2026-11-13";
export const FIXTURE_DISCLAIMER = "Fixture disclaimer: not investment advice.";

export function buildPick(overrides: Partial<Pick> = {}): Pick {
  return {
    recommendation_id: "rec-1",
    side: "buy",
    rank: 1,
    ticker: "AAA",
    display_score: 82,
    band: "strong_buy",
    confidence: 0.74,
    supertrend: { dir_d: 1, dir_w: 1, bars_since_flip: 6, line: 101.5, distance_atr: 1.2 },
    invalidation: { level: 99.8, rule: "daily close below the Supertrend line" },
    top_factors: [{ id: "trend", contribution: 12.5 }],
    ribbon: "UUUUUUDDUUUU",
    flags: [],
    ...overrides,
  };
}

export function buildRecommendations(overrides: Partial<RecommendationsResponse> = {}): RecommendationsResponse {
  return {
    date: FIXTURE_DATE,
    run_id: "run-1",
    published_at: "2026-11-13T22:34:00Z",
    market_regime: "risk_on",
    config: { version: 3, hash: "sha256:abc1234" },
    buys: [buildPick(), buildPick({ recommendation_id: "rec-2", rank: 2, ticker: "BBB", display_score: 77 })],
    sells: [buildPick({ recommendation_id: "rec-3", side: "sell", rank: 1, ticker: "ZZZ", display_score: 21, band: "strong_sell" })],
    also_qualified: [],
    nearest_miss: {},
    excluded: [],
    summary: { tickers_total: 40, tickers_scored: 38, tickers_excluded: 2, narrative_llm: 0, narrative_template: 3 },
    superseded_runs: [],
    disclaimer: FIXTURE_DISCLAIMER,
    ...overrides,
  };
}

export function buildRankingItem(overrides: Partial<RankingItem> = {}): RankingItem {
  return {
    rank: 1,
    ticker: "AAA",
    display_score: 82,
    band: "strong_buy",
    confidence: 0.74,
    composite: 0.64,
    regime: "trend",
    st_dir_d: 1,
    st_dir_w: 1,
    bars_since_flip: 6,
    candidate: "buy",
    flags: [],
    groups: [],
    picked: "buy",
    ribbon: "UUUUUUDDUUUU",
    ...overrides,
  };
}

export function buildRankings(overrides: Partial<RankingsResponse> = {}): RankingsResponse {
  return {
    date: FIXTURE_DATE,
    run_id: "run-1",
    total: 1,
    limit: 50,
    offset: 0,
    items: [buildRankingItem()],
    excluded: [],
    disclaimer: FIXTURE_DISCLAIMER,
    ...overrides,
  };
}

export function buildAnalysis(overrides: Partial<AnalysisResponse> = {}): AnalysisResponse {
  return {
    ticker: "AAPL",
    name: "Example Corp",
    date: FIXTURE_DATE,
    run_id: "run-1",
    market_regime: "risk_on",
    config: { version: 3, hash: "sha256:abc1234" },
    status: "scored",
    exclusion_reason: null,
    data_quality: "ok",
    display_score: 68.4,
    band: "buy",
    confidence: 0.61,
    composite: 0.37,
    regime: "trend",
    candidate: "buy",
    thresholds: { buy: 65, sell: 35 },
    factors: [],
    adjustments: [],
    flags: [],
    event_risk: false,
    days_to_earnings: null,
    fundamentals: null,
    supertrend: { dir_d: 1, dir_w: 1, bars_since_flip: 4, line: 180.2, distance_atr: 0.8 },
    ripster: {},
    expected_1d_move: 1.4,
    ribbon: "UUUUUUDDUUUU",
    picked: null,
    narrative: null,
    disclaimer: FIXTURE_DISCLAIMER,
    ...overrides,
  };
}

export function buildWatchlistItem(overrides: Partial<WatchlistItem> = {}): WatchlistItem {
  return {
    symbol: "AAPL",
    name: "Example Corp",
    type: "stock",
    groups: [],
    added_at: "2026-11-01T12:00:00Z",
    resolution: "resolved",
    resolution_reason: null,
    scored: true,
    ...overrides,
  };
}

export function buildWatchlist(overrides: Partial<WatchlistResponse> = {}): WatchlistResponse {
  return {
    id: 1,
    name: "Default",
    count: 2,
    max: 100,
    groups: [],
    items: [buildWatchlistItem(), buildWatchlistItem({ symbol: "MSFT", name: "Sample Inc" })],
    benchmarks: ["SPY"],
    ...overrides,
  };
}

export function buildRun(overrides: Partial<RunListItem> = {}): RunListItem {
  return {
    id: "run-1",
    trade_date: FIXTURE_DATE,
    state: "published",
    trigger: "schedule",
    created_at: "2026-11-13T22:30:00Z",
    finished_at: "2026-11-13T22:34:00Z",
    published_at: "2026-11-13T22:34:00Z",
    superseded_by: null,
    error_code: null,
    picks: { buy: 2, sell: 1 },
    duration_seconds: 240,
    ...overrides,
  };
}

export function buildRunList(items: RunListItem[] = [buildRun()], nextBefore: string | null = null): RunListResponse {
  return { items, next_before: nextBefore };
}

export function buildRunDetail(overrides: Partial<RunDetail> = {}): RunDetail {
  return {
    id: "run-1",
    trade_date: FIXTURE_DATE,
    state: "published",
    trigger: "schedule",
    config_hash: "sha256:abc1234",
    code_version: "0.0.0",
    market_regime: "risk_on",
    created_at: "2026-11-13T22:30:00Z",
    started_at: "2026-11-13T22:30:01Z",
    finished_at: "2026-11-13T22:34:00Z",
    published_at: "2026-11-13T22:34:00Z",
    superseded_by: null,
    error_code: null,
    error_detail: null,
    summary: {},
    transitions: [],
    ...overrides,
  };
}

export function buildConfig(overrides: Partial<ConfigResponse> = {}): ConfigResponse {
  return { version: 3, hash: "sha256:abc1234", document: {}, loaded_at: "2026-11-13T00:00:00Z", ...overrides };
}

export type Problem = {
  type: string;
  title: string;
  status: number;
  detail: string;
  instance: string;
  request_id: string;
};

export function buildProblem(overrides: Partial<Problem> = {}): Problem {
  return {
    type: "urn:supertrends:problem:internal",
    title: "Internal Server Error",
    status: 500,
    detail: "The ranking store is unavailable.",
    instance: "/api/v1/recommendations/latest",
    request_id: "req-500-abc",
    ...overrides,
  };
}
