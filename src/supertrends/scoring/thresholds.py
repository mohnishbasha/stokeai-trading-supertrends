# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Market regime and per-ticker threshold shifts (FR-320 to FR-322; S5-T05).

`market_regime_from_directions` maps the daily Supertrend direction of QQQ and SPY to
`risk_off`, `risk_on` or `neutral`. `threshold_shifts` returns the additive shift of the buy
and sell display thresholds for one ticker (market regime plus fundamentals score) and the text
of each shift that fired. Both are pure and read only the config; no LLM output reaches them.
"""

from __future__ import annotations

from dataclasses import dataclass

from supertrends.scoring.config import ScoringConfig

__all__ = [
    "NEUTRAL",
    "RISK_OFF",
    "RISK_ON",
    "ThresholdShifts",
    "market_regime_from_directions",
    "threshold_shifts",
]

RISK_ON = "risk_on"
RISK_OFF = "risk_off"
NEUTRAL = "neutral"


@dataclass(frozen=True)
class ThresholdShifts:
    """`buy` raises the buy bar and `sell` lowers the sell bar, in display points (>= 0)."""

    buy: float = 0.0
    sell: float = 0.0
    adjustments: tuple[str, ...] = ()


def market_regime_from_directions(qqq: int | None, spy: int | None) -> str:
    """Both benchmarks down is `risk_off`, both up `risk_on`; mixed or unknown is `neutral`."""
    if qqq is None or spy is None:
        return NEUTRAL
    if qqq < 0 and spy < 0:
        return RISK_OFF
    if qqq > 0 and spy > 0:
        return RISK_ON
    return NEUTRAL


def _fmt(points: float) -> str:
    return f"{points:g}"


def threshold_shifts(
    market_regime: str | None, fundamentals_score: float | None, config: ScoringConfig
) -> ThresholdShifts:
    """Shifts for one ticker. `fundamentals_score` is None when the factor is missing."""
    t = config.thresholds
    buy = 0.0
    sell = 0.0
    fired: list[str] = []
    if market_regime == RISK_OFF:
        buy += t.market_regime_threshold_shift
        fired.append(f"risk-off market: buy threshold +{_fmt(t.market_regime_threshold_shift)}")
    elif market_regime == RISK_ON:
        sell += t.market_regime_threshold_shift
        fired.append(f"risk-on market: sell threshold -{_fmt(t.market_regime_threshold_shift)}")
    if fundamentals_score is not None:
        if fundamentals_score <= t.weak_fundamentals_score:
            buy += t.fundamentals_threshold_shift
            fired.append(
                f"weak fundamentals: buy threshold +{_fmt(t.fundamentals_threshold_shift)}"
            )
        elif fundamentals_score >= t.strong_fundamentals_score:
            sell += t.fundamentals_threshold_shift
            fired.append(
                f"strong fundamentals: sell threshold -{_fmt(t.fundamentals_threshold_shift)}"
            )
    return ThresholdShifts(buy, sell, tuple(fired))
