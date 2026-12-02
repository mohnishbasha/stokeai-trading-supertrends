# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Data-quality classification, holidays, delistings and splits (TS-ING-019 to 024, 036, 037)."""

import itertools
import statistics
from datetime import UTC, date, datetime

import pytest

from supertrends.data.calendar import last_completed_session, sessions_between
from supertrends.data.ingest_plan import new_splits
from supertrends.data.providers.fixture import FixtureProvider, FixtureUniverse
from supertrends.data.quality import classify_quality, longest_gap
from supertrends.runs.pipeline import classify_universe

LAST = date(2026, 11, 13)


def _history(end: date, count: int) -> list[date]:
    days = sessions_between(date(2024, 1, 1), end)
    return days[-count:]


def test_unit_quality_full_history_latest_session_is_ok() -> None:
    assert classify_quality(_history(LAST, 300), LAST) == "ok"


def test_unit_quality_fewer_than_250_bars_marks_insufficient_history() -> None:
    assert classify_quality(_history(LAST, 249), LAST) == "insufficient_history"
    assert classify_quality([], LAST) == "insufficient_history"


def test_unit_quality_exactly_250_bars_is_scoreable() -> None:
    assert classify_quality(_history(LAST, 250), LAST) == "ok"


def test_unit_quality_latest_bar_older_than_last_session_marks_stale() -> None:
    bars = _history(date(2026, 11, 11), 300)  # two sessions old
    assert classify_quality(bars, LAST) == "stale"


def test_unit_quality_gap_more_than_3_sessions_marks_degraded() -> None:
    bars = _history(LAST, 300)
    missing = set(bars[-60:-56])  # a 4 session gap
    assert longest_gap(bars, LAST, 252) == 0
    kept = [d for d in bars if d not in missing]
    assert longest_gap(kept, LAST, 252) == 4
    assert classify_quality(kept, LAST) == "degraded"


def test_unit_quality_gap_of_exactly_3_sessions_is_ok() -> None:
    bars = _history(LAST, 300)
    kept = [d for d in bars if d not in set(bars[-60:-57])]
    assert classify_quality(kept, LAST) == "ok"


def test_unit_quality_gap_outside_scoring_window_ignored() -> None:
    bars = _history(LAST, 400)
    kept = [d for d in bars if d not in set(bars[10:16])]  # far older than 252 sessions
    assert classify_quality(kept, LAST) == "ok"


def test_unit_ingest_holiday_does_not_mark_tickers_stale() -> None:
    # Thanksgiving 2026-11-26: the last completed session is Wednesday, which every ticker has.
    now = datetime(2026, 11, 26, 15, tzinfo=UTC)
    last = last_completed_session(now)
    assert last == date(2026, 11, 25)
    assert classify_quality(_history(last, 300), last) == "ok"


def test_unit_ingest_half_day_session_treated_as_complete_session() -> None:
    # The day after Thanksgiving closes at 13:00 ET and counts as a session once closed.
    now = datetime(2026, 11, 27, 19, tzinfo=UTC)  # 14:00 ET
    last = last_completed_session(now)
    assert last == date(2026, 11, 27)
    assert classify_quality(_history(last, 300), last) == "ok"
    assert classify_quality(_history(date(2026, 11, 25), 300), last) == "stale"


def test_unit_ingest_delisted_ticker_mid_history_marked_stale_not_scored() -> None:
    # TS-ING-036: bars that stop well before the trade date (a delisting) make the ticker
    # stale, and stale tickers are excluded before scoring (FR-412).
    full = _history(LAST, 300)
    long_delisted = _history(full[-60], 300)  # enough history, last bar 59 sessions ago
    assert classify_quality(long_delisted, LAST) == "stale"
    quality, excluded = classify_universe(
        ["FXA", "GONE"], {"FXA": full, "GONE": long_delisted}, LAST
    )
    assert quality == {"FXA": "ok", "GONE": "stale"}
    assert [(e.ticker, e.reason) for e in excluded] == [("GONE", "stale")]


def test_unit_ingest_adjusted_prices_used_for_returns_across_split() -> None:
    # TS-ING-037: ingest stores the provider's split-adjusted series as delivered (and refetches
    # the whole history when a new split appears), so returns across the ex-date are continuous.
    universe = FixtureUniverse(seed=20261114, end_date=LAST)
    market = FixtureProvider(universe)
    start = date(2023, 1, 1)
    (split,) = [a for a in market.corporate_actions("FXE", start, LAST) if a.kind == "split"]
    bars = list(market.daily_bars("FXE", start, LAST))
    closes = [b.close for b in bars]
    returns = [b / a - 1 for a, b in itertools.pairwise(closes)]
    at_ex = next(i for i, b in enumerate(bars) if b.ts.date() == split.ex_date) - 1
    typical = statistics.pstdev(returns)
    assert abs(returns[at_ex]) < 5 * typical  # no cliff on the ex-date
    # Unadjusted history (prices before the ex-date times the ratio) shows the cliff the
    # adjustment removes; this is what a refetch replaces.
    raw = [b.close * (split.ratio if b.ts.date() < split.ex_date else 1.0) for b in bars]
    raw_at_ex = raw[at_ex + 1] / raw[at_ex] - 1
    assert raw_at_ex == pytest.approx((1 + returns[at_ex]) / split.ratio - 1)
    assert raw_at_ex < -0.7
    # A split not seen before triggers the refetch; a known one does not.
    assert new_splits(set(), [split]) == [split]
    assert new_splits({(split.ex_date, "split")}, [split]) == []
