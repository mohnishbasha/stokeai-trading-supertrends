# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Point-in-time reads of fundamentals and earnings dates for scoring (FR-115, FR-116; S5-T04).

`load_fundamentals_context` is what the daily run and the backtest call: for each symbol it
returns the Factor 11 inputs built only from quarters with `known_at` on or before the scoring
date (see `scoring.fundamentals_inputs`), plus `days_to_earnings` in XNYS trading days. ETFs get
`{"etf": True}`; a stock with no known quarter gets `fundamentals=None`. Both score as `missing`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from supertrends.data.calendar import sessions_between
from supertrends.data.models import BarDaily, EarningsCalendar, Fundamental, Ticker
from supertrends.scoring.fundamentals_inputs import (
    VALUATION_HISTORY_DAYS,
    QuarterRow,
    derive_fundamentals_inputs,
)

__all__ = [
    "FundamentalsContext",
    "days_to_earnings",
    "load_fundamentals_context",
    "load_quarter_rows",
    "trading_days_until",
]


@dataclass(frozen=True)
class FundamentalsContext:
    """Per-symbol scoring inputs: Factor 11 inputs (None: missing) and days to earnings."""

    fundamentals: dict[str, Any] | None
    days_to_earnings: int | None


def trading_days_until(as_of: date, target: date) -> int:
    """XNYS sessions after `as_of` up to and including `target` (0 when `target <= as_of`)."""
    return sum(1 for s in sessions_between(as_of, target) if s > as_of)


def _cutoff(as_of: date) -> datetime:
    """The first instant after the scoring day (UTC): a row is visible when known before it."""
    return datetime.combine(as_of + timedelta(days=1), time.min, tzinfo=UTC)


def load_quarter_rows(
    session: Session, symbols: Sequence[str], as_of: date
) -> dict[str, list[QuarterRow]]:
    """Stored quarters per symbol with `known_at` before the end of `as_of` (point in time)."""
    out: dict[str, list[QuarterRow]] = {s: [] for s in symbols}
    stmt = (
        sa.select(
            Fundamental.symbol, Fundamental.period_end, Fundamental.known_at, Fundamental.metrics
        )
        .where(Fundamental.symbol.in_(list(symbols)), Fundamental.known_at < _cutoff(as_of))
        .order_by(Fundamental.symbol, Fundamental.period_end, Fundamental.known_at)
    )
    for symbol, period_end, known_at, metrics in session.execute(stmt):
        out[symbol].append(QuarterRow(period_end, known_at, metrics))
    return out


def days_to_earnings(
    session: Session, symbols: Sequence[str], as_of: date
) -> dict[str, int | None]:
    """Trading days from `as_of` to each symbol's next stored earnings date (None: none known)."""
    stmt = (
        sa.select(EarningsCalendar.symbol, sa.func.min(EarningsCalendar.date))
        .where(EarningsCalendar.symbol.in_(list(symbols)), EarningsCalendar.date >= as_of)
        .group_by(EarningsCalendar.symbol)
    )
    nxt: dict[str, date] = {symbol: first for symbol, first in session.execute(stmt).all()}  # noqa: C416
    return {s: (trading_days_until(as_of, nxt[s]) if s in nxt else None) for s in symbols}


def _closes(
    session: Session, symbols: Sequence[str], as_of: date
) -> dict[str, list[tuple[date, float]]]:
    out: dict[str, list[tuple[date, float]]] = {s: [] for s in symbols}
    stmt = (
        sa.select(BarDaily.symbol, BarDaily.date, BarDaily.close)
        .where(
            BarDaily.symbol.in_(list(symbols)),
            BarDaily.date <= as_of,
            BarDaily.date > as_of - timedelta(days=VALUATION_HISTORY_DAYS),
        )
        .order_by(BarDaily.symbol, BarDaily.date)
    )
    for symbol, day, close in session.execute(stmt):
        out[symbol].append((day, close))
    return out


def load_fundamentals_context(
    session: Session, symbols: Sequence[str], as_of: date
) -> dict[str, FundamentalsContext]:
    """Factor 11 inputs and days to earnings for each symbol as of `as_of`."""
    wanted = sorted(set(symbols))
    if not wanted:
        return {}
    etfs = set(
        session.scalars(
            sa.select(Ticker.symbol).where(Ticker.symbol.in_(wanted), Ticker.type == "etf")
        )
    )
    rows = load_quarter_rows(session, [s for s in wanted if s not in etfs], as_of)
    closes = _closes(session, [s for s, r in rows.items() if r], as_of)
    earnings = days_to_earnings(session, wanted, as_of)
    out: dict[str, FundamentalsContext] = {}
    for symbol in wanted:
        inputs: dict[str, Any] | None
        if symbol in etfs:
            inputs = {"etf": True}
        else:
            inputs = derive_fundamentals_inputs(rows[symbol], closes.get(symbol, []), as_of)
        out[symbol] = FundamentalsContext(inputs, earnings[symbol])
    return out
