# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Track-record statistics (TS-TRK-009 to TS-TRK-018, TS-TRK-020; S6-T02)."""

from __future__ import annotations

import random
from datetime import date, timedelta

import pandas as pd
import pytest

from supertrends.trackrecord.stats import (
    HORIZONS,
    OutcomeRow,
    PickRecord,
    StatRow,
    compute_stats,
    excess_histogram,
)

BANDS = {"buy": ("Buy", "Strong Buy"), "sell": ("Sell", "Strong Sell")}


def pick(
    i: int, side: str, excess: dict[int, float], band: str | None = None, symbol: str | None = None
) -> PickRecord:
    return PickRecord(
        recommendation_id=f"rec-{i}",
        trade_date=date(2026, 1, 1) + timedelta(days=i),
        symbol=symbol or f"T{i}",
        side=side,
        rank=1,
        band=band or BANDS[side][0],
        display_score=70.0,
        confidence=60.0,
        config_hash="sha256:" + "a" * 64,
        entry_price=10.0,
        entry_date=None,
        outcomes={h: OutcomeRow(e + 0.01, 0.01, e) for h, e in excess.items()},
    )


def one(rows: list[StatRow], side: str, horizon: int, band: str | None = None) -> StatRow:
    (row,) = [r for r in rows if (r.side, r.horizon_days, r.band) == (side, horizon, band)]
    return row


def test_unit_stats_buy_hit_is_positive_excess_return_vs_spy() -> None:
    picks = [pick(1, "buy", {5: 0.03}), pick(2, "buy", {5: -0.01}), pick(3, "buy", {5: 0.02})]
    row = one(compute_stats(picks), "buy", 5)
    assert row.n == 3
    assert row.hit_rate == pytest.approx(2 / 3)


def test_unit_stats_sell_hit_is_negative_excess_return_vs_spy() -> None:
    picks = [pick(1, "sell", {5: -0.02}), pick(2, "sell", {5: 0.01}), pick(3, "sell", {5: -0.05})]
    row = one(compute_stats(picks), "sell", 5)
    assert row.hit_rate == pytest.approx(2 / 3)


def test_unit_stats_excess_return_exactly_zero_is_not_a_hit_either_side() -> None:
    rows = compute_stats([pick(1, "buy", {1: 0.0}), pick(2, "sell", {1: 0.0})])
    assert one(rows, "buy", 1).hit_rate == 0.0
    assert one(rows, "sell", 1).hit_rate == 0.0
    assert one(rows, "buy", 1).n == 1


def test_unit_stats_hit_rate_mean_median_worst_match_pandas_reference() -> None:
    rng = random.Random(7)  # noqa: S311 (test data)
    picks = [
        pick(
            i,
            side,
            {h: rng.gauss(0.002, 0.04) for h in HORIZONS if rng.random() < 0.8},
            band=rng.choice(BANDS[side]),
        )
        for i, side in enumerate(rng.choice(["buy", "sell"]) for _ in range(300))
    ]
    frame = pd.DataFrame(
        [
            {
                "side": p.side,
                "band": p.band,
                "h": h,
                "excess": o.excess_return,
                "id": p.recommendation_id,
            }
            for p in picks
            for h, o in p.outcomes.items()
        ]
    )
    rows = compute_stats(picks)
    checked = 0
    for (side, h), grp in frame.groupby(["side", "h"]):
        for band, sub in [(None, grp), *list(grp.groupby("band"))]:
            row = one(rows, str(side), int(h), band)  # type: ignore[arg-type]
            hit = (sub["excess"] > 0) if side == "buy" else (sub["excess"] < 0)
            assert row.n == len(sub)
            assert row.hit_rate == pytest.approx(hit.mean())
            assert row.mean_excess_pct == pytest.approx(sub["excess"].mean() * 100)
            assert row.median_excess_pct == pytest.approx(sub["excess"].median() * 100)
            worst = sub.loc[sub["excess"].idxmin() if side == "buy" else sub["excess"].idxmax()]
            assert row.worst is not None
            assert row.worst.recommendation_id == worst["id"]
            assert row.worst.excess_pct == pytest.approx(worst["excess"] * 100)
            checked += 1
    assert checked >= 20


def test_unit_stats_sample_size_reported_next_to_every_statistic() -> None:
    rows = compute_stats([pick(1, "buy", {5: 0.01}), pick(2, "buy", {1: 0.01})])
    assert all(isinstance(r.n, int) for r in rows)
    assert one(rows, "buy", 5).n == 1
    assert one(rows, "buy", 1).n == 1
    assert one(rows, "buy", 10).n == 0


def test_unit_stats_sample_19_labeled_small_sample() -> None:
    picks = [pick(i, "buy", {20: 0.01}) for i in range(19)]
    row = one(compute_stats(picks), "buy", 20)
    assert (row.n, row.small_sample) == (19, True)


def test_unit_stats_sample_20_not_labeled_small_sample() -> None:
    picks = [pick(i, "buy", {20: 0.01}) for i in range(20)]
    row = one(compute_stats(picks), "buy", 20)
    assert (row.n, row.small_sample) == (20, False)


def test_unit_stats_group_by_side_horizon_overall_and_by_band() -> None:
    picks = [
        pick(1, "buy", {1: 0.01, 5: 0.02}, band="Buy"),
        pick(2, "buy", {1: 0.03}, band="Strong Buy"),
        pick(3, "sell", {1: -0.01}, band="Sell"),
    ]
    rows = compute_stats(picks)
    assert one(rows, "buy", 1).n == 2
    assert one(rows, "buy", 1, "Buy").n == 1
    assert one(rows, "buy", 1, "Strong Buy").n == 1
    assert one(rows, "buy", 5, "Buy").n == 1
    assert one(rows, "sell", 1, "Sell").n == 1
    assert not [r for r in rows if r.side == "sell" and r.band == "Buy"]
    assert {r.side for r in rows} == {"buy", "sell"}
    assert {r.horizon_days for r in rows} == set(HORIZONS)


def test_unit_stats_empty_range_returns_zeros_sample_size_0_not_error() -> None:
    rows = compute_stats([])
    assert len(rows) == 8
    for r in rows:
        assert (r.n, r.hit_rate, r.mean_excess_pct, r.median_excess_pct) == (0, 0.0, 0.0, 0.0)
        assert r.small_sample is True
        assert r.worst is None


def test_unit_stats_worst_pick_reported_per_side_per_horizon() -> None:
    picks = [
        pick(1, "buy", {5: 0.02, 10: -0.04}, symbol="AAA"),
        pick(2, "buy", {5: -0.07, 10: 0.01}, symbol="BBB"),
        pick(3, "sell", {5: 0.09, 10: -0.02}, symbol="CCC"),
        pick(4, "sell", {5: -0.03, 10: 0.05}, symbol="DDD"),
    ]
    rows = compute_stats(picks)
    assert one(rows, "buy", 5).worst.ticker == "BBB"  # type: ignore[union-attr]
    assert one(rows, "buy", 10).worst.ticker == "AAA"  # type: ignore[union-attr]
    assert one(rows, "sell", 5).worst.ticker == "CCC"  # type: ignore[union-attr]
    assert one(rows, "sell", 5).worst.excess_pct == pytest.approx(9.0)  # type: ignore[union-attr]
    assert one(rows, "sell", 10).worst.ticker == "DDD"  # type: ignore[union-attr]


def test_unit_stats_losing_picks_included_with_same_weight_as_winners() -> None:
    picks = [pick(1, "buy", {5: 0.10}), pick(2, "buy", {5: -0.10}), pick(3, "buy", {5: -0.10})]
    row = one(compute_stats(picks), "buy", 5)
    assert row.n == 3
    assert row.hit_rate == pytest.approx(1 / 3)
    assert row.mean_excess_pct == pytest.approx(-10 / 3)


def test_unit_stats_histogram_bins_cover_every_pick_with_open_ends() -> None:
    picks = [pick(i, "buy", {5: e}) for i, e in enumerate([-0.5, -0.0999, 0.0, 0.0049, 0.10, 0.3])]
    bins = excess_histogram(picks, "buy", 5)
    assert len(bins) == 22
    assert bins[0].from_pct is None
    assert bins[-1].to_pct is None
    assert sum(b.count for b in bins) == 6
    assert bins[0].count == 1  # -50 percent
    assert bins[-1].count == 2  # +10 and +30
    zero = next(b for b in bins if b.from_pct == 0.0)
    assert zero.count == 2
