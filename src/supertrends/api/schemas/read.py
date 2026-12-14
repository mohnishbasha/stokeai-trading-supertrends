# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Response and request models of the read API (ARCHITECTURE 6.1, FR-801 to FR-807, S3-T09).

Every payload that carries a pick or a score also carries the disclaimer (FR-805). These models
define the committed OpenAPI document, so field names are part of the public contract.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "AlsoQualified",
    "AnalysisResponse",
    "BacktestDetailResponse",
    "BacktestListResponse",
    "BarsResponse",
    "ConfigRef",
    "ConfigResponse",
    "ConfigVersionResponse",
    "Excluded",
    "NearestMiss",
    "Pick",
    "RankingsResponse",
    "RecommendationsResponse",
    "RunDetail",
    "RunListResponse",
    "RunTriggerRequest",
    "RunTriggerResponse",
    "SignalsResponse",
    "StatusResponse",
    "TickerHistoryResponse",
    "TrackRecordResponse",
]


class _Out(BaseModel):
    model_config = ConfigDict(populate_by_name=True)


class ConfigRef(_Out):
    """The scoring config a run used. `version` is null when it is not the active config."""

    version: int | None
    hash: str


class Excluded(_Out):
    """A ticker left out of the run and why."""

    ticker: str
    reason: str


class SupertrendBlock(_Out):
    """Supertrend state of the pick or ticker."""

    dir_d: int | None = None
    dir_w: int | None = None
    bars_since_flip: int | None = None
    line: float | None = None
    distance_atr: float | None = None


class Invalidation(_Out):
    """The level that invalidates the pick and the rule."""

    level: float | None = None
    rule: str | None = None


class TopFactor(_Out):
    """One of the factors that moved the score most."""

    id: str
    contribution: float


class NarrativeOut(_Out):
    """Stored narrative text and provenance."""

    text: str
    source: str
    model: str | None = None


class Pick(_Out):
    """A published pick (FR-801).

    `name` is the company or fund name, `event_risk` is true when earnings fall inside the
    event window, `days_to_earnings` is the trading-day distance the run scored with and
    `earnings_date` the next known earnings date on or after the trade date (GD-024).
    """

    recommendation_id: str
    side: Literal["buy", "sell"]
    rank: int
    ticker: str
    name: str | None = None
    display_score: float
    band: str
    confidence: int
    regime: str | None = None
    supertrend: SupertrendBlock
    invalidation: Invalidation
    top_factors: list[TopFactor]
    ribbon: str
    flags: list[str]
    days_on_list: int | None = None
    expected_1d_move: float | None = None
    levels: dict[str, Any] | None = None
    narrative: NarrativeOut | None = None
    entry_price: float | None = None
    entry_date: dt.date | None = None
    event_risk: bool = False
    days_to_earnings: int | None = None
    earnings_date: dt.date | None = None


class AlsoQualified(_Out):
    """A ticker that qualified but duplicates a pick (ADR-007 correlation limit)."""

    ticker: str
    side: str
    display_score: float | None = None
    confidence: int | None = None
    duplicates: str | None = None
    correlation: float | None = None


class NearestMiss(_Out):
    """The closest ticker to a threshold when a side has no pick."""

    ticker: str
    display_score: float
    reason: str


class NearestMisses(_Out):
    """Nearest miss per side."""

    buy: NearestMiss | None = None
    sell: NearestMiss | None = None


class SummaryCounts(_Out):
    """Run counts shown with the picks."""

    tickers_total: int = 0
    tickers_scored: int = 0
    tickers_excluded: int = 0
    narrative_llm: int = 0
    narrative_template: int = 0
    duration_seconds: float | None = None


class SupersededOut(_Out):
    """An earlier published run of the same date."""

    id: str
    published_at: dt.datetime | None = None


class RecommendationsResponse(_Out):
    """Picks of one trade date (`GET /recommendations/latest` and `GET /recommendations`)."""

    date: dt.date
    run_id: str
    published_at: dt.datetime | None
    market_regime: str | None
    config: ConfigRef
    buys: list[Pick]
    sells: list[Pick]
    also_qualified: list[AlsoQualified]
    nearest_miss: NearestMisses
    excluded: list[Excluded]
    summary: SummaryCounts
    superseded_runs: list[SupersededOut]
    disclaimer: str


class RankingItem(_Out):
    """One ranked ticker. `ribbon` is the last 60 daily Supertrend directions (U or D), or empty.

    `relative_volume` is the session volume over its 20-day average and `data_quality` the
    ticker's bar quality in the run (`ok`, `degraded`, ...); `name` is the company or fund name.
    """

    rank: int
    ticker: str
    display_score: float
    band: str
    confidence: int
    composite: float
    regime: str
    st_dir_d: int | None
    st_dir_w: int | None
    bars_since_flip: int | None
    candidate: str | None
    flags: list[str]
    groups: list[str]
    picked: Literal["buy", "sell", "also_qualified"] | None
    ribbon: str
    name: str | None = None
    relative_volume: float | None = None
    data_quality: str | None = None


class RankingsResponse(_Out):
    """A page of the run's ranking, with data-quality exclusions."""

    date: dt.date
    run_id: str
    total: int
    limit: int
    offset: int
    items: list[RankingItem]
    excluded: list[Excluded]
    disclaimer: str


class FactorOut(_Out):
    """One factor's score and its stated reasons."""

    id: str
    score: float | None
    base_weight: float | None
    weight: float | None
    contribution: float
    quality: str
    reasons: list[str]


class FundamentalItem(_Out):
    """One stored fundamentals evidence item (a named sub-score with its reason)."""

    name: str
    value: float | int | str | bool | None
    unit: str
    reason: str


class FundamentalsOut(_Out):
    """The fundamentals factor as scored: score, quality and its evidence items (S5-T06)."""

    score: float | None
    quality: str
    items: list[FundamentalItem]


class Thresholds(_Out):
    """The buy and sell display-score thresholds applied to the ticker."""

    buy: float | None
    sell: float | None


class RipsterBlock(_Out):
    """Ripster EMA cloud state (Factor 12)."""

    bias: float | None = None
    stack: float | None = None
    bars_since_stack_flip: float | None = None
    c2_dir: float | None = None
    c3_dir: float | None = None
    c3_top: float | None = None
    c3_bot: float | None = None
    dir_w: float | None = None


class PickedRef(_Out):
    """The pick the ticker became in this run."""

    side: Literal["buy", "sell"]
    rank: int
    recommendation_id: str


class AnalysisResponse(_Out):
    """Full factor breakdown of one ticker in one run (FR-803)."""

    ticker: str
    name: str | None
    exchange: str | None = Field(
        default=None, description="Listing exchange, e.g. NYSE Arca. Display only (FR-1527)."
    )
    date: dt.date
    run_id: str
    market_regime: str | None
    config: ConfigRef
    status: Literal["scored", "excluded"]
    exclusion_reason: str | None
    data_quality: str | None
    display_score: float | None
    band: str | None
    confidence: int | None
    composite: float | None
    regime: str | None
    candidate: str | None
    thresholds: Thresholds
    factors: list[FactorOut]
    adjustments: list[Any]
    flags: list[Any]
    event_risk: bool
    days_to_earnings: int | None
    fundamentals: FundamentalsOut | None
    supertrend: SupertrendBlock
    ripster: RipsterBlock
    expected_1d_move: float | None
    picked: PickedRef | None
    narrative: NarrativeOut | None
    ribbon: str
    disclaimer: str


class BarOut(_Out):
    """One OHLCV bar. `t` is a date (1d, 1w) or a UTC timestamp (5m)."""

    t: str
    o: float
    h: float
    l: float  # noqa: E741 - the API field is `l`
    c: float
    v: int


class BarsResponse(_Out):
    """Bars and chart overlays for a ticker (FR-804, ARCHITECTURE 6.1).

    Every overlay key is always present (an empty list when there is nothing to draw). Time series
    points carry `t` plus value fields; `fibonacci`, `support` and `resistance` are the levels as
    of the last bar and carry no `t`. Overlays are presentation only and never feed a score.
    """

    ticker: str
    tf: Literal["1d", "1w", "5m"]
    from_: dt.date | None = Field(alias="from")
    to: dt.date | None
    bars: list[BarOut]
    overlays: dict[str, list[dict[str, float | int | str]]]


class RunListItem(_Out):
    """A run in the list view."""

    id: str
    trade_date: dt.date
    state: str
    trigger: str
    created_at: dt.datetime
    finished_at: dt.datetime | None
    published_at: dt.datetime | None
    superseded_by: str | None
    error_code: str | None
    picks: dict[str, int]
    duration_seconds: float | None


class RunListResponse(_Out):
    """Runs newest first; pass `next_before` as `before` for the next page."""

    items: list[RunListItem]
    next_before: str | None


class TransitionOut(_Out):
    """One state transition."""

    seq: int
    from_: str | None = Field(alias="from")
    to: str
    at: dt.datetime


class NarrativeCounts(_Out):
    """Narratives by source."""

    llm: int = 0
    template: int = 0


class RunSummaryOut(_Out):
    """The stored run summary (FR-906)."""

    tickers_total: int | None = None
    tickers_scored: int | None = None
    tickers_excluded: int | None = None
    excluded: list[Excluded] = Field(default_factory=list)
    buys: list[str] = Field(default_factory=list)
    sells: list[str] = Field(default_factory=list)
    narrative: NarrativeCounts = Field(default_factory=NarrativeCounts)
    duration_seconds: float | None = None


class RunDetail(_Out):
    """One run with its state history."""

    id: str
    trade_date: dt.date
    state: str
    trigger: str
    config_hash: str
    code_version: str
    market_regime: str | None
    created_at: dt.datetime
    started_at: dt.datetime | None
    finished_at: dt.datetime | None
    published_at: dt.datetime | None
    superseded_by: str | None
    error_code: str | None
    error_detail: str | None
    summary: RunSummaryOut
    transitions: list[TransitionOut]


class RunTriggerRequest(BaseModel):
    """Body of `POST /runs`; no date means today's completed session."""

    model_config = ConfigDict(extra="forbid")

    date: dt.date | None = None


class RunTriggerResponse(_Out):
    """A queued run (202)."""

    run_id: str
    state: Literal["queued"]
    trade_date: dt.date


class MarketClosedResponse(_Out):
    """No session to run today (200)."""

    run_id: None = None
    state: Literal["market_closed"] = "market_closed"


class ConfigResponse(_Out):
    """The active scoring config."""

    version: int
    hash: str
    document: dict[str, Any]
    loaded_at: dt.datetime


class ConfigVersionResponse(_Out):
    """A stored scoring config, looked up by the hash a run or recommendation recorded."""

    version: int
    hash: str
    document: dict[str, Any]
    first_seen_at: dt.datetime


class TrackRecordFilters(_Out):
    """The filters the response was computed with (null means not filtered)."""

    from_: dt.date | None = Field(default=None, alias="from")
    to: dt.date | None = None
    side: str | None = None
    band: str | None = None
    config: str | None = None


class TrackRecordWorst(_Out):
    """Worst pick of a group: lowest excess for a buy, highest excess for a sell."""

    ticker: str
    date: dt.date
    excess_pct: float
    recommendation_id: str


class TrackRecordStat(_Out):
    """Statistics of one side and horizon, overall (`band` null) or for one band.

    With `n` 0 every number is 0 and `worst` is null.
    """

    side: Literal["buy", "sell"]
    horizon_days: int
    band: str | None
    n: int
    small_sample: bool
    hit_rate: float
    mean_excess_pct: float
    median_excess_pct: float
    worst: TrackRecordWorst | None


class TrackRecordOutcome(_Out):
    """Forward return of a pick at one horizon, in percent."""

    pick_pct: float
    benchmark_pct: float
    excess_pct: float


class TrackRecordPick(_Out):
    """A past pick with its measured outcomes; a horizon not yet measured is null."""

    recommendation_id: str
    date: dt.date
    ticker: str
    side: Literal["buy", "sell"]
    rank: int
    band: str
    display_score: float
    confidence: int
    config_hash: str
    entry_price: float | None
    entry_date: dt.date | None
    outcomes: dict[str, TrackRecordOutcome | None]


class HistogramBinOut(_Out):
    """Excess-return bin `[from_pct, to_pct)` in percent; a null edge is open ended."""

    from_pct: float | None
    to_pct: float | None
    count: int


class Distribution(_Out):
    """Excess-return histogram of one side and horizon (same filters as `stats`)."""

    side: Literal["buy", "sell"]
    horizon_days: int
    bins: list[HistogramBinOut]


class TrackRecordResponse(_Out):
    """`GET /api/v1/track-record`: statistics, distributions and a page of past picks."""

    filters: TrackRecordFilters
    benchmark: str
    stats: list[TrackRecordStat]
    distributions: list[Distribution]
    picks: list[TrackRecordPick]
    picks_total: int
    limit: int
    offset: int
    disclaimer: str


class BacktestListItem(_Out):
    """A backtest run in the list."""

    id: str
    from_date: dt.date
    to_date: dt.date
    config_hash: str
    state: str
    created_at: dt.datetime
    finished_at: dt.datetime | None
    tickers: int


class BacktestListResponse(_Out):
    """`GET /api/v1/backtests`. Always hypothetical."""

    items: list[BacktestListItem]
    hypothetical: Literal[True] = True
    label: str
    disclaimer: str


class EquityPointOut(_Out):
    """One point of the hypothetical equity curve."""

    date: dt.date
    strategy: float
    benchmark: float


class BacktestDetailResponse(_Out):
    """`GET /api/v1/backtests/{id}`. Always hypothetical."""

    id: str
    from_date: dt.date
    to_date: dt.date
    config: ConfigRef
    state: str
    stats: list[TrackRecordStat]
    equity_curve: list[EquityPointOut]
    picks_count: int
    hypothetical: Literal[True] = True
    label: str
    disclaimer: str


class RuleVariantOut(_Out):
    """One entry-gate and exit-rule variant of a backtest (ADR-143). Hypothetical."""

    variant: str
    entry: str
    exit: str
    entry_rule: str
    exit_rule: str
    baseline: bool
    trades: int
    win_rate: float | None
    avg_r: float | None
    expectancy_pct: float | None
    profit_factor: float | None
    total_return_pct: float
    cagr_pct: float | None
    max_drawdown_pct: float
    avg_hold_sessions: float | None
    stopped_at_loss_pct: float | None
    mfe_captured: float | None
    avg_entry_distance_atr: float | None
    open_at_end: int
    deferred_fills: int
    skipped: dict[str, int]


class BacktestRulesResponse(_Out):
    """`GET /api/v1/backtests/{id}/rules`. Entry and exit rule comparison, always hypothetical.

    `variants` is empty when the backtest ran without the comparison.
    """

    id: str
    from_date: dt.date
    to_date: dt.date
    signals: int
    rules_version: int | None
    rules_hash: str | None
    variants: list[RuleVariantOut]
    hypothetical: Literal[True] = True
    label: str
    disclaimer: str


Health = Literal["ok", "degraded", "unconfigured", "unreachable"]


class LicenseOut(_Out):
    """The license notice (ADR-016)."""

    notice: str
    spdx: str
    source_url: str


class StatusRun(_Out):
    """The latest run in any state."""

    id: str
    trade_date: dt.date
    state: str
    published_at: dt.datetime | None = None


class ActiveRun(_Out):
    """The run currently queued or executing; `state` is the current step."""

    id: str
    trade_date: dt.date
    state: str


class DataFreshness(_Out):
    """Freshness facts the StaleBanner reads (DESIGN.md)."""

    latest_bar_date: dt.date | None
    stale_tickers: int
    seconds_since_session_close: int


class ProviderHealth(_Out):
    """One data provider: health and the last successful call (never a secret)."""

    name: str
    status: Health
    last_success_at: dt.datetime | None = None
    capabilities: dict[str, bool] | None = None


class ProvidersOut(_Out):
    """Market and fundamentals providers."""

    market: ProviderHealth
    fundamentals: ProviderHealth


class ModelUse(_Out):
    """A language model that wrote published narrative text (FR-1528)."""

    model: str
    narratives: int
    last_trade_date: dt.date | None


class LlmHealth(_Out):
    """The narrative provider. `template_fallback_last_run` is the template share (0..1).

    `models_used` lists every model that has written published narrative text, newest first;
    empty when every narrative came from templates. Models only write the explanation text:
    they never feed scoring, ranking, selection or orders.
    """

    provider: str
    model: str | None
    status: Health
    last_success_at: dt.datetime | None = None
    template_fallback_last_run: float | None = None
    models_used: list[ModelUse] = Field(default_factory=list)


class ScoringRef(_Out):
    """The active scoring config."""

    version: int
    hash: str


class StatusResponse(_Out):
    """`GET /api/v1/status`: version, license, runs, freshness, provider and LLM health."""

    version: str
    commit: str
    deployed_at: dt.datetime | None = Field(
        default=None,
        description="When this release was deployed (UTC), if the deploy recorded it.",
    )
    env: str
    license: LicenseOut
    demo: bool
    latest_run: StatusRun | None
    active_run: ActiveRun | None
    last_completed_session: dt.date
    data_freshness: DataFreshness
    providers: ProvidersOut
    llm: LlmHealth
    scoring: ScoringRef
    next_scheduled_run: dt.datetime


class HistoryScoreOut(_Out):
    """One day of a ticker's score; an excluded day has a null score, band and confidence."""

    date: dt.date
    run_id: str
    display_score: float | None
    band: str | None
    confidence: int | None
    regime: str | None
    status: Literal["scored", "excluded"]


class HistoryPickOut(_Out):
    """A day the ticker was a published pick; a horizon not yet measured is null."""

    date: dt.date
    side: Literal["buy", "sell"]
    rank: int
    recommendation_id: str
    entry_price: float | None
    outcomes: dict[str, TrackRecordOutcome | None]


class TickerHistoryResponse(_Out):
    """`GET /api/v1/tickers/{symbol}/history`: scores and pick appearances, newest first."""

    ticker: str
    scores: list[HistoryScoreOut]
    picks: list[HistoryPickOut]
    disclaimer: str


class SignalMetric(_Out):
    """One number of a signal widget."""

    key: str = Field(description="Stable machine name of the metric.")
    label: str = Field(description="Human label.")
    value: float | int | str | None = Field(
        description="The value; null when it cannot be computed."
    )
    unit: str = Field(description="Unit text such as %, ATR, x, sessions or price; may be empty.")


class SignalPoint(_Out):
    """One chart point; `x` is an ISO date or a session offset such as +21."""

    x: str
    y: float


class SignalSeries(_Out):
    """A small chart series of a signal widget."""

    id: str
    label: str
    points: list[SignalPoint]


class SignalWidgetOut(_Out):
    """One Signals widget: headline, status chip, numbers, optional chart and limits."""

    id: str = Field(description="Widget id; the guide section is /guide/signals#<guide_anchor>.")
    title: str
    status: Literal["ok", "watch", "alert", "info", "unavailable"] = Field(
        description="Status chip. Display only: it never feeds a score, rank or pick."
    )
    headline: str = Field(description="One line summary.")
    guide_anchor: str = Field(description="Anchor of the widget's section on the signals guide.")
    hypothetical: bool = Field(description="True for a simulation; it is not a forecast.")
    metrics: list[SignalMetric]
    series: list[SignalSeries]
    notes: list[str] = Field(description="What the widget cannot see.")


class SignalsResponse(_Out):
    """`GET /api/v1/tickers/{symbol}/signals`: display-only widgets from stored data (ADR-142).

    Computed on request from stored daily bars and stored run history. No model text, no social
    data, and nothing here feeds scoring, ranking or selection.
    """

    ticker: str
    as_of: dt.date | None = Field(
        description="Date of the last stored daily bar; null without bars."
    )
    run_id: str | None = Field(description="Latest published run used for earnings, or null.")
    widgets: list[SignalWidgetOut]
    disclaimer: str
