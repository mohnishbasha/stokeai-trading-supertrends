# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""One pure function per Signals widget (docs/SIGNALS.md, PRD FR-1550 to FR-1569).

Every function returns a `SignalWidget`: a one-line headline, a status, the numbers, optional
chart series and the notes that say what the widget cannot see. Indicator math comes from
`supertrends.indicators`; this module only combines it. Inputs are daily bars, oldest first.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Literal

import numpy as np
from numpy.typing import NDArray

from supertrends.indicators.levels import support_resistance
from supertrends.indicators.primitives import atr, rsi, sma
from supertrends.indicators.supertrend import bars_since_flip, distance_atr, supertrend
from supertrends.indicators.volatility import atr_pct, bandwidth, bbw_rank

FloatArray = NDArray[np.float64]
Status = Literal["ok", "watch", "alert", "info", "unavailable"]

# Documented thresholds (docs/SIGNALS.md). Display only: none of these is a scoring parameter.
VOLUME_AVG_SHORT = 20
VOLUME_AVG_LONG = 50
VOLUME_Z_WATCH = 2.0
VOLUME_Z_ALERT = 3.0
VOLUME_LOOKBACK = 20
SQUEEZE_RANK_MAX = 15.0
SQUEEZE_FLAT_PCT = 5.0
SQUEEZE_RANK_WINDOW = 252
STRETCH_ATR = 2.0
STRETCH_RSI = 75.0
STRETCH_RR = 1.5
SESSIONS_52W = 252
RS_HORIZONS = (("1m", 21), ("3m", 63), ("6m", 126))
HISTORY_DAYS = 30
SIM_SEED = 1550
SIM_PATHS = 2000
SIM_LOOKBACK = 252
SIM_HORIZONS = (63, 126)
SIM_POINTS = 24
SIM_MIN_BARS = 60
EARNINGS_WATCH_DAYS = 5

SOCIAL_PROMPTS = (
    "Sentiment pulse: the mood of the crowd on a ticker",
    "Attention spike: a jump in mentions or searches",
    "Influencer and insider language: what named accounts say",
    "Whisper numbers: unofficial earnings expectations",
    "Meme formation: a ticker turning into a trade of the moment",
    "Regulatory and global chatter: rumours and foreign-language discussion",
)

Scalar = float | int | str | None


@dataclass(frozen=True)
class Metric:
    key: str
    label: str
    value: Scalar
    unit: str = ""


@dataclass(frozen=True)
class Series:
    id: str
    label: str
    points: tuple[tuple[str, float], ...]


@dataclass(frozen=True)
class SignalWidget:
    id: str
    title: str
    status: Status
    headline: str
    metrics: tuple[Metric, ...] = ()
    series: tuple[Series, ...] = ()
    notes: tuple[str, ...] = ()
    hypothetical: bool = False


@dataclass(frozen=True)
class BarSeries:
    """Daily bars, oldest first, as aligned numpy arrays."""

    dates: tuple[dt.date, ...]
    open: FloatArray
    high: FloatArray
    low: FloatArray
    close: FloatArray
    volume: FloatArray

    def __len__(self) -> int:
        return len(self.dates)


@dataclass(frozen=True)
class ScorePoint:
    """A stored score of one published run (newest or oldest first; the caller sorts)."""

    date: dt.date
    score: float | None
    band: str | None
    top_factors: tuple[tuple[str, float], ...] = field(default_factory=tuple)


def _num(value: float, digits: int = 2) -> float | None:
    return None if not math.isfinite(value) else round(float(value), digits)


def _unavailable(wid: str, title: str, why: str) -> SignalWidget:
    return SignalWidget(wid, title, "unavailable", why, notes=(why,))


def unusual_volume(bars: BarSeries) -> SignalWidget:
    """Today's volume against the 20 and 50 session averages, with a z-score."""
    wid, title = "unusual_volume", "Unusual volume"
    n = len(bars)
    if n < VOLUME_AVG_LONG + VOLUME_LOOKBACK:
        return _unavailable(wid, title, "Not enough stored daily bars (needs 70 sessions).")
    vol = bars.volume
    avg20 = float(sma(vol, VOLUME_AVG_SHORT)[-1])
    avg50 = float(sma(vol, VOLUME_AVG_LONG)[-1])

    def z_at(i: int) -> float:
        window = vol[i - VOLUME_AVG_LONG : i]
        sd = float(np.std(window))
        return float((vol[i] - np.mean(window)) / sd) if sd > 0 else float("nan")

    zs = [z_at(i) for i in range(n - VOLUME_LOOKBACK, n)]
    z_now = zs[-1]
    unusual = sum(1 for z in zs if math.isfinite(z) and z >= VOLUME_Z_WATCH)
    ratio20 = float(vol[-1]) / avg20 if avg20 > 0 else float("nan")
    status: Status = "ok"
    if math.isfinite(z_now) and z_now >= VOLUME_Z_ALERT:
        status = "alert"
    elif math.isfinite(z_now) and z_now >= VOLUME_Z_WATCH:
        status = "watch"
    head = (
        f"Volume {ratio20:.1f}x the 20-day average (z {z_now:.1f}); "
        f"{unusual} unusual day{'s' if unusual != 1 else ''} in the last {VOLUME_LOOKBACK} sessions"
        if math.isfinite(ratio20) and math.isfinite(z_now)
        else "Volume has no usable average."
    )
    return SignalWidget(
        wid,
        title,
        status,
        head,
        metrics=(
            Metric("volume", "Volume today", int(vol[-1]), "shares"),
            Metric("avg20", "20-day average", _num(avg20, 0), "shares"),
            Metric("avg50", "50-day average", _num(avg50, 0), "shares"),
            Metric("ratio20", "Versus 20-day average", _num(ratio20), "x"),
            Metric("z", "Z-score versus prior 50 sessions", _num(z_now), "sd"),
            Metric("unusual_days", "Unusual days in last 20", unusual, "days"),
        ),
        series=(
            Series(
                "volume",
                "Volume, last 60 sessions",
                tuple(
                    (d.isoformat(), float(v))
                    for d, v in zip(bars.dates[-60:], vol[-60:], strict=True)
                ),
            ),
        ),
        notes=("Super Trends has no news feed, so this cannot say why volume is unusual.",),
    )


def volatility_squeeze(bars: BarSeries) -> SignalWidget:
    """ATR% and Bollinger bandwidth percentile over up to a year; contracting while flat."""
    wid, title = "volatility_squeeze", "Volatility squeeze"
    n = len(bars)
    if n < 60:
        return _unavailable(wid, title, "Not enough stored daily bars (needs 60 sessions).")
    close, high, low = bars.close, bars.high, bars.low
    window = min(SQUEEZE_RANK_WINDOW, n - 19)
    rank = float(bbw_rank(close, 20, 2.0, window)[-1])
    width = float(bandwidth(close, 20, 2.0)[-1])
    apct = atr_pct(high, low, close, 14)
    atr_now = float(apct[-1]) * 100.0
    atr_prev = float(apct[-21]) * 100.0 if n > 21 else float("nan")
    contracting = math.isfinite(atr_prev) and atr_now < atr_prev
    move = (float(close[-1]) / float(close[-21]) - 1.0) * 100.0
    flat = abs(move) <= SQUEEZE_FLAT_PCT
    squeeze = math.isfinite(rank) and rank <= SQUEEZE_RANK_MAX and contracting and flat
    status: Status = "watch" if squeeze else "ok"
    if squeeze:
        head = f"Squeeze: bandwidth at the {rank:.0f}th percentile while price is flat"
    elif math.isfinite(rank) and rank >= 100 - SQUEEZE_RANK_MAX:
        head = f"Volatility is wide: bandwidth at the {rank:.0f}th percentile"
    else:
        head = f"No squeeze: bandwidth at the {rank:.0f}th percentile, ATR {atr_now:.1f}% of price"
    bw = bandwidth(close, 20, 2.0)
    return SignalWidget(
        wid,
        title,
        status,
        head,
        metrics=(
            Metric("atr_pct", "ATR(14) as percent of price", _num(atr_now), "%"),
            Metric("atr_pct_20_ago", "ATR(14) percent 20 sessions ago", _num(atr_prev), "%"),
            Metric("bbw", "Bollinger bandwidth (20, 2)", _num(width * 100.0), "%"),
            Metric(
                "bbw_rank", f"Bandwidth percentile over {window} sessions", _num(rank, 0), "pct"
            ),
            Metric("move_20", "Price change over 20 sessions", _num(move), "%"),
        ),
        series=(
            Series(
                "bandwidth",
                "Bollinger bandwidth %, last 120 sessions",
                tuple(
                    (d.isoformat(), float(v) * 100.0)
                    for d, v in zip(bars.dates[-120:], bw[-120:], strict=True)
                    if math.isfinite(float(v))
                ),
            ),
        ),
        notes=(
            "A squeeze says range is tight, not which way price will break.",
            "Needs about a year of bars for a full-length percentile; shorter history ranks over what is stored.",  # noqa: E501
        ),
    )


def stretched_check(bars: BarSeries, *, atr_length: int = 10, factor: float = 3.0) -> SignalWidget:
    """Is the move extended: Supertrend distance, RSI, 52 week high, reward to risk."""
    wid, title = "stretched", "Stretched or crowded check"
    n = len(bars)
    if n < 60:
        return _unavailable(wid, title, "Not enough stored daily bars (needs 60 sessions).")
    high, low, close, vol = bars.high, bars.low, bars.close, bars.volume
    st = supertrend(high, low, close, atr_length, factor)
    line = float(st.line[-1])
    px = float(close[-1])
    atr_arr = atr(high, low, close, atr_length)
    dist = float(distance_atr(close, st.line, atr_arr)[-1])
    rsi_now = float(rsi(close, 14)[-1])
    sma20 = float(sma(close, 20)[-1])
    sma50 = float(sma(close, 50)[-1])
    hi52 = float(np.max(high[-SESSIONS_52W:]))
    flip = float(bars_since_flip(st.direction)[-1])
    uptrend = float(st.direction[-1]) == 1.0
    sr = support_resistance(high, low, close, vol)
    res = sr.nearest_resistance.price if sr is not None and sr.nearest_resistance else None
    rr: float | None = None
    if uptrend and res is not None and px > line:
        rr = (res - px) / (px - line)
    flags: list[str] = []
    if uptrend and math.isfinite(dist) and dist > STRETCH_ATR:
        flags.append(f"{dist:.1f} ATR above the Supertrend line (limit {STRETCH_ATR:g})")
    if math.isfinite(rsi_now) and rsi_now > STRETCH_RSI:
        flags.append(f"RSI {rsi_now:.0f} (limit {STRETCH_RSI:g})")
    if rr is not None and rr < STRETCH_RR:
        flags.append(f"reward to risk {rr:.2f} (minimum {STRETCH_RR:g})")
    stretched = bool(flags)
    status: Status = "alert" if len(flags) >= 2 else ("watch" if stretched else "ok")
    head = (
        ("Stretched: " + "; ".join(flags))
        if stretched
        else "Not stretched on distance, RSI or reward to risk"
    )
    notes = ["Flags are display only; they never change a score or a pick."]
    if rr is None:
        notes.append(
            "Reward to risk needs an uptrend and a resistance level above the close; "
            "none applies right now."
        )
    return SignalWidget(
        wid,
        title,
        status,
        head,
        metrics=(
            Metric("distance_atr", "Distance from Supertrend line", _num(dist), "ATR"),
            Metric("supertrend_line", "Supertrend line", _num(line), "price"),
            Metric("pct_above_sma20", "Above SMA(20)", _num((px / sma20 - 1.0) * 100.0), "%"),
            Metric("pct_above_sma50", "Above SMA(50)", _num((px / sma50 - 1.0) * 100.0), "%"),
            Metric("rsi14", "RSI(14)", _num(rsi_now, 1), ""),
            Metric("pct_from_high52", "From 52-week high", _num((px / hi52 - 1.0) * 100.0), "%"),
            Metric("bars_since_flip", "Bars since Supertrend flip", _num(flip, 0), "bars"),
            Metric("resistance", "Next resistance", None if res is None else _num(res), "price"),
            Metric("reward_risk", "Reward to risk", None if rr is None else _num(rr), "x"),
        ),
        notes=tuple(notes),
    )


def _returns(close: FloatArray, sessions: int) -> float | None:
    if len(close) <= sessions or close[-1 - sessions] <= 0:
        return None
    return (float(close[-1]) / float(close[-1 - sessions]) - 1.0) * 100.0


def relative_strength(
    bars: BarSeries,
    benchmark: BarSeries | None,
    *,
    benchmark_symbol: str = "SPY",
    is_benchmark: bool = False,
) -> SignalWidget:
    """1, 3 and 6 month return against the market, on the dates both series share."""
    wid, title = "relative_strength", "Relative strength"
    if is_benchmark:
        return _unavailable(wid, title, f"{benchmark_symbol} is the benchmark itself.")
    if benchmark is None or len(benchmark) == 0:
        return _unavailable(wid, title, f"{benchmark_symbol} bars are not stored.")
    common = sorted(set(bars.dates) & set(benchmark.dates))
    if len(common) <= RS_HORIZONS[0][1]:
        return _unavailable(wid, title, "Too few shared sessions with the benchmark.")
    mine = dict(zip(bars.dates, bars.close.tolist(), strict=True))
    bench = dict(zip(benchmark.dates, benchmark.close.tolist(), strict=True))
    a = np.array([mine[d] for d in common], dtype=np.float64)
    b = np.array([bench[d] for d in common], dtype=np.float64)
    metrics: list[Metric] = []
    ahead = 0
    known = 0
    for label, sessions in RS_HORIZONS:
        ra, rb = _returns(a, sessions), _returns(b, sessions)
        metrics.append(
            Metric(f"ret_{label}", f"Return {label}", None if ra is None else _num(ra), "%")
        )
        metrics.append(
            Metric(
                f"{benchmark_symbol.lower()}_{label}",
                f"{benchmark_symbol} {label}",
                None if rb is None else _num(rb),
                "%",
            )
        )
        diff = None if ra is None or rb is None else ra - rb
        metrics.append(
            Metric(
                f"excess_{label}",
                f"Versus {benchmark_symbol} {label}",
                None if diff is None else _num(diff),
                "pts",
            )
        )
        if diff is not None:
            known += 1
            ahead += diff > 0
    status: Status = "info"
    if known:
        status = "ok" if ahead == known else ("watch" if ahead == 0 else "info")
    head = (
        f"Ahead of {benchmark_symbol} on {ahead} of {known} horizons (1m, 3m, 6m)"
        if known
        else "Not enough history for a comparison"
    )
    rebased = 126 if len(common) > 126 else len(common) - 1
    base_a, base_b = a[-1 - rebased], b[-1 - rebased]
    series = (
        Series(
            "ticker",
            "Ticker, rebased to 100",
            tuple(
                (d.isoformat(), float(v / base_a * 100.0))
                for d, v in zip(common[-1 - rebased :], a[-1 - rebased :], strict=True)
            ),
        ),
        Series(
            "benchmark",
            f"{benchmark_symbol}, rebased to 100",
            tuple(
                (d.isoformat(), float(v / base_b * 100.0))
                for d, v in zip(common[-1 - rebased :], b[-1 - rebased :], strict=True)
            ),
        ),
    )
    return SignalWidget(
        wid,
        title,
        status,
        head,
        metrics=tuple(metrics),
        series=series,
        notes=(
            f"Compared with {benchmark_symbol} only: Super Trends stores no sector or industry for a ticker, so there is no sector comparison.",  # noqa: E501
        ),
    )


def earnings(
    *,
    days_to_earnings: int | None,
    next_date: dt.date | None,
    last_date: dt.date | None = None,
) -> SignalWidget:
    """Next and last earnings date, when the fundamentals provider supplies them."""
    wid, title = "earnings", "Earnings"
    if days_to_earnings is None and next_date is None and last_date is None:
        return SignalWidget(
            wid,
            title,
            "unavailable",
            "Earnings dates are not available from the current provider",
            notes=(
                "The Massive provider has no earnings calendar. Dates appear only when a fundamentals provider supplies them.",  # noqa: E501
            ),
        )
    soon = days_to_earnings is not None and 0 <= days_to_earnings <= EARNINGS_WATCH_DAYS
    head = (
        f"Earnings in {days_to_earnings} trading day{'s' if days_to_earnings != 1 else ''}"
        if days_to_earnings is not None
        else "Earnings date known, trading days not computed"
    )
    return SignalWidget(
        wid,
        title,
        "watch" if soon else "info",
        head,
        metrics=(
            Metric(
                "next_date",
                "Next earnings date",
                None if next_date is None else next_date.isoformat(),
            ),
            Metric("days_to_earnings", "Trading days to earnings", days_to_earnings, "days"),
            Metric(
                "last_date",
                "Last earnings date",
                None if last_date is None else last_date.isoformat(),
            ),
        ),
        notes=("The last earnings date is shown only when it is stored; it often is not.",),
    )


def score_history(points: Sequence[ScorePoint]) -> SignalWidget:
    """How the ticker's score, band and top factors changed over the last 30 days of runs."""
    wid, title = "score_history", "Score and factor history"
    ordered = sorted((p for p in points if p.score is not None), key=lambda p: p.date)
    if not ordered:
        return _unavailable(wid, title, "No scored published runs for this ticker.")
    last = ordered[-1]
    window = [p for p in ordered if (last.date - p.date).days <= HISTORY_DAYS]
    first = window[0]
    assert last.score is not None  # noqa: S101 - filtered above
    assert first.score is not None  # noqa: S101 - filtered above
    delta = last.score - first.score
    bands = [p.band for p in window]
    changes = sum(1 for x, y in pairwise(bands) if x != y)
    now = {f for f, _ in last.top_factors}
    before = {f for f, _ in first.top_factors}
    new, dropped = sorted(now - before), sorted(before - now)
    status: Status = "info"
    if len(window) < 2:
        head = f"Only one scored run in the window: {last.score:.0f} ({last.band})"
    else:
        head = f"Score {first.score:.0f} to {last.score:.0f} ({delta:+.0f}) over {len(window)} runs; {changes} band change{'s' if changes != 1 else ''}"  # noqa: E501
        if new:
            head += f"; new top factor: {', '.join(new)}"
    metrics = [
        Metric("score_now", "Score now", _num(last.score, 1)),
        Metric("score_start", "Score at window start", _num(first.score, 1)),
        Metric("score_change", "Change", _num(delta, 1), "pts"),
        Metric("band_now", "Band now", last.band),
        Metric("band_start", "Band at window start", first.band),
        Metric("band_changes", "Band changes", changes),
        Metric("runs", "Runs in window", len(window)),
        Metric("top_now", "Top factors now", ", ".join(f for f, _ in last.top_factors) or None),
        Metric(
            "top_start", "Top factors at start", ", ".join(f for f, _ in first.top_factors) or None
        ),
        Metric("new_factors", "New in the top factors", ", ".join(new) or None),
        Metric("dropped_factors", "Dropped from the top factors", ", ".join(dropped) or None),
    ]
    return SignalWidget(
        wid,
        title,
        status,
        head,
        metrics=tuple(metrics),
        series=(
            Series(
                "score",
                "Display score",
                tuple((p.date.isoformat(), float(p.score)) for p in window if p.score is not None),
            ),
        ),
        notes=("Built from this system's own published runs, not from news or text.",),
    )


def _bootstrap_paths(
    returns: FloatArray, start: float, horizon: int, seed: int
) -> NDArray[np.float64]:
    rng = np.random.default_rng(seed)
    draws = rng.choice(returns, size=(SIM_PATHS, horizon), replace=True)
    return np.asarray(start * np.exp(np.cumsum(draws, axis=1)), dtype=np.float64)


def price_path_simulation(bars: BarSeries) -> SignalWidget:
    """Hypothetical bootstrap of past daily log returns: p10, p50 and p90 paths. Not a forecast."""
    wid, title = "price_path", "Hypothetical price paths"
    close = bars.close[-(SIM_LOOKBACK + 1) :]
    if len(close) < SIM_MIN_BARS or np.any(close <= 0):
        return _unavailable(wid, title, "Not enough stored daily bars (needs 60 sessions).")
    rets = np.diff(np.log(close))
    start = float(close[-1])
    metrics: list[Metric] = [
        Metric("start", "Last close", _num(start), "price"),
        Metric("paths", "Simulated paths", SIM_PATHS),
        Metric("sample", "Past sessions resampled", len(rets), "sessions"),
    ]
    series: list[Series] = []
    for horizon in SIM_HORIZONS:
        paths = _bootstrap_paths(rets, start, horizon, SIM_SEED + horizon)
        pcts = np.percentile(paths, [10, 50, 90], axis=0)
        idx = sorted({round(x) for x in np.linspace(0, horizon - 1, SIM_POINTS)})
        for name, row in zip(("p10", "p50", "p90"), pcts, strict=True):
            metrics.append(
                Metric(
                    f"{name}_{horizon}",
                    f"{name} after {horizon} sessions",
                    _num(float(row[-1])),
                    "price",
                )
            )
            pts = ((f"+{i + 1}", float(row[i])) for i in idx)
            series.append(
                Series(
                    f"{name}_{horizon}",
                    f"{name}, {horizon} sessions",
                    (("+0", start), *tuple(pts)),
                )
            )
    mid = next(m for m in metrics if m.key == f"p50_{SIM_HORIZONS[0]}")
    lo = next(m for m in metrics if m.key == f"p10_{SIM_HORIZONS[0]}")
    hi = next(m for m in metrics if m.key == f"p90_{SIM_HORIZONS[0]}")
    head = f"Hypothetical, not a forecast: after {SIM_HORIZONS[0]} sessions, p10 {lo.value}, p50 {mid.value}, p90 {hi.value}"  # noqa: E501
    return SignalWidget(
        wid,
        title,
        "info",
        head,
        metrics=tuple(metrics),
        series=tuple(series),
        notes=(
            "HYPOTHETICAL. This replays shuffled past daily returns; it is not a forecast and not a price target.",  # noqa: E501
            "It assumes the next sessions look like the last year, and ignores news, earnings and regime change.",  # noqa: E501
        ),
        hypothetical=True,
    )


def not_available() -> SignalWidget:
    """The social prompts Super Trends cannot cover without a social data source."""
    return SignalWidget(
        "not_available",
        "Not available",
        "unavailable",
        "Six social signals need a social data provider, which Super Trends does not use",
        metrics=tuple(
            Metric(f"social_{i}", p.split(":")[0], p.split(": ", 1)[1])
            for i, p in enumerate(SOCIAL_PROMPTS, 1)
        ),
        notes=(
            "Covering these would need a social data provider. The owner chose to build only from data already stored: no X or Twitter data, no new providers and no model text.",  # noqa: E501
        ),
    )


def widget_ids() -> Mapping[str, str]:
    return {
        "unusual_volume": "unusual-volume",
        "volatility_squeeze": "volatility-squeeze",
        "stretched": "stretched",
        "relative_strength": "relative-strength",
        "earnings": "earnings",
        "score_history": "score-history",
        "price_path": "price-path",
        "not_available": "not-available",
    }
