# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Read models and the Postgres-backed read store behind the read API (S3-T09, ADR-072).

`PgStore` is the production implementation of `supertrends.api.store.ReadStore`: it answers the
HTTP read endpoints from the stored run, ranking, factor, snapshot, recommendation and bar rows.
Everything is read-only except `trigger`, which only inserts a `queued` run (ADR-020). Readers
follow the read rule of `runs.service`: only current published runs are ever served as results.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import numpy as np
import sqlalchemy as sa
from sqlalchemy import Engine

from supertrends.data.db import session_scope
from supertrends.data.models import (
    BarDaily,
    BarIntraday,
    ConfigVersion,
    EarningsCalendar,
    FactorScore,
    IndicatorSnapshot,
    Narrative,
    ProviderCall,
    Recommendation,
    Run,
    Ticker,
    TickerScore,
    WatchlistGroup,
    WatchlistGroupMember,
    WatchlistItem,
)
from supertrends.indicators.supertrend import supertrend
from supertrends.runs import service
from supertrends.runs.overlays import (
    RIBBON_LENGTH,
    OhlcvSeries,
    compute_overlays,
    empty_overlays,
    ribbon,
    weekly_series,
)
from supertrends.runs.service import RecommendationView, RunView, TriggerResult
from supertrends.scoring.config import ScoringConfig
from supertrends.trackrecord import queries as track_queries
from supertrends.trackrecord.stats import PickRecord

__all__ = [
    "AnalysisRows",
    "BarRow",
    "BarsData",
    "ConfigVersionRow",
    "FactorRow",
    "HistoryScore",
    "PgStore",
    "PickExtras",
    "RankingPage",
    "RankingRow",
    "ScoreRow",
    "SupersededRun",
    "TickerHistory",
    "TickerInfo",
]

RIBBON_HISTORY_BARS = 400  # Supertrend warm-up plus the 60-session ribbon
RIBBON_HISTORY_DAYS = 640  # calendar days that always cover RIBBON_HISTORY_BARS sessions
ATR_DECIMALS = 2


@dataclass(frozen=True)
class ConfigVersionRow:
    """A stored scoring config document (FR-331, FR-332)."""

    hash: str
    version: int
    document: dict[str, Any]
    first_seen_at: datetime


@dataclass(frozen=True)
class HistoryScore:
    """One day of a ticker's stored score in a current published run (FR-804)."""

    trade_date: date
    run_id: str
    status: str
    display_score: float | None
    band: str | None
    confidence: float | None
    regime: str | None


@dataclass(frozen=True)
class TickerHistory:
    """A ticker's scores and pick appearances, newest first."""

    scores: list[HistoryScore]
    picks: list[PickRecord]


@dataclass(frozen=True)
class SupersededRun:
    """An earlier published run of the same date, replaced by a later one."""

    id: str
    published_at: datetime | None


@dataclass(frozen=True)
class PickExtras:
    """Per-ticker values the pick cards need that the evidence document does not carry.

    `expected_move` is the daily ATR (price units), `ribbon` the last 60 daily Supertrend
    directions, `scores` the (display score, confidence) of the also-qualified tickers, `names`
    the company or fund names, `days_to_earnings` the trading days to the next earnings date the
    run scored with (fundamentals factor context) and `earnings_date` the next stored earnings
    date on or after the trade date (GD-024).
    """

    expected_move: Mapping[str, float | None]
    ribbon: Mapping[str, str]
    scores: Mapping[str, tuple[float, float]]
    names: Mapping[str, str] = field(default_factory=dict)
    days_to_earnings: Mapping[str, int] = field(default_factory=dict)
    earnings_date: Mapping[str, date] = field(default_factory=dict)


@dataclass(frozen=True)
class RankingRow:
    """One scored ticker of a run, in overall rank order."""

    rank: int
    ticker: str
    display_score: float
    band: str
    confidence: float
    composite: float
    regime: str
    st_dir_d: int | None
    st_dir_w: int | None
    bars_since_flip: int | None
    candidate: str | None
    flags: list[str]
    groups: list[str]
    name: str | None = None
    rel_volume: float | None = None
    data_quality: str | None = None


@dataclass(frozen=True)
class RankingPage:
    """A page of ranking rows and the total number of scored tickers (after the group filter)."""

    total: int
    rows: list[RankingRow]


@dataclass(frozen=True)
class TickerInfo:
    """A known ticker (watchlist member, benchmark, or scored in some run)."""

    symbol: str
    name: str | None
    exchange: str | None = None


@dataclass(frozen=True)
class ScoreRow:
    """A `ticker_scores` row (scored or excluded)."""

    status: str
    exclusion_reason: str | None
    data_quality: str
    composite: float | None
    display_score: float | None
    band: str | None
    confidence: float | None
    regime: str | None
    st_dir_d: int | None
    st_dir_w: int | None
    bars_since_flip: int | None
    st_line: float | None
    buy_threshold: float | None
    sell_threshold: float | None
    candidate: str | None
    weights: Mapping[str, Any] | None
    adjustments: list[Any]
    flags: list[Any]


@dataclass(frozen=True)
class FactorRow:
    """A `factor_scores` row; `items` are the stored evidence items (name, value, unit, reason)."""

    id: str
    score: float | None
    weight: float
    contribution: float
    quality: str
    items: list[Mapping[str, Any]]
    context: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AnalysisRows:
    """The stored rows of one ticker in one run."""

    score: ScoreRow
    factors: list[FactorRow]
    snapshot: Mapping[str, Any] | None


@dataclass(frozen=True)
class BarRow:
    """One bar; `t` is the session date (daily, weekly) or the UTC start (5-minute)."""

    t: date | datetime
    o: float
    h: float
    l: float  # noqa: E741 - the API field is `l`
    c: float
    v: int


@dataclass(frozen=True)
class BarsData:
    """Bars in range and the overlay series aligned to them."""

    bars: list[BarRow]
    overlays: dict[str, list[dict[str, Any]]] = field(default_factory=dict)


@dataclass(frozen=True)
class ProviderCallFacts:
    """The latest recorded call of one provider and its latest successful call."""

    last_status: str | None
    last_success_at: datetime | None


@dataclass(frozen=True)
class NarrativeModelUse:
    """One language model that wrote published narrative text, with its count and last day."""

    model: str
    narratives: int
    last_trade_date: date | None


@dataclass(frozen=True)
class StatusFacts:
    """Database facts behind `GET /api/v1/status` (ARCHITECTURE 6.1)."""

    latest_run: RunView | None
    active_run: RunView | None
    latest_bar_date: date | None
    provider_calls: Mapping[str, ProviderCallFacts] = field(default_factory=dict)
    narrative_models: tuple[NarrativeModelUse, ...] = ()


def _f(value: Any) -> float | None:
    return None if value is None else float(value)


class PgStore:
    """Read store over one engine and the active scoring config."""

    def __init__(self, engine: Engine, config: ScoringConfig) -> None:
        self._engine = engine
        self._config = config

    # runs --------------------------------------------------------------------------------

    def latest_published(self) -> RunView | None:
        """The current published run with the greatest trade date."""
        return service.latest_published_run(self._engine)

    def published_for_date(self, trade_date: date) -> RunView | None:
        """The current published run of `trade_date`."""
        return service.published_run_for_date(self._engine, trade_date)

    def superseded_for_date(self, trade_date: date) -> list[SupersededRun]:
        """Earlier published runs of the date, oldest first."""
        with session_scope(self._engine) as session:
            rows = session.execute(
                sa.select(Run.id, Run.published_at)
                .where(
                    Run.trade_date == trade_date,
                    Run.published_at.is_not(None),
                    Run.superseded_by.is_not(None),
                )
                .order_by(Run.published_at, Run.id)
            ).all()
        return [SupersededRun(r.id, r.published_at) for r in rows]

    def list_runs(self, limit: int, before: str | None) -> list[RunView]:
        """Runs newest first."""
        return service.list_runs(self._engine, limit=limit, before=before)

    def config_version(self, digest: str) -> ConfigVersionRow | None:
        """The stored config document for a hash, or None when never used by a run."""
        with session_scope(self._engine) as session:
            row = session.get(ConfigVersion, digest)
            if row is None:
                return None
            return ConfigVersionRow(row.hash, row.version, dict(row.document), row.first_seen_at)

    def get_run(self, run_id: str) -> RunView | None:
        """One run with its transitions."""
        return service.get_run(self._engine, run_id)

    def status_facts(self) -> StatusFacts:
        """Latest run in any state, the active run, the latest daily bar, provider call health."""
        latest = service.list_runs(self._engine, limit=1, before=None)
        with session_scope(self._engine) as session:
            active_id = session.scalar(
                sa.select(Run.id)
                .where(Run.state.not_in(("published", "failed")))
                .order_by(Run.id.desc())
                .limit(1)
            )
            bar_date = session.scalar(sa.select(sa.func.max(BarDaily.date)))
            calls: dict[str, ProviderCallFacts] = {}
            for name in session.scalars(sa.select(ProviderCall.provider).distinct()):
                last = session.scalar(
                    sa.select(ProviderCall.status)
                    .where(ProviderCall.provider == name)
                    .order_by(ProviderCall.ts.desc(), ProviderCall.id.desc())
                    .limit(1)
                )
                ok_at = session.scalar(
                    sa.select(sa.func.max(ProviderCall.ts)).where(
                        ProviderCall.provider == name, ProviderCall.status.like("2%")
                    )
                )
                calls[name] = ProviderCallFacts(last, ok_at)
            models = tuple(
                NarrativeModelUse(str(row.model), int(row.n), row.last)
                for row in session.execute(
                    sa.select(
                        Narrative.model,
                        sa.func.count().label("n"),
                        sa.func.max(Recommendation.trade_date).label("last"),
                    )
                    .join(Recommendation, Recommendation.id == Narrative.recommendation_id)
                    .where(Narrative.source == "llm", Narrative.model.is_not(None))
                    .group_by(Narrative.model)
                    .order_by(sa.func.max(Recommendation.trade_date).desc(), Narrative.model)
                )
            )
        active = None if active_id is None else service.get_run(self._engine, active_id)
        return StatusFacts(latest[0] if latest else None, active, bar_date, calls, models)

    def trigger(self, config: ScoringConfig, trade_date: date) -> TriggerResult:
        """Insert a queued run (the worker executes it)."""
        return service.trigger_run(self._engine, config, trade_date=trade_date, trigger="api")

    # track record ------------------------------------------------------------------------

    def track_record_picks(
        self,
        *,
        start: date | None,
        end: date | None,
        side: str | None,
        band: str | None,
        config: str | None,
    ) -> list[PickRecord]:
        """Published picks with their measured outcomes, newest first."""
        return track_queries.track_record_picks(
            self._engine, start=start, end=end, side=side, band=band, config=config
        )

    def ticker_history(
        self, symbol: str, *, start: date | None, end: date | None, limit: int
    ) -> TickerHistory:
        """Scores and pick appearances of `symbol` in current published runs, newest first.

        A run is current when it is published and not superseded (the read rule of
        `runs.service`); `limit` applies to the scores and to the picks separately.
        """
        conditions: list[Any] = [Run.published_at.is_not(None), Run.superseded_by.is_(None)]
        conditions.append(TickerScore.symbol == symbol)
        if start is not None:
            conditions.append(Run.trade_date >= start)
        if end is not None:
            conditions.append(Run.trade_date <= end)
        query = (
            sa.select(
                Run.trade_date,
                Run.id,
                TickerScore.status,
                TickerScore.display_score,
                TickerScore.band,
                TickerScore.confidence,
                TickerScore.regime,
            )
            .join(Run, Run.id == TickerScore.run_id)
            .where(*conditions)
            .order_by(Run.trade_date.desc(), Run.published_at.desc())
            .limit(limit)
        )
        with session_scope(self._engine) as session:
            scores = [
                HistoryScore(
                    r.trade_date,
                    r.id,
                    r.status,
                    None if r.display_score is None else float(r.display_score),
                    r.band,
                    r.confidence,
                    r.regime,
                )
                for r in session.execute(query)
            ]
        picks = track_queries.track_record_picks(
            self._engine, start=start, end=end, side=None, band=None, config=None, symbol=symbol
        )
        return TickerHistory(scores, picks[:limit])

    def backtest_list(self, limit: int) -> list[track_queries.BacktestSummary]:
        """Hypothetical backtest runs, newest first."""
        return track_queries.backtest_list(self._engine, limit)

    def backtest_detail(self, backtest_id: str) -> track_queries.BacktestDetail | None:
        """One hypothetical backtest with picks and equity curve."""
        return track_queries.backtest_detail(self._engine, backtest_id)

    # picks -------------------------------------------------------------------------------

    def picks(self, run_id: str) -> list[RecommendationView]:
        """The run's published picks."""
        return service.recommendations_for_run(self._engine, run_id)

    def pick_extras(self, run_id: str, picked: Sequence[str], others: Sequence[str]) -> PickExtras:
        """ATR, ribbon and scores for the pick cards."""
        moves: dict[str, float | None] = {}
        ribbons: dict[str, str] = {}
        scores: dict[str, tuple[float, float]] = {}
        with session_scope(self._engine) as session:
            trade_date = session.scalar(sa.select(Run.trade_date).where(Run.id == run_id))
            for symbol in picked:
                doc = session.scalar(
                    sa.select(IndicatorSnapshot.values).where(
                        IndicatorSnapshot.run_id == run_id, IndicatorSnapshot.symbol == symbol
                    )
                )
                atr = None if doc is None else (doc.get("daily") or {}).get("atr")
                moves[symbol] = None if atr is None else round(float(atr), ATR_DECIMALS)
            if others:
                for row in session.execute(
                    sa.select(
                        TickerScore.symbol, TickerScore.display_score, TickerScore.confidence
                    ).where(TickerScore.run_id == run_id, TickerScore.symbol.in_(others))
                ):
                    if row.display_score is not None and row.confidence is not None:
                        scores[row.symbol] = (float(row.display_score), float(row.confidence))
            names = {
                sym: name
                for sym, name in session.execute(
                    sa.select(Ticker.symbol, Ticker.name).where(Ticker.symbol.in_(list(picked)))
                )
                if name
            }
            days: dict[str, int] = {}
            for sym, evidence in session.execute(
                sa.select(FactorScore.symbol, FactorScore.evidence).where(
                    FactorScore.run_id == run_id,
                    FactorScore.factor_id == "fundamentals",
                    FactorScore.symbol.in_(list(picked)),
                )
            ):
                value = ((evidence or {}).get("context") or {}).get("days_to_earnings")
                if isinstance(value, int) and not isinstance(value, bool):
                    days[sym] = value
            earnings: dict[str, date] = {}
            if trade_date is not None:
                ribbons = self._ribbons(session, picked, trade_date)
                earnings = dict(
                    session.execute(
                        sa.select(EarningsCalendar.symbol, sa.func.min(EarningsCalendar.date))
                        .where(
                            EarningsCalendar.symbol.in_(list(picked)),
                            EarningsCalendar.date >= trade_date,
                        )
                        .group_by(EarningsCalendar.symbol)
                    ).all()
                )
        return PickExtras(moves, ribbons, scores, names, days, earnings)

    def ribbons(self, symbols: Sequence[str], trade_date: date) -> dict[str, str]:
        """Ribbon per symbol with stored bars on or before `trade_date`, from one bars query."""
        with session_scope(self._engine) as session:
            return self._ribbons(session, symbols, trade_date)

    def _ribbons(self, session: Any, symbols: Sequence[str], trade_date: date) -> dict[str, str]:
        if not symbols:
            return {}
        rows = session.execute(
            sa.select(BarDaily.symbol, BarDaily.high, BarDaily.low, BarDaily.close)
            .where(
                BarDaily.symbol.in_(list(symbols)),
                BarDaily.date <= trade_date,
                BarDaily.date > trade_date - timedelta(days=RIBBON_HISTORY_DAYS),
            )
            .order_by(BarDaily.symbol, BarDaily.date)
        ).all()
        by_symbol: dict[str, list[Any]] = {}
        for row in rows:
            by_symbol.setdefault(row.symbol, []).append(row)
        cfg = self._config.supertrend
        out: dict[str, str] = {}
        for symbol, history in by_symbol.items():
            bars = history[-RIBBON_HISTORY_BARS:]
            st = supertrend(
                np.array([b.high for b in bars], dtype=np.float64),
                np.array([b.low for b in bars], dtype=np.float64),
                np.array([b.close for b in bars], dtype=np.float64),
                cfg.atr_length,
                cfg.factor,
            )
            out[symbol] = ribbon(st.direction, RIBBON_LENGTH)
        return out

    # rankings and analysis ---------------------------------------------------------------

    def rankings(
        self, run_id: str, limit: int, offset: int, group: str | None
    ) -> RankingPage | None:
        """A page of the ranking; None when `group` is not a known group slug."""
        scored = sa.and_(TickerScore.run_id == run_id, TickerScore.status == "scored")
        with session_scope(self._engine) as session:
            where = scored
            if group is not None:
                gid = session.scalar(
                    sa.select(WatchlistGroup.id).where(WatchlistGroup.slug == group)
                )
                if gid is None:
                    return None
                members = sa.select(WatchlistGroupMember.symbol).where(
                    WatchlistGroupMember.group_id == gid
                )
                where = sa.and_(scored, TickerScore.symbol.in_(members))
            total = session.scalar(sa.select(sa.func.count()).select_from(TickerScore).where(where))
            rows = session.scalars(
                sa.select(TickerScore)
                .where(where)
                .order_by(TickerScore.rank_overall, TickerScore.symbol)
                .limit(limit)
                .offset(offset)
            ).all()
            slugs: dict[str, list[str]] = {}
            for symbol, slug in session.execute(
                sa.select(WatchlistGroupMember.symbol, WatchlistGroup.slug)
                .join(WatchlistGroup, WatchlistGroup.id == WatchlistGroupMember.group_id)
                .where(WatchlistGroupMember.symbol.in_([r.symbol for r in rows]))
                .order_by(WatchlistGroup.position, WatchlistGroup.slug)
            ):
                slugs.setdefault(symbol, []).append(slug)
            names = dict(
                session.execute(
                    sa.select(Ticker.symbol, Ticker.name).where(
                        Ticker.symbol.in_([r.symbol for r in rows])
                    )
                ).all()
            )
        return RankingPage(
            int(total or 0),
            [
                RankingRow(
                    rank=r.rank_overall or 0,
                    ticker=r.symbol,
                    display_score=float(r.display_score or 0),
                    band=r.band or "",
                    confidence=float(r.confidence or 0),
                    composite=float(r.composite or 0),
                    regime=r.regime or "",
                    st_dir_d=r.st_dir_d,
                    st_dir_w=r.st_dir_w,
                    bars_since_flip=r.bars_since_flip,
                    candidate=r.candidate,
                    flags=[str(f) for f in r.flags],
                    groups=slugs.get(r.symbol, []),
                    name=names.get(r.symbol),
                    rel_volume=r.rel_volume,
                    data_quality=r.data_quality,
                )
                for r in rows
            ],
        )

    def ticker(self, symbol: str) -> TickerInfo | None:
        """The ticker when it is on the watchlist, a benchmark, or was ever scored."""
        with session_scope(self._engine) as session:
            row = session.execute(
                sa.select(Ticker.symbol, Ticker.name, Ticker.exchange, Ticker.is_benchmark).where(
                    Ticker.symbol == symbol
                )
            ).first()
            if row is None:
                return None
            known = row.is_benchmark or session.scalar(
                sa.select(
                    sa.or_(
                        sa.exists().where(WatchlistItem.symbol == symbol),
                        sa.exists().where(TickerScore.symbol == symbol),
                    )
                )
            )
            return TickerInfo(row.symbol, row.name, row.exchange) if known else None

    def analysis_rows(self, run_id: str, symbol: str) -> AnalysisRows | None:
        """The ticker's score row, factor rows and snapshot in the run; None without a score row."""
        with session_scope(self._engine) as session:
            score = session.get(TickerScore, (run_id, symbol))
            if score is None:
                return None
            factors = session.scalars(
                sa.select(FactorScore).where(
                    FactorScore.run_id == run_id, FactorScore.symbol == symbol
                )
            ).all()
            snapshot = session.scalar(
                sa.select(IndicatorSnapshot.values).where(
                    IndicatorSnapshot.run_id == run_id, IndicatorSnapshot.symbol == symbol
                )
            )
        return AnalysisRows(
            score=ScoreRow(
                status=score.status,
                exclusion_reason=score.exclusion_reason,
                data_quality=score.data_quality,
                composite=score.composite,
                display_score=_f(score.display_score),
                band=score.band,
                confidence=score.confidence,
                regime=score.regime,
                st_dir_d=score.st_dir_d,
                st_dir_w=score.st_dir_w,
                bars_since_flip=score.bars_since_flip,
                st_line=score.st_line,
                buy_threshold=_f(score.buy_threshold),
                sell_threshold=_f(score.sell_threshold),
                candidate=score.candidate,
                weights=score.weights,
                adjustments=list(score.adjustments),
                flags=list(score.flags),
            ),
            factors=[
                FactorRow(
                    id=f.factor_id,
                    score=f.score,
                    weight=f.weight,
                    contribution=f.contribution,
                    quality=f.quality,
                    items=list((f.evidence or {}).get("items", [])),
                    context=dict((f.evidence or {}).get("context") or {}),
                )
                for f in factors
            ],
            snapshot=snapshot,
        )

    # bars --------------------------------------------------------------------------------

    def latest_bar_date(self, symbol: str, tf: str) -> date | None:
        """The latest stored bar date for the timeframe."""
        with session_scope(self._engine) as session:
            if tf == "5m":
                ts = session.scalar(
                    sa.select(sa.func.max(BarIntraday.ts)).where(BarIntraday.symbol == symbol)
                )
                return None if ts is None else ts.astimezone(UTC).date() if ts.tzinfo else ts.date()
            return session.scalar(
                sa.select(sa.func.max(BarDaily.date)).where(BarDaily.symbol == symbol)
            )

    def bars(self, symbol: str, tf: str, start: date, end: date) -> BarsData:
        """Bars in [start, end] with overlays computed over the full history up to `end`."""
        if tf == "5m":
            return self._intraday(symbol, start, end)
        with session_scope(self._engine) as session:
            rows = session.execute(
                sa.select(
                    BarDaily.date,
                    BarDaily.open,
                    BarDaily.high,
                    BarDaily.low,
                    BarDaily.close,
                    BarDaily.volume,
                )
                .where(BarDaily.symbol == symbol, BarDaily.date <= end)
                .order_by(BarDaily.date)
            ).all()
        if not rows:
            return BarsData([], self._empty())
        series = OhlcvSeries(
            [r.date for r in rows],
            np.array([r.open for r in rows], dtype=np.float64),
            np.array([r.high for r in rows], dtype=np.float64),
            np.array([r.low for r in rows], dtype=np.float64),
            np.array([r.close for r in rows], dtype=np.float64),
            np.array([float(r.volume) for r in rows], dtype=np.float64),
        )
        if tf == "1w":
            series = weekly_series(series)
        overlays = compute_overlays(series, self._config, tf)
        low, high = start.isoformat(), end.isoformat()
        kept = {
            key: [p for p in points if "t" not in p or low <= p["t"] <= high]
            for key, points in overlays.items()
        }
        bars = [
            BarRow(
                series.dates[i],
                float(series.open[i]),
                float(series.high[i]),
                float(series.low[i]),
                float(series.close[i]),
                int(series.volume[i]),
            )
            for i in range(len(series.dates))
            if start <= series.dates[i] <= end
        ]
        return BarsData(bars, kept)

    def _empty(self) -> dict[str, list[dict[str, Any]]]:
        return empty_overlays(self._config)

    def _intraday(self, symbol: str, start: date, end: date) -> BarsData:
        first = datetime.combine(start, time(), tzinfo=UTC)
        limit = datetime.combine(end + timedelta(days=1), time(), tzinfo=UTC)
        with session_scope(self._engine) as session:
            rows = session.execute(
                sa.select(
                    BarIntraday.ts,
                    BarIntraday.open,
                    BarIntraday.high,
                    BarIntraday.low,
                    BarIntraday.close,
                    BarIntraday.volume,
                )
                .where(
                    BarIntraday.symbol == symbol, BarIntraday.ts >= first, BarIntraday.ts < limit
                )
                .order_by(BarIntraday.ts)
            ).all()
        bars = [
            BarRow(
                r.ts if r.ts.tzinfo else r.ts.replace(tzinfo=UTC),
                r.open,
                r.high,
                r.low,
                r.close,
                int(r.volume),
            )
            for r in rows
        ]
        return BarsData(bars, self._empty())
