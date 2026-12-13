# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""TS-TRD-060: docs/RISK_AND_TRADING.md numbers match config/scoring.yaml and Settings defaults."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from supertrends.scoring import confidence
from supertrends.scoring.config import load_scoring_config
from supertrends.settings import Settings

REPO = Path(__file__).resolve().parents[3]
DOC = (REPO / "docs" / "RISK_AND_TRADING.md").read_text(encoding="utf-8")
CFG = load_scoring_config(REPO / "config" / "scoring.yaml")
FIELDS = Settings.model_fields
FLAT = " ".join(DOC.split())


def _default(name: str) -> object:
    return FIELDS[name].default


def _num(value: object) -> str:
    """Whole floats print without a decimal point (65.0 -> "65"), others as written."""
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else f"{value:g}"
    return str(value)


def _has(text: str) -> bool:
    """Whitespace-insensitive: line wrapping in the doc never breaks a check."""
    return " ".join(text.split()) in FLAT


def test_ts_trd_060_confidence_deductions_match_code_and_config() -> None:
    rows = re.findall(r"^\|[^|\n]+\|\s*(\d+)\s*\|\s*$", DOC, flags=re.MULTILINE)
    expected = [
        confidence.ATR_RANK_PENALTY,
        confidence.DEGRADED_PENALTY,
        confidence.WEEKLY_DISAGREE_PENALTY,
        float(CFG.ripster.confidence_stack_conflict_penalty),
        confidence.EVENT_RISK_PENALTY,
    ]
    assert [float(r) for r in rows] == expected
    assert _has(f"ATR percentile rank above {_num(CFG.volatility.extreme_atr_rank)}")
    assert _has(f"earnings within {_num(CFG.events.earnings_window_days)} trading days")


def test_ts_trd_060_selection_gates_match_config() -> None:
    t = CFG.thresholds
    sel = CFG.selection
    checks = [
        f"display score of at least {_num(t.buy_display_min)}",
        f"shifted by {_num(t.market_regime_threshold_shift)}",
        f"display score at most {_num(t.sell_display_max)}",
        f"confidence of at least {_num(t.min_confidence)}",
        f"at least\n{_num(CFG.min_history_bars)} daily bars",
        f"At most {_num(sel.max_buys)} buys and {_num(sel.max_sells)} sells",
        f"{_num(sel.correlation_window)}-day return correlation",
        f"is above {sel.correlation_max:g}",
        f"ATR length {_num(CFG.supertrend.atr_length)}, factor\n{CFG.supertrend.factor:.1f}",
        f"below {_num(CFG.track_record.small_sample)}",
    ]
    assert t.fundamentals_threshold_shift == t.market_regime_threshold_shift
    missing = [c for c in checks if not _has(c)]
    assert missing == []
    assert _has(f"{int(CFG.liquidity.min_avg_dollar_volume_20d):,}")


@pytest.mark.parametrize(
    ("text", "field"),
    [
        ("plus {} x ATR14", "trading_max_gap_atr"),
        ("minus {} x ATR14", "trading_catastrophic_stop_atr"),
        ("risk {}% of account equity", "trading_risk_per_trade_pct"),
        ("capped at {}% of equity", "trading_max_position_pct"),
        ("({} USD per pick)", "trading_notional_per_pick_usd"),
        ("at most {} open positions", "trading_max_open_positions"),
        ("at most {} new buys per day", "trading_max_daily_new_positions"),
        ("reached {} sessions", "trading_max_hold_sessions"),
        ("falls {}% below its peak", "trading_max_drawdown_pct"),
    ],
)
def test_ts_trd_060_paper_rules_match_settings_defaults(text: str, field: str) -> None:
    value = _default(field)
    rendered = f"{value:.1f}" if field.endswith("_atr") else _num(value)
    assert _has(text.format(rendered)), text.format(rendered)


def test_ts_trd_060_defaults_off_paper_host_and_approved_choices() -> None:
    assert _default("trading_enabled") is False
    assert _default("trading_allow_short") is False
    assert _default("trading_trail_stop") is False
    assert _default("trading_sizing") == "risk"
    assert _has("**off by default**")
    assert _has("paper-api.alpaca.markets")
    for phrase in (
        "not in `config/scoring.yaml`",
        "GTC OTO limit orders, cancelled at the next run if unfilled",
        "even if the ticker is still a Buy",
        "**Gaps fill at the open.**",
        "at least 50 closed\npaper trades",
        "not investment advice",
    ):
        assert _has(phrase), phrase
