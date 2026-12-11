# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Pure paper-account rules (TS-TRD-010 to TS-TRD-017, ADR-136)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import supertrends.trading as pkg
from supertrends.settings import Settings
from supertrends.trading import rules as tr

RULES = tr.TradingRules()


def test_unit_trading_rules_defaults_match_settings() -> None:
    """TS-TRD-010: the rule defaults are the settings defaults (one source of numbers)."""
    assert tr.TradingRules.from_settings(Settings(_env_file=None)) == RULES
    assert RULES.risk_per_trade_pct == 0.5
    assert RULES.max_position_pct == 10.0
    assert RULES.catastrophic_stop_atr == 1.0
    assert RULES.max_gap_atr == 1.5
    assert RULES.max_hold_sessions == 5
    assert RULES.max_open_positions == 10
    assert RULES.max_daily_new_positions == 3
    assert RULES.max_drawdown_pct == 15.0
    assert RULES.sizing == "risk"
    assert RULES.allow_short is False


def test_unit_trading_catastrophic_stop_sits_below_invalidation_by_atr() -> None:
    """TS-TRD-011: stop = invalidation - 1.0 x ATR14 (long), + for a short."""
    assert tr.stop_price("buy", 123.0, 2.0, RULES) == 121.0
    assert tr.stop_price("sell", 123.0, 2.0, RULES) == 125.0


def test_unit_trading_gap_guard_limit_is_close_plus_max_gap_atr() -> None:
    """TS-TRD-012: entry limit = signal close + 1.5 x ATR14 (minus for a short)."""
    assert tr.limit_price("buy", 129.5, 2.0, RULES) == 132.5
    assert tr.limit_price("sell", 129.5, 2.0, RULES) == 126.5


def test_unit_trading_risk_sizing_and_position_cap() -> None:
    """TS-TRD-013: floor(0.5% x equity / (entry - stop)), capped at 10% of equity."""
    s = tr.size_shares("buy", equity=100_000, entry=129.5, stop=121.0, rules=RULES)
    assert s == tr.Sizing(58, None)
    tight = tr.size_shares("buy", equity=100_000, entry=100.0, stop=99.5, rules=RULES)
    assert tight.shares == 100  # 1000 risk shares capped at 10% of equity / 100
    assert tr.size_shares("buy", equity=100_000, entry=100, stop=100, rules=RULES).reason == (
        "stop_not_below_entry"
    )
    assert tr.size_shares("buy", equity=100, entry=500, stop=400, rules=RULES).reason == (
        "below_one_share"
    )


def test_unit_trading_notional_sizing_fallback() -> None:
    """TS-TRD-013: `sizing: notional` buys floor(notional / entry), still capped."""
    rules = tr.TradingRules(sizing="notional", notional_per_pick_usd=1000)
    assert tr.size_shares("buy", equity=100_000, entry=129.5, stop=0, rules=rules).shares == 7


@pytest.mark.parametrize(
    ("close", "line", "direction", "expected"),
    [(124.0, 123.5, 1.0, False), (123.0, 123.5, 1.0, True), (124.0, 123.5, -1.0, True)],
)
def test_unit_trading_invalidation_uses_the_daily_close_and_direction(
    close: float, line: float, direction: float, expected: bool
) -> None:
    """TS-TRD-014: a daily close below the line, or a flip to -1, invalidates a long."""
    assert tr.invalidated("buy", tr.DailyTrend(close, line, direction, 2.0)) is expected


def test_unit_trading_intraday_wick_does_not_invalidate() -> None:
    """TS-TRD-014: only the close is read; a low far below the line does not count."""
    highs = [101.0 + 0.5 * i for i in range(60)]
    lows = [99.0 + 0.5 * i for i in range(60)]
    closes = [100.0 + 0.5 * i for i in range(60)]
    lows[-1] = 80.0  # a deep wick on the last bar, close stays high
    trend = tr.daily_trend(highs, lows, closes, atr_length=10, factor=3.0)
    assert trend is not None
    assert trend.direction == 1.0
    assert not tr.invalidated("buy", trend)


def test_unit_trading_drawdown_and_pnl() -> None:
    """TS-TRD-015: drawdown from peak in percent; P&L signed by side."""
    assert tr.drawdown_pct(100_000, 84_000) == pytest.approx(16.0)
    assert tr.drawdown_pct(0, 1) == 0.0
    assert tr.pnl("buy", 100, 110, 10) == 100.0
    assert tr.pnl("sell", 100, 110, 10) == -100.0


def test_unit_trading_stats_carry_sample_size_and_small_sample_flag() -> None:
    """TS-TRD-016: win rate, averages, expectancy and max drawdown with n; small when n < 20."""
    s = tr.trade_stats([100.0, -50.0, 200.0, -100.0])
    assert s.n == 4
    assert s.small_sample is True
    assert s.win_rate == 0.5
    assert s.avg_win == 150.0
    assert s.avg_loss == -75.0
    assert s.expectancy == 37.5
    assert s.max_drawdown == 100.0
    assert tr.trade_stats([1.0] * 20).small_sample is False
    empty = tr.trade_stats([])
    assert (empty.n, empty.win_rate, empty.expectancy) == (0, None, None)


def test_unit_trading_package_never_imports_narrative_or_llm_code() -> None:
    """TS-TRD-017: orders come only from deterministic evidence; no narrative or LLM import."""
    imported: set[str] = set()
    for path in Path(pkg.__file__).parent.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
            elif isinstance(node, ast.Import):
                imported.update(a.name for a in node.names)
    assert imported
    assert not {m for m in imported if "narrative" in m or "llm" in m}
