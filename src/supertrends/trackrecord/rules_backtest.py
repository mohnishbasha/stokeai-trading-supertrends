# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Entry-gate and exit-rule backtest (S10-T17, ADR-143, PRD FR-1570 to FR-1589).

Research only. It takes the buy picks the replay engine (`backtest.replay`) produced, the same
candidate set as the live run, and asks: what if each pick had been entered with a stricter
entry gate, or managed with a different exit rule? Live scoring, selection and picks never read
anything here, and every number it produces is hypothetical.

Entry gates (decided on the signal session's close, filled at the next session's open):

* E0 baseline: every buy pick is entered.
* E1 fresh flip: enter only when the daily Supertrend is up, flipped up at most
  `max_bars_since_flip` bars ago, and the close is at most `max_distance_atr` ATR above the line.
  Otherwise the pick is skipped.
* E2 no chase: a pick whose close is more than `max_distance_atr` ATR above the line, whose
  RSI is above `max_rsi`, or whose reward to risk (nearest resistance minus close, over close
  minus line) is below `min_reward_risk` is deferred. It fills at the next open after the first
  close inside the buy zone (from the Supertrend line up to the top of the 34/50 EMA cloud, the
  daily trend still up) within `pullback_sessions` sessions; otherwise it expires.
* E12: E1, then E2 on the picks E1 keeps.

Exit rules (decided on each session's close, filled at the next session's open):

* X0 baseline: exit everything after a close below the Supertrend line.
* X1 ratchet: the stop is the highest Supertrend line since entry; after a close at or above
  entry + 1R the stop is at least the entry price; after a close at or above the take-profit
  level (the lower of the first resistance above entry and entry + 2R) a fraction is sold;
  the rest trails on the ratcheted line.
* X2 chandelier: X1, but after the partial sale the rest trails at the highest high since entry
  minus 3 x ATR(22) (ratcheted, never lowered).
* X3: X1, plus an exit of everything after a close below the bottom of the 34/50 EMA cloud.

1R is the entry price minus the Supertrend line at the decision close, never less than
`min_risk_atr` ATR. Indicators come from `supertrend.indicators` with the scoring config's
periods; nothing is reimplemented. Every per-bar value used at session k is computed from bars
up to k; `check_lookahead` re-derives sampled features from bars cut at the session and raises
`backtest.LookaheadError` when one differs (the replay engine's guard, ADR-102).
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Annotated, Any

import numpy as np
import yaml
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from supertrends.errors import ConfigError
from supertrends.indicators.levels import support_resistance
from supertrends.indicators.primitives import atr, rsi
from supertrends.indicators.registry import Bundle
from supertrends.indicators.ripster_clouds import ema_cloud
from supertrends.indicators.supertrend import bars_since_flip, distance_atr, supertrend
from supertrends.scoring.config import ScoringConfig
from supertrends.trackrecord.backtest import LookaheadError, SymbolBars, _sample_indexes

__all__ = [
    "ENTRY_GATES",
    "EXIT_RULES",
    "FILTERS",
    "LABEL",
    "Features",
    "RulesConfig",
    "Signal",
    "Trade",
    "VariantResult",
    "check_lookahead",
    "compute_features",
    "load_rules_config",
    "parse_variant",
    "rules_hash",
    "run_variants",
    "signals_from_days",
    "weekly_direction",
]

LABEL = "Entry and exit rules backtest (hypothetical)"
ENTRY_GATES: tuple[str, ...] = ("E0", "E1", "E2", "E12", "ET", "EM", "EW", "EE", "EA")
EXIT_RULES: tuple[str, ...] = ("X0", "X1", "X2", "X3", "X4")
# The S10-T19 filters each skip a pick; EA applies all four. Gate -> the filters it applies.
FILTERS: dict[str, tuple[str, ...]] = {
    "ET": ("top_rank",),
    "EM": ("market",),
    "EW": ("weekly",),
    "EE": ("earnings",),
    "EA": ("top_rank", "market", "weekly", "earnings"),
}
ENTRY_TEXT = {
    "E0": "Baseline: every buy pick, next open",
    "E1": "Fresh flip: Supertrend flipped up recently and close near the line",
    "E2": "No chase: stretched picks wait for a pullback into the buy zone",
    "E12": "Fresh flip and no chase",
    "ET": "Top-scored: only the highest-ranked buy picks of the day",
    "EM": "Market filter: SPY daily Supertrend up at the signal close",
    "EW": "Weekly confirmation: weekly Supertrend up at the signal close",
    "EE": "Earnings blackout: skip picks with earnings within the next few sessions",
    "EA": "All four filters: top-scored, market, weekly and earnings",
}
EXIT_TEXT = {
    "X0": "Baseline: close below the Supertrend line",
    "X1": "Ratchet: line stop, break-even at 1R, partial at resistance or 2R",
    "X2": "Chandelier: X1, rest trails at highest high - 3 ATR(22)",
    "X3": "X1 plus exit on a close below the 34/50 EMA cloud",
    "X4": "X2 with the partial taken at resistance or 1.5R",
}
TRADING_DAYS = 252
YEAR_BARS = 252  # the 52-week window of the levels indicator, as in scoring.snapshot
CLOUD = 2  # c3, the 34/50 EMA cloud, in the scoring config's cloud order
STOP_REASONS = frozenset({"supertrend", "stop", "breakeven", "trail", "cloud"})

FloatArray = NDArray[np.float64]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


PosFloat = Annotated[float, Field(gt=0)]
PosInt = Annotated[int, Field(gt=0)]


class FreshFlip(_Strict):
    max_bars_since_flip: Annotated[int, Field(ge=0)]
    max_distance_atr: PosFloat


class NoChase(_Strict):
    max_distance_atr: PosFloat
    max_rsi: Annotated[float, Field(gt=0, le=100)]
    min_reward_risk: PosFloat
    pullback_sessions: PosInt


class TopRank(_Strict):
    max_rank: PosInt


class Market(_Strict):
    symbol: Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9.\-]{0,9}$")]


class Weekly(_Strict):
    min_weeks: PosInt


class Earnings(_Strict):
    blackout_sessions: Annotated[int, Field(ge=0)]


class EntryRules(_Strict):
    fresh_flip: FreshFlip
    no_chase: NoChase
    top_rank: TopRank
    market: Market
    weekly: Weekly
    earnings: Earnings


class ExitRules(_Strict):
    breakeven_r: PosFloat
    take_profit_r: PosFloat
    take_profit_fraction: Annotated[float, Field(gt=0, lt=1)]
    chandelier_atr_length: PosInt
    chandelier_mult: PosFloat
    min_risk_atr: PosFloat
    x4_take_profit_r: PosFloat


class Portfolio(_Strict):
    position_fraction: Annotated[float, Field(gt=0, le=1)]
    cost_bps_per_side: Annotated[float, Field(ge=0, le=500)]


class RulesConfig(_Strict):
    """config/backtest_rules.yaml: the parameters of every entry gate and exit rule."""

    version: Annotated[int, Field(ge=1)]
    entry: EntryRules
    exit: ExitRules
    portfolio: Portfolio
    variants: list[str]

    @field_validator("variants")
    @classmethod
    def _known(cls, value: list[str]) -> list[str]:
        for v in value:
            parse_variant(v)
        if not value:
            msg = "variants must not be empty"
            raise ValueError(msg)
        return value


def parse_variant(variant: str) -> tuple[str, str]:
    """`E12X3` -> ("E12", "X3"). Raises ValueError for an unknown gate or rule."""
    entry, sep, rest = variant.upper().partition("X")
    exit_ = f"X{rest}"
    if not sep or entry not in ENTRY_GATES or exit_ not in EXIT_RULES:
        msg = f"unknown variant {variant!r}: expected one of {ENTRY_GATES} followed by {EXIT_RULES}"
        raise ValueError(msg)
    return entry, exit_


def load_rules_config(path: str | Path) -> RulesConfig:
    """Read and validate the rules config. Raises ConfigError."""
    p = Path(path)
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        msg = f"backtest rules config not found: {p}"
        raise ConfigError(msg) from exc
    except yaml.YAMLError as exc:
        msg = f"backtest rules config is not valid YAML: {p}: {exc}"
        raise ConfigError(msg) from exc
    try:
        return RulesConfig.model_validate(data)
    except ValidationError as exc:
        msg = f"invalid backtest rules config {p}: {exc.error_count()} error(s): {exc}"
        raise ConfigError(msg) from exc


def rules_hash(rules: RulesConfig) -> str:
    """ "sha256:<hex>" of the canonical JSON of the rules config."""
    text = json.dumps(rules.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Signal:
    """One buy pick of the replay: the session it was published for, its symbol, its rank
    among that day's buys and the trading days to its next earnings as known then (None:
    unknown)."""

    trade_date: date
    symbol: str
    rank: int | None = None
    days_to_earnings: int | None = None


@dataclass(frozen=True)
class Features:
    """Per-bar indicator values of one symbol, aligned to its bars (index i uses bars <= i)."""

    line: FloatArray
    direction: FloatArray
    st_atr: FloatArray
    since_flip: FloatArray
    distance: FloatArray
    rsi: FloatArray
    cloud_top: FloatArray
    cloud_bot: FloatArray
    chandelier_atr: FloatArray

    def at(self, i: int) -> tuple[float, ...]:
        return tuple(float(getattr(self, f)[i]) for f in self.__dataclass_fields__)


FeaturesFn = Callable[[Bundle, ScoringConfig, RulesConfig], Features]


def compute_features(bundle: Bundle, scoring: ScoringConfig, rules: RulesConfig) -> Features:
    """Supertrend, RSI, the 34/50 EMA cloud and ATR(22) from the live indicator functions."""
    st = supertrend(
        bundle.high,
        bundle.low,
        bundle.close,
        scoring.supertrend.atr_length,
        scoring.supertrend.factor,
    )
    short, long = scoring.ripster.clouds.pairs()[CLOUD]
    cloud = ema_cloud((bundle.high + bundle.low) / 2.0, bundle.close, short, long)
    return Features(
        line=st.line,
        direction=st.direction,
        st_atr=st.atr,
        since_flip=bars_since_flip(st.direction),
        distance=distance_atr(bundle.close, st.line, st.atr),
        rsi=rsi(bundle.close, scoring.mean_reversion.rsi_length),
        cloud_top=cloud.top,
        cloud_bot=cloud.bot,
        chandelier_atr=atr(bundle.high, bundle.low, bundle.close, rules.exit.chandelier_atr_length),
    )


def _same(a: tuple[float, ...], b: tuple[float, ...]) -> bool:
    return all((math.isnan(x) and math.isnan(y)) or x == y for x, y in zip(a, b, strict=True))


def check_lookahead(  # noqa: PLR0913, PLR0917 - positional record of one check
    symbol: str,
    bars: SymbolBars,
    features: Features,
    index: int,
    scoring: ScoringConfig,
    rules: RulesConfig,
    features_fn: FeaturesFn = compute_features,
) -> None:
    """Raise LookaheadError when the features at `index` change once later bars are removed."""
    cut = features_fn(bars.bundle.head(index + 1), scoring, rules)
    if not _same(cut.at(index), features.at(index)):
        day = bars.dates[index].isoformat()
        msg = (
            f"look-ahead detected: the {symbol} entry and exit features for {day} change when "
            "the bars after that session are removed"
        )
        raise LookaheadError(msg)


def nearest_resistance(
    bars: SymbolBars, index: int, above: float, scoring: ScoringConfig
) -> float | None:
    """The nearest resistance above `above` from the levels indicator on bars up to `index`."""
    b = bars.bundle.head(index + 1)
    sr = support_resistance(
        b.high,
        b.low,
        b.close,
        b.volume,
        width=scoring.levels.pivot_width,
        lookback=scoring.levels.lookback_bars,
        atr_period=scoring.volatility.atr_length,
        cluster_atr=scoring.levels.cluster_atr,
        year_bars=YEAR_BARS,
        rv_min=scoring.levels.breakout_rel_volume,
    )
    if sr is None:
        return None
    prices = [lv.price for lv in sr.resistances if lv.price > above]
    return min(prices) if prices else None


@dataclass(frozen=True)
class Leg:
    """Part of a position sold: fraction of the entry, session index of the fill, price, why."""

    fraction: float
    index: int
    price: float
    reason: str


@dataclass(frozen=True)
class Trade:
    """One hypothetical trade of one variant."""

    symbol: str
    signal_date: date
    decision_date: date
    entry_date: date
    entry_price: float
    risk: float
    entry_distance_atr: float
    deferred: bool
    legs: tuple[Leg, ...]
    exit_date: date | None
    exit_reason: str
    return_pct: float
    r_multiple: float
    hold_sessions: int
    mfe: float
    mfe_pct: float
    mfe_captured: float | None
    daily_pnl: dict[date, float] = field(default_factory=dict, repr=False)

    @property
    def stopped_at_loss(self) -> bool:
        return self.exit_reason in STOP_REASONS and self.return_pct < 0


@dataclass(frozen=True)
class VariantResult:
    """One variant's trades, skipped picks and summary metrics."""

    variant: str
    entry: str
    exit: str
    trades: list[Trade]
    skipped: dict[str, int]
    metrics: dict[str, Any]


@dataclass
class _Context:
    bars: Mapping[str, SymbolBars]
    features: dict[str, Features]
    scoring: ScoringConfig
    rules: RulesConfig
    last: dict[str, int]  # last usable bar index per symbol (on or before last_closed)
    resistance: dict[tuple[str, int, float], float | None] = field(default_factory=dict)
    market: Features | None = None
    weekly: dict[tuple[str, int], float] = field(default_factory=dict)

    def nearest(self, symbol: str, index: int, above: float) -> float | None:
        key = (symbol, index, above)
        if key not in self.resistance:
            self.resistance[key] = nearest_resistance(self.bars[symbol], index, above, self.scoring)
        return self.resistance[key]


def _finite(*values: float) -> bool:
    return all(not math.isnan(v) for v in values)


def _fresh_flip(f: Features, i: int, rules: RulesConfig) -> bool:
    ff = rules.entry.fresh_flip
    return (
        _finite(f.direction[i], f.since_flip[i], f.distance[i])
        and f.direction[i] > 0
        and f.since_flip[i] <= ff.max_bars_since_flip
        and f.distance[i] <= ff.max_distance_atr
    )


def chase_reasons(ctx: _Context, symbol: str, i: int) -> list[str]:
    """Why E2 would defer the pick on session `i` (empty: take it now)."""
    f = ctx.features[symbol]
    nc = ctx.rules.entry.no_chase
    close = float(ctx.bars[symbol].bundle.close[i])
    reasons = []
    if not _finite(f.distance[i]) or f.distance[i] > nc.max_distance_atr:
        reasons.append("stretched")
    if _finite(f.rsi[i]) and f.rsi[i] > nc.max_rsi:
        reasons.append("rsi")
    risk = close - float(f.line[i])
    resistance = ctx.nearest(symbol, i, close)
    if risk <= 0 or (resistance is not None and (resistance - close) / risk < nc.min_reward_risk):
        reasons.append("reward_risk")
    return reasons


def _in_zone(ctx: _Context, symbol: str, j: int) -> bool:
    f = ctx.features[symbol]
    close = float(ctx.bars[symbol].bundle.close[j])
    line, top = float(f.line[j]), float(f.cloud_top[j])
    if not _finite(line, f.direction[j]) or f.direction[j] <= 0:
        return False
    return line <= close <= max(line, top if _finite(top) else line)


def weekly_direction(bundle: Bundle, i: int, scoring: ScoringConfig, min_weeks: int) -> float:
    """The weekly Supertrend direction (+1 up, -1 down) as of daily bar `i`, NaN with fewer
    than `min_weeks` weeks. Weeks are ISO weeks of bars 0..i; the current week is partial and
    closes at bar i, so nothing after bar i is used."""
    days = bundle.dates[: i + 1].astype("datetime64[D]").astype(np.int64)
    keys = (days + 3) // 7  # Monday-based week number (1970-01-01 was a Thursday)
    starts = [0, *(np.flatnonzero(np.diff(keys)) + 1).tolist()]
    if len(starts) < min_weeks:
        return math.nan
    ends = [*starts[1:], len(keys)]
    high = np.array([np.max(bundle.high[a:b]) for a, b in zip(starts, ends, strict=True)])
    low = np.array([np.min(bundle.low[a:b]) for a, b in zip(starts, ends, strict=True)])
    close = np.array([bundle.close[b - 1] for b in ends], dtype=np.float64)
    st = supertrend(high, low, close, scoring.supertrend.atr_length, scoring.supertrend.factor)
    return float(st.direction[-1])


def _top_rank(ctx: _Context, sig: Signal, _i: int) -> str | None:
    if sig.rank is None or sig.rank > ctx.rules.entry.top_rank.max_rank:
        return "not_top_ranked"
    return None


def _market(ctx: _Context, sig: Signal, _i: int) -> str | None:
    market = ctx.bars.get(ctx.rules.entry.market.symbol)
    m = market.upto(sig.trade_date) - 1 if market is not None else -1
    if ctx.market is None or m < 0 or not _finite(ctx.market.direction[m]):
        return "no_market_data"
    return None if ctx.market.direction[m] > 0 else "market_down"


def _weekly(ctx: _Context, sig: Signal, i: int) -> str | None:
    key = (sig.symbol, i)
    if key not in ctx.weekly:
        ctx.weekly[key] = weekly_direction(
            ctx.bars[sig.symbol].bundle, i, ctx.scoring, ctx.rules.entry.weekly.min_weeks
        )
    w = ctx.weekly[key]
    if not _finite(w):
        return "no_weekly_data"
    return None if w > 0 else "weekly_down"


def _earnings(ctx: _Context, sig: Signal, _i: int) -> str | None:
    dte = sig.days_to_earnings  # unknown earnings dates pass
    if dte is not None and 0 <= dte <= ctx.rules.entry.earnings.blackout_sessions:
        return "earnings_soon"
    return None


# Each filter returns why it skips the pick, None when the pick passes.
_FILTER_FNS: dict[str, Callable[[_Context, Signal, int], str | None]] = {
    "top_rank": _top_rank,
    "market": _market,
    "weekly": _weekly,
    "earnings": _earnings,
}


def _plan_entry(ctx: _Context, gate: str, sig: Signal, i: int) -> tuple[int, bool] | str:
    """(decision index, deferred) or the reason the pick is not entered."""
    symbol = sig.symbol
    f = ctx.features[symbol]
    for name in FILTERS.get(gate, ()):
        reason = _FILTER_FNS[name](ctx, sig, i)
        if reason is not None:
            return reason
    if gate in {"E1", "E12"} and not _fresh_flip(f, i, ctx.rules):
        return "not_fresh_flip"
    if gate in {"E2", "E12"} and chase_reasons(ctx, symbol, i):
        window = ctx.rules.entry.no_chase.pullback_sessions
        for j in range(i + 1, min(i + window, ctx.last[symbol] - 1) + 1):
            if not _finite(f.direction[j]) or f.direction[j] <= 0:
                return "trend_broken"
            if _in_zone(ctx, symbol, j):
                return j, True
        return "expired"
    return i, False


def _simulate(  # noqa: PLR0912, PLR0913, PLR0915, PLR0917 - one loop over a trade
    ctx: _Context, rule: str, symbol: str, signal: date, decision: int, deferred: bool
) -> Trade:
    sb, f, ex = ctx.bars[symbol], ctx.features[symbol], ctx.rules.exit
    o, h, c = sb.bundle.open, sb.bundle.high, sb.bundle.close
    last = ctx.last[symbol]
    e = decision + 1
    price = float(o[e])
    st_atr = float(f.st_atr[decision]) if _finite(f.st_atr[decision]) else 0.0
    risk = max(price - float(f.line[decision]), ex.min_risk_atr * st_atr, price * 1e-4)
    target = price + (ex.x4_take_profit_r if rule == "X4" else ex.take_profit_r) * risk
    if rule != "X0":
        resistance = ctx.nearest(symbol, decision, price)
        if resistance is not None:
            target = min(target, resistance)
    stop = float(f.line[decision])
    breakeven = partial = False
    held = 1.0
    high = -math.inf
    legs: list[Leg] = []
    for k in range(e, last + 1):
        high = max(high, float(h[k]))
        close = float(c[k])
        line = float(f.line[k])
        exit_reason: str | None = None
        if rule == "X0":
            if close < line or f.direction[k] < 0:
                exit_reason = "supertrend"
        else:
            if partial and rule in {"X2", "X4"}:
                ch = float(f.chandelier_atr[k])
                if _finite(ch):
                    stop = max(stop, high - ex.chandelier_mult * ch)
            elif _finite(line) and f.direction[k] > 0:
                stop = max(stop, line)
            if rule == "X3" and _finite(float(f.cloud_bot[k])) and close < f.cloud_bot[k]:
                exit_reason = "cloud"
            elif close < stop:
                exit_reason = "trail" if partial else ("breakeven" if breakeven else "stop")
        if k == last:
            break
        if exit_reason is not None:
            legs.append(Leg(held, k + 1, float(o[k + 1]), exit_reason))
            held = 0.0
            break
        if rule != "X0":
            if not partial and close >= target:
                sold = ex.take_profit_fraction
                legs.append(Leg(sold, k + 1, float(o[k + 1]), "take_profit"))
                held -= sold
                partial = True
            if not breakeven and close >= price + ex.breakeven_r * risk:
                stop = max(stop, price)
                breakeven = True
    cost = ctx.rules.portfolio.cost_bps_per_side / 10_000.0
    gain = sum(leg.fraction * (leg.price - price) for leg in legs)
    if held > 0:
        gain += held * (float(c[last]) - price)
    traded = 1.0 + sum(leg.fraction for leg in legs)
    ret = gain / price - cost * traded
    final = legs[-1] if held == 0 and legs else None
    hold = (final.index - e) if final else (last - e + 1)
    mfe_end = final.index - 1 if final else last
    mfe = max(float(np.max(h[e : mfe_end + 1])) - price, 0.0)
    return Trade(
        symbol=symbol,
        signal_date=signal,
        decision_date=sb.dates[decision],
        entry_date=sb.dates[e],
        entry_price=price,
        risk=risk,
        entry_distance_atr=float(f.distance[decision]),
        deferred=deferred,
        legs=tuple(legs),
        exit_date=sb.dates[final.index] if final else None,
        exit_reason=final.reason if final else "open",
        return_pct=ret * 100.0,
        r_multiple=(gain - cost * traded * price) / risk,
        hold_sessions=hold,
        mfe=mfe,
        mfe_pct=mfe / price * 100.0,
        mfe_captured=(gain / mfe) if mfe > 0 else None,
        daily_pnl=_daily_pnl(sb, e, last, price, legs, cost),
    )


def _daily_pnl(  # noqa: PLR0913, PLR0917 - positional record of one trade
    sb: SymbolBars, e: int, last: int, price: float, legs: Sequence[Leg], cost: float
) -> dict[date, float]:
    """Mark-to-market P&L per session as a fraction of the position's entry notional."""
    o, c = sb.bundle.open, sb.bundle.close
    exits: dict[int, list[Leg]] = {}
    for leg in legs:
        exits.setdefault(leg.index, []).append(leg)
    closed = bool(legs) and sum(leg.fraction for leg in legs) >= 1.0 - 1e-9
    end = legs[-1].index if closed else last
    held = 1.0
    out: dict[date, float] = {}
    for k in range(e, end + 1):
        pnl = 0.0
        if k == e:
            pnl += held * (float(c[k]) - price) / price - cost
        else:
            for leg in exits.get(k, []):
                pnl += leg.fraction * (float(o[k]) - float(c[k - 1])) / price - leg.fraction * cost
                held -= leg.fraction
            if held > 1e-12:
                pnl += held * (float(c[k]) - float(c[k - 1])) / price
        out[sb.dates[k]] = pnl
    return out


def _metrics(
    trades: Sequence[Trade], position_fraction: float, start: date | None = None
) -> dict[str, Any]:
    """Per-variant metrics. CAGR annualizes over the whole window from ``start``
    (the first signal date) so variants with few trades are not flattered or
    punished by a short span."""
    n = len(trades)
    out: dict[str, Any] = {
        "trades": n,
        "win_rate": None,
        "avg_r": None,
        "expectancy_pct": None,
        "profit_factor": None,
        "total_return_pct": 0.0,
        "cagr_pct": None,
        "max_drawdown_pct": 0.0,
        "avg_hold_sessions": None,
        "stopped_at_loss_pct": None,
        "mfe_captured": None,
        "avg_entry_distance_atr": None,
        "open_at_end": sum(1 for t in trades if t.exit_reason == "open"),
        "deferred_fills": sum(1 for t in trades if t.deferred),
    }
    if n == 0:
        return out
    rets = [t.return_pct for t in trades]
    gains = sum(r for r in rets if r > 0)
    losses = -sum(r for r in rets if r < 0)
    mfe_total = sum(t.mfe_pct for t in trades)
    distances = [t.entry_distance_atr for t in trades if not math.isnan(t.entry_distance_atr)]
    out |= {
        "win_rate": sum(1 for r in rets if r > 0) / n,
        "avg_r": sum(t.r_multiple for t in trades) / n,
        "expectancy_pct": sum(rets) / n,
        "profit_factor": None if losses == 0 else gains / losses,
        "avg_hold_sessions": sum(t.hold_sessions for t in trades) / n,
        "stopped_at_loss_pct": 100.0 * sum(1 for t in trades if t.stopped_at_loss) / n,
        # total return over total maximum favorable excursion, both in % of entry
        "mfe_captured": sum(rets) / mfe_total if mfe_total > 0 else None,
        "avg_entry_distance_atr": sum(distances) / len(distances) if distances else None,
    }
    curve = equity_curve(trades, position_fraction)
    if curve:
        equity = [v for _, v in curve]
        peak, worst = 1.0, 0.0
        for v in equity:
            peak = max(peak, v)
            worst = min(worst, v / peak - 1.0)
        out["total_return_pct"] = (equity[-1] - 1.0) * 100.0
        out["max_drawdown_pct"] = worst * 100.0
        first = min(t.entry_date for t in trades) if start is None else start
        years = (curve[-1][0] - first).days / 365.25
        if years > 0 and equity[-1] > 0:
            out["cagr_pct"] = (equity[-1] ** (1.0 / years) - 1.0) * 100.0
    return out


def equity_curve(trades: Iterable[Trade], position_fraction: float) -> list[tuple[date, float]]:
    """Fixed-notional equity from 1.0: each trade uses `position_fraction` of the start."""
    pnl: dict[date, float] = {}
    for t in trades:
        for day, value in t.daily_pnl.items():
            pnl[day] = pnl.get(day, 0.0) + position_fraction * value
    equity, out = 1.0, []
    for day in sorted(pnl):
        equity += pnl[day]
        out.append((day, equity))
    return out


def signals_from_days(
    days: Iterable[Any], earnings: Mapping[tuple[date, str], int | None] | None = None
) -> list[Signal]:
    """The buy picks of `backtest.replay` results, oldest first. `earnings` maps (session,
    symbol) to the trading days to the next earnings as the replay knew them."""
    known = earnings or {}
    return [
        Signal(
            day.trade_date,
            pick.symbol,
            rank=pick.rank,
            days_to_earnings=known.get((day.trade_date, pick.symbol)),
        )
        for day in days
        for pick in day.picks
        if pick.side == "buy"
    ]


def _run_one(ctx: _Context, variant: str, signals: Sequence[Signal]) -> VariantResult:
    gate, rule = parse_variant(variant)
    trades: list[Trade] = []
    skipped: dict[str, int] = {}
    busy: dict[str, int] = {}  # symbol -> last session index of its open or pending position

    def skip(reason: str) -> None:
        skipped[reason] = skipped.get(reason, 0) + 1

    for sig in sorted(signals, key=lambda s: (s.trade_date, s.symbol)):
        sb = ctx.bars.get(sig.symbol)
        if sb is None or sig.symbol not in ctx.features:
            skip("no_bars")
            continue
        n = sb.upto(sig.trade_date)
        i = n - 1
        if i < 0 or sb.dates[i] != sig.trade_date or i + 1 > ctx.last[sig.symbol]:
            skip("no_entry_bar")
            continue
        if busy.get(sig.symbol, -1) >= i:
            skip("already_in_position")
            continue
        plan = _plan_entry(ctx, gate, sig, i)
        if isinstance(plan, str):
            skip(plan)
            if plan == "expired":
                busy[sig.symbol] = i + ctx.rules.entry.no_chase.pullback_sessions
            continue
        decision, deferred = plan
        trade = _simulate(ctx, rule, sig.symbol, sig.trade_date, decision, deferred)
        trades.append(trade)
        end = sb.upto(trade.exit_date) - 1 if trade.exit_date else ctx.last[sig.symbol]
        busy[sig.symbol] = end
    return VariantResult(
        variant=f"{gate}{rule}",
        entry=gate,
        exit=rule,
        trades=trades,
        skipped=dict(sorted(skipped.items())),
        metrics=_metrics(
            trades,
            ctx.rules.portfolio.position_fraction,
            start=min((s.trade_date for s in signals), default=None),
        ),
    )


def run_variants(  # noqa: PLR0913 - keyword-only engine inputs
    *,
    signals: Sequence[Signal],
    bars: Mapping[str, SymbolBars],
    scoring: ScoringConfig,
    rules: RulesConfig,
    last_closed: date,
    variants: Sequence[str] | None = None,
    features_fn: FeaturesFn = compute_features,
    lookahead_samples: int = 12,
) -> list[VariantResult]:
    """Simulate every variant over the same buy picks. Pure: no I/O, no clock.

    Bars after `last_closed` are ignored. Raises LookaheadError when a sampled signal's features
    are not truncation-invariant, ValueError for an unknown variant.
    """
    names = list(variants or rules.variants)
    for v in names:
        parse_variant(v)
    symbols = sorted({s.symbol for s in signals if s.symbol in bars})
    features = {s: features_fn(bars[s].bundle, scoring, rules) for s in symbols}
    last = {s: bars[s].upto(last_closed) - 1 for s in symbols}
    ordered = sorted(signals, key=lambda s: (s.trade_date, s.symbol))
    for idx in sorted(_sample_indexes(len(ordered), lookahead_samples)):
        sig = ordered[idx]
        if sig.symbol in features:
            i = bars[sig.symbol].upto(sig.trade_date) - 1
            if i >= 0:
                check_lookahead(
                    sig.symbol,
                    bars[sig.symbol],
                    features[sig.symbol],
                    i,
                    scoring,
                    rules,
                    features_fn,
                )
    market_symbol = rules.entry.market.symbol
    market = (
        features.get(market_symbol) or features_fn(bars[market_symbol].bundle, scoring, rules)
        if market_symbol in bars
        else None
    )
    ctx = _Context(
        bars=bars, features=features, scoring=scoring, rules=rules, last=last, market=market
    )
    return [_run_one(ctx, v, signals) for v in names]


METRIC_COLUMNS: tuple[tuple[str, str], ...] = (
    ("trades", "Trades"),
    ("win_rate", "Win rate"),
    ("avg_r", "Avg R"),
    ("expectancy_pct", "Expectancy %"),
    ("profit_factor", "Profit factor"),
    ("total_return_pct", "Total return %"),
    ("cagr_pct", "CAGR %"),
    ("max_drawdown_pct", "Max drawdown %"),
    ("avg_hold_sessions", "Avg hold (sessions)"),
    ("stopped_at_loss_pct", "Stopped at a loss %"),
    ("mfe_captured", "MFE captured"),
    ("avg_entry_distance_atr", "Entry distance (ATR)"),
)


def _round(value: Any) -> Any:
    return round(value, 4) if isinstance(value, float) else value


def _trade_json(t: Trade) -> dict[str, Any]:
    return {
        "symbol": t.symbol,
        "signal_date": t.signal_date.isoformat(),
        "decision_date": t.decision_date.isoformat(),
        "entry_date": t.entry_date.isoformat(),
        "entry_price": _round(t.entry_price),
        "risk": _round(t.risk),
        "entry_distance_atr": None
        if math.isnan(t.entry_distance_atr)
        else _round(t.entry_distance_atr),
        "deferred": t.deferred,
        "exit_date": None if t.exit_date is None else t.exit_date.isoformat(),
        "exit_reason": t.exit_reason,
        "return_pct": _round(t.return_pct),
        "r_multiple": _round(t.r_multiple),
        "hold_sessions": t.hold_sessions,
        "mfe_captured": None if t.mfe_captured is None else _round(t.mfe_captured),
        "legs": [
            {"fraction": _round(leg.fraction), "price": _round(leg.price), "reason": leg.reason}
            for leg in t.legs
        ],
    }


def comparison_document(  # noqa: PLR0913 - keyword-only report fields
    results: Sequence[VariantResult],
    *,
    from_date: date,
    to_date: date,
    signals: int,
    rules: RulesConfig,
    scoring_hash: str,
    source: str,
    include_trades: bool = False,
) -> dict[str, Any]:
    """The comparison as JSON: hypothetical label, disclaimer, parameters, one row per variant."""
    from supertrends.runs.narrator import DISCLAIMER  # noqa: PLC0415 - avoid an import cycle

    variants = []
    for r in results:
        row: dict[str, Any] = {
            "variant": r.variant,
            "entry": r.entry,
            "exit": r.exit,
            "entry_rule": ENTRY_TEXT[r.entry],
            "exit_rule": EXIT_TEXT[r.exit],
            "baseline": r.variant == "E0X0",
            "skipped": r.skipped,
            **{k: _round(v) for k, v in r.metrics.items()},
        }
        if include_trades:
            row["trade_list"] = [_trade_json(t) for t in r.trades]
        variants.append(row)
    return {
        "hypothetical": True,
        "label": LABEL,
        "disclaimer": DISCLAIMER,
        "from_date": from_date.isoformat(),
        "to_date": to_date.isoformat(),
        "source": source,
        "signals": signals,
        "scoring_config_hash": scoring_hash,
        "rules_version": rules.version,
        "rules_hash": rules_hash(rules),
        "rules": rules.model_dump(mode="json"),
        "variants": variants,
    }


def _cell(key: str, value: Any) -> str:
    if value is None:
        return "n/a"
    if key == "win_rate":
        return f"{value:.1%}"
    if isinstance(value, float):
        return f"{value:.2f}"
    return str(value)


def render_markdown(doc: Mapping[str, Any]) -> str:
    """The comparison as a Markdown table, the hypothetical label and disclaimer first."""
    head = "| Variant | " + " | ".join(t for _, t in METRIC_COLUMNS) + " | Skipped |"
    lines = [
        f"# {LABEL}",
        "",
        f"**Hypothetical results.** {doc['disclaimer']}",
        "",
        f"- Range: {doc['from_date']} to {doc['to_date']} ({doc['source']})",
        f"- Buy picks replayed: {doc['signals']}",
        f"- Scoring config: `{doc['scoring_config_hash']}`; rules v{doc['rules_version']} "
        f"`{doc['rules_hash']}`",
        "",
        head,
        "|" + "---|" * (len(METRIC_COLUMNS) + 2),
    ]
    for v in doc["variants"]:
        skipped = ", ".join(f"{k} {n}" for k, n in v["skipped"].items()) or "none"
        cells = " | ".join(_cell(k, v.get(k)) for k, _ in METRIC_COLUMNS)
        lines.append(f"| {v['variant']} | {cells} | {skipped} |")
    lines += ["", "Variants:", ""]
    lines += [f"- {g}: {ENTRY_TEXT[g]}" for g in ENTRY_GATES]
    lines += [f"- {x}: {EXIT_TEXT[x]}" for x in EXIT_RULES]
    lines += [
        "",
        "Hypothetical performance is not a track record and does not predict results. Live "
        "picks are unchanged by this backtest.",
        "",
    ]
    return "\n".join(lines)


def render_csv(doc: Mapping[str, Any]) -> str:
    """One row per variant; the first line is the hypothetical label."""
    keys = [k for k, _ in METRIC_COLUMNS]
    rows = [f"# {LABEL}", ",".join(["variant", "entry", "exit", *keys])]
    for v in doc["variants"]:
        values = ["" if v.get(k) is None else str(v.get(k)) for k in keys]
        rows.append(",".join([v["variant"], v["entry"], v["exit"], *values]))
    return "\n".join(rows) + "\n"


def write_artifacts(doc: Mapping[str, Any], out: Path) -> tuple[Path, Path, Path]:
    """Write `<out>.json`, `.md` and `.csv`; `out` is the JSON path or a directory."""
    json_path = out / "backtest-rules.json" if out.is_dir() else out
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    md_path, csv_path = json_path.with_suffix(".md"), json_path.with_suffix(".csv")
    md_path.write_text(render_markdown(doc), encoding="utf-8")
    csv_path.write_text(render_csv(doc), encoding="utf-8")
    return json_path, md_path, csv_path
