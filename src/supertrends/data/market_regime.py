# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Market regime from the SPY and QQQ daily Supertrend (FR-321; S5-T05).

The benchmarks are ingested on every run even when they are not on the watchlist (FR-0xx), so
their direction is computed here from stored bars, without writing a snapshot for them.
"""

from __future__ import annotations

import math
from datetime import date

from sqlalchemy.orm import Session

from supertrends.data.snapshots import load_bundle
from supertrends.indicators.registry import Bundle
from supertrends.scoring.config import ScoringConfig
from supertrends.scoring.snapshot import compute_snapshot
from supertrends.scoring.thresholds import market_regime_from_directions

__all__ = ["benchmark_direction", "compute_market_regime", "direction_from_bundle"]


def direction_from_bundle(bundle: Bundle, as_of: date, config: ScoringConfig) -> int | None:
    """Daily Supertrend direction (+1 or -1) from `bundle` at `as_of`; None during warm-up.

    Shared by the live run (bars loaded per run) and the backtest (bars loaded once).
    """
    value = compute_snapshot(bundle, config, as_of)["daily"]["supertrend"]["direction"]
    if value is None or math.isnan(value):  # NaN during warm-up
        return None
    return int(value)


def benchmark_direction(
    session: Session, symbol: str, as_of: date, config: ScoringConfig
) -> int | None:
    """Daily Supertrend direction (+1 or -1) of `symbol` on `as_of`; None without bars."""
    bundle = load_bundle(session, symbol, as_of)
    if bundle is None:
        return None
    return direction_from_bundle(bundle, as_of, config)


def compute_market_regime(session: Session, as_of: date, config: ScoringConfig) -> str:
    """`risk_off`, `risk_on` or `neutral` from QQQ and SPY."""
    return market_regime_from_directions(
        benchmark_direction(session, "QQQ", as_of, config),
        benchmark_direction(session, "SPY", as_of, config),
    )
