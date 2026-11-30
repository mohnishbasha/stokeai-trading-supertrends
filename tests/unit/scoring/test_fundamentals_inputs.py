# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Point-in-time derivation of the fundamentals inputs (TS-SCR-176 to TS-SCR-179; FR-115; S5-T04).

Expected values are worked by hand from small quarterly tables.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from supertrends.scoring.fundamentals_inputs import (
    MIN_VALUATION_SAMPLES,
    QuarterRow,
    derive_fundamentals_inputs,
    visible_rows,
)

Q_ENDS = [
    date(2025, 3, 31),
    date(2025, 6, 30),
    date(2025, 9, 30),
    date(2025, 12, 31),
    date(2026, 3, 31),
    date(2026, 6, 30),
]


def row(i: int, **metrics: float | None) -> QuarterRow:
    end = Q_ENDS[i]
    known = datetime.combine(end + timedelta(days=30), datetime.min.time(), tzinfo=UTC)
    base: dict[str, float | None] = {
        "revenue": 100.0,
        "eps_diluted": 1.0,
        "gross_margin": 0.40,
        "operating_margin": 0.20,
        "fcf": 10.0,
        "net_debt": 100.0,
        "shares": 10.0,
    }
    base.update(metrics)
    return QuarterRow(period_end=end, known_at=known, metrics=base)


def table() -> list[QuarterRow]:
    return [
        row(0, revenue=100.0, eps_diluted=1.0, gross_margin=0.40),
        row(1),
        row(2),
        row(3),
        row(4, revenue=120.0, eps_diluted=1.2, gross_margin=0.43, fcf=24.0),
        row(5, revenue=110.0, eps_diluted=1.5, gross_margin=0.44, fcf=22.0),
    ]


AS_OF = date(2026, 8, 31)  # six quarters known (the last known 2026-07-30)


def test_visible_rows_excludes_rows_known_after_the_as_of_date() -> None:
    """TS-SCR-177: an as-of date before `known_at` does not see the row (FR-115)."""
    rows = table()
    last = rows[-1]
    day_before = last.known_at.date() - timedelta(days=1)
    assert last not in visible_rows(rows, day_before)
    assert last in visible_rows(rows, last.known_at.date())
    assert [r.period_end for r in visible_rows(rows, day_before)] == Q_ENDS[:5]


def test_visible_rows_sorted_by_period_end() -> None:
    rows = list(reversed(table()))
    assert [r.period_end for r in visible_rows(rows, AS_OF)] == Q_ENDS


def test_no_visible_rows_gives_none() -> None:
    assert derive_fundamentals_inputs(table(), [], date(2025, 1, 1)) is None


def test_growth_margin_fcf_leverage_inputs() -> None:
    data = derive_fundamentals_inputs(table(), [], AS_OF)
    assert data is not None
    # latest quarter 2026-06-30 versus 2025-06-30
    assert data["revenue_growth_yoy"] == pytest.approx(110.0 / 100.0 - 1)
    assert data["eps_growth_yoy"] == pytest.approx(0.5)
    assert data["gross_margin_change_pts"] == pytest.approx((0.44 - 0.40) * 100)
    # TTM fcf (quarters 2..5): 10 + 10 + 24 + 22 = 66; TTM revenue 100 + 100 + 120 + 110 = 430
    assert data["fcf_margin_ttm"] == pytest.approx(66.0 / 430.0)
    # EBITDA proxy: operating income TTM = 0.2 * 430 = 86; net debt 100
    assert data["net_debt_to_ebitda"] == pytest.approx(100.0 / 86.0)
    assert data["age_days"] == (AS_OF - Q_ENDS[5]).days
    assert data["period_end"] == "2026-06-30"
    assert data["known_at"].startswith("2026-07-30")


def test_as_of_before_latest_known_at_uses_the_prior_quarter() -> None:
    day_before = table()[-1].known_at.date() - timedelta(days=1)
    data = derive_fundamentals_inputs(table(), [], day_before)
    assert data is not None
    assert data["period_end"] == "2026-03-31"
    assert data["revenue_growth_yoy"] == pytest.approx(0.2)


def test_explicit_ebitda_metric_wins_over_operating_income_proxy() -> None:
    rows = [r if i < 5 else row(5, ebitda=50.0) for i, r in enumerate(table())]
    rows = [
        QuarterRow(r.period_end, r.known_at, {**r.metrics, "ebitda": 25.0}) for r in rows[:-1]
    ] + [rows[-1]]
    data = derive_fundamentals_inputs(rows, [], AS_OF)
    assert data is not None
    assert data["net_debt_to_ebitda"] == pytest.approx(100.0 / (25 * 3 + 50))


def test_missing_prior_year_or_metric_gives_none_inputs() -> None:
    data = derive_fundamentals_inputs(table()[3:], [], AS_OF)
    assert data is not None
    assert data["revenue_growth_yoy"] is None
    assert data["eps_growth_yoy"] is None
    assert data["gross_margin_change_pts"] is None
    assert data["fcf_margin_ttm"] is None  # fewer than four quarters
    assert data["net_debt_to_ebitda"] is None
    assert data["valuation_percentile"] is None


def test_eps_growth_from_negative_base_uses_absolute_base() -> None:
    rows = table()
    rows[1] = row(1, eps_diluted=-1.0)
    data = derive_fundamentals_inputs(rows, [], AS_OF)
    assert data is not None
    assert data["eps_growth_yoy"] == pytest.approx((1.5 - -1.0) / 1.0)


def test_zero_prior_eps_gives_none() -> None:
    rows = table()
    rows[1] = row(1, eps_diluted=0.0)
    data = derive_fundamentals_inputs(rows, [], AS_OF)
    assert data is not None
    assert data["eps_growth_yoy"] is None


def test_non_positive_ebitda_with_net_debt_caps_the_ratio_at_four() -> None:
    rows = [
        QuarterRow(r.period_end, r.known_at, {**r.metrics, "operating_margin": -0.1})
        for r in table()
    ]
    data = derive_fundamentals_inputs(rows, [], AS_OF)
    assert data is not None
    assert data["net_debt_to_ebitda"] == 4.0
    rows = [
        QuarterRow(
            r.period_end, r.known_at, {**r.metrics, "operating_margin": -0.1, "net_debt": -5.0}
        )
        for r in table()
    ]
    data = derive_fundamentals_inputs(rows, [], AS_OF)
    assert data is not None
    assert data["net_debt_to_ebitda"] == 0.0


def closes_for(days: int, price_for) -> list[tuple[date, float]]:  # type: ignore[no-untyped-def]
    out = []
    for i in range(days):
        d = AS_OF - timedelta(days=days - 1 - i)
        out.append((d, float(price_for(i))))
    return out


def test_valuation_percentile_trailing_pe() -> None:
    """TTM EPS is 1 + 1 + 1.2 + 1.5 = 4.7 now; the price falls so today is the cheapest P/E."""
    n = MIN_VALUATION_SAMPLES + 40
    closes = closes_for(n, lambda i: 200.0 - i)  # last close lowest
    data = derive_fundamentals_inputs(table(), closes, AS_OF)
    assert data is not None
    assert data["valuation_basis"] == "trailing_pe"
    assert data["valuation_percentile"] is not None
    assert data["valuation_percentile"] < 5.0
    rising = closes_for(n, lambda i: 100.0 + i)
    data2 = derive_fundamentals_inputs(table(), rising, AS_OF)
    assert data2 is not None
    assert data2["valuation_percentile"] is not None
    assert data2["valuation_percentile"] > 95.0


def test_valuation_needs_min_samples() -> None:
    closes = closes_for(MIN_VALUATION_SAMPLES - 1, lambda i: 100.0 + i)
    data = derive_fundamentals_inputs(table(), closes, AS_OF)
    assert data is not None
    assert data["valuation_percentile"] is None


def test_negative_ttm_earnings_switch_to_ev_sales() -> None:
    rows = [
        QuarterRow(r.period_end, r.known_at, {**r.metrics, "eps_diluted": -0.5}) for r in table()
    ]
    closes = closes_for(MIN_VALUATION_SAMPLES + 10, lambda i: 100.0 + i)
    data = derive_fundamentals_inputs(rows, closes, AS_OF)
    assert data is not None
    assert data["valuation_basis"] == "ev_sales"
    assert data["valuation_percentile"] is not None
    assert data["valuation_percentile"] > 95.0


def test_valuation_history_only_uses_data_known_at_each_date() -> None:
    """A future quarter must not change the P/E of an earlier date (no look-ahead)."""
    closes = closes_for(MIN_VALUATION_SAMPLES + 10, lambda i: 100.0)
    base = derive_fundamentals_inputs(table(), closes, AS_OF)
    shifted = table()
    shifted[-1] = QuarterRow(
        shifted[-1].period_end,
        datetime.combine(AS_OF, datetime.min.time(), tzinfo=UTC),
        {**shifted[-1].metrics, "eps_diluted": 1.5},
    )
    other = derive_fundamentals_inputs(shifted, closes, AS_OF)
    assert base is not None
    assert other is not None
    # With a flat price, the share of history at a P/E below today's differs only when the
    # last quarter was visible earlier; the later `known_at` leaves more history at the old P/E.
    assert base["valuation_percentile"] != other["valuation_percentile"]
