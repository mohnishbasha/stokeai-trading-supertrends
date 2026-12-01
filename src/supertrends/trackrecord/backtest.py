# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""The backtest replay engine (ARCHITECTURE section 4.4, ADR-102).

`replay` walks the sessions of a range and, for each one, runs the same steps as the live daily
run: data-quality classification, indicator snapshot, market regime, factor scoring, composite,
candidate rules and selection. It calls the live functions (`runs.pipeline`, `scoring`,
`selection`, `TemplateNarrator` for the stored evidence); there is no second scoring path.
Everything is point in time: bars on or before the session, fundamentals known by its end,
earnings as known then.

Nothing here touches a database: bars arrive as `SymbolBars` and fundamentals through a
callable, so the engine is a pure function of its inputs (the writer is `backtest_store`).

No-look-ahead check: the snapshot of a sampled (symbol, session) is recomputed from bars cut
physically at the session and must equal the snapshot computed with all later bars present. A
snapshot function that reads a later bar differs and raises `LookaheadError`.

Outcomes use the live definitions (`returns.forward_return`): entry at the next session's open,
horizons 1, 5, 10 and 20 sessions, excess return against SPY. The equity curve equal-weights
each day's buys and holds each tranche for 5 sessions, against SPY.
"""

from __future__ import annotations

import logging
from bisect import bisect_right
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from supertrends.data.fundamentals_store import FundamentalsContext
from supertrends.data.market_regime import direction_from_bundle
from supertrends.indicators.registry import Bundle
from supertrends.runs import pipeline
from supertrends.runs.narrator import MinimalNarrator, PickContext, TemplateNarrator
from supertrends.scoring.config import ScoringConfig
from supertrends.scoring.factor import FactorContext, FactorRegistry
from supertrends.scoring.factors import default_registry
from supertrends.scoring.snapshot import compute_snapshot
from supertrends.scoring.thresholds import market_regime_from_directions
from supertrends.scoring.weights import NoScorableFactorsError
from supertrends.selection import Exclusion, PriorPicks, select
from supertrends.selection.ranking import Pick, Selection
from supertrends.trackrecord.returns import (
    HORIZONS,
    ForwardReturn,
    exit_session,
    forward_return,
    next_session,
)

__all__ = [
    "BENCHMARK",
    "CURVE_HOLD_SESSIONS",
    "DEFAULT_LOOKAHEAD_SAMPLES",
    "PRIOR_PICK_DAYS",
    "BacktestPickRow",
    "DayResult",
    "EquityRow",
    "FundamentalsAt",
    "LookaheadError",
    "SnapshotFn",
    "SymbolBars",
    "build_equity_curve",
    "last_date",
    "measure_outcomes",
    "replay",
]

log = logging.getLogger(__name__)

BENCHMARK = "SPY"
MARKET_SYMBOLS = ("QQQ", "SPY")
PRIOR_PICK_DAYS = 30
CURVE_HOLD_SESSIONS = 5
DEFAULT_LOOKAHEAD_SAMPLES = 12
EQUITY_START = 100.0

SnapshotFn = Callable[[Bundle, ScoringConfig, date], dict[str, Any]]
FundamentalsAt = Callable[[Sequence[str], date], Mapping[str, FundamentalsContext]]


class LookaheadError(Exception):
    """A snapshot changed when the bars after the session were removed (look-ahead)."""


@dataclass(frozen=True)
class SymbolBars:
    """One symbol's stored daily bars up to the end of the range, with date lookups."""

    bundle: Bundle
    dates: list[date]
    opens: dict[date, float]
    closes: dict[date, float]

    @classmethod
    def from_bundle(cls, bundle: Bundle) -> SymbolBars:
        dates: list[date] = [d.item() for d in bundle.dates]
        return cls(
            bundle=bundle,
            dates=dates,
            opens=dict(zip(dates, bundle.open.tolist(), strict=True)),
            closes=dict(zip(dates, bundle.close.tolist(), strict=True)),
        )

    def upto(self, day: date) -> int:
        """Number of bars dated on or before `day`."""
        return bisect_right(self.dates, day)


@dataclass(frozen=True)
class BacktestPickRow:
    """One hypothetical pick, its entry and its measured outcomes."""

    trade_date: date
    side: str
    rank: int
    symbol: str
    display_score: Decimal
    confidence: float
    band: str
    evidence: dict[str, Any]
    entry_date: date | None = None
    entry_price: float | None = None
    outcomes: dict[int, ForwardReturn] = field(default_factory=dict)


@dataclass(frozen=True)
class DayResult:
    """What the replay of one session produced."""

    trade_date: date
    picks: list[BacktestPickRow]
    scored: int
    excluded: list[Exclusion]
    market_regime: str


@dataclass(frozen=True)
class EquityRow:
    """One point of the hypothetical equity curve (both series start at 100)."""

    date: date
    strategy: float
    benchmark: float


def _sample_indexes(count: int, samples: int) -> set[int]:
    if count == 0 or samples <= 0:
        return set()
    if samples >= count:
        return set(range(count))
    return {round(i * (count - 1) / (samples - 1)) for i in range(samples)} if samples > 1 else {0}


def _check_lookahead(  # noqa: PLR0913, PLR0917 - positional record of one check
    symbol: str,
    day: date,
    bars: SymbolBars,
    snapshot: dict[str, Any],
    config: ScoringConfig,
    snapshot_fn: SnapshotFn,
) -> None:
    cut = bars.bundle.head(bars.upto(day))
    if snapshot_fn(cut, config, day) != snapshot:
        msg = (
            f"look-ahead detected: the {symbol} snapshot for {day.isoformat()} changes when "
            "the bars after that session are removed"
        )
        raise LookaheadError(msg)


def _market_regime(bars: Mapping[str, SymbolBars], day: date, config: ScoringConfig) -> str:
    directions: dict[str, int | None] = {}
    for symbol in MARKET_SYMBOLS:
        sb = bars.get(symbol)
        n = 0 if sb is None else sb.upto(day)
        directions[symbol] = (
            None if sb is None or n == 0 else direction_from_bundle(sb.bundle, day, config)
        )
    return market_regime_from_directions(directions["QQQ"], directions["SPY"])


def _closes_window(bars: SymbolBars, day: date, start: date) -> dict[date, float]:
    hi = bars.upto(day)
    lo = bisect_right(bars.dates, start)
    return {d: bars.closes[d] for d in bars.dates[lo:hi]}


def _evidence(  # noqa: PLR0913, PLR0917 - positional record of one pick
    narrator: TemplateNarrator,
    pick: Pick,
    day: date,
    scored: Mapping[str, pipeline.ScoredTicker],
    selection: Selection,
    config: ScoringConfig,
) -> dict[str, Any]:
    st = scored[pick.ticker]
    ctx = PickContext(
        pick=pick,
        trade_date=day,
        snapshot=st.snapshot,
        factor_results=st.results,
        config=config,
        selection=selection,
    )
    try:
        doc = narrator.narrate(ctx).evidence
    except Exception:
        log.exception("evidence failed for %s; using the minimal document", pick.ticker)
        doc = MinimalNarrator().narrate(ctx).evidence
    return dict(pipeline.json_safe(dict(doc)))


def _replay_day(  # noqa: PLR0913 - one keyword per engine input
    day: date,
    *,
    symbols: Sequence[str],
    bars: Mapping[str, SymbolBars],
    config: ScoringConfig,
    registry: FactorRegistry,
    fundamentals_at: FundamentalsAt,
    snapshot_fn: SnapshotFn,
    prior: Sequence[PriorPicks],
    check: bool,
) -> tuple[DayResult, PriorPicks]:
    bar_dates = {s: bars[s].dates[: bars[s].upto(day)] for s in symbols if s in bars}
    quality, classified = pipeline.classify_universe(symbols, bar_dates, day)
    excluded = list(classified)
    gone = {e.ticker for e in excluded}
    remaining = [s for s in symbols if s not in gone]
    snapshots: dict[str, dict[str, Any]] = {}
    for symbol in remaining:
        snapshots[symbol] = snapshot_fn(bars[symbol].bundle, config, day)
        if check:
            _check_lookahead(symbol, day, bars[symbol], snapshots[symbol], config, snapshot_fn)
    regime = _market_regime(bars, day, config)
    base = FactorContext(config=config, as_of=day, market_regime=regime)
    fundamentals = fundamentals_at(remaining, day)
    factors = registry.ordered(config)
    scored: list[pipeline.ScoredTicker] = []
    for symbol in remaining:
        fund = fundamentals[symbol]
        context = pipeline.context_for(
            base,
            snapshots[symbol],
            config,
            fundamentals=fund.fundamentals,
            days_to_earnings=fund.days_to_earnings,
        )
        try:
            scored.append(
                pipeline.score_one(symbol, snapshots[symbol], factors, context, quality[symbol])
            )
        except NoScorableFactorsError:
            excluded.append(Exclusion(symbol, pipeline.NO_DATA))
    excluded.sort(key=lambda e: e.ticker)
    start = pipeline.closes_window_start(day, config)
    closes = {s.ticker: _closes_window(bars[s.ticker], day, start) for s in scored}
    selection = select([s.entry for s in scored], closes, config, excluded=excluded, previous=prior)
    by_ticker = {s.ticker: s for s in scored}
    narrator = TemplateNarrator()
    rows = [
        BacktestPickRow(
            trade_date=day,
            side=pick.side,
            rank=pick.rank,
            symbol=pick.ticker,
            display_score=pipeline.display_decimal(pick.display_score),
            confidence=pick.confidence,
            band=str(pick.band),
            evidence=_evidence(narrator, pick, day, by_ticker, selection, config),
        )
        for pick in (*selection.buys, *selection.sells)
    ]
    today = PriorPicks(
        frozenset(p.ticker for p in selection.buys), frozenset(p.ticker for p in selection.sells)
    )
    return DayResult(day, rows, len(scored), excluded, regime), today


def replay(  # noqa: PLR0913 - keyword-only engine inputs
    *,
    symbols: Sequence[str],
    sessions: Sequence[date],
    bars: Mapping[str, SymbolBars],
    config: ScoringConfig,
    fundamentals_at: FundamentalsAt,
    registry: FactorRegistry | None = None,
    snapshot_fn: SnapshotFn = compute_snapshot,
    lookahead_samples: int = DEFAULT_LOOKAHEAD_SAMPLES,
) -> list[DayResult]:
    """Replay the daily loop over `sessions`, oldest first, and return one result per session.

    `symbols` are the scored watchlist; `bars` also holds SPY and QQQ (market regime and the
    benchmark). `prior` picks for `days_on_list` are the engine's own earlier days, like the
    live run's published runs. Raises LookaheadError when a sampled snapshot is not
    truncation-invariant.
    """
    chosen = registry or default_registry()
    sampled = _sample_indexes(len(sessions), lookahead_samples)
    prior: list[PriorPicks] = []
    out: list[DayResult] = []
    for i, day in enumerate(sessions):
        result, today = _replay_day(
            day,
            symbols=sorted(set(symbols)),
            bars=bars,
            config=config,
            registry=chosen,
            fundamentals_at=fundamentals_at,
            snapshot_fn=snapshot_fn,
            prior=prior[:PRIOR_PICK_DAYS],
            check=i in sampled,
        )
        prior.insert(0, today)
        out.append(result)
    return out


def measure_outcomes(
    days: Sequence[DayResult], bars: Mapping[str, SymbolBars], last_closed: date
) -> list[BacktestPickRow]:
    """Every pick with its entry (next session open) and forward returns that have closed."""
    bench = bars[BENCHMARK]
    rows: list[BacktestPickRow] = []
    for day in days:
        entry = next_session(day.trade_date)
        for pick in day.picks:
            sb = bars.get(pick.symbol)
            price = None if sb is None else sb.opens.get(entry)
            bench_open = bench.opens.get(entry)
            outcomes: dict[int, ForwardReturn] = {}
            if sb is not None and price is not None and bench_open is not None:
                for horizon in HORIZONS:
                    result = forward_return(
                        entry_session=entry,
                        horizon=horizon,
                        entry_price=price,
                        closes=sb.closes,
                        benchmark_entry_open=bench_open,
                        benchmark_closes=bench.closes,
                        last_closed=last_closed,
                    )
                    if result is not None:
                        outcomes[horizon] = result
            rows.append(
                BacktestPickRow(
                    trade_date=pick.trade_date,
                    side=pick.side,
                    rank=pick.rank,
                    symbol=pick.symbol,
                    display_score=pick.display_score,
                    confidence=pick.confidence,
                    band=pick.band,
                    evidence=pick.evidence,
                    entry_date=entry if price is not None else None,
                    entry_price=price,
                    outcomes=outcomes,
                )
            )
    return rows


def _session_return(sb: SymbolBars, session: date, entry: date, prev: date | None) -> float | None:
    close = sb.closes.get(session)
    base = sb.opens.get(session) if session == entry or prev is None else sb.closes.get(prev)
    if close is None or base is None or base <= 0:
        return None
    return close / base - 1.0


def build_equity_curve(
    picks: Sequence[BacktestPickRow],
    bars: Mapping[str, SymbolBars],
    last_closed: date,
) -> list[EquityRow]:
    """Equal weight each day's buys, hold 5 sessions, against SPY; both start at 100.

    A tranche is the buys of one trade date. It enters at the next session's open and exits at
    the close of its 5th session (the entry session is session 1, ADR-036). On each session the
    strategy return is the mean of the active tranches' returns, a tranche's return is the mean
    of its buys' returns that session (open to close on entry, close to close afterwards), and a
    session without an active tranche returns 0. SPY is held from the first entry session.
    """
    tranches: dict[date, list[str]] = {}
    for p in picks:
        if p.side == "buy" and p.entry_price is not None:
            tranches.setdefault(p.trade_date, []).append(p.symbol)
    if not tranches:
        return []
    spans = {
        d: (next_session(d), exit_session(next_session(d), CURVE_HOLD_SESSIONS)) for d in tranches
    }
    bench = bars[BENCHMARK]
    first = min(entry for entry, _ in spans.values())
    sessions = [d for d in bench.dates if first <= d <= last_closed]
    strategy = benchmark = EQUITY_START
    out: list[EquityRow] = []
    prev: date | None = None
    for session in sessions:
        returns = []
        for trade_date, symbols in tranches.items():
            entry, exit_ = spans[trade_date]
            if not entry <= session <= exit_:
                continue
            legs = [
                r
                for s in symbols
                if (r := _session_return(bars[s], session, entry, prev)) is not None
            ]
            if legs:
                returns.append(sum(legs) / len(legs))
        strategy *= 1.0 + (sum(returns) / len(returns) if returns else 0.0)
        bench_return = _session_return(bench, session, first, prev)
        benchmark *= 1.0 + (bench_return or 0.0)
        out.append(EquityRow(session, strategy, benchmark))
        prev = session
    return out


def last_date(bars: Mapping[str, SymbolBars]) -> date:
    """The last SPY bar date: nothing after it has closed as far as the backtest can see."""
    return bars[BENCHMARK].dates[-1]
