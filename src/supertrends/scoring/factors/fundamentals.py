# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Factor 11, Fundamentals overlay (Signal Engine Specification 7.12; FR-314, FR-315; S5-T04).

Six sub-scores, each linear between two anchors and clipped to its range:

```
revenue growth YoY       +/- 20   -10% -> -20, +20% -> +20
EPS growth YoY           +/- 20   -20% -> -20, +30% -> +20
gross margin change      +/- 15   -3pt -> -15, +3pt -> +15
FCF margin (TTM)         +/- 15   -5% -> -15, +20% -> +15
net debt / EBITDA        +/- 10   <= 1 -> +10, >= 4 -> -10
valuation percentile     +/- 20   10th -> +20, 90th -> -20
score = clip(sum, -100, 100)
```

The inputs are derived from point-in-time quarterly financials by
`scoring.fundamentals_inputs.derive_fundamentals_inputs` and reach the factor through
`FactorContext.fundamentals`, so the factor is pure and never reads the database. An input that is
`None` (not derivable) contributes 0 and is reported. No fundamentals (an ETF such as QQQ or SPY,
or a ticker without data) or no usable input gives `missing`: the weight is redistributed. Data
whose latest `period_end` is older than `fundamentals.stale_days` is `degraded` and the weight is
multiplied by `fundamentals.stale_weight_multiplier`. `days_to_earnings` is not part of the score.

Context inputs (`FactorContext.fundamentals`):

* `age_days`, `revenue_growth_yoy` (ratio), `eps_growth_yoy` (ratio), `gross_margin_change_pts`,
  `fcf_margin_ttm` (ratio), `net_debt_to_ebitda`, `valuation_percentile` (0 to 100),
  `valuation_basis` (`trailing_pe` or `ev_sales`), `etf` (flag)
"""

from collections.abc import Mapping
from typing import Any

from supertrends.scoring.factor import (
    SCORE_MAX,
    SCORE_MIN,
    EvidenceItem,
    FactorContext,
    FactorResult,
    Quality,
    format_number,
)

FACTOR_ID = "fundamentals"
OWNER_TASK = "S5-T04"
INPUT_PATHS: tuple[str, ...] = ()

MISSING_REASON = "Fundamentals are not available for this ticker"
ETF_REASON = "Funds have no fundamentals"
NO_INPUT_REASON = "No fundamentals sub-score could be derived from the stored financials"

# (input key, evidence name, label, unit, low anchor, high anchor, range); the low anchor maps to
# -range and the high anchor to +range.
_LINEAR: tuple[tuple[str, str, str, str, float, float, float], ...] = (
    (
        "revenue_growth_yoy",
        "revenue_growth_score",
        "Revenue growth YoY",
        "ratio",
        -0.10,
        0.20,
        20.0,
    ),
    ("eps_growth_yoy", "eps_growth_score", "EPS growth YoY", "ratio", -0.20, 0.30, 20.0),
    (
        "gross_margin_change_pts",
        "gross_margin_score",
        "Gross margin change vs 4 quarters ago",
        "percentage points",
        -3.0,
        3.0,
        15.0,
    ),
    (
        "fcf_margin_ttm",
        "fcf_margin_score",
        "Free cash flow margin (TTM)",
        "ratio",
        -0.05,
        0.20,
        15.0,
    ),
)
NET_DEBT_GOOD = 1.0
NET_DEBT_BAD = 4.0
NET_DEBT_RANGE = 10.0
VALUATION_CHEAP_PCT = 10.0
VALUATION_RICH_PCT = 90.0
VALUATION_RANGE = 20.0
BASIS_LABEL = {"trailing_pe": "trailing P/E", "ev_sales": "EV/Sales"}


def _clip(value: float, limit: float) -> float:
    return max(-limit, min(limit, value))


def _linear(value: float, low: float, high: float, limit: float) -> float:
    """`low` maps to -limit, `high` to +limit, linear between, clipped outside."""
    return _clip(-limit + (value - low) * (2 * limit) / (high - low), limit)


def net_debt_sub_score(ratio: float) -> float:
    """+10 at or below 1, -10 at or above 4, linear between (zero at 2.5)."""
    return _clip(
        NET_DEBT_RANGE - (ratio - NET_DEBT_GOOD) * 2 * NET_DEBT_RANGE / 3.0, NET_DEBT_RANGE
    )


def valuation_sub_score(percentile: float) -> float:
    """+20 at the 10th percentile, -20 at the 90th, linear between (zero at the 50th)."""
    span = VALUATION_RICH_PCT - VALUATION_CHEAP_PCT
    raw = VALUATION_RANGE - (percentile - VALUATION_CHEAP_PCT) * 2 * VALUATION_RANGE / span
    return _clip(raw, VALUATION_RANGE)


def _number(data: Mapping[str, Any], key: str) -> float | None:
    value = data.get(key)
    if value is None or isinstance(value, bool):
        return None
    return float(value)


def _item(name: str, value: float | None, unit: str, reason: str) -> EvidenceItem:
    return EvidenceItem(name=name, value=value, unit=unit, reason=reason)


def _sub_scores(data: Mapping[str, Any]) -> list[tuple[EvidenceItem, float | None]]:
    out: list[tuple[EvidenceItem, float | None]] = []
    for key, name, label, unit, low, high, limit in _LINEAR:
        raw = _number(data, key)
        if raw is None:
            out.append((_item(name, None, "points", f"{label} is not available"), None))
            continue
        score = _linear(raw, low, high, limit)
        text = f"{format_number(raw)} {unit}" if unit != "ratio" else format_number(raw)
        out.append(
            (_item(name, score, "points", f"{label} is {text}: {format_number(score)}"), score)
        )
    ratio = _number(data, "net_debt_to_ebitda")
    if ratio is None:
        out.append(
            (_item("net_debt_score", None, "points", "Net debt / EBITDA is not available"), None)
        )
    else:
        score = net_debt_sub_score(ratio)
        reason = f"Net debt / EBITDA is {format_number(ratio)}: {format_number(score)}"
        out.append((_item("net_debt_score", score, "points", reason), score))
    pct = _number(data, "valuation_percentile")
    basis = str(data.get("valuation_basis") or "trailing_pe")
    if pct is None:
        out.append(
            (_item("valuation_score", None, "points", "Valuation history is not available"), None)
        )
    else:
        score = valuation_sub_score(pct)
        reason = (
            f"{BASIS_LABEL.get(basis, basis).capitalize()} sits at the {format_number(pct)}th "
            f"percentile of its own 3-year history: {format_number(score)}"
        )
        out.append((_item("valuation_score", score, "points", reason), score))
    return out


class _Fundamentals:
    id = FACTOR_ID
    input_paths = INPUT_PATHS

    def compute(self, snapshot: Mapping[str, Any], context: FactorContext) -> FactorResult:
        data = context.fundamentals
        if data is None:
            return FactorResult.missing(FACTOR_ID, reason=MISSING_REASON)
        if data.get("etf"):
            return FactorResult.missing(FACTOR_ID, reason=ETF_REASON)
        subs = _sub_scores(data)
        scored = [s for _, s in subs if s is not None]
        if not scored:
            return FactorResult.missing(FACTOR_ID, reason=NO_INPUT_REASON)
        score = max(SCORE_MIN, min(SCORE_MAX, sum(scored)))
        evidence = [item for item, _ in subs]
        age = _number(data, "age_days")
        stale = context.config.fundamentals
        degraded = age is not None and age > stale.stale_days
        if age is not None:
            reason = (
                f"Latest quarter ended {format_number(age)} days ago, older than "
                f"{stale.stale_days} days: weight x{format_number(stale.stale_weight_multiplier)}"
                if degraded
                else f"Latest quarter ended {format_number(age)} days ago"
            )
            evidence.append(_item("age_days", age, "days", reason))
        basis = data.get("valuation_basis")
        label = BASIS_LABEL.get(str(basis), "not available")
        evidence.append(
            EvidenceItem(
                name="valuation_basis",
                value=None if basis is None else str(basis),
                unit="basis",
                reason=f"Valuation basis: {label}",
            )
        )
        return FactorResult(
            factor_id=FACTOR_ID,
            score=score,
            quality=Quality.DEGRADED if degraded else Quality.OK,
            evidence=tuple(evidence),
            weight_multiplier=stale.stale_weight_multiplier if degraded else 1.0,
        )


FACTOR = _Fundamentals()
