# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Track-record statistics (FR-603 to FR-606, ARCHITECTURE 4.5 step 3, ADR-101).

Pure functions over picks with their measured outcomes. A buy is a hit when its excess return
versus SPY is above zero, a sell when it is below zero; exactly zero is a hit on neither side.
Every statistic carries its sample size `n`, and `small_sample` is true below the configured
threshold. An empty group yields zeros with `n = 0`, never an error. Losing picks count with the
same weight as winners: nothing is filtered by outcome.
"""

from __future__ import annotations

import bisect
import datetime as dt
import itertools
import statistics
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

HORIZONS: tuple[int, ...] = (1, 5, 10, 20)
SIDES: tuple[str, ...] = ("buy", "sell")
SMALL_SAMPLE_N = 20
PCT = 100.0
HIST_LOW_PCT = -10.0
HIST_HIGH_PCT = 10.0
HIST_WIDTH_PCT = 1.0

__all__ = [
    "HORIZONS",
    "SIDES",
    "SMALL_SAMPLE_N",
    "HistogramBin",
    "OutcomeRow",
    "PickRecord",
    "StatRow",
    "Worst",
    "compute_stats",
    "excess_histogram",
]


@dataclass(frozen=True, slots=True)
class OutcomeRow:
    """Forward returns of one pick at one horizon, as fractions (0.01 is 1 percent)."""

    pick_return: float
    benchmark_return: float
    excess_return: float


@dataclass(frozen=True, slots=True)
class PickRecord:
    """A past pick with whatever outcomes have been measured so far."""

    recommendation_id: str
    trade_date: dt.date
    symbol: str
    side: str
    rank: int
    band: str
    display_score: float
    confidence: float
    config_hash: str
    entry_price: float | None
    entry_date: dt.date | None
    outcomes: dict[int, OutcomeRow] = field(default_factory=dict)


@dataclass(frozen=True)
class Worst:
    """The worst pick of a group: the lowest excess for a buy, the highest for a sell."""

    ticker: str
    date: dt.date
    excess_pct: float
    recommendation_id: str


@dataclass(frozen=True)
class StatRow:
    """Statistics of one (side, horizon, band) group. `band` is None for the overall row."""

    side: str
    horizon_days: int
    band: str | None
    n: int
    small_sample: bool
    hit_rate: float
    mean_excess_pct: float
    median_excess_pct: float
    worst: Worst | None


@dataclass(frozen=True)
class HistogramBin:
    """One excess-return bin in percent; a null edge is open ended."""

    from_pct: float | None
    to_pct: float | None
    count: int


def _is_hit(side: str, excess: float) -> bool:
    return excess > 0 if side == "buy" else excess < 0


def _row(
    side: str,
    horizon: int,
    band: str | None,
    items: Sequence[tuple[PickRecord, float]],
    small_sample_n: int,
) -> StatRow:
    n = len(items)
    small = n < small_sample_n
    if n == 0:
        return StatRow(side, horizon, band, 0, small, 0.0, 0.0, 0.0, None)
    excess = [e for _, e in items]
    hits = sum(1 for e in excess if _is_hit(side, e))
    pick, value = (min if side == "buy" else max)(items, key=lambda it: it[1])
    return StatRow(
        side=side,
        horizon_days=horizon,
        band=band,
        n=n,
        small_sample=small,
        hit_rate=hits / n,
        mean_excess_pct=statistics.fmean(excess) * PCT,
        median_excess_pct=statistics.median(excess) * PCT,
        worst=Worst(pick.symbol, pick.trade_date, value * PCT, pick.recommendation_id),
    )


def compute_stats(
    picks: Iterable[PickRecord],
    *,
    sides: Sequence[str] = SIDES,
    horizons: Sequence[int] = HORIZONS,
    small_sample_n: int = SMALL_SAMPLE_N,
) -> list[StatRow]:
    """One overall row per side and horizon, then one row per band that has picks of that side.

    Overall rows are always present (zeros when empty). Band rows follow their overall row,
    sorted by band name, so output is deterministic.
    """
    pool = list(picks)
    rows: list[StatRow] = []
    for side in sides:
        side_picks = [p for p in pool if p.side == side]
        bands = sorted({p.band for p in side_picks})
        for horizon in horizons:
            items = [
                (p, p.outcomes[horizon].excess_return) for p in side_picks if horizon in p.outcomes
            ]
            rows.append(_row(side, horizon, None, items, small_sample_n))
            for band in bands:
                in_band = [(p, e) for p, e in items if p.band == band]
                if in_band:
                    rows.append(_row(side, horizon, band, in_band, small_sample_n))
    return rows


def excess_histogram(picks: Iterable[PickRecord], side: str, horizon: int) -> list[HistogramBin]:
    """Excess-return distribution in 1 percentage point bins from -10 to +10, open at both ends.

    Bin edges are `[from, to)`. Every bin is present, so the UI can draw a fixed axis.
    """
    values = [
        p.outcomes[horizon].excess_return * PCT
        for p in picks
        if p.side == side and horizon in p.outcomes
    ]
    edges = [
        HIST_LOW_PCT + i * HIST_WIDTH_PCT
        for i in range(int((HIST_HIGH_PCT - HIST_LOW_PCT) / HIST_WIDTH_PCT) + 1)
    ]
    counts = [0] * (len(edges) + 1)
    for v in values:
        counts[bisect.bisect_right(edges, v)] += 1
    bounds: list[tuple[float | None, float | None]] = [(None, edges[0])]
    bounds += list(itertools.pairwise(edges))
    bounds.append((edges[-1], None))
    return [HistogramBin(lo, hi, c) for (lo, hi), c in zip(bounds, counts, strict=True)]
