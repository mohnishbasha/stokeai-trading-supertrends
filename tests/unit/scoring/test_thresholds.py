# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Market regime and threshold shifts (FR-320 to FR-322, TS-REG-015 to TS-REG-023; S5-T05)."""

from __future__ import annotations

import pytest

from supertrends.scoring.composite import score_ticker
from supertrends.scoring.config import ScoringConfig
from supertrends.scoring.factor import FactorContext
from supertrends.scoring.thresholds import market_regime_from_directions, threshold_shifts
from tests.unit.scoring.cmp_support import AS_OF, load_cfg, make_results, make_snapshot


@pytest.fixture(scope="module")
def cfg() -> ScoringConfig:
    return load_cfg()


def test_fundamentals_minus_40_raises_buy_threshold_5(cfg: ScoringConfig) -> None:
    s = threshold_shifts(None, -40.0, cfg)
    assert (s.buy, s.sell) == (5.0, 0.0)


def test_fundamentals_minus_39_no_buy_shift(cfg: ScoringConfig) -> None:
    assert threshold_shifts(None, -39.0, cfg).buy == 0.0


def test_fundamentals_plus_40_lowers_sell_threshold_5(cfg: ScoringConfig) -> None:
    s = threshold_shifts(None, 40.0, cfg)
    assert (s.buy, s.sell) == (0.0, 5.0)
    assert threshold_shifts(None, 39.0, cfg).sell == 0.0


def test_missing_fundamentals_no_shift(cfg: ScoringConfig) -> None:
    s = threshold_shifts("neutral", None, cfg)
    assert (s.buy, s.sell, s.adjustments) == (0.0, 0.0, ())


@pytest.mark.parametrize(
    ("qqq", "spy", "expected"),
    [
        (-1, -1, "risk_off"),
        (1, 1, "risk_on"),
        (1, -1, "neutral"),
        (-1, 1, "neutral"),
        (None, -1, "neutral"),
        (-1, None, "neutral"),
    ],
)
def test_market_regime_from_benchmark_directions(
    qqq: int | None, spy: int | None, expected: str
) -> None:
    assert market_regime_from_directions(qqq, spy) == expected


def test_risk_off_raises_buy_5_risk_on_lowers_sell_5(cfg: ScoringConfig) -> None:
    assert (
        threshold_shifts("risk_off", 0.0, cfg).buy,
        threshold_shifts("risk_off", 0.0, cfg).sell,
    ) == (5.0, 0.0)
    assert (
        threshold_shifts("risk_on", 0.0, cfg).buy,
        threshold_shifts("risk_on", 0.0, cfg).sell,
    ) == (0.0, 5.0)
    assert threshold_shifts("neutral", 0.0, cfg).adjustments == ()


def test_adjustments_stack_risk_off_plus_weak_fundamentals_buy_75(cfg: ScoringConfig) -> None:
    s = threshold_shifts("risk_off", -50.0, cfg)
    assert cfg.thresholds.buy_display_min + s.buy == 75.0


def test_adjustments_stack_risk_on_plus_strong_fundamentals_sell_25(cfg: ScoringConfig) -> None:
    s = threshold_shifts("risk_on", 40.0, cfg)
    assert cfg.thresholds.sell_display_max - s.sell == 25.0


def test_adjustments_list_records_every_fired_shift(cfg: ScoringConfig) -> None:
    s = threshold_shifts("risk_off", -50.0, cfg)
    assert s.adjustments == (
        "risk-off market: buy threshold +5",
        "weak fundamentals: buy threshold +5",
    )
    t = threshold_shifts("risk_on", 45.0, cfg)
    assert t.adjustments == (
        "risk-on market: sell threshold -5",
        "strong fundamentals: sell threshold -5",
    )


def test_score_card_carries_shifts_and_lists_every_fired_adjustment(cfg: ScoringConfig) -> None:
    """TS-REG-023: regime, earnings and threshold shifts are all listed on the score card."""

    ctx = FactorContext(
        config=cfg, as_of=AS_OF, regime="trending", days_to_earnings=3, market_regime="risk_off"
    )
    card = score_ticker(make_snapshot(), make_results({"fundamentals": -50.0}), ctx)
    assert card.adjustments == (
        "trending regime",
        "earnings in 3 days",
        "risk-off market: buy threshold +5",
        "weak fundamentals: buy threshold +5",
    )
    assert (card.buy_threshold_shift, card.sell_threshold_shift) == (10.0, 0.0)
    assert card.market_regime == "risk_off"
    assert card.event_risk is True
    assert sum(card.weights.values()) == pytest.approx(100.0)


def test_missing_fundamentals_card_has_no_fundamentals_shift(cfg: ScoringConfig) -> None:

    ctx = FactorContext(config=cfg, as_of=AS_OF, market_regime="neutral")
    card = score_ticker(make_snapshot(), make_results(missing=("fundamentals",)), ctx)
    assert (card.buy_threshold_shift, card.sell_threshold_shift) == (0.0, 0.0)
