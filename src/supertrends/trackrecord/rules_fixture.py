# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Run the entry and exit rule comparison on the synthetic fixture universe (ADR-143).

No database and no network: daily bars come from `FixtureUniverse` (the demo and golden data
set), the replay engine picks buys with the live scoring and selection code, and
`rules_backtest.run_variants` compares the variants. Fixture fundamentals and 5-minute bars are
not used, so the factors that need them score as missing. Results are hypothetical and only
show how the rules behave; they say nothing about real markets.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np

from supertrends.data.calendar import sessions_between
from supertrends.data.fundamentals_store import FundamentalsContext
from supertrends.data.providers.fixture import FixtureProvider, FixtureUniverse
from supertrends.indicators.registry import Bundle
from supertrends.scoring.config import ScoringConfig
from supertrends.trackrecord import backtest as bt
from supertrends.trackrecord import rules_backtest as rb

__all__ = ["DEFAULT_SEED", "FixtureComparison", "fixture_bars", "run_fixture_comparison"]

DEFAULT_SEED = 20261114
FOLLOW_SESSIONS = 63  # bars after --to so the last entries can still exit


@dataclass(frozen=True)
class FixtureComparison:
    """The variants, the buy picks they replayed and the last bar date used."""

    results: list[rb.VariantResult]
    signals: list[rb.Signal]
    sessions: int
    data_end: date


def _bundle(provider: FixtureProvider, symbol: str, start: date, end: date) -> Bundle | None:
    bars = provider.daily_bars(symbol, start, end)
    if not bars:
        return None
    empty = np.zeros(0)
    return Bundle(
        np.array([b.ts.date().isoformat() for b in bars], dtype="datetime64[D]"),
        np.array([b.open for b in bars], dtype=np.float64),
        np.array([b.high for b in bars], dtype=np.float64),
        np.array([b.low for b in bars], dtype=np.float64),
        np.array([b.close for b in bars], dtype=np.float64),
        np.array([b.volume for b in bars], dtype=np.float64),
        np.zeros(0, dtype=np.int64),
        np.zeros(0, dtype="datetime64[m]"),
        empty,
        empty,
        empty,
        empty,
    )


def fixture_bars(
    seed: int, to_date: date, symbols: Sequence[str] | None
) -> tuple[list[str], dict[str, bt.SymbolBars], date]:
    """The symbols, their daily bars plus SPY and QQQ, and the last bar date (after `to_date`)."""
    ahead = sessions_between(to_date, to_date + timedelta(days=FOLLOW_SESSIONS * 2))
    data_end = ahead[min(FOLLOW_SESSIONS, len(ahead) - 1)]
    universe = FixtureUniverse(seed, data_end)
    provider = FixtureProvider(universe)
    names = sorted(
        {s.upper() for s in symbols}
        if symbols
        else set(FixtureUniverse.symbols()) - {bt.BENCHMARK, *bt.MARKET_SYMBOLS}
    )
    start = universe.sessions[0]
    bars: dict[str, bt.SymbolBars] = {}
    for symbol in sorted({*names, *bt.MARKET_SYMBOLS, bt.BENCHMARK}):
        bundle = _bundle(provider, symbol, start, data_end)
        if bundle is not None:
            bars[symbol] = bt.SymbolBars.from_bundle(bundle)
    return [n for n in names if n in bars], bars, data_end


def run_fixture_comparison(  # noqa: PLR0913 - keyword-only run parameters
    *,
    config: ScoringConfig,
    rules: rb.RulesConfig,
    from_date: date,
    to_date: date,
    seed: int = DEFAULT_SEED,
    symbols: Sequence[str] | None = None,
    variants: Sequence[str] | None = None,
) -> FixtureComparison:
    """Replay `from_date` to `to_date` on fixture bars and compare the rule variants."""
    names, bars, data_end = fixture_bars(seed, to_date, symbols)
    sessions = sessions_between(from_date, to_date)

    def no_fundamentals(syms: Sequence[str], _day: date) -> dict[str, FundamentalsContext]:
        return {s: FundamentalsContext(None, None) for s in syms}

    days = bt.replay(
        symbols=names, sessions=sessions, bars=bars, config=config, fundamentals_at=no_fundamentals
    )
    signals = rb.signals_from_days(days)
    results = rb.run_variants(
        signals=signals,
        bars=bars,
        scoring=config,
        rules=rules,
        last_closed=data_end,
        variants=variants,
    )
    return FixtureComparison(results, signals, len(sessions), data_end)
