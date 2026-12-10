# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Outcome tracker: forward-return math (S6-T01, TEST_PLAN section 10.9)."""

from __future__ import annotations

from datetime import date

import pytest

from supertrends.data.calendar import sessions_between
from supertrends.trackrecord.returns import (
    HORIZONS,
    exit_session,
    forward_return,
    next_session,
    window_return,
)

# Fixture window: the trade date is Monday 2026-11-02; the entry session (session 1) is
# 2026-11-03. Thanksgiving (2026-11-26) is closed, so session 20 is 2026-12-01.
TRADE_DATE = date(2026, 11, 2)
ENTRY = date(2026, 11, 3)
EXITS = {1: date(2026, 11, 3), 5: date(2026, 11, 9), 10: date(2026, 11, 16), 20: date(2026, 12, 1)}
SESSIONS = sessions_between(ENTRY, date(2026, 12, 31))


def _closes(base: float, step: float) -> dict[date, float]:
    """close of session n (entry = 1) is base + step * n."""
    return {d: base + step * (i + 1) for i, d in enumerate(SESSIONS)}


PICK = _closes(100.0, 1.0)
SPY = _closes(400.0, 2.0)
LAST = SESSIONS[-1]


def test_unit_outcomes_next_session_skips_weekend_and_holiday() -> None:
    assert next_session(date(2026, 10, 30)) == date(2026, 11, 2)
    assert next_session(date(2026, 11, 25)) == date(2026, 11, 27)
    assert next_session(TRADE_DATE) == ENTRY


def test_unit_outcomes_exit_session_counts_entry_as_session_one() -> None:
    assert {h: exit_session(ENTRY, h) for h in HORIZONS} == EXITS


def test_unit_outcomes_forward_returns_1_5_10_20_match_handcomputed_on_fixture() -> None:
    expected = {1: 0.01, 5: 0.05, 10: 0.10, 20: 0.20}
    for horizon, want in expected.items():
        got = window_return(ENTRY, horizon, 100.0, PICK, LAST)
        assert got is not None
        assert got == (EXITS[horizon], pytest.approx(want))


def test_unit_outcomes_spy_return_same_window_as_pick() -> None:
    expected = {1: (0.01, 0.005), 5: (0.05, 0.025), 10: (0.10, 0.05), 20: (0.20, 0.10)}
    for horizon, (pick, spy) in expected.items():
        res = forward_return(
            entry_session=ENTRY,
            horizon=horizon,
            entry_price=100.0,
            closes=PICK,
            benchmark_entry_open=400.0,
            benchmark_closes=SPY,
            last_closed=LAST,
        )
        assert res is not None
        assert res.exit_date == EXITS[horizon]
        assert res.pick_return == pytest.approx(pick)
        assert res.benchmark_return == pytest.approx(spy)
        assert res.excess_return == pytest.approx(pick - spy)
        assert res.adjustment_factor == 1.0


def test_unit_outcomes_not_computed_before_horizon_session_has_closed() -> None:
    # Session 5 is 2026-11-09: one day earlier is not closed, the day itself is.
    assert window_return(ENTRY, 5, 100.0, PICK, date(2026, 11, 6)) is None
    assert window_return(ENTRY, 5, 100.0, PICK, date(2026, 11, 9)) is not None
    # A stored bar for a session that has not closed yet is still ignored.
    assert window_return(ENTRY, 20, 100.0, PICK, date(2026, 11, 30)) is None


def test_unit_outcomes_missing_exit_bar_defers_the_outcome() -> None:
    closes = {d: c for d, c in PICK.items() if d != EXITS[5]}
    assert window_return(ENTRY, 5, 100.0, closes, LAST) is None
    res = forward_return(
        entry_session=ENTRY,
        horizon=5,
        entry_price=100.0,
        closes=PICK,
        benchmark_entry_open=400.0,
        benchmark_closes={d: c for d, c in SPY.items() if d != EXITS[5]},
        last_closed=LAST,
    )
    assert res is None


def test_unit_outcomes_sell_pick_return_is_not_sign_flipped() -> None:
    falling = _closes(100.0, -1.0)
    got = window_return(ENTRY, 5, 100.0, falling, LAST)
    assert got is not None
    assert got[1] == pytest.approx(-0.05)


def test_unit_outcomes_split_between_entry_and_exit_uses_adjusted_prices() -> None:
    # Entry open was stored as 100 before a 2-for-1 split; the refetched adjusted history now
    # shows 50 for that open and halves every close. The return must be the economic one.
    adjusted = {d: c / 2 for d, c in PICK.items()}
    res = forward_return(
        entry_session=ENTRY,
        horizon=5,
        entry_price=100.0,
        entry_open_now=50.0,
        closes=adjusted,
        benchmark_entry_open=400.0,
        benchmark_closes=SPY,
        last_closed=LAST,
    )
    assert res is not None
    assert res.adjustment_factor == pytest.approx(0.5)
    assert res.pick_return == pytest.approx(0.05)
    # Without the rescale the stored price would fake a -47.5 percent loss.
    naive = window_return(ENTRY, 5, 100.0, adjusted, LAST)
    assert naive is not None
    assert naive[1] == pytest.approx(-0.475)


def test_unit_outcomes_entry_must_be_a_session() -> None:
    with pytest.raises(ValueError, match="not a trading session"):
        exit_session(date(2026, 11, 7), 1)


def test_unit_outcomes_horizon_must_be_supported() -> None:
    with pytest.raises(ValueError, match="horizon"):
        exit_session(ENTRY, 3)
