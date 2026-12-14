# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Signals widget functions on fixture bars (TS-SIG-001 to TS-SIG-013, FR-1550 to FR-1559)."""

from __future__ import annotations

import ast
import datetime as dt
from pathlib import Path

import numpy as np
import pytest

from supertrends.signals import widgets as w


def make_bars(
    n: int = 300, *, drift: float = 0.0005, sigma: float = 0.01, seed: int = 7, start: float = 100.0
) -> w.BarSeries:
    rng = np.random.default_rng(seed)
    close = start * np.exp(np.cumsum(rng.normal(drift, sigma, n)))
    high = close * (1 + np.abs(rng.normal(0, 0.004, n)))
    low = close * (1 - np.abs(rng.normal(0, 0.004, n)))
    vol = rng.integers(900_000, 1_100_000, n).astype(np.float64)
    day0 = dt.date(2025, 1, 1)
    dates = tuple(day0 + dt.timedelta(days=i) for i in range(n))
    return w.BarSeries(dates, close, high, low, close, vol)


def with_volume(bars: w.BarSeries, last: float) -> w.BarSeries:
    vol = bars.volume.copy()
    vol[-1] = last
    return w.BarSeries(bars.dates, bars.open, bars.high, bars.low, bars.close, vol)


def metric(widget: w.SignalWidget, key: str) -> float | int | str | None:
    return next(m.value for m in widget.metrics if m.key == key)


def test_unusual_volume_flags_a_spike_and_counts_unusual_days() -> None:
    quiet = w.unusual_volume(make_bars())
    assert quiet.status == "ok"
    spike = w.unusual_volume(with_volume(make_bars(), 5_000_000))
    assert spike.status == "alert"
    assert float(metric(spike, "z") or 0) >= w.VOLUME_Z_ALERT
    assert metric(spike, "unusual_days") == 1
    assert "no news feed" in " ".join(spike.notes)


def test_unusual_volume_needs_70_sessions() -> None:
    assert w.unusual_volume(make_bars(40)).status == "unavailable"


def test_volatility_squeeze_detects_contraction_with_flat_price() -> None:
    wide = make_bars(250, sigma=0.03, drift=0.0, seed=3)
    n = 40
    close = np.concatenate(
        [wide.close, np.full(n, wide.close[-1]) * (1 + 0.0005 * np.sin(np.arange(n)))]
    )
    bars = w.BarSeries(
        tuple(dt.date(2025, 1, 1) + dt.timedelta(days=i) for i in range(len(close))),
        close,
        close * 1.0005,
        close * 0.9995,
        close,
        np.full(len(close), 1e6),
    )
    out = w.volatility_squeeze(bars)
    assert out.status == "watch"
    assert out.headline.startswith("Squeeze")
    assert float(metric(out, "bbw_rank") or 100) <= w.SQUEEZE_RANK_MAX


def test_volatility_squeeze_ok_for_ordinary_bars() -> None:
    out = w.volatility_squeeze(make_bars())
    assert out.status == "ok"
    assert metric(out, "atr_pct") is not None
    assert w.volatility_squeeze(make_bars(30)).status == "unavailable"


def test_stretched_flags_a_parabolic_run_with_poor_reward_to_risk() -> None:
    base = make_bars(260, drift=0.0, sigma=0.008, seed=11)
    ramp = base.close[-1] * np.exp(np.cumsum(np.full(25, 0.02)))
    close = np.concatenate([base.close, ramp])
    n = len(close)
    bars = w.BarSeries(
        tuple(dt.date(2025, 1, 1) + dt.timedelta(days=i) for i in range(n)),
        close,
        close * 1.004,
        close * 0.996,
        close,
        np.full(n, 1e6),
    )
    out = w.stretched_check(bars)
    assert out.status in {"watch", "alert"}
    assert out.headline.startswith("Stretched")
    assert float(metric(out, "rsi14") or 0) > w.STRETCH_RSI
    assert float(metric(out, "distance_atr") or 0) > 0
    assert "never change a score" in " ".join(out.notes)


def test_stretched_ok_in_a_calm_series_and_unavailable_when_short() -> None:
    calm = make_bars(300, drift=0.0, sigma=0.004, seed=5)
    assert w.stretched_check(calm).status in {"ok", "watch"}
    assert w.stretched_check(make_bars(20)).status == "unavailable"


def test_relative_strength_compares_horizons_with_the_benchmark() -> None:
    bench = make_bars(300, drift=0.0, sigma=0.005, seed=1)
    strong = make_bars(300, drift=0.004, sigma=0.005, seed=2)
    out = w.relative_strength(strong, bench)
    assert out.status == "ok"
    assert float(metric(out, "excess_3m") or 0) > 0
    assert "no sector" in " ".join(out.notes)
    lagging = w.relative_strength(bench, strong)
    assert lagging.status == "watch"
    assert w.relative_strength(bench, None).status == "unavailable"
    assert w.relative_strength(bench, bench, is_benchmark=True).status == "unavailable"


def test_earnings_graceful_without_data_and_watch_inside_the_window() -> None:
    none = w.earnings(days_to_earnings=None, next_date=None)
    assert none.status == "unavailable"
    assert "not available from the current provider" in none.headline
    soon = w.earnings(days_to_earnings=3, next_date=dt.date(2026, 11, 18))
    assert soon.status == "watch"
    assert w.earnings(days_to_earnings=30, next_date=dt.date(2026, 12, 30)).status == "info"


def test_score_history_reports_change_band_moves_and_new_factors() -> None:
    pts = [
        w.ScorePoint(dt.date(2026, 11, 1), 55.0, "Neutral", (("sma", 5.0), ("macd", 4.0))),
        w.ScorePoint(dt.date(2026, 11, 10), 62.0, "Neutral"),
        w.ScorePoint(dt.date(2026, 11, 20), 71.0, "Buy", (("supertrend", 9.0), ("sma", 5.0))),
        w.ScorePoint(dt.date(2026, 9, 1), 40.0, "Sell"),
    ]
    out = w.score_history(pts)
    assert metric(out, "score_change") == 16.0
    assert metric(out, "band_changes") == 1
    assert metric(out, "runs") == 3
    assert metric(out, "new_factors") == "supertrend"
    assert metric(out, "dropped_factors") == "macd"
    assert w.score_history([]).status == "unavailable"


def test_price_path_is_deterministic_hypothetical_and_ordered() -> None:
    bars = make_bars()
    a, b = w.price_path_simulation(bars), w.price_path_simulation(bars)
    assert a == b
    assert a.hypothetical is True
    assert "HYPOTHETICAL" in " ".join(a.notes)
    assert a.headline.startswith("Hypothetical")
    for horizon in w.SIM_HORIZONS:
        p10, p50, p90 = (float(metric(a, f"{k}_{horizon}") or 0) for k in ("p10", "p50", "p90"))
        assert p10 < p50 < p90
    ids = {s.id for s in a.series}
    assert {"p10_63", "p50_63", "p90_63", "p10_126", "p50_126", "p90_126"} <= ids
    assert w.price_path_simulation(make_bars(30)).status == "unavailable"


def test_not_available_lists_every_social_prompt() -> None:
    out = w.not_available()
    assert len(out.metrics) == 6
    assert "social data provider" in " ".join(out.notes)


def test_every_widget_has_a_guide_anchor() -> None:
    ids = w.widget_ids()
    assert set(ids) == {
        "unusual_volume",
        "volatility_squeeze",
        "stretched",
        "relative_strength",
        "earnings",
        "score_history",
        "price_path",
        "not_available",
    }


@pytest.mark.parametrize(
    "package", ["scoring", "selection", "runs", "trading", "indicators", "data", "narrative"]
)
def test_no_engine_package_imports_signals(package: str) -> None:
    """Signals are display only: no engine module imports supertrends.signals (FR-1558)."""
    for path in (Path("src/supertrends") / package).rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                names = []
            assert not any(n.startswith("supertrends.signals") for n in names), path
