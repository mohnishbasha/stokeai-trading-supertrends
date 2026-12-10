# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Factor 11, Fundamentals sub-scores (TS-SCR-160 to TS-SCR-175; FR-314, FR-315; S5-T04).

Expected values are derived by hand from the PRD anchors, never from the code under test.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Any

import pytest

from supertrends.scoring.config import ScoringConfig
from supertrends.scoring.factor import FactorContext, FactorResult, Quality
from supertrends.scoring.factors.fundamentals import FACTOR
from supertrends.scoring.weights import compute_weights
from tests.unit.scoring.cmp_support import make_results
from tests.unit.scoring.factor_support import evidence_by_name, load_cfg

AS_OF = date(2026, 11, 13)


@pytest.fixture(scope="module")
def cfg() -> ScoringConfig:
    return load_cfg()


def run(cfg: ScoringConfig, fundamentals: Mapping[str, Any] | None) -> FactorResult:
    ctx = FactorContext(config=cfg, as_of=AS_OF, fundamentals=fundamentals)
    return FACTOR.compute({}, ctx)


def only(cfg: ScoringConfig, **inputs: Any) -> FactorResult:
    """A fundamentals input with a single sub-score input set and fresh data."""
    return run(cfg, {"age_days": 10, **inputs})


def sub(result: FactorResult, name: str) -> float:
    value = evidence_by_name(result)[name][0]
    assert isinstance(value, float)
    return value


@pytest.mark.parametrize(
    ("scenario", "growth", "expected"),
    [
        ("minus_10pct_gives_minus_20", -0.10, -20.0),  # TS-SCR-160
        ("plus_20pct_gives_plus_20", 0.20, 20.0),  # TS-SCR-161
        ("plus_5pct_interpolates_linearly", 0.05, 0.0),  # TS-SCR-162
        ("beyond_range_clips_at_20", 0.40, 20.0),  # TS-SCR-163
        ("below_range_clips_at_minus_20", -0.50, -20.0),
        ("plus_12_5pct_is_half_of_upper_half", 0.125, 10.0),
    ],
)
def test_revenue_growth_sub_score(
    cfg: ScoringConfig, scenario: str, growth: float, expected: float
) -> None:
    res = only(cfg, revenue_growth_yoy=growth)
    assert sub(res, "revenue_growth_score") == pytest.approx(expected), scenario
    assert res.score == pytest.approx(expected)


@pytest.mark.parametrize(
    ("growth", "expected"),
    [(-0.20, -20.0), (0.30, 20.0), (0.05, 0.0), (0.175, 10.0), (1.0, 20.0)],
)
def test_eps_growth_sub_score(cfg: ScoringConfig, growth: float, expected: float) -> None:
    """TS-SCR-164: -20% to -20, +30% to +20, linear between, clipped."""
    res = only(cfg, eps_growth_yoy=growth)
    assert sub(res, "eps_growth_score") == pytest.approx(expected)


@pytest.mark.parametrize(
    ("pts", "expected"), [(-3.0, -15.0), (3.0, 15.0), (0.0, 0.0), (1.5, 7.5), (-9.0, -15.0)]
)
def test_gross_margin_change_sub_score(cfg: ScoringConfig, pts: float, expected: float) -> None:
    """TS-SCR-165: -3pt to -15, +3pt to +15."""
    res = only(cfg, gross_margin_change_pts=pts)
    assert sub(res, "gross_margin_score") == pytest.approx(expected)


@pytest.mark.parametrize(
    ("margin", "expected"), [(-0.05, -15.0), (0.20, 15.0), (0.075, 0.0), (0.5, 15.0), (-0.3, -15.0)]
)
def test_fcf_margin_sub_score(cfg: ScoringConfig, margin: float, expected: float) -> None:
    """TS-SCR-166: -5% to -15, +20% to +15, linear."""
    res = only(cfg, fcf_margin_ttm=margin)
    assert sub(res, "fcf_margin_score") == pytest.approx(expected)


@pytest.mark.parametrize(
    ("scenario", "ratio", "expected"),
    [
        ("le_1_gives_plus_10", 1.0, 10.0),  # TS-SCR-167
        ("negative_net_debt_gives_plus_10", -2.0, 10.0),
        ("ge_4_gives_minus_10", 4.0, -10.0),  # TS-SCR-168
        ("far_above_4_clips", 9.0, -10.0),
        ("two_and_a_half_is_zero", 2.5, 0.0),  # TS-SCR-169 (FR-314 example)
        ("zero_point_five_gives_plus_10", 0.5, 10.0),
        ("three_quarters_of_range", 3.25, -5.0),
    ],
)
def test_net_debt_ebitda_sub_score(
    cfg: ScoringConfig, scenario: str, ratio: float, expected: float
) -> None:
    res = only(cfg, net_debt_to_ebitda=ratio)
    assert sub(res, "net_debt_score") == pytest.approx(expected), scenario


@pytest.mark.parametrize(
    ("scenario", "pct", "expected"),
    [
        ("10th_percentile_gives_plus_20", 10.0, 20.0),  # TS-SCR-170
        ("90th_percentile_gives_minus_20", 90.0, -20.0),  # TS-SCR-171
        ("50th_percentile_is_zero", 50.0, 0.0),  # FR-314 example
        ("5th_percentile_clips_to_plus_20", 5.0, 20.0),  # FR-314 example
        ("99th_percentile_clips", 99.0, -20.0),
        ("30th_percentile", 30.0, 10.0),
    ],
)
def test_valuation_sub_score(
    cfg: ScoringConfig, scenario: str, pct: float, expected: float
) -> None:
    res = only(cfg, valuation_percentile=pct, valuation_basis="trailing_pe")
    assert sub(res, "valuation_score") == pytest.approx(expected), scenario


def test_negative_earnings_uses_ev_sales_percentile(cfg: ScoringConfig) -> None:
    """TS-SCR-172: the valuation basis is reported in the evidence."""
    res = only(cfg, valuation_percentile=10.0, valuation_basis="ev_sales")
    ev = evidence_by_name(res)
    assert ev["valuation_basis"][0] == "ev_sales"
    assert sub(res, "valuation_score") == pytest.approx(20.0)
    res_pe = only(cfg, valuation_percentile=10.0, valuation_basis="trailing_pe")
    assert evidence_by_name(res_pe)["valuation_basis"][0] == "trailing_pe"


def test_sum_of_sub_scores_and_clip(cfg: ScoringConfig) -> None:
    """TS-SCR-173: the factor score is the sum clipped to -100..100 (all maxima sum to 100)."""
    best = only(
        cfg,
        revenue_growth_yoy=0.2,
        eps_growth_yoy=0.3,
        gross_margin_change_pts=3.0,
        fcf_margin_ttm=0.2,
        net_debt_to_ebitda=0.0,
        valuation_percentile=0.0,
        valuation_basis="trailing_pe",
    )
    assert best.score == pytest.approx(100.0)
    worst = only(
        cfg,
        revenue_growth_yoy=-0.5,
        eps_growth_yoy=-0.9,
        gross_margin_change_pts=-9.0,
        fcf_margin_ttm=-0.5,
        net_debt_to_ebitda=9.0,
        valuation_percentile=100.0,
        valuation_basis="trailing_pe",
    )
    assert worst.score == pytest.approx(-100.0)
    mixed = only(cfg, revenue_growth_yoy=0.2, eps_growth_yoy=-0.2, fcf_margin_ttm=0.2)
    assert mixed.score == pytest.approx(20 - 20 + 15)


def test_unavailable_sub_inputs_contribute_zero_and_are_reported(cfg: ScoringConfig) -> None:
    res = only(cfg, revenue_growth_yoy=0.2, eps_growth_yoy=None)
    assert res.quality is Quality.OK
    assert res.score == pytest.approx(20.0)
    assert evidence_by_name(res)["eps_growth_score"][0] is None


def test_no_usable_sub_input_is_missing(cfg: ScoringConfig) -> None:
    res = only(cfg, revenue_growth_yoy=None)
    assert res.is_missing


@pytest.mark.parametrize("fundamentals", [None, {"etf": True}])
def test_etf_or_no_fundamentals_is_missing(
    cfg: ScoringConfig, fundamentals: Mapping[str, Any] | None
) -> None:
    """TS-SCR-174: QQQ and SPY have no fundamentals: missing, score 0."""
    res = run(cfg, fundamentals)
    assert res.quality is Quality.MISSING
    assert res.score == 0
    assert res.weight_multiplier == 1.0


@pytest.mark.parametrize(
    ("age", "quality", "multiplier"),
    [(120, Quality.OK, 1.0), (121, Quality.DEGRADED, 0.5), (130, Quality.DEGRADED, 0.5)],
)
def test_older_than_120_days_is_degraded_with_weight_halved(
    cfg: ScoringConfig, age: int, quality: Quality, multiplier: float
) -> None:
    """TS-SCR-175: boundary 120 versus 121 days; the score itself is unchanged."""
    res = run(cfg, {"age_days": age, "revenue_growth_yoy": 0.2})
    assert res.quality is quality
    assert res.weight_multiplier == multiplier
    assert res.score == pytest.approx(20.0)


def test_every_evidence_item_has_a_reason_and_names_are_unique(cfg: ScoringConfig) -> None:
    res = only(cfg, revenue_growth_yoy=0.2, valuation_percentile=40.0, valuation_basis="ev_sales")
    assert all(e.reason for e in res.evidence)
    evidence_by_name(res)


def test_etf_weight_is_redistributed_across_the_other_factors(cfg: ScoringConfig) -> None:
    """FR-315: QQQ gets `missing`, weight 0, and the other eleven weights sum to 100."""
    ctx = FactorContext(config=cfg, as_of=date(2026, 11, 13), fundamentals={"etf": True})
    fund = FACTOR.compute({}, ctx)
    assert fund.quality == Quality.MISSING
    detail = compute_weights(make_results(missing=("fundamentals",)), cfg)
    assert detail.weights["fundamentals"] == 0.0
    assert sum(detail.weights.values()) == pytest.approx(100.0)
