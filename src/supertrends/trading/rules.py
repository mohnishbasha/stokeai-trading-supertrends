# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Pure paper-account rules: sizing, stop, gap limit, invalidation, drawdown, P&L (ADR-136).

No I/O. Every number comes from `TradingRules`, which `TradingRules.from_settings` builds from the
`SUPERTRENDS_TRADING_*` settings (Helm `trading.*`). These are internal rules of a simulated
paper account. They are never shown as advice and never read LLM text.
"""

from __future__ import annotations

import datetime as dt
import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np

from supertrends.indicators.primitives import atr as atr_series
from supertrends.indicators.supertrend import supertrend
from supertrends.settings import Settings

ATR_LENGTH = 14
SMALL_SAMPLE_N = 20
PCT = 100.0
MIN_TICK = 0.01

Side = Literal["buy", "sell"]
ExitReason = Literal["time", "invalidated", "sell_signal"]


@dataclass(frozen=True)
class TradingRules:
    """Every paper-account threshold, from settings. Percent values are in percent units."""

    sizing: Literal["risk", "notional"] = "risk"
    risk_per_trade_pct: float = 0.5
    max_position_pct: float = 10.0
    notional_per_pick_usd: float = 1000.0
    catastrophic_stop_atr: float = 1.0
    max_gap_atr: float = 1.5
    max_hold_sessions: int = 5
    max_open_positions: int = 10
    max_daily_new_positions: int = 3
    max_drawdown_pct: float = 15.0
    allow_short: bool = False
    trail_stop: bool = False

    @classmethod
    def from_settings(cls, settings: Settings) -> TradingRules:
        return cls(
            sizing=settings.trading_sizing,
            risk_per_trade_pct=settings.trading_risk_per_trade_pct,
            max_position_pct=settings.trading_max_position_pct,
            notional_per_pick_usd=settings.trading_notional_per_pick_usd,
            catastrophic_stop_atr=settings.trading_catastrophic_stop_atr,
            max_gap_atr=settings.trading_max_gap_atr,
            max_hold_sessions=settings.trading_max_hold_sessions,
            max_open_positions=settings.trading_max_open_positions,
            max_daily_new_positions=settings.trading_max_daily_new_positions,
            max_drawdown_pct=settings.trading_max_drawdown_pct,
            allow_short=settings.trading_allow_short,
            trail_stop=settings.trading_trail_stop,
        )


def _sign(side: Side) -> float:
    return 1.0 if side == "buy" else -1.0


def stop_price(side: Side, invalidation: float, atr: float, rules: TradingRules) -> float:
    """Catastrophic stop: beyond the invalidation level by `catastrophic_stop_atr` x ATR14."""
    return round(invalidation - _sign(side) * rules.catastrophic_stop_atr * atr, 2)


def raised_stop(
    side: Side, *, current: float, trend: DailyTrend, rules: TradingRules
) -> float | None:
    """The stop a held trade moves to when `trail_stop` is on, or None to leave it (FR-1526).

    The candidate is the current daily Supertrend line beyond by `catastrophic_stop_atr` x ATR14,
    the same formula as the entry stop. It is used only when the trend still points the trade's
    way, the candidate is tighter than the current stop by at least a tick (a stop never
    loosens), and it is still on the far side of the last close (no stop that fills at once).
    """
    if (trend.direction > 0) != (side == "buy"):
        return None
    candidate = stop_price(side, trend.line, trend.atr14, rules)
    sign = _sign(side)
    if sign * (candidate - current) < MIN_TICK or sign * (trend.close - candidate) <= 0:
        return None
    return candidate


def limit_price(side: Side, signal_close: float, atr: float, rules: TradingRules) -> float:
    """Gap guard: the entry limit is the signal close plus `max_gap_atr` x ATR14 (minus, short)."""
    return round(signal_close + _sign(side) * rules.max_gap_atr * atr, 2)


@dataclass(frozen=True)
class Sizing:
    shares: int
    reason: str | None


def size_shares(
    side: Side, *, equity: float, entry: float, stop: float, rules: TradingRules
) -> Sizing:
    """Whole shares for one entry, risk based by default, capped by `max_position_pct`.

    risk: floor(risk_per_trade_pct% x equity / |entry - stop|). notional: floor(notional / entry).
    """
    if entry <= 0 or equity <= 0:
        return Sizing(0, "no_price")
    if rules.sizing == "risk":
        per_share = _sign(side) * (entry - stop)
        if per_share < MIN_TICK:
            return Sizing(0, "stop_not_below_entry" if side == "buy" else "stop_not_above_entry")
        shares = math.floor(equity * rules.risk_per_trade_pct / PCT / per_share)
    else:
        shares = math.floor(rules.notional_per_pick_usd / entry)
    cap = math.floor(equity * rules.max_position_pct / PCT / entry)
    shares = min(shares, cap)
    if shares < 1:
        return Sizing(0, "below_one_share")
    return Sizing(shares, None)


@dataclass(frozen=True)
class DailyTrend:
    """The last daily close, Supertrend line and direction, and ATR14 of one ticker."""

    close: float
    line: float
    direction: float
    atr14: float


def daily_trend(
    high: Sequence[float],
    low: Sequence[float],
    close: Sequence[float],
    *,
    atr_length: int,
    factor: float,
) -> DailyTrend | None:
    """Compute the last bar's Supertrend (scoring.yaml periods) and ATR14, or None when short."""
    if len(close) < max(ATR_LENGTH, atr_length) + 1:
        return None
    h = np.asarray(high, dtype=np.float64)
    lo = np.asarray(low, dtype=np.float64)
    c = np.asarray(close, dtype=np.float64)
    st = supertrend(h, lo, c, atr_length=atr_length, factor=factor)
    a = atr_series(h, lo, c, n=ATR_LENGTH)
    values = (float(c[-1]), float(st.line[-1]), float(st.direction[-1]), float(a[-1]))
    if any(math.isnan(v) for v in values):
        return None
    return DailyTrend(*values)


def invalidated(side: Side, trend: DailyTrend) -> bool:
    """True when the DAILY CLOSE is through the Supertrend line or the direction flipped.

    An intraday wick never counts: only the completed daily bar is read.
    """
    if side == "buy":
        return trend.close < trend.line or trend.direction < 0
    return trend.close > trend.line or trend.direction > 0


def exit_reason(
    side: Side,
    *,
    as_of: dt.date,
    exit_due_date: dt.date | None,
    trend: DailyTrend | None,
    opposite_signal: bool,
) -> ExitReason | None:
    """The exit the daily run sends for one filled trade, or None to keep holding (FR-1524).

    One check, used by the run and by the Active trades page, in this order: the hold limit
    reached (`time`), the daily close through the Supertrend line or a flip (`invalidated`), then
    an opposite pick in the published run (`sell_signal`). A resting stop exits on its own.
    """
    if exit_due_date is not None and as_of >= exit_due_date:
        return "time"
    if trend is not None and invalidated(side, trend):
        return "invalidated"
    if opposite_signal:
        return "sell_signal"
    return None


def r_multiple(side: Side, *, entry: float, stop: float, exit_price: float) -> float | None:
    """P&L per share in units of the planned risk per share (entry to stop); None without risk."""
    risk = _sign(side) * (entry - stop)
    if risk < MIN_TICK:
        return None
    return round(_sign(side) * (exit_price - entry) / risk, 2)


def return_pct(side: Side, *, entry: float, exit_price: float) -> float | None:
    """Return on the entry price in percent, signed for the side."""
    if entry <= 0:
        return None
    return round(_sign(side) * (exit_price - entry) / entry * PCT, 2)


def pnl(side: Side, entry: float, exit_price: float, shares: float) -> float:
    return round(_sign(side) * (exit_price - entry) * shares, 2)


def drawdown_pct(peak: float, equity: float) -> float:
    if peak <= 0:
        return 0.0
    return max(0.0, (peak - equity) / peak * PCT)


@dataclass(frozen=True)
class TradeStats:
    """Closed-trade statistics. Every value carries its sample size `n` (ADR-136)."""

    n: int
    small_sample: bool
    realized_pl: float
    win_rate: float | None
    avg_win: float | None
    avg_loss: float | None
    expectancy: float | None
    max_drawdown: float
    wins: int
    losses: int


def trade_stats(realized: Sequence[float]) -> TradeStats:
    """Stats over closed trades in exit order. Max drawdown is on the cumulative realized curve."""
    n = len(realized)
    wins = [p for p in realized if p > 0]
    losses = [p for p in realized if p <= 0]
    peak = 0.0
    cum = 0.0
    max_dd = 0.0
    for p in realized:
        cum += p
        peak = max(peak, cum)
        max_dd = max(max_dd, peak - cum)
    return TradeStats(
        n=n,
        small_sample=n < SMALL_SAMPLE_N,
        realized_pl=round(sum(realized), 2),
        win_rate=len(wins) / n if n else None,
        avg_win=round(statistics.fmean(wins), 2) if wins else None,
        avg_loss=round(statistics.fmean(losses), 2) if losses else None,
        expectancy=round(statistics.fmean(realized), 2) if n else None,
        max_drawdown=round(max_dd, 2),
        wins=len(wins),
        losses=len(losses),
    )
