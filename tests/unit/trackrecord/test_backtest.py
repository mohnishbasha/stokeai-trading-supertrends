# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Backtest engine, pure parts (S6-T03, TEST_PLAN section 10.10): outcomes, curve, leak check."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from supertrends.indicators.registry import Bundle
from supertrends.scoring.config import ScoringConfig, load_scoring_config
from supertrends.scoring.snapshot import compute_snapshot
from supertrends.trackrecord import backtest as bt
from tests.unit.indicators.lookahead_support import make_bundle

CONFIG = Path(__file__).resolve().parents[3] / "config" / "scoring.yaml"
SESSIONS = [
    date(2026, 11, 3),
    date(2026, 11, 4),
    date(2026, 11, 5),
    date(2026, 11, 6),
    date(2026, 11, 9),
]
TRADE = date(2026, 11, 2)


@pytest.fixture(scope="module")
def cfg() -> ScoringConfig:
    return load_scoring_config(CONFIG)


def _bars(opens: list[float], closes: list[float]) -> bt.SymbolBars:
    n = len(closes)
    dates = np.array([d.isoformat() for d in SESSIONS[:n]], dtype="datetime64[D]")
    o, c = np.array(opens), np.array(closes)
    empty = np.zeros(0)
    return bt.SymbolBars.from_bundle(
        Bundle(
            dates,
            o,
            np.maximum(o, c),
            np.minimum(o, c),
            c,
            np.full(n, 1e6),
            np.zeros(0, dtype=np.int64),
            np.zeros(0, dtype="datetime64[m]"),
            empty,
            empty,
            empty,
            empty,
        )
    )


def _pick(symbol: str = "AAA", side: str = "buy", **extra: Any) -> bt.BacktestPickRow:
    return bt.BacktestPickRow(
        trade_date=TRADE,
        side=side,
        rank=1,
        symbol=symbol,
        display_score=Decimal("80.0"),
        confidence=0.7,
        band="strong",
        evidence={},
        **extra,
    )


BARS = {
    "AAA": _bars([100, 110, 121, 121, 121], [110, 121, 121, 121, 121]),
    "SPY": _bars([400, 404, 404, 404, 404], [404, 404, 404, 404, 404]),
}
LAST = SESSIONS[-1]


def test_unit_backtest_entry_is_next_session_open_and_outcomes_use_live_returns() -> None:
    day = bt.DayResult(TRADE, [_pick()], 1, [], "bull")
    (row,) = bt.measure_outcomes([day], BARS, LAST)
    assert row.entry_date == SESSIONS[0]
    assert row.entry_price == 100.0
    assert sorted(row.outcomes) == [1, 5]  # 10 and 20 sessions have not closed
    assert row.outcomes[1].pick_return == pytest.approx(0.10)
    assert row.outcomes[1].benchmark_return == pytest.approx(404 / 400 - 1)
    assert row.outcomes[5].pick_return == pytest.approx(0.21)
    assert row.outcomes[5].exit_date == SESSIONS[4]


def test_unit_backtest_pick_without_entry_bar_has_no_outcomes() -> None:
    day = bt.DayResult(TRADE, [_pick("ZZZ")], 1, [], "bull")
    (row,) = bt.measure_outcomes([day], BARS, LAST)
    assert row.entry_price is None
    assert row.entry_date is None
    assert row.outcomes == {}


def test_unit_backtest_equity_curve_matches_handcomputed_numbers() -> None:
    day = bt.DayResult(TRADE, [_pick(), _pick("AAA", "sell")], 1, [], "bull")
    picks = bt.measure_outcomes([day], BARS, LAST)
    curve = bt.build_equity_curve(picks, BARS, LAST)
    assert [e.date for e in curve] == SESSIONS
    assert [round(e.strategy, 6) for e in curve] == [110.0, 121.0, 121.0, 121.0, 121.0]
    assert [round(e.benchmark, 6) for e in curve] == [101.0] * 5


def test_unit_backtest_equity_curve_empty_without_buys() -> None:
    day = bt.DayResult(TRADE, [_pick(side="sell")], 1, [], "bull")
    assert bt.build_equity_curve(bt.measure_outcomes([day], BARS, LAST), BARS, LAST) == []


def test_unit_backtest_last_date_is_the_last_benchmark_bar() -> None:
    assert bt.last_date(BARS) == LAST


@pytest.mark.parametrize(
    ("count", "samples", "want"), [(0, 5, 0), (10, 0, 0), (3, 12, 3), (1, 1, 1)]
)
def test_unit_backtest_sample_indexes_sizes(count: int, samples: int, want: int) -> None:
    assert len(bt._sample_indexes(count, samples)) == want


def test_unit_backtest_sample_indexes_include_first_and_last() -> None:
    picked = bt._sample_indexes(100, 5)
    assert len(picked) == 5
    assert {0, 99} <= picked


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_unit_backtest_indicators_at_t_use_only_bars_up_to_t(seed: int, cfg: ScoringConfig) -> None:
    sb = bt.SymbolBars.from_bundle(make_bundle(seed, 330))
    for index in (260, 300, 329):
        day = sb.dates[index]
        full = compute_snapshot(sb.bundle, cfg, day)
        bt._check_lookahead("X", day, sb, full, cfg, compute_snapshot)


def test_unit_backtest_leaky_snapshot_function_raises_lookahead_error(
    cfg: ScoringConfig,
) -> None:
    sb = bt.SymbolBars.from_bundle(make_bundle(4, 330))
    day = sb.dates[280]

    def leaky(bundle: Bundle, config: ScoringConfig, as_of: date) -> dict[str, Any]:
        return compute_snapshot(bundle, config, bundle.dates[-1].item())

    with pytest.raises(bt.LookaheadError, match="look-ahead"):
        bt._check_lookahead("X", day, sb, leaky(sb.bundle, cfg, day), cfg, leaky)
