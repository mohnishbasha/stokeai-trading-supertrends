# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Trade journal and active trades (FR-1522 to FR-1524, ADR-136).

Both views are derived from `paper_orders` and `paper_order_events`: nothing new is stored, and
nothing here calls Alpaca or reads narrative text.

- Active trades: every open paper trade with the exit check the next daily run applies. The check
  is `rules.exit_reason`, the same function the run calls, so a trade flagged here is a trade the
  run exits (FR-1524).
- Both show the resting stop (`current_stop`): the planned stop, or the latest raised stop when
  the optional stop raise moved it (FR-1526). Risk and R multiple keep using the planned stop.
- Journal: one entry per executed (filled) trade, open or closed: the pick it followed, the plan,
  the fill, the outcome, and the event timeline with allowlisted details.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from supertrends.data.calendar import in_regular_hours, sessions_between
from supertrends.data.models import BarDaily, PaperOrder, PaperOrderEvent, Recommendation, Run
from supertrends.trading import rules as tr
from supertrends.trading.service import OPEN_STATUSES, current_stops, trend_as_of

Outcome = Literal["open", "closed"]

EVENT_DETAIL_KEYS = frozenset(
    {
        "shares",
        "limit_price",
        "stop_price",
        "previous_stop",
        "sizing",
        "alpaca_status",
        "filled_qty",
        "filled_avg_price",
        "reason",
        "qty",
        "realized_pl",
        "status",
    }
)


@dataclass(frozen=True)
class ActiveTrade:
    order: PaperOrder
    exit_signal: str | None
    exit_sent: bool
    last_close: float | None
    supertrend_line: float | None
    sessions_held: int | None
    stop_distance_pct: float | None
    line_distance_pct: float | None
    current_stop: float | None = None


@dataclass(frozen=True)
class ActiveBook:
    as_of: dt.date | None
    items: list[ActiveTrade]


@dataclass(frozen=True)
class JournalFilters:
    symbol: str | None = None
    outcome: Outcome | None = None


@dataclass(frozen=True)
class JournalEvent:
    kind: str
    at: dt.datetime
    detail: dict[str, Any]


@dataclass(frozen=True)
class JournalEntry:
    order: PaperOrder
    pick_rank: int | None
    pick_score: float | None
    pick_confidence: float | None
    pick_band: str | None
    risk_per_share: float | None
    initial_risk_usd: float | None
    slippage: float | None
    r_multiple: float | None
    return_pct: float | None
    sessions_held: int | None
    fill_in_regular_hours: bool | None = None
    exit_in_regular_hours: bool | None = None
    current_stop: float | None = None
    events: list[JournalEvent] = field(default_factory=list)


def _sign(side: str) -> float:
    return -1.0 if side == "sell" else 1.0


def _held_sessions(filled_at: dt.datetime | None, until: dt.date | None) -> int | None:
    """XNYS sessions after the fill day up to and including `until`."""
    if filled_at is None or until is None:
        return None
    return len(sessions_between(filled_at.date() + dt.timedelta(days=1), until))


def _pct_from(close: float | None, level: float | None) -> float | None:
    if close is None or level is None or close <= 0:
        return None
    return round((close - level) / close * tr.PCT, 2)


def latest_bar_date(s: Session) -> dt.date | None:
    return s.scalar(select(func.max(BarDaily.date)))


def published_signals(s: Session) -> tuple[set[str], set[str]]:
    """Buy and sell tickers of the latest published, current run: what the run trades on."""
    run_id = s.scalar(
        select(Run.id)
        .where(Run.published_at.is_not(None), Run.superseded_by.is_(None))
        .order_by(Run.published_at.desc())
        .limit(1)
    )
    if run_id is None:
        return set(), set()
    rows = s.execute(
        select(Recommendation.symbol, Recommendation.side).where(Recommendation.run_id == run_id)
    ).all()
    return {r[0] for r in rows if r[1] == "buy"}, {r[0] for r in rows if r[1] == "sell"}


def active_trades(engine: Engine, *, st_atr_length: int, st_factor: float) -> ActiveBook:
    """Open paper trades and the exit each one gets from the next run (FR-1523, FR-1524)."""
    with Session(engine) as s:
        as_of = latest_bar_date(s)
        buys, sells = published_signals(s)
        orders = s.scalars(
            select(PaperOrder)
            .where(PaperOrder.status.in_(OPEN_STATUSES))
            .order_by(PaperOrder.trade_date.desc(), PaperOrder.symbol, PaperOrder.id)
        ).all()
        moved = current_stops(s, [o.id for o in orders])
        items: list[ActiveTrade] = []
        for o in orders:
            side: tr.Side = "sell" if o.side == "sell" else "buy"
            trend = (
                None
                if as_of is None
                else trend_as_of(s, o.symbol, as_of, atr_length=st_atr_length, factor=st_factor)
            )
            if o.status == "closing":
                signal: str | None = o.exit_reason
            elif o.status == "filled" and as_of is not None:
                signal = tr.exit_reason(
                    side,
                    as_of=as_of,
                    exit_due_date=o.exit_due_date,
                    trend=trend,
                    opposite_signal=o.symbol in (sells if side == "buy" else buys),
                )
            else:
                signal = None
            close = None if trend is None else trend.close
            line = None if trend is None else trend.line
            stop = moved.get(o.id, o.stop_price)
            items.append(
                ActiveTrade(
                    order=o,
                    exit_signal=signal,
                    exit_sent=o.status == "closing",
                    last_close=close,
                    supertrend_line=line,
                    sessions_held=_held_sessions(o.filled_at, as_of),
                    stop_distance_pct=_pct_from(close, stop),
                    line_distance_pct=_pct_from(close, line),
                    current_stop=stop,
                )
            )
        s.expunge_all()
        return ActiveBook(as_of=as_of, items=items)


def _clean(detail: dict[str, Any] | None) -> dict[str, Any]:
    return {k: v for k, v in (detail or {}).items() if k in EVENT_DETAIL_KEYS}


def _entry(
    o: PaperOrder,
    pick: Recommendation | None,
    events: list[JournalEvent],
    as_of: dt.date | None,
    current_stop: float | None = None,
) -> JournalEntry:
    side: tr.Side = "sell" if o.side == "sell" else "buy"
    fill = o.filled_avg_price
    shares = o.filled_shares if o.filled_shares is not None else float(o.shares)
    risk = None
    if fill is not None and o.stop_price is not None:
        risk = round(_sign(side) * (fill - o.stop_price), 4)
    closed = o.status == "closed" and o.exit_price is not None and fill is not None
    return JournalEntry(
        order=o,
        pick_rank=None if pick is None else pick.rank,
        pick_score=None if pick is None else float(pick.display_score),
        pick_confidence=None if pick is None else float(pick.confidence),
        pick_band=None if pick is None else pick.band,
        risk_per_share=risk,
        initial_risk_usd=None if risk is None else round(risk * shares, 2),
        slippage=(
            None
            if fill is None or o.reference_price is None
            else round(_sign(side) * (fill - o.reference_price), 4)
        ),
        r_multiple=(
            tr.r_multiple(side, entry=fill, stop=o.stop_price, exit_price=o.exit_price)
            if closed and o.stop_price is not None and fill is not None and o.exit_price is not None
            else None
        ),
        return_pct=(
            tr.return_pct(side, entry=fill, exit_price=o.exit_price)
            if closed and fill is not None and o.exit_price is not None
            else None
        ),
        sessions_held=_held_sessions(
            o.filled_at, o.exit_at.date() if o.exit_at is not None else as_of
        ),
        fill_in_regular_hours=_regular(o.filled_at),
        exit_in_regular_hours=_regular(o.exit_at),
        current_stop=current_stop if current_stop is not None else o.stop_price,
        events=events,
    )


def _regular(at: dt.datetime | None) -> bool | None:
    if at is None:
        return None
    return in_regular_hours(at if at.tzinfo is not None else at.replace(tzinfo=dt.UTC))


def journal(
    engine: Engine, f: JournalFilters, *, limit: int = 50, offset: int = 0
) -> tuple[list[JournalEntry], int]:
    """One page of journal entries (filled trades), newest fill first, and the total (FR-1522)."""
    cond: list[Any] = [PaperOrder.filled_at.is_not(None)]
    if f.symbol is not None:
        cond.append(PaperOrder.symbol == f.symbol)
    if f.outcome == "closed":
        cond.append(PaperOrder.status == "closed")
    elif f.outcome == "open":
        cond.append(PaperOrder.status != "closed")
    with Session(engine) as s:
        total = s.scalar(select(func.count()).select_from(PaperOrder).where(*cond)) or 0
        orders = s.scalars(
            select(PaperOrder)
            .where(*cond)
            .order_by(PaperOrder.filled_at.desc(), PaperOrder.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
        ids = [o.id for o in orders]
        rec_ids = [o.recommendation_id for o in orders if o.recommendation_id]
        picks = {
            r.id: r
            for r in s.scalars(select(Recommendation).where(Recommendation.id.in_(rec_ids))).all()
        }
        events: dict[int, list[JournalEvent]] = {i: [] for i in ids}
        for ev in s.scalars(
            select(PaperOrderEvent)
            .where(PaperOrderEvent.paper_order_id.in_(ids))
            .order_by(PaperOrderEvent.at, PaperOrderEvent.id)
        ).all():
            if ev.paper_order_id is not None:
                events[ev.paper_order_id].append(JournalEvent(ev.kind, ev.at, _clean(ev.detail)))
        as_of = latest_bar_date(s)
        moved = current_stops(s, ids)
        out = [
            _entry(o, picks.get(o.recommendation_id or ""), events[o.id], as_of, moved.get(o.id))
            for o in orders
        ]
        s.expunge_all()
        return out, int(total)
