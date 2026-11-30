# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Chart overlays and the Supertrend ribbon (S3-T09, FR-804)."""

from __future__ import annotations

import itertools
import math
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pytest

from supertrends.indicators.momentum import macd
from supertrends.indicators.primitives import rsi
from supertrends.runs.overlays import (
    RIBBON_LENGTH,
    OhlcvSeries,
    compute_overlays,
    overlay_keys,
    ribbon,
    weekly_series,
)
from supertrends.scoring.config import load_scoring_config

CONFIG = load_scoring_config(Path(__file__).resolve().parents[3] / "config" / "scoring.yaml")


def _series(count: int = 260, amplitude: float = 6.0) -> OhlcvSeries:
    days: list[date] = []
    day = date(2025, 1, 6)
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    close = np.array([100 + i * 0.2 + amplitude * math.sin(i / 5) for i in range(count)])
    return OhlcvSeries(days, close - 0.5, close + 1.5, close - 1.5, close, np.full(count, 1e6))


def test_overlays_have_all_keys_and_no_nan() -> None:
    out = compute_overlays(_series(), CONFIG)
    assert set(out) == set(overlay_keys(CONFIG))
    for key, points in out.items():
        assert points or key == "fibonacci", key
        for p in points:
            assert all(not (isinstance(v, float) and math.isnan(v)) for v in p.values())
    assert {"value", "dir"} <= set(out["supertrend"][0])
    assert {"top", "bot", "dir"} <= set(out["ripster_c2"][0])


def test_sma_warmup_points_are_omitted() -> None:
    out = compute_overlays(_series(60), CONFIG)
    longest = max(CONFIG.sma.periods)
    assert longest > 60
    assert out[f"sma_{longest}"] == []
    assert len(out["sma_20"]) == 60 - 20 + 1


def test_weekly_series_labels_the_last_session_of_each_week() -> None:
    daily = _series(30)
    weekly = weekly_series(daily)
    assert len(weekly.dates) == 6
    assert all(d.weekday() <= 4 for d in weekly.dates)
    assert weekly.high[0] == max(daily.high[:5])


def test_ribbon_is_last_sixty_directions_oldest_first() -> None:
    assert RIBBON_LENGTH == 60
    direction = np.array([np.nan, 1, 1, -1] + [1] * 7 + [-1], dtype=np.float64)
    assert ribbon(direction) == "UUDUUUUUUUD"
    assert ribbon(np.array([np.nan, np.nan])) == ""
    long = np.array([-1.0] * 30 + [1.0] * 60)
    assert ribbon(long) == "U" * 60
    assert ribbon(long, 10) == "U" * 10
    assert len(ribbon(np.tile([1.0, -1.0], 100))) == 60


def test_supertrend_flips_mark_every_direction_change() -> None:
    out = compute_overlays(_series(), CONFIG)
    points = out["supertrend"]
    flips = out["supertrend_flips"]
    expected = [(b["t"], b["dir"]) for a, b in itertools.pairwise(points) if a["dir"] != b["dir"]]
    assert expected, "the fixture must flip at least once"
    assert [(f["t"], f["dir"]) for f in flips] == expected
    by_t = {p["t"]: p for p in points}
    assert all(f["value"] == by_t[f["t"]]["value"] for f in flips)


def test_ripster_has_all_five_clouds_with_state() -> None:
    out = compute_overlays(_series(), CONFIG)
    for key in ("ripster_c1", "ripster_c2", "ripster_c3", "ripster_c4", "ripster_c5"):
        assert out[key], key
        point = out[key][-1]
        assert {"t", "top", "bot", "dir", "state"} <= set(point)
        assert point["top"] >= point["bot"]
        assert point["state"] == ("bullish" if point["dir"] > 0 else "bearish")
    assert len(out["ripster_c5"]) < len(out["ripster_c2"])  # 180/200 warms up longer


def test_macd_series_matches_indicator_and_omits_warmup() -> None:
    series = _series()
    out = compute_overlays(series, CONFIG)["macd"]
    ref = macd(series.close, CONFIG.macd.fast, CONFIG.macd.slow, CONFIG.macd.signal)
    finite = int(np.isfinite(ref.hist).sum())
    assert len(out) == finite
    last = out[-1]
    assert last["t"] == series.dates[-1].isoformat()
    assert last["line"] == round(float(ref.line[-1]), 4)
    assert last["signal"] == round(float(ref.signal[-1]), 4)
    assert last["hist"] == round(float(ref.hist[-1]), 4)


def test_rsi_series_and_divergence_markers_have_date_kind_indicator() -> None:
    series = _series()
    out = compute_overlays(series, CONFIG)
    ref = rsi(series.close, CONFIG.mean_reversion.rsi_length)
    assert out["rsi"][-1] == {"t": series.dates[-1].isoformat(), "value": round(float(ref[-1]), 4)}
    markers = out["divergences"]
    assert markers, "the oscillating fixture must produce divergences"
    labels = {d.isoformat() for d in series.dates}
    for marker in markers:
        assert set(marker) == {"t", "kind", "type", "indicator", "confirmed_t"}
        assert marker["kind"] in {"bullish", "bearish"}
        assert marker["type"] in {"regular", "hidden"}
        assert marker["indicator"] in {"rsi", "macd_hist"}
        assert marker["t"] in labels
        assert marker["t"] <= marker["confirmed_t"] <= series.dates[-1].isoformat()


def test_volume_flow_split_sums_to_volume_and_is_labelled_estimated() -> None:
    series = _series()
    flow = compute_overlays(series, CONFIG)["volume_flow"]
    assert len(flow) == len(series.dates)
    for point in flow:
        assert point["buy"] + point["sell"] == pytest.approx(1e6, abs=1.0)
        assert point["buy"] >= 0
        assert point["sell"] >= 0
        assert point["quality"] == "daily_estimate"
        assert point["label"] == "estimated"


def test_fibonacci_levels_have_ratio_price_and_kind() -> None:
    levels = compute_overlays(_series(amplitude=25.0), CONFIG)["fibonacci"]
    assert levels
    assert {lv["kind"] for lv in levels} == {"retracement", "extension"}
    assert [lv["ratio"] for lv in levels if lv["kind"] == "retracement"] == [
        0.236,
        0.382,
        0.5,
        0.618,
        0.786,
    ]
    assert all(set(lv) == {"ratio", "price", "kind"} for lv in levels)


def test_support_resistance_strength_word_matches_numeric() -> None:
    out = compute_overlays(_series(), CONFIG)
    close = float(_series().close[-1])
    assert out["support"] or out["resistance"]
    for key in ("support", "resistance"):
        for lv in out[key]:
            assert set(lv) == {"price", "strength", "strength_label", "touches", "kind"}
            strength = lv["strength"]
            word = "strong" if strength >= 2.5 else "moderate" if strength >= 1.5 else "weak"
            assert lv["strength_label"] == word
    assert all(lv["price"] <= close for lv in out["support"])
    assert all(lv["price"] > close for lv in out["resistance"])


def test_truncated_series_gives_same_points_no_lookahead() -> None:
    full = _series(300)
    cut = 250
    head = OhlcvSeries(
        full.dates[:cut],
        full.open[:cut],
        full.high[:cut],
        full.low[:cut],
        full.close[:cut],
        full.volume[:cut],
    )
    a = compute_overlays(full, CONFIG)
    b = compute_overlays(head, CONFIG)
    last = head.dates[-1].isoformat()
    for key in overlay_keys(CONFIG):
        if key in {"fibonacci", "support", "resistance"}:
            continue  # as-of-last-bar levels
        # Pivot-based markers confirm later; compare by their confirmation date.
        full_pts = [p for p in a[key] if p.get("confirmed_t", p.get("t", "")) <= last]
        assert full_pts == b[key], key


def test_weekly_timeframe_has_every_key() -> None:
    out = compute_overlays(weekly_series(_series(520)), CONFIG, timeframe="1w")
    assert set(out) == set(overlay_keys(CONFIG))
    assert out["macd"]
    assert out["supertrend"]


def test_short_history_gives_empty_lists_not_errors() -> None:
    out = compute_overlays(_series(8), CONFIG)
    assert set(out) == set(overlay_keys(CONFIG))
    for key in ("macd", "fibonacci", "support", "resistance", "divergences", "ripster_c5"):
        assert out[key] == []
    for points in out.values():
        for p in points:
            assert all(not (isinstance(v, float) and math.isnan(v)) for v in p.values())
