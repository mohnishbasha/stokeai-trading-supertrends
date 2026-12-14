# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Postgres reads for the track record and the hypothetical backtests (ADR-029, ADR-101).

The live record joins `recommendations` of currently published runs with `outcomes`; the
backtest reads touch only the `backtests` schema. Nothing here writes.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any

import sqlalchemy as sa
from sqlalchemy import Engine

from supertrends.data.db import session_scope
from supertrends.data.models import (
    BacktestEquity,
    BacktestOutcome,
    BacktestPick,
    BacktestRun,
    ConfigVersion,
    Outcome,
    Recommendation,
    Run,
)
from supertrends.trackrecord.stats import OutcomeRow, PickRecord

__all__ = [
    "BacktestDetail",
    "BacktestSummary",
    "EquityPoint",
    "backtest_detail",
    "backtest_list",
    "track_record_picks",
]


@dataclass(frozen=True)
class BacktestSummary:
    id: str
    from_date: dt.date
    to_date: dt.date
    config_hash: str
    state: str
    created_at: dt.datetime
    finished_at: dt.datetime | None
    tickers: int


@dataclass(frozen=True)
class EquityPoint:
    date: dt.date
    strategy: float
    benchmark: float


@dataclass(frozen=True)
class BacktestDetail:
    summary: BacktestSummary
    config_version: int | None
    picks: list[PickRecord]
    equity_curve: list[EquityPoint]
    rule_variants: dict[str, Any] | None = None  # summary.rule_variants (ADR-143)


def _outcome(row: Any) -> OutcomeRow:
    return OutcomeRow(float(row.pick_return), float(row.benchmark_return), float(row.excess_return))


def track_record_picks(  # noqa: PLR0913 (keyword-only filters)
    engine: Engine,
    *,
    start: dt.date | None,
    end: dt.date | None,
    side: str | None,
    band: str | None,
    config: str | None,
    symbol: str | None = None,
) -> list[PickRecord]:
    """Every pick of a currently published run that matches the filters, newest first.

    Picks without any outcome yet are included so the table shows what is still pending.
    """
    rec = Recommendation
    conditions: list[Any] = [Run.published_at.is_not(None), Run.superseded_by.is_(None)]
    if start is not None:
        conditions.append(rec.trade_date >= start)
    if end is not None:
        conditions.append(rec.trade_date <= end)
    if side is not None:
        conditions.append(rec.side == side)
    if band is not None:
        conditions.append(rec.band == band)
    if config is not None:
        conditions.append(Run.config_hash == config)
    if symbol is not None:
        conditions.append(rec.symbol == symbol)
    # Columns only: the evidence document is large and the statistics never read it.
    picks = (
        sa.select(
            rec.id,
            rec.trade_date,
            rec.symbol,
            rec.side,
            rec.rank,
            rec.band,
            rec.display_score,
            rec.confidence,
            rec.entry_price,
            rec.entry_date,
            Run.config_hash,
        )
        .join(Run, Run.id == rec.run_id)
        .where(*conditions)
        .order_by(rec.trade_date.desc(), rec.side, rec.rank)
    )
    # The same filter in the join, not a bound list of every recommendation id.
    outcomes = (
        sa.select(
            Outcome.recommendation_id,
            Outcome.horizon_days,
            Outcome.pick_return,
            Outcome.benchmark_return,
            Outcome.excess_return,
        )
        .join(rec, rec.id == Outcome.recommendation_id)
        .join(Run, Run.id == rec.run_id)
        .where(*conditions)
    )
    with session_scope(engine) as session:
        # Core rows, unpacked by position: thousands per request, and the ORM row layer and
        # attribute lookups were most of the cost.
        connection = session.connection()
        rows = connection.execute(picks).all()
        by_id: dict[str, dict[int, OutcomeRow]] = {}
        for rec_id, horizon, pick, bench, excess in connection.execute(outcomes):
            by_id.setdefault(rec_id, {})[horizon] = OutcomeRow(
                float(pick), float(bench), float(excess)
            )
        return [
            PickRecord(
                recommendation_id=r.id,
                trade_date=r.trade_date,
                symbol=r.symbol,
                side=r.side,
                rank=r.rank,
                band=r.band,
                display_score=float(r.display_score),
                confidence=r.confidence,
                config_hash=r.config_hash,
                entry_price=r.entry_price,
                entry_date=r.entry_date,
                outcomes=by_id.get(r.id, {}),
            )
            for r in rows
        ]


def _summary(r: BacktestRun) -> BacktestSummary:
    return BacktestSummary(
        r.id, r.from_date, r.to_date, r.config_hash, r.state, r.created_at, r.finished_at, r.tickers
    )


def backtest_list(engine: Engine, limit: int) -> list[BacktestSummary]:
    """Backtest runs, newest first."""
    with session_scope(engine) as session:
        runs = session.scalars(
            sa.select(BacktestRun).order_by(BacktestRun.created_at.desc(), BacktestRun.id.desc())
        ).fetchmany(limit)
        return [_summary(r) for r in runs]


def backtest_detail(engine: Engine, backtest_id: str) -> BacktestDetail | None:
    """One backtest with its hypothetical picks and equity curve, or None."""
    with session_scope(engine) as session:
        run = session.get(BacktestRun, backtest_id)
        if run is None:
            return None
        version = session.scalar(
            sa.select(ConfigVersion.version).where(ConfigVersion.hash == run.config_hash)
        )
        picks = session.scalars(
            sa.select(BacktestPick)
            .where(BacktestPick.backtest_id == backtest_id)
            .order_by(BacktestPick.trade_date.desc(), BacktestPick.side, BacktestPick.rank)
        ).all()
        outs: dict[tuple[dt.date, str, int], dict[int, OutcomeRow]] = {}
        for o in session.scalars(
            sa.select(BacktestOutcome).where(BacktestOutcome.backtest_id == backtest_id)
        ):
            outs.setdefault((o.trade_date, o.side, o.rank), {})[o.horizon_days] = _outcome(o)
        curve = session.scalars(
            sa.select(BacktestEquity)
            .where(BacktestEquity.backtest_id == backtest_id)
            .order_by(BacktestEquity.date)
        ).all()
        return BacktestDetail(
            summary=_summary(run),
            config_version=version,
            picks=[
                PickRecord(
                    recommendation_id=f"{backtest_id}:{p.trade_date}:{p.side}:{p.rank}",
                    trade_date=p.trade_date,
                    symbol=p.symbol,
                    side=p.side,
                    rank=p.rank,
                    band=p.band,
                    display_score=float(p.display_score),
                    confidence=p.confidence,
                    config_hash=run.config_hash,
                    entry_price=p.entry_price,
                    entry_date=p.entry_date,
                    outcomes=outs.get((p.trade_date, p.side, p.rank), {}),
                )
                for p in picks
            ],
            equity_curve=[
                EquityPoint(c.date, c.strategy_equity, c.benchmark_equity) for c in curve
            ],
            rule_variants=(run.summary or {}).get("rule_variants"),
        )
