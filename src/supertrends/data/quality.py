# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Data-quality classification (PRD FR-107, FR-108; ARCHITECTURE section 4).

Pure logic, no database. A ticker is, in precedence order:

- `insufficient_history`: fewer than `min_history_bars` daily bars (default 250, config key
  `min_history_bars`), or none at all;
- `stale`: the latest daily bar is older than the last completed session. The caller passes
  the last completed session from the XNYS calendar, so a holiday never makes a ticker stale;
- `inconsistent`: the caller found a history problem with `history_problem`: bars from more
  than one provider inside the scoring window, or an overnight jump of more than
  `MAX_OVERNIGHT_JUMP` in the last `JUMP_LOOKBACK_SESSIONS` sessions with no split recorded on
  that date. Either means the stored series is not one continuous price history (ADR-140);
- `degraded`: a run of more than `MAX_GAP_SESSIONS` consecutive missing sessions inside the
  scoring window (the last `GAP_WINDOW_SESSIONS` sessions up to the latest bar);
- `ok` otherwise.

The result is returned to the caller; the daily run stores it per run in
`ticker_scores.data_quality` (ARCHITECTURE section 5, ticker_scores).
"""

import itertools
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from supertrends.data.calendar import sessions_between

Quality = Literal["ok", "degraded", "stale", "insufficient_history", "inconsistent"]

MIN_HISTORY_BARS = 250
MAX_GAP_SESSIONS = 3
GAP_WINDOW_SESSIONS = 252  # roughly one trading year
_CALENDAR_DAYS_PER_SESSION_WINDOW = 400  # generous calendar span covering the window
MAX_OVERNIGHT_JUMP = 0.5  # open versus prior close, either direction
JUMP_LOOKBACK_SESSIONS = 20


@dataclass(frozen=True)
class BarPoint:
    """The fields of one stored daily bar that the history check reads."""

    date: date
    open: float
    close: float
    provider: str


def history_problem(
    bars: Iterable[BarPoint],
    *,
    split_dates: Collection[date] = (),
    window: int = GAP_WINDOW_SESSIONS,
    lookback: int = JUMP_LOOKBACK_SESSIONS,
    max_jump: float = MAX_OVERNIGHT_JUMP,
) -> str | None:
    """Why the stored daily series is not one continuous history, or None when it is.

    Checks the last `window` bars for more than one provider, then the last `lookback`
    sessions for an overnight jump (open over prior close) above `max_jump` on a date with no
    recorded split.
    """
    recent = sorted(bars, key=lambda b: b.date)[-window:]
    providers = sorted({b.provider for b in recent})
    if len(providers) > 1:
        return f"bars from more than one provider in the scoring window: {', '.join(providers)}"
    splits = set(split_dates)
    for prev, cur in itertools.pairwise(recent[-(lookback + 1) :]):
        if prev.close <= 0 or cur.date in splits:
            continue
        jump = cur.open / prev.close - 1
        if abs(jump) > max_jump:
            return (
                f"unexplained overnight jump of {jump:+.0%} on {cur.date} "
                f"({prev.close:g} to {cur.open:g}) with no split recorded"
            )
    return None


def longest_gap(bar_dates: Iterable[date], last_session: date, window: int) -> int:
    """Longest run of consecutive missing sessions between the window start and the latest bar."""
    present = sorted(set(bar_dates))
    if not present:
        return 0
    latest = min(present[-1], last_session)
    span = sessions_between(latest - timedelta(days=_CALENDAR_DAYS_PER_SESSION_WINDOW), latest)
    in_window = span[-window:]
    have = set(present)
    longest = run = 0
    for session in in_window:
        if session in have:
            run = 0
        else:
            run += 1
            longest = max(longest, run)
    return longest


def classify_quality(  # noqa: PLR0913
    bar_dates: Iterable[date],
    last_session: date,
    *,
    min_history_bars: int = MIN_HISTORY_BARS,
    max_gap_sessions: int = MAX_GAP_SESSIONS,
    window: int = GAP_WINDOW_SESSIONS,
    problem: str | None = None,
) -> Quality:
    """Classify one ticker from its stored daily bar dates and the last completed session.

    `problem` is the `history_problem` result for the ticker; a non-empty one is `inconsistent`.
    """
    dates = sorted(set(bar_dates))
    if len(dates) < min_history_bars:
        return "insufficient_history"
    if dates[-1] < last_session:
        return "stale"
    if problem:
        return "inconsistent"
    if longest_gap(dates, last_session, window) > max_gap_sessions:
        return "degraded"
    return "ok"
