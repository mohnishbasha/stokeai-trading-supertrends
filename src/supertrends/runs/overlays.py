# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Chart overlays and the Supertrend ribbon for the read API (FR-804, ARCHITECTURE 6.1 bars).

Pure functions over bar arrays, aligned to the bars: the Supertrend with flip markers, the SMAs,
all five Ripster clouds, MACD, RSI with divergence markers, the estimated buy and sell volume
split, and (as of the last bar) Fibonacci, support and resistance levels (DESIGN 6.1, ADR-076).
Warm-up points (NaN) are omitted, so the output is NaN-free JSON. Every call uses the periods of
the active scoring config and only the bars passed in, so nothing looks past the last bar. The
output is presentation only and never feeds a score (ADR-072). The ribbon is the last 60 daily
Supertrend directions, oldest first (DESIGN 5.1).
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

import numpy as np
from numpy.typing import NDArray

from supertrends.indicators.divergence import Divergence, divergence_records
from supertrends.indicators.fibonacci import EXTENSION_RATIOS, RETRACEMENT_RATIOS, fib_leg
from supertrends.indicators.flow import FlowQuality, split_volume
from supertrends.indicators.levels import Level, support_resistance
from supertrends.indicators.momentum import macd
from supertrends.indicators.primitives import resample_weekly, rsi, sma
from supertrends.indicators.ripster_clouds import ripster_clouds
from supertrends.indicators.supertrend import supertrend
from supertrends.scoring.config import ScoringConfig

__all__ = [
    "RIBBON_LENGTH",
    "OhlcvSeries",
    "compute_overlays",
    "empty_overlays",
    "overlay_keys",
    "ribbon",
    "strength_label",
    "weekly_series",
]

RIBBON_LENGTH = 60
CLOUD_COUNT = 5
STRONG_STRENGTH = 2.5  # about three recent touches
MODERATE_STRENGTH = 1.5  # about two recent touches
YEAR_BARS = 252
FLOW_LABEL = "estimated"
FloatArray = NDArray[np.float64]
Points = list[dict[str, Any]]


@dataclass(frozen=True)
class OhlcvSeries:
    """Aligned OHLCV arrays; `dates[i]` labels bar i."""

    dates: Sequence[date]
    open: FloatArray
    high: FloatArray
    low: FloatArray
    close: FloatArray
    volume: FloatArray


def weekly_series(daily: OhlcvSeries) -> OhlcvSeries:
    """Weekly bars of `daily` (ADR-033 semantics), labeled by the last session of the week."""
    arr_dates = np.array(list(daily.dates), dtype="datetime64[D]")
    weekly = resample_weekly(
        arr_dates, daily.open, daily.high, daily.low, daily.close, daily.volume
    )
    labels = [date.fromisoformat(str(d)) for d in weekly.week_ending]
    return OhlcvSeries(labels, weekly.open, weekly.high, weekly.low, weekly.close, weekly.volume)


def _finite(value: float) -> bool:
    return math.isfinite(float(value))


def _round(value: float) -> float:
    return round(float(value), 4)


def overlay_keys(cfg: ScoringConfig) -> list[str]:
    """Every key `compute_overlays` returns for the config, in output order."""
    return [
        "supertrend",
        "supertrend_flips",
        *(f"sma_{p}" for p in cfg.sma.periods),
        *(f"ripster_c{i}" for i in range(1, CLOUD_COUNT + 1)),
        "macd",
        "rsi",
        "divergences",
        "volume_flow",
        "fibonacci",
        "support",
        "resistance",
    ]


def empty_overlays(cfg: ScoringConfig) -> dict[str, Points]:
    """Every overlay key with no points."""
    return {key: [] for key in overlay_keys(cfg)}


def strength_label(strength: float) -> str:
    """`strong`, `moderate` or `weak` for a level strength (sum of recency weights of touches)."""
    if strength >= STRONG_STRENGTH:
        return "strong"
    return "moderate" if strength >= MODERATE_STRENGTH else "weak"


def _supertrend(
    series: OhlcvSeries, labels: list[str], cfg: ScoringConfig
) -> tuple[Points, Points]:
    st = supertrend(
        series.high, series.low, series.close, cfg.supertrend.atr_length, cfg.supertrend.factor
    )
    line: Points = [
        {"t": labels[i], "value": _round(st.line[i]), "dir": int(st.direction[i])}
        for i in range(len(labels))
        if _finite(st.line[i]) and _finite(st.direction[i])
    ]
    flips: Points = [
        {"t": cur["t"], "dir": cur["dir"], "value": cur["value"]}
        for prev, cur in itertools.pairwise(line)
        if prev["dir"] != cur["dir"]
    ]
    return line, flips


def _clouds(series: OhlcvSeries, labels: list[str], cfg: ScoringConfig) -> dict[str, Points]:
    rc = cfg.ripster
    clouds = ripster_clouds(
        series.high,
        series.low,
        series.close,
        rc.clouds.pairs(),
        pullback_lookback=rc.pullback_lookback_bars,
    ).clouds
    out: dict[str, Points] = {}
    for number, cloud in enumerate(clouds, start=1):
        out[f"ripster_c{number}"] = [
            {
                "t": labels[i],
                "top": _round(cloud.top[i]),
                "bot": _round(cloud.bot[i]),
                "dir": int(cloud.direction[i]),
                "state": "bullish" if cloud.direction[i] > 0 else "bearish",
            }
            for i in range(len(labels))
            if _finite(cloud.top[i]) and _finite(cloud.bot[i]) and _finite(cloud.direction[i])
        ]
    return out


def _marker(d: Divergence, labels: list[str]) -> dict[str, Any]:
    return {
        "t": labels[d.p2],
        "kind": d.side,
        "type": d.kind,
        "indicator": d.oscillator,
        "confirmed_t": labels[d.confirmed_at],
    }


def _divergences(  # noqa: PLR0913, PLR0917
    series: OhlcvSeries,
    labels: list[str],
    cfg: ScoringConfig,
    timeframe: str,
    rsi_values: FloatArray,
    hist: FloatArray,
) -> Points:
    dv = cfg.divergence
    weekly = timeframe == "1w"
    found: list[Divergence] = []
    for name, osc in (("rsi", rsi_values), ("macd_hist", hist)):
        found += divergence_records(
            series.high,
            series.low,
            osc,
            oscillator=name,
            timeframe="weekly" if weekly else "daily",
            width=dv.pivot_width_weekly if weekly else dv.pivot_width_daily,
            lookback=dv.window_bars,
            recency=dv.recency_bars,
        )
    found.sort(key=lambda d: (d.confirmed_at, d.oscillator, d.side, d.kind))
    return [_marker(d, labels) for d in found if d.confirmed_at < len(labels)]


def _volume_flow(series: OhlcvSeries, labels: list[str]) -> Points:
    """Estimated buy and sell volume per bar (daily estimate; `buy + sell == volume`)."""
    prev_close = np.concatenate(([series.close[0]], series.close[:-1]))
    buy, sell = split_volume(series.high, series.low, series.close, series.volume, prev_close)
    return [
        {
            "t": labels[i],
            "buy": _round(buy[i]),
            "sell": _round(sell[i]),
            "quality": FlowQuality.DAILY_ESTIMATE.value,
            "label": FLOW_LABEL,
        }
        for i in range(len(labels))
        if _finite(buy[i]) and _finite(sell[i])
    ]


def _fibonacci(series: OhlcvSeries, cfg: ScoringConfig) -> Points:
    fb = cfg.fibonacci
    leg = fib_leg(
        series.high,
        series.low,
        series.close,
        lookback=fb.lookback_bars,
        min_pct=fb.min_reversal_pct,
        atr_mult=fb.min_reversal_atr,
        atr_period=cfg.volatility.atr_length,
    )
    if leg is None:
        return []
    out: Points = [
        {"ratio": r, "price": _round(p), "kind": "retracement"}
        for r, p in zip(RETRACEMENT_RATIOS, leg.retracements, strict=True)
    ]
    out += [
        {"ratio": r, "price": _round(p), "kind": "extension"}
        for r, p in zip(EXTENSION_RATIOS, leg.extensions, strict=True)
    ]
    return out


def _level(level: Level) -> dict[str, Any]:
    return {
        "price": _round(level.price),
        "strength": _round(level.strength),
        "strength_label": strength_label(level.strength),
        "touches": level.touches,
        "kind": level.kind,
    }


def _support_resistance(series: OhlcvSeries, cfg: ScoringConfig) -> tuple[Points, Points]:
    lv = cfg.levels
    sr = support_resistance(
        series.high,
        series.low,
        series.close,
        series.volume,
        width=lv.pivot_width,
        lookback=lv.lookback_bars,
        atr_period=cfg.volatility.atr_length,
        cluster_atr=lv.cluster_atr,
        year_bars=YEAR_BARS,
        rv_min=lv.breakout_rel_volume,
    )
    if sr is None:
        return [], []
    return [_level(x) for x in sr.supports], [_level(x) for x in sr.resistances]


def compute_overlays(
    series: OhlcvSeries, cfg: ScoringConfig, timeframe: str = "1d"
) -> dict[str, Points]:
    """All overlay series (see `overlay_keys`) over `series`, using only its bars.

    Time series points carry `t` (the bar date). `fibonacci`, `support` and `resistance` are the
    levels as of the last bar and carry no `t`. `timeframe` (`1d` or `1w`) picks the divergence
    pivot width. A series too short for an indicator gives an empty list for its keys.
    """
    out = empty_overlays(cfg)
    if not len(series.dates):
        return out
    labels = [d.isoformat() for d in series.dates]
    out["supertrend"], out["supertrend_flips"] = _supertrend(series, labels, cfg)
    for period in cfg.sma.periods:
        values = sma(series.close, period)
        out[f"sma_{period}"] = [
            {"t": labels[i], "value": _round(values[i])}
            for i in range(len(labels))
            if _finite(values[i])
        ]
    out.update(_clouds(series, labels, cfg))
    m = macd(series.close, cfg.macd.fast, cfg.macd.slow, cfg.macd.signal)
    out["macd"] = [
        {
            "t": labels[i],
            "line": _round(m.line[i]),
            "signal": _round(m.signal[i]),
            "hist": _round(m.hist[i]),
        }
        for i in range(len(labels))
        if _finite(m.line[i]) and _finite(m.signal[i]) and _finite(m.hist[i])
    ]
    rsi_values = rsi(series.close, cfg.mean_reversion.rsi_length)
    out["rsi"] = [
        {"t": labels[i], "value": _round(rsi_values[i])}
        for i in range(len(labels))
        if _finite(rsi_values[i])
    ]
    out["divergences"] = _divergences(series, labels, cfg, timeframe, rsi_values, m.hist)
    out["volume_flow"] = _volume_flow(series, labels)
    out["fibonacci"] = _fibonacci(series, cfg)
    out["support"], out["resistance"] = _support_resistance(series, cfg)
    return out


def ribbon(direction: FloatArray, length: int = RIBBON_LENGTH) -> str:
    """The last `length` Supertrend directions as `U` and `D`, oldest first."""
    tail = [d for d in direction[-length:] if _finite(d)]
    return "".join("U" if d > 0 else "D" for d in tail)
