# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Read queries for paper trades (ADR-136, FR-1517 and FR-1518).

Reads never call Alpaca: they report what the last sync stored. The track-record comparison is
the 5-session hit rate of buy picks from currently published runs, so the paper results can be
read next to the analysis they came from.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from dataclasses import dataclass
from typing import Any

import sqlalchemy as sa
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from supertrends.data.models import (
    PAPER_EXIT_REASONS,
    Outcome,
    PaperOrder,
    PaperOrderEvent,
    Recommendation,
    Run,
)
from supertrends.settings import Settings
from supertrends.trading import rules as tr
from supertrends.trading.alpaca import PAPER_BASE_URL
from supertrends.trading.service import OPEN_STATUSES, BreakerState, Gate, PaperTrader

COMPARE_HORIZON = 5
PAGE_MAX = 200


@dataclass(frozen=True)
class TradeFilters:
    run_date: dt.date | None = None
    status: str | None = None
    symbol: str | None = None


@dataclass(frozen=True)
class HitRate:
    horizon_days: int
    n: int
    hit_rate: float | None
    small_sample: bool


@dataclass(frozen=True)
class TradeSummary:
    stats: tr.TradeStats
    unrealized_pl: float
    open_positions: int
    exits_by_reason: dict[str, int]
    track_record: HitRate


@dataclass(frozen=True)
class TradingStatus:
    gate: Gate
    enabled: bool
    key_configured: bool
    base_url: str
    rules: tr.TradingRules
    breaker: BreakerState
    last_sync_at: dt.datetime | None
    last_error: str | None
    last_error_at: dt.datetime | None


def _conditions(f: TradeFilters) -> list[Any]:
    out: list[Any] = []
    if f.run_date is not None:
        out.append(PaperOrder.trade_date == f.run_date)
    if f.status is not None:
        out.append(PaperOrder.status == f.status)
    if f.symbol is not None:
        out.append(PaperOrder.symbol == f.symbol)
    return out


def list_trades(
    engine: Engine, f: TradeFilters, *, limit: int = 50, offset: int = 0
) -> tuple[list[PaperOrder], int]:
    """One page of paper orders, newest trade date first, and the total that match."""
    cond = _conditions(f)
    with Session(engine) as s:
        total = s.scalar(select(func.count()).select_from(PaperOrder).where(*cond)) or 0
        rows = s.scalars(
            select(PaperOrder)
            .where(*cond)
            .order_by(PaperOrder.trade_date.desc(), PaperOrder.symbol, PaperOrder.id)
            .limit(limit)
            .offset(offset)
        ).all()
        s.expunge_all()
        return list(rows), int(total)


def track_record_hit_rate(s: Session, small_sample_n: int = tr.SMALL_SAMPLE_N) -> HitRate:
    """Share of buy picks of currently published runs with positive 5-session excess return."""
    row = s.execute(
        select(
            func.count(),
            func.sum(sa.case((Outcome.excess_return > 0, 1), else_=0)),
        )
        .select_from(Outcome)
        .join(Recommendation, Recommendation.id == Outcome.recommendation_id)
        .join(Run, Run.id == Recommendation.run_id)
        .where(
            Outcome.horizon_days == COMPARE_HORIZON,
            Recommendation.side == "buy",
            Run.published_at.is_not(None),
            Run.superseded_by.is_(None),
        )
    ).one()
    n = int(row[0] or 0)
    hits = int(row[1] or 0)
    return HitRate(COMPARE_HORIZON, n, hits / n if n else None, n < small_sample_n)


def summary(engine: Engine) -> TradeSummary:
    """Closed-trade statistics, open exposure, exits by reason, and the track-record rate."""
    with Session(engine) as s:
        closed = s.scalars(
            select(PaperOrder)
            .where(PaperOrder.status == "closed", PaperOrder.realized_pl.is_not(None))
            .order_by(PaperOrder.exit_at, PaperOrder.id)
        ).all()
        open_rows = s.scalars(select(PaperOrder).where(PaperOrder.status.in_(OPEN_STATUSES))).all()
        reasons = Counter(o.exit_reason for o in closed if o.exit_reason)
        return TradeSummary(
            stats=tr.trade_stats([float(o.realized_pl or 0.0) for o in closed]),
            unrealized_pl=round(sum(float(o.unrealized_pl or 0.0) for o in open_rows), 2),
            open_positions=sum(1 for o in open_rows if o.status in {"filled", "closing"}),
            exits_by_reason={r: reasons.get(r, 0) for r in PAPER_EXIT_REASONS},
            track_record=track_record_hit_rate(s),
        )


def _latest(s: Session, *kinds: str) -> PaperOrderEvent | None:
    return s.scalars(
        select(PaperOrderEvent)
        .where(PaperOrderEvent.kind.in_(kinds))
        .order_by(PaperOrderEvent.id.desc())
        .limit(1)
    ).first()


def _reason(event: PaperOrderEvent) -> str:
    """A short error code only: never a message body that could echo a request."""
    if event.detail.get("reason"):
        return str(event.detail["reason"])
    code = event.detail.get("status")
    return "order_rejected" if code is None else f"order_rejected_http_{code}"


def status(engine: Engine, settings: Settings) -> TradingStatus:
    """Gate, rules, breaker, and the last sync and error. Never calls Alpaca."""
    trader = PaperTrader(
        enabled=settings.trading_enabled,
        client=None,
        rules=tr.TradingRules.from_settings(settings),
    )
    gate: Gate = (
        "off"
        if not settings.trading_enabled
        else ("on" if settings.trading_key_configured else "key_missing")
    )
    with Session(engine) as s:
        breaker = trader.breaker(s)
        last_sync = _latest(s, "sync", "equity")
        last_error = _latest(s, "error")
        return TradingStatus(
            gate=gate,
            enabled=settings.trading_enabled,
            key_configured=settings.trading_key_configured,
            base_url=PAPER_BASE_URL,
            rules=trader.rules,
            breaker=breaker,
            last_sync_at=None if last_sync is None else last_sync.at,
            last_error=None if last_error is None else _reason(last_error),
            last_error_at=None if last_error is None else last_error.at,
        )
