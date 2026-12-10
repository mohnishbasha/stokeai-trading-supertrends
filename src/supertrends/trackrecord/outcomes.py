# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Outcome measurement against the database (ARCHITECTURE section 4.5, ADR-100).

1. `fill_entry_prices` sets `recommendations.entry_price` (once) to the adjusted open of the
   first session after the trade date, as soon as that session has a stored bar.
2. `compute_outcomes` inserts one `outcomes` row per (recommendation, horizon) whose exit
   session has closed and has a stored bar. Rows are never updated; a rerun inserts nothing
   for a pair that already has a row.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime

import sqlalchemy as sa
from sqlalchemy import Engine
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from supertrends.data.calendar import last_completed_session
from supertrends.data.db import session_scope
from supertrends.data.models import BarDaily, Outcome, Recommendation
from supertrends.trackrecord.returns import HORIZONS, forward_return, next_session

__all__ = [
    "BENCHMARK",
    "RefreshResult",
    "compute_outcomes",
    "fill_entry_prices",
    "refresh_outcomes",
]

log = logging.getLogger(__name__)

BENCHMARK = "SPY"


@dataclass(frozen=True)
class RefreshResult:
    """What one refresh changed."""

    entries_filled: int
    outcomes_inserted: int


def fill_entry_prices(session: Session, as_of: date) -> int:
    """Set `entry_price` and `entry_date` on picks whose next session has opened and is stored.

    `as_of` is the last completed session; an entry session after it is never filled. The
    database trigger allows exactly one NULL-to-value update, so a pick is never refilled.
    """
    pending = session.execute(
        sa.select(Recommendation.id, Recommendation.symbol, Recommendation.trade_date).where(
            Recommendation.entry_price.is_(None), Recommendation.trade_date < as_of
        )
    ).all()
    by_entry: dict[date, list[tuple[str, str]]] = defaultdict(list)
    for rec_id, symbol, trade_date in pending:
        entry = next_session(trade_date)
        if entry <= as_of:
            by_entry[entry].append((rec_id, symbol))
    filled = 0
    for entry, recs in by_entry.items():
        opens = dict(
            session.execute(
                sa.select(BarDaily.symbol, BarDaily.open).where(
                    BarDaily.date == entry, BarDaily.symbol.in_({s for _, s in recs})
                )
            ).all()
        )
        for rec_id, symbol in recs:
            if symbol not in opens:
                continue
            session.execute(
                sa.update(Recommendation)
                .where(Recommendation.id == rec_id, Recommendation.entry_price.is_(None))
                .values(entry_price=opens[symbol], entry_date=entry)
            )
            filled += 1
    return filled


def compute_outcomes(session: Session, as_of: date) -> int:
    """Insert every outcome whose horizon has closed; return the number of rows inserted."""
    done = (
        sa.select(Outcome.recommendation_id)
        .group_by(Outcome.recommendation_id)
        .having(sa.func.count() >= len(HORIZONS))
    )
    recs = session.execute(
        sa.select(
            Recommendation.id,
            Recommendation.symbol,
            Recommendation.entry_price,
            Recommendation.entry_date,
        ).where(
            Recommendation.entry_price.is_not(None),
            Recommendation.entry_date.is_not(None),
            Recommendation.entry_date <= as_of,
            Recommendation.id.not_in(done),
        )
    ).all()
    if not recs:
        return 0
    have: dict[str, set[int]] = defaultdict(set)
    for rec_id, horizon in session.execute(
        sa.select(Outcome.recommendation_id, Outcome.horizon_days).where(
            Outcome.recommendation_id.in_([r.id for r in recs])
        )
    ):
        have[rec_id].add(horizon)
    start = min(r.entry_date for r in recs)
    symbols = {r.symbol for r in recs} | {BENCHMARK}
    opens: dict[tuple[str, date], float] = {}
    closes: dict[str, dict[date, float]] = defaultdict(dict)
    for symbol, day, open_, close in session.execute(
        sa.select(BarDaily.symbol, BarDaily.date, BarDaily.open, BarDaily.close).where(
            BarDaily.symbol.in_(symbols), BarDaily.date >= start, BarDaily.date <= as_of
        )
    ):
        opens[symbol, day] = open_
        closes[symbol][day] = close
    rows: list[dict[str, object]] = []
    for rec in recs:
        bench_open = opens.get((BENCHMARK, rec.entry_date))
        pick_open = opens.get((rec.symbol, rec.entry_date))
        if bench_open is None or pick_open is None:
            continue
        for horizon in HORIZONS:
            if horizon in have[rec.id]:
                continue
            result = forward_return(
                entry_session=rec.entry_date,
                horizon=horizon,
                entry_price=rec.entry_price,
                entry_open_now=pick_open,
                closes=closes[rec.symbol],
                benchmark_entry_open=bench_open,
                benchmark_closes=closes[BENCHMARK],
                last_closed=as_of,
            )
            if result is not None:
                rows.append(
                    {
                        "recommendation_id": rec.id,
                        "horizon_days": horizon,
                        "exit_date": result.exit_date,
                        "pick_return": result.pick_return,
                        "benchmark_return": result.benchmark_return,
                        "excess_return": result.excess_return,
                        "adjustment_factor": result.adjustment_factor,
                    }
                )
    if not rows:
        return 0
    inserted = session.execute(
        insert(Outcome).values(rows).on_conflict_do_nothing().returning(Outcome.recommendation_id)
    )
    return len(inserted.all())


def refresh_outcomes(
    engine: Engine, *, as_of: date | None = None, now: datetime | None = None
) -> RefreshResult:
    """Fill entries then compute outcomes in one transaction. `as_of` defaults to the last
    completed session at `now`."""
    day = as_of or last_completed_session(now)
    with session_scope(engine) as session:
        filled = fill_entry_prices(session, day)
        session.flush()
        inserted = compute_outcomes(session, day)
    log.info("outcome refresh as_of=%s entries_filled=%d outcomes=%d", day, filled, inserted)
    return RefreshResult(entries_filled=filled, outcomes_inserted=inserted)
