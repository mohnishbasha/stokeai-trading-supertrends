# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Forward-return math for the outcome tracker and the backtest (ADR-036, ADR-100).

Pure functions over adjusted prices; no database access. The entry session (the first session
after the trade date) counts as session 1 and the horizon-h exit is the close of session h, so
the 1-day return is the entry session's close over its open. The backtest reuses
`forward_return` and `window_return`, so live and hypothetical results share one definition.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache

from supertrends.data.calendar import is_session, sessions_between

__all__ = [
    "HORIZONS",
    "ForwardReturn",
    "exit_session",
    "forward_return",
    "next_session",
    "window_return",
]

HORIZONS: tuple[int, ...] = (1, 5, 10, 20)
_FACTOR_EPSILON = 1e-9
_LOOKAHEAD_DAYS = 14  # enough calendar days to contain the next session


@dataclass(frozen=True)
class ForwardReturn:
    """One outcome: pick and benchmark returns over the same sessions."""

    horizon: int
    exit_date: date
    pick_return: float
    benchmark_return: float
    excess_return: float
    adjustment_factor: float


@lru_cache(maxsize=4096)
def next_session(day: date) -> date:
    """The first XNYS session strictly after `day`."""
    found = sessions_between(day + timedelta(days=1), day + timedelta(days=_LOOKAHEAD_DAYS))
    if not found:
        msg = f"no trading session within {_LOOKAHEAD_DAYS} days after {day.isoformat()}"
        raise ValueError(msg)
    return found[0]


@lru_cache(maxsize=4096)
def exit_session(entry_session: date, horizon: int) -> date:
    """The session whose close ends horizon `horizon`; the entry session is session 1."""
    if horizon not in HORIZONS:
        msg = f"unsupported horizon {horizon}; expected one of {HORIZONS}"
        raise ValueError(msg)
    if not is_session(entry_session):
        msg = f"{entry_session.isoformat()} is not a trading session"
        raise ValueError(msg)
    window = sessions_between(entry_session, entry_session + timedelta(days=horizon * 2 + 14))
    return window[horizon - 1]


def window_return(
    entry_session: date,
    horizon: int,
    entry_price: float,
    closes: Mapping[date, float],
    last_closed: date,
) -> tuple[date, float] | None:
    """`(exit_date, close(exit) / entry_price - 1)`, or None when it cannot be computed yet.

    None when the exit session has not closed (`exit_date > last_closed`) or its bar is not
    stored. `closes` must be adjusted consistently with `entry_price`.
    """
    exit_date = exit_session(entry_session, horizon)
    if exit_date > last_closed or exit_date not in closes or entry_price <= 0:
        return None
    return exit_date, closes[exit_date] / entry_price - 1.0


def forward_return(  # noqa: PLR0913 - keyword-only description of one window
    *,
    entry_session: date,
    horizon: int,
    entry_price: float,
    closes: Mapping[date, float],
    benchmark_entry_open: float,
    benchmark_closes: Mapping[date, float],
    last_closed: date,
    entry_open_now: float | None = None,
) -> ForwardReturn | None:
    """Pick, benchmark and excess return over one horizon, or None before it has closed.

    `entry_price` is the adjusted open stored when the entry filled. When a later split
    re-adjusted history, `entry_open_now` is that same open in today's adjusted series; the
    ratio is the `adjustment_factor` and the return uses the rescaled entry price (section 4.5).
    Without it the factor is 1.0 (the backtest path).
    """
    factor = 1.0
    if entry_open_now is not None and entry_price > 0:
        factor = entry_open_now / entry_price
        if abs(factor - 1.0) < _FACTOR_EPSILON:
            factor = 1.0
    pick = window_return(entry_session, horizon, entry_price * factor, closes, last_closed)
    bench = window_return(
        entry_session, horizon, benchmark_entry_open, benchmark_closes, last_closed
    )
    if pick is None or bench is None:
        return None
    return ForwardReturn(
        horizon=horizon,
        exit_date=pick[0],
        pick_return=pick[1],
        benchmark_return=bench[1],
        excess_return=pick[1] - bench[1],
        adjustment_factor=factor,
    )
