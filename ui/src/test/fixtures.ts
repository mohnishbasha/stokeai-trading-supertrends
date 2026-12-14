// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type {
  PickReview,
  SignalsResponse,
  SignalWidget,
  RunReviewsResponse,
  ScoringReviewResponse,
  TickerReviewResponse,
  AnalysisResponse,
  TickerHistoryResponse,
  ConfigResponse,
  Pick,
  RankingItem,
  RankingsResponse,
  RecommendationsResponse,
  RunDetail,
  RunListItem,
  RunListResponse,
  StatusResponse,
  WatchlistItem,
  WatchlistResponse,
  BacktestDetailResponse,
  BacktestRulesResponse,
  BacktestListResponse,
  TrackRecordDistribution,
  TrackRecordPick,
  TrackRecordResponse,
  TrackRecordStat,
  PaperTrade,
  TradeListResponse,
  TradeSummaryResponse,
  TradingStatusResponse,
  ActiveTrade,
  ActiveTradesResponse,
  JournalEntry,
  JournalResponse,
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
    supertrend: {
      dir_d: 1,
      dir_w: 1,
      bars_since_flip: 6,
      line: 101.5,
      distance_atr: 1.2,
    },
    invalidation: {
      level: 99.8,
      rule: "daily close below the Supertrend line",
    },
    top_factors: [{ id: "trend", contribution: 12.5 }],
    ribbon: "UUUUUUDDUUUU",
    flags: [],
    event_risk: false,
    ...overrides,
  };
}

export function buildRecommendations(
  overrides: Partial<RecommendationsResponse> = {},
): RecommendationsResponse {
  return {
    date: FIXTURE_DATE,
    run_id: "run-1",
    published_at: "2026-11-13T22:34:00Z",
    market_regime: "risk_on",
    config: { version: 3, hash: "sha256:abc1234" },
    buys: [
      buildPick(),
      buildPick({
        recommendation_id: "rec-2",
        rank: 2,
        ticker: "BBB",
        display_score: 77,
      }),
    ],
    sells: [
      buildPick({
        recommendation_id: "rec-3",
        side: "sell",
        rank: 1,
        ticker: "ZZZ",
        display_score: 21,
        band: "strong_sell",
      }),
    ],
    also_qualified: [],
    nearest_miss: {},
    excluded: [],
    summary: {
      tickers_total: 40,
      tickers_scored: 38,
      tickers_excluded: 2,
      narrative_llm: 0,
      narrative_template: 3,
    },
    superseded_runs: [],
    disclaimer: FIXTURE_DISCLAIMER,
    ...overrides,
  };
}

export function buildRankingItem(
  overrides: Partial<RankingItem> = {},
): RankingItem {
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

export function buildRankings(
  overrides: Partial<RankingsResponse> = {},
): RankingsResponse {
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

export function buildHistory(
  overrides: Partial<TickerHistoryResponse> = {},
): TickerHistoryResponse {
  return {
    ticker: "AAPL",
    scores: [
      {
        date: "2026-11-13",
        run_id: "run-2",
        display_score: 78.4,
        band: "Buy",
        confidence: 71,
        regime: "trending",
        status: "scored",
      },
      {
        date: "2026-11-12",
        run_id: "run-1",
        display_score: 66,
        band: "Buy",
        confidence: 64,
        regime: "trending",
        status: "scored",
      },
    ],
    picks: [
      {
        date: "2026-11-13",
        side: "buy",
        rank: 1,
        recommendation_id: "rec-1",
        entry_price: null,
        outcomes: { "1": null, "5": null, "10": null, "20": null },
      },
    ],
    disclaimer: FIXTURE_DISCLAIMER,
    ...overrides,
  };
}

export function buildAnalysis(
  overrides: Partial<AnalysisResponse> = {},
): AnalysisResponse {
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
    supertrend: {
      dir_d: 1,
      dir_w: 1,
      bars_since_flip: 4,
      line: 180.2,
      distance_atr: 0.8,
    },
    ripster: {},
    expected_1d_move: 1.4,
    ribbon: "UUUUUUDDUUUU",
    picked: null,
    narrative: null,
    disclaimer: FIXTURE_DISCLAIMER,
    ...overrides,
  };
}

export function buildWatchlistItem(
  overrides: Partial<WatchlistItem> = {},
): WatchlistItem {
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

export function buildWatchlist(
  overrides: Partial<WatchlistResponse> = {},
): WatchlistResponse {
  return {
    id: 1,
    name: "Default",
    count: 2,
    max: 100,
    groups: [],
    items: [
      buildWatchlistItem(),
      buildWatchlistItem({ symbol: "MSFT", name: "Sample Inc" }),
    ],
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

export function buildStatus(
  overrides: Partial<StatusResponse> = {},
): StatusResponse {
  return {
    version: "0.1.0",
    commit: "abc1234",
    env: "test",
    demo: false,
    license: {
      notice: "Noncommercial use only.",
      source_url: "https://example.invalid/license",
      spdx: "PolyForm-Noncommercial-1.0.0",
    },
    scoring: { version: 3, hash: "sha256:abc1234" },
    last_completed_session: FIXTURE_DATE,
    next_scheduled_run: "2026-11-16T22:30:00Z",
    active_run: null,
    latest_run: {
      id: "run-1",
      state: "published",
      trade_date: FIXTURE_DATE,
      published_at: "2026-11-13T22:34:00Z",
    },
    data_freshness: {
      latest_bar_date: FIXTURE_DATE,
      seconds_since_session_close: 3600,
      stale_tickers: 0,
    },
    providers: {
      market: { name: "fixture", status: "ok" },
      fundamentals: { name: "fixture", status: "ok" },
    },
    llm: { provider: "none", model: null, status: "unconfigured" },
    ...overrides,
  };
}

export function buildRunList(
  items: RunListItem[] = [buildRun()],
  nextBefore: string | null = null,
): RunListResponse {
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

export function buildConfig(
  overrides: Partial<ConfigResponse> = {},
): ConfigResponse {
  return {
    version: 3,
    hash: "sha256:abc1234",
    document: {},
    loaded_at: "2026-11-13T00:00:00Z",
    ...overrides,
  };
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

export function buildTrackRecordStat(
  overrides: Partial<TrackRecordStat> = {},
): TrackRecordStat {
  return {
    side: "buy",
    horizon_days: 5,
    band: null,
    n: 150,
    hit_rate: 0.54,
    mean_excess_pct: 0.4,
    median_excess_pct: 0.2,
    small_sample: false,
    worst: {
      ticker: "ABC",
      date: "2026-03-09",
      excess_pct: -14.2,
      recommendation_id: "rec-worst",
    },
    ...overrides,
  };
}

export function buildTrackRecordPick(
  overrides: Partial<TrackRecordPick> = {},
): TrackRecordPick {
  return {
    recommendation_id: "rec-1",
    date: "2026-11-04",
    ticker: "GHI",
    side: "buy",
    rank: 1,
    band: "Strong Buy",
    display_score: 83.5,
    confidence: 77,
    config_hash: "sha256:abc1234567890def",
    entry_price: 220,
    entry_date: "2026-11-05",
    outcomes: {
      "1": { pick_pct: 2.2, benchmark_pct: 1, excess_pct: 1.2 },
      "5": { pick_pct: 4, benchmark_pct: 0.6, excess_pct: 3.4 },
      "10": null,
      "20": null,
    },
    ...overrides,
  };
}

export function buildDistribution(
  overrides: Partial<TrackRecordDistribution> = {},
): TrackRecordDistribution {
  const edges = [-10, -5, 0, 5, 10];
  const counts = [1, 4, 9, 6, 2, 1];
  const bins = counts.map((count, i) => ({
    from_pct: i === 0 ? null : (edges[i - 1] ?? null),
    to_pct: edges[i] ?? null,
    count,
  }));
  return { side: "buy", horizon_days: 5, bins, ...overrides };
}

/** A track record with one winning and one losing buy, and a losing sell. */
export function buildTrackRecord(
  overrides: Partial<TrackRecordResponse> = {},
): TrackRecordResponse {
  const picks = [
    buildTrackRecordPick({
      recommendation_id: "rec-win",
      ticker: "GHI",
      date: "2026-11-06",
    }),
    buildTrackRecordPick({
      recommendation_id: "rec-loss",
      ticker: "ABC",
      date: "2026-11-05",
      band: "Buy",
      display_score: 72.1,
      outcomes: {
        "1": { pick_pct: -2.1, benchmark_pct: 0, excess_pct: -2.1 },
        "5": { pick_pct: -4.8, benchmark_pct: 0, excess_pct: -4.8 },
        "10": null,
        "20": null,
      },
    }),
    buildTrackRecordPick({
      recommendation_id: "rec-sell-loss",
      ticker: "DEF",
      date: "2026-11-04",
      side: "sell",
      band: "Sell",
      display_score: 31,
      outcomes: {
        "1": { pick_pct: 0.5, benchmark_pct: 0, excess_pct: 0.5 },
        "5": { pick_pct: 1, benchmark_pct: 0, excess_pct: 1 },
        "10": null,
        "20": null,
      },
    }),
  ];
  const stats: TrackRecordStat[] = [];
  for (const horizon_days of [1, 5, 10, 20]) {
    stats.push(buildTrackRecordStat({ side: "buy", horizon_days }));
    stats.push(
      buildTrackRecordStat({
        side: "sell",
        horizon_days,
        n: 12,
        small_sample: true,
        hit_rate: 0.4,
        mean_excess_pct: -0.1,
        median_excess_pct: -0.3,
        worst: {
          ticker: "XYZ",
          date: "2026-05-20",
          excess_pct: 11,
          recommendation_id: "rec-xyz",
        },
      }),
    );
    stats.push(
      buildTrackRecordStat({
        side: "buy",
        horizon_days,
        band: "Strong Buy",
        n: 31,
      }),
    );
    stats.push(
      buildTrackRecordStat({ side: "buy", horizon_days, band: "Buy", n: 119 }),
    );
    stats.push(
      buildTrackRecordStat({
        side: "sell",
        horizon_days,
        band: "Sell",
        n: 12,
        small_sample: true,
      }),
    );
  }
  return {
    benchmark: "SPY",
    disclaimer: FIXTURE_DISCLAIMER,
    distributions: [1, 5, 10, 20].flatMap((horizon_days) => [
      buildDistribution({ side: "buy", horizon_days }),
      buildDistribution({ side: "sell", horizon_days }),
    ]),
    filters: {},
    limit: 25,
    offset: 0,
    picks,
    picks_total: picks.length,
    stats,
    ...overrides,
  };
}

export function buildBacktestList(
  overrides: Partial<BacktestListResponse> = {},
): BacktestListResponse {
  return {
    hypothetical: true,
    label: "Hypothetical: backtested, not real trading.",
    disclaimer: FIXTURE_DISCLAIMER,
    items: [
      {
        id: "01BACKTEST0000000000000001",
        from_date: "2025-01-02",
        to_date: "2026-11-13",
        state: "completed",
        tickers: 20,
        config_hash: "sha256:abc1234567890def",
        created_at: "2026-11-14T10:00:00Z",
        finished_at: "2026-11-14T10:02:00Z",
      },
    ],
    ...overrides,
  };
}

export function buildBacktestDetail(
  overrides: Partial<BacktestDetailResponse> = {},
): BacktestDetailResponse {
  return {
    hypothetical: true,
    label: "Hypothetical: backtested, not real trading.",
    disclaimer: FIXTURE_DISCLAIMER,
    id: "01BACKTEST0000000000000001",
    state: "completed",
    from_date: "2025-01-02",
    to_date: "2026-11-13",
    picks_count: 240,
    config: { version: 3, hash: "sha256:abc1234567890def" },
    stats: [
      buildTrackRecordStat({
        side: "buy",
        horizon_days: 5,
        n: 240,
        mean_excess_pct: 0.6,
      }),
      buildTrackRecordStat({
        side: "sell",
        horizon_days: 5,
        n: 14,
        small_sample: true,
      }),
      buildTrackRecordStat({
        side: "buy",
        horizon_days: 5,
        band: "Buy",
        n: 200,
      }),
    ],
    equity_curve: [
      { date: "2025-01-02", strategy: 100, benchmark: 100 },
      { date: "2025-06-02", strategy: 104.5, benchmark: 102 },
      { date: "2026-11-13", strategy: 112.25, benchmark: 108.5 },
    ],
    ...overrides,
  };
}

export function buildBacktestRules(overrides: Partial<BacktestRulesResponse> = {}): BacktestRulesResponse {
  const row = {
    entry_rule: "Baseline: every buy pick",
    exit_rule: "Exit on a close below the Supertrend line",
    trades: 16,
    win_rate: 0.375,
    avg_r: 0.23,
    expectancy_pct: 0.22,
    profit_factor: 1.07,
    total_return_pct: 0.35,
    cagr_pct: 0.79,
    max_drawdown_pct: -2.12,
    avg_hold_sessions: 26.4,
    stopped_at_loss_pct: 62.5,
    mfe_captured: 0.12,
    avg_entry_distance_atr: 3.02,
    open_at_end: 1,
    deferred_fills: 0,
    skipped: {},
  };
  return {
    hypothetical: true,
    label: "Entry and exit rules backtest (hypothetical)",
    disclaimer: FIXTURE_DISCLAIMER,
    id: "01BACKTEST0000000000000001",
    from_date: "2025-01-02",
    to_date: "2026-11-13",
    signals: 230,
    rules_version: 1,
    rules_hash: "sha256:rules0000",
    variants: [
      { ...row, variant: "E0X0", entry: "E0", exit: "X0", baseline: true },
      {
        ...row,
        variant: "E1X1",
        entry: "E1",
        exit: "X1",
        entry_rule: "Fresh flip",
        baseline: false,
        trades: 0,
        win_rate: null,
        avg_r: null,
        profit_factor: null,
        mfe_captured: null,
        skipped: { not_fresh_flip: 230 },
      },
    ],
    ...overrides,
  };
}

export const FIXTURE_PAPER_NOTICE =
  "Simulated paper trades on an Alpaca paper account. No real money is involved.";

export function buildPaperTrade(
  overrides: Partial<PaperTrade> = {},
): PaperTrade {
  return {
    id: 1,
    run_id: "run-1",
    recommendation_id: "rec-1",
    trade_date: FIXTURE_DATE,
    symbol: "ABC",
    side: "buy",
    status: "closed",
    alpaca_status: "filled",
    skip_reason: null,
    client_ref: "st-20261113-ABC-buy-entry",
    shares: 20,
    notional_usd: 2000,
    reference_price: 100,
    limit_price: 103,
    stop_price: 94,
    invalidation_level: 96,
    atr: 2,
    submitted_at: "2026-11-13T22:40:00Z",
    filled_at: "2026-11-16T14:30:00Z",
    filled_shares: 20,
    filled_avg_price: 100.5,
    exit_due_date: "2026-11-20",
    exit_reason: "time",
    exit_at: "2026-11-20T14:30:00Z",
    exit_price: 104.5,
    realized_pl: 80,
    last_price: null,
    unrealized_pl: null,
    ...overrides,
  };
}

export function buildTradeList(
  items: PaperTrade[] = [buildPaperTrade()],
  overrides: Partial<TradeListResponse> = {},
): TradeListResponse {
  return {
    filters: { run_date: null, status: null, symbol: null },
    items,
    total: items.length,
    limit: 50,
    offset: 0,
    paper_notice: FIXTURE_PAPER_NOTICE,
    disclaimer: FIXTURE_DISCLAIMER,
    ...overrides,
  };
}

export function buildTradeSummary(
  overrides: Partial<TradeSummaryResponse> = {},
): TradeSummaryResponse {
  return {
    stats: {
      n: 3,
      small_sample: true,
      realized_pl: 80,
      win_rate: 2 / 3,
      avg_win: 65,
      avg_loss: -50,
      expectancy: 26.67,
      max_drawdown: 50,
      wins: 2,
      losses: 1,
    },
    unrealized_pl: 12.5,
    open_positions: 1,
    exits_by_reason: { time: 2, stop: 1 },
    track_record: { horizon_days: 5, n: 1, hit_rate: 1, small_sample: true },
    paper_notice: FIXTURE_PAPER_NOTICE,
    disclaimer: FIXTURE_DISCLAIMER,
    ...overrides,
  };
}

export function buildTradingStatus(
  overrides: Partial<TradingStatusResponse> = {},
): TradingStatusResponse {
  return {
    gate: "off",
    enabled: false,
    key_configured: false,
    paper_only: true,
    base_url: "https://paper-api.alpaca.markets",
    rules: {
      sizing: "risk",
      risk_per_trade_pct: 0.5,
      max_position_pct: 10,
      notional_per_pick_usd: 1000,
      catastrophic_stop_atr: 1,
      max_gap_atr: 1.5,
      max_hold_sessions: 5,
      max_open_positions: 10,
      max_daily_new_positions: 3,
      max_drawdown_pct: 15,
      allow_short: false,
      trail_stop: false,
    },
    breaker: {
      tripped: false,
      peak_equity: null,
      equity: null,
      drawdown_pct: null,
      limit_pct: 15,
    },
    last_sync_at: null,
    last_error: null,
    last_error_at: null,
    paper_notice: FIXTURE_PAPER_NOTICE,
    disclaimer: FIXTURE_DISCLAIMER,
    ...overrides,
  };
}

export function buildActiveTrade(
  overrides: Partial<ActiveTrade> = {},
): ActiveTrade {
  return {
    trade: buildPaperTrade({
      status: "filled",
      exit_reason: null,
      exit_at: null,
      exit_price: null,
      realized_pl: null,
      last_price: 104,
      unrealized_pl: 70,
    }),
    exit_signal: null,
    exit_sent: false,
    last_close: 104,
    supertrend_line: 98,
    sessions_held: 3,
    stop_distance_pct: 9.62,
    line_distance_pct: 5.77,
    current_stop: 94,
    ...overrides,
  };
}

export function buildActiveTrades(
  items: ActiveTrade[] = [buildActiveTrade()],
  overrides: Partial<ActiveTradesResponse> = {},
): ActiveTradesResponse {
  return {
    as_of: FIXTURE_DATE,
    items,
    paper_notice: FIXTURE_PAPER_NOTICE,
    disclaimer: FIXTURE_DISCLAIMER,
    ...overrides,
  };
}

export function buildJournalEntry(
  overrides: Partial<JournalEntry> = {},
): JournalEntry {
  return {
    trade: buildPaperTrade(),
    pick_rank: 2,
    pick_score: 80,
    pick_confidence: 70,
    pick_band: "High",
    risk_per_share: 6.5,
    initial_risk_usd: 130,
    slippage: 0.5,
    r_multiple: 0.62,
    return_pct: 3.98,
    sessions_held: 4,
    fill_in_regular_hours: true,
    exit_in_regular_hours: true,
    current_stop: 94,
    events: [
      {
        kind: "intent",
        at: "2026-11-13T22:39:00Z",
        detail: { shares: 20, limit_price: 103 },
      },
      {
        kind: "submitted",
        at: "2026-11-13T22:40:00Z",
        detail: { alpaca_status: "accepted" },
      },
      {
        kind: "fill",
        at: "2026-11-16T14:30:00Z",
        detail: { filled_qty: 20, filled_avg_price: 100.5 },
      },
      {
        kind: "exit_submitted",
        at: "2026-11-19T22:40:00Z",
        detail: { reason: "time", qty: 20 },
      },
      {
        kind: "closed",
        at: "2026-11-20T14:30:00Z",
        detail: { reason: "time", realized_pl: 80 },
      },
    ],
    ...overrides,
  };
}

export function buildJournal(
  items: JournalEntry[] = [buildJournalEntry()],
  overrides: Partial<JournalResponse> = {},
): JournalResponse {
  return {
    filters: { symbol: null, outcome: null },
    items,
    total: items.length,
    limit: 50,
    offset: 0,
    paper_notice: FIXTURE_PAPER_NOTICE,
    disclaimer: FIXTURE_DISCLAIMER,
    ...overrides,
  };
}

const REVIEW_ADVISORY =
  "Advisory review by a language model. It is written after the picks are published and never changes scores, picks or orders. It can be wrong.";

export function buildPickReview(
  overrides: Partial<PickReview> = {},
): PickReview {
  return {
    recommendation_id: "rec-1",
    symbol: "AAPL",
    trade_date: "2026-11-13",
    stance: "mixed",
    summary: "Trend factors agree, volume is thin.",
    concerns: ["Earnings in 3 days"],
    model: "narrative-model",
    prompt_version: "v1",
    created_at: "2026-11-13T23:00:00Z",
    ...overrides,
  };
}

export function buildTickerReview(
  overrides: Partial<TickerReviewResponse> = {},
): TickerReviewResponse {
  return {
    enabled: true,
    advisory: REVIEW_ADVISORY,
    disclaimer: FIXTURE_DISCLAIMER,
    symbol: "AAPL",
    review: buildPickReview(),
    ...overrides,
  };
}

export function buildRunReviews(
  overrides: Partial<RunReviewsResponse> = {},
): RunReviewsResponse {
  return {
    enabled: true,
    advisory: REVIEW_ADVISORY,
    disclaimer: FIXTURE_DISCLAIMER,
    run_id: "run-1",
    run_review: {
      summary: "A quiet run.",
      concerns: ["Few sells"],
      model: "narrative-model",
      prompt_version: "v1",
      created_at: "2026-11-13T23:00:00Z",
    },
    pick_reviews: [buildPickReview()],
    ...overrides,
  };
}

export function buildScoringReview(
  overrides: Partial<ScoringReviewResponse> = {},
): ScoringReviewResponse {
  return {
    enabled: true,
    advisory: REVIEW_ADVISORY,
    disclaimer: FIXTURE_DISCLAIMER,
    adopt:
      "Nothing here is applied. The owner edits config/scoring.yaml in a pull request and bumps scoring.version.",
    model: "narrative-model",
    created_at: "2026-11-13T23:00:00Z",
    scoring_version: "1.4.0",
    current_scoring_version: "1.4.0",
    measured: 42,
    summary: "Momentum looks overweighted.",
    suggestions: [
      {
        path: "weights.momentum",
        current: 0.2,
        suggested: 0.15,
        reason: "Hit rate lags other factors.",
      },
    ],
    ...overrides,
  };
}

export function buildSignals(
  overrides: Partial<SignalsResponse> = {},
): SignalsResponse {
  const widget = (
    id: string,
    anchor: string,
    title: string,
    over: Partial<SignalWidget> = {},
  ): SignalWidget => ({
    id,
    title,
    status: "ok",
    headline: `${title} headline`,
    guide_anchor: anchor,
    hypothetical: false,
    metrics: [{ key: "m", label: `${title} metric`, value: 1.5, unit: "x" }],
    series: [],
    notes: [`${title} note`],
    ...over,
  });
  return {
    ticker: "AAPL",
    as_of: "2026-11-13",
    run_id: "run-2",
    widgets: [
      widget("unusual_volume", "unusual-volume", "Unusual volume", {
        status: "watch",
      }),
      widget("volatility_squeeze", "volatility-squeeze", "Volatility squeeze"),
      widget("stretched", "stretched", "Stretched or crowded check", {
        status: "alert",
        headline: "Stretched: RSI 82, reward to risk 0.09",
      }),
      widget("relative_strength", "relative-strength", "Relative strength", {
        series: [
          {
            id: "ticker",
            label: "AAPL rebased",
            points: [
              { x: "2026-11-11", y: 100 },
              { x: "2026-11-12", y: 104 },
              { x: "2026-11-13", y: 106 },
            ],
          },
          {
            id: "spy",
            label: "SPY rebased",
            points: [
              { x: "2026-11-11", y: 100 },
              { x: "2026-11-12", y: 101 },
              { x: "2026-11-13", y: 102 },
            ],
          },
        ],
      }),
      widget("earnings", "earnings", "Earnings", {
        status: "unavailable",
        headline: "Earnings dates are not available from the current provider",
      }),
      widget("score_history", "score-history", "Score and factor history", {
        status: "info",
      }),
      widget("price_path", "price-path", "Hypothetical price paths", {
        status: "info",
        hypothetical: true,
      }),
      widget("not_available", "not-available", "Not available", {
        status: "unavailable",
      }),
    ],
    disclaimer: FIXTURE_DISCLAIMER,
    ...overrides,
  };
}
