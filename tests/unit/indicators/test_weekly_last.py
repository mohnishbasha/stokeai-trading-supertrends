# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""The `_last` weekly direction forms equal the last value of the series forms (TS-OPS-750, 751).

The snapshot reads only the last bar, so it uses the O(weeks) forms; the backtest calls it once
per symbol and session (S9-T03). The series forms stay the oracle.
"""

from __future__ import annotations

import importlib
import math

import numpy as np

from tests.unit.indicators.test_supertrend import weekly_inputs

st = importlib.import_module("supertrends.indicators.supertrend")
rc = importlib.import_module("supertrends.indicators.ripster_clouds")


def _same(a: float, b: float) -> bool:
    return (math.isnan(a) and math.isnan(b)) or a == b


def test_unit_perf_supertrend_weekly_direction_last_equals_series_last_at_every_cut() -> None:
    """TS-OPS-750: every truncation, including mid-week cuts and a partial first week."""
    days, open_, high, low, close, vol = weekly_inputs(30)
    for atr_length, factor in ((10, 3.0), (3, 1.5)):
        full = st.supertrend_weekly_direction(
            days, open_, high, low, close, vol, atr_length, factor
        )
        for cut in range(1, len(days) + 1):
            got = st.supertrend_weekly_direction_last(
                days[:cut], open_[:cut], high[:cut], low[:cut], close[:cut], vol[:cut],
                atr_length, factor,
            )  # fmt: skip
            assert _same(got, float(full[cut - 1])), (atr_length, cut)
    empty = np.zeros(0)
    assert math.isnan(
        st.supertrend_weekly_direction_last(days[:0], empty, empty, empty, empty, empty)
    )


def test_unit_perf_ripster_weekly_direction_last_equals_series_last_at_every_cut() -> None:
    """TS-OPS-751: the 34/50 cloud (and 3/5 for short fixtures) at every truncation."""
    days, open_, high, low, close, vol = weekly_inputs(60)
    for short, long in ((34, 50), (3, 5)):
        full = rc.ripster_weekly_direction(days, open_, high, low, close, vol, short, long)
        for cut in range(1, len(days) + 1):
            got = rc.ripster_weekly_direction_last(
                days[:cut], open_[:cut], high[:cut], low[:cut], close[:cut], vol[:cut], short, long
            )
            assert _same(got, float(full[cut - 1])), (short, cut)
    empty = np.zeros(0)
    assert math.isnan(rc.ripster_weekly_direction_last(days[:0], empty, empty, empty, empty, empty))
