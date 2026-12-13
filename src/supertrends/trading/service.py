# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Paper trading service: entries for published picks, exits, sync, close, breaker (ADR-136).

Gate: nothing is sent unless `SUPERTRENDS_TRADING_ENABLED=true` AND the separate paper key pair is
set. Turning trading off is the kill switch: no new entries, no exits, no cancels; positions stay
as they are until the owner runs `supertrends trades close --all`. Reads (sync) still work.

Orders come only from published `recommendations` rows and their deterministic evidence
(`evidence.invalidation.level`, the Supertrend line). Narratives are never read here.

Exit rules, checked by every daily run (the run happens after the close):
- invalidated: the last DAILY close is through the ticker's current Supertrend line, or the
  daily direction flipped. Market exit at the next open. Intraday wicks never count.
- stop: the resting catastrophic stop (an OTO leg placed with the entry) filled. Stops do not
  protect against overnight gaps: a gap through the stop fills at the open.
- Optional stop raise (`trail_stop`, off by default, FR-1526): while a trade is held and no exit
  applies, each run moves the resting stop to the current Supertrend line beyond by
  `catastrophic_stop_atr` x ATR14, only toward profit. Alpaca cannot replace an OTO leg, so the
  run cancels the stop, waits for the cancel, and sends a standalone GTC stop. If the new stop
  is refused, the previous level is sent again; if that fails too, the trade is flagged
  `unprotected` in the audit trail. The planned stop on the order never changes.
- sell_signal: a published sell pick on a ticker the paper account holds long (FR-403).
- time: `max_hold_sessions` held sessions reached. Simpler rule chosen: exit even when the
  ticker is still a published buy that day.
- manual: `supertrends trades close --all`.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, cast

import structlog
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from supertrends.data.calendar import sessions_between
from supertrends.data.models import BarDaily, PaperOrder, PaperOrderEvent, Recommendation
from supertrends.errors import LiveEndpointRefused, TradingError, TradingRequestError
from supertrends.settings import Settings
from supertrends.trading import rules as tr
from supertrends.trading.alpaca import (
    PAPER_BASE_URL,
    AlpacaIdentity,
    AlpacaOrder,
    AlpacaPaperClient,
    OrderRequest,
)

log = structlog.get_logger(__name__)

OPEN_STATUSES = ("pending", "submitted", "filled", "closing")
HELD_STATUSES = ("submitted", "filled", "closing")
TERMINAL_ALPACA = frozenset({"canceled", "expired", "rejected", "suspended", "stopped"})
BAR_LOOKBACK = 120
SESSION_SEARCH_DAYS = 60

Gate = Literal["off", "key_missing", "on"]


def client_order_id(trade_date: dt.date, symbol: str, side: str, role: str) -> str:
    """Deterministic id, so a retried run never sends the same order twice."""
    return f"st-{trade_date:%Y%m%d}-{symbol}-{side}-{role}"


def _f(value: float | None) -> float | None:
    return None if value is None else float(value)


def _parse_ts(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


def nth_session(start: dt.date, n: int) -> dt.date:
    """The `n`-th XNYS session after `start` (1 = the next session)."""
    found = sessions_between(
        start + dt.timedelta(days=1), start + dt.timedelta(days=SESSION_SEARCH_DAYS)
    )
    return found[n - 1]


def trend_as_of(
    s: Session, symbol: str, as_of: dt.date, *, atr_length: int, factor: float
) -> tr.DailyTrend | None:
    """The ticker's daily Supertrend and ATR14 from `bars_daily` up to `as_of`."""
    rows = s.execute(
        select(BarDaily.high, BarDaily.low, BarDaily.close)
        .where(BarDaily.symbol == symbol, BarDaily.date <= as_of)
        .order_by(BarDaily.date.desc())
        .limit(BAR_LOOKBACK)
    ).all()
    rows = list(reversed(rows))
    return tr.daily_trend(
        [r[0] for r in rows],
        [r[1] for r in rows],
        [r[2] for r in rows],
        atr_length=atr_length,
        factor=factor,
    )


def current_stops(s: Session, order_ids: Sequence[int]) -> dict[int, float]:
    """The resting stop of each order whose stop was moved: the latest `stop_submitted` event.

    Orders without such an event are left out; their resting stop is the planned `stop_price`.
    """
    if not order_ids:
        return {}
    out: dict[int, float] = {}
    for ev in s.scalars(
        select(PaperOrderEvent)
        .where(
            PaperOrderEvent.paper_order_id.in_(order_ids),
            PaperOrderEvent.kind == "stop_submitted",
        )
        .order_by(PaperOrderEvent.at, PaperOrderEvent.id)
    ).all():
        price = (ev.detail or {}).get("stop_price")
        if ev.paper_order_id is not None and price is not None:
            out[ev.paper_order_id] = float(price)
    return out


@dataclass
class TradeResult:
    """What one pass did. Logged and returned to the CLI; never written to the run summary."""

    gate: Gate
    submitted: int = 0
    skipped: int = 0
    exits: int = 0
    updated: int = 0
    errors: list[str] = field(default_factory=list)
    breaker_tripped: bool = False


@dataclass(frozen=True)
class BreakerState:
    tripped: bool
    peak_equity: float | None
    equity: float | None
    drawdown_pct: float | None


class PaperTrader:
    """Places and tracks paper orders. `client` is None when the key pair is not configured."""

    def __init__(  # noqa: PLR0913 (keyword-only seams)
        self,
        *,
        enabled: bool,
        client: AlpacaPaperClient | None,
        rules: tr.TradingRules,
        st_atr_length: int = 10,
        st_factor: float = 3.0,
        now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC),
    ) -> None:
        self.enabled = enabled
        self.client = client
        self.rules = rules
        self.st_atr_length = st_atr_length
        self.st_factor = st_factor
        self.now = now

    def _api(self) -> AlpacaPaperClient:
        if self.client is None:
            msg = "the Alpaca paper trading key pair is not configured"
            raise TradingError(msg)
        return self.client

    @property
    def gate(self) -> Gate:
        if not self.enabled:
            return "off"
        if self.client is None:
            return "key_missing"
        return "on"

    # -- events -------------------------------------------------------------------------------

    def _event(self, s: Session, kind: str, order: PaperOrder | None, **detail: Any) -> None:
        s.add(
            PaperOrderEvent(
                paper_order_id=None if order is None else order.id,
                kind=kind,
                at=self.now(),
                detail=detail,
            )
        )

    def _touch(self, order: PaperOrder) -> None:
        order.updated_at = self.now()

    # -- market data from bars_daily ------------------------------------------------------------

    def _trend(self, s: Session, symbol: str, as_of: dt.date) -> tr.DailyTrend | None:
        return trend_as_of(s, symbol, as_of, atr_length=self.st_atr_length, factor=self.st_factor)

    # -- breaker ------------------------------------------------------------------------------

    def breaker(self, s: Session) -> BreakerState:
        """Peak equity since the last owner reset, the latest equity, and whether it tripped."""
        events = s.scalars(
            select(PaperOrderEvent)
            .where(
                PaperOrderEvent.paper_order_id.is_(None),
                PaperOrderEvent.kind.in_(("equity", "breaker_tripped", "breaker_reset")),
            )
            .order_by(PaperOrderEvent.id)
        ).all()
        peak: float | None = None
        equity: float | None = None
        tripped = False
        for e in events:
            if e.kind == "breaker_reset":
                tripped = False
                peak = _f(e.detail.get("equity"))
                continue
            if e.kind == "breaker_tripped":
                tripped = True
                continue
            equity = float(e.detail["equity"])
            peak = equity if peak is None else max(peak, equity)
        dd = None if peak is None or equity is None else tr.drawdown_pct(peak, equity)
        return BreakerState(tripped, peak, equity, dd)

    def _record_equity(self, s: Session) -> BreakerState:
        account = self._api().account()
        self._event(s, "equity", None, equity=account.equity)
        s.flush()
        state = self.breaker(s)
        if (
            not state.tripped
            and state.drawdown_pct is not None
            and state.drawdown_pct > self.rules.max_drawdown_pct
        ):
            self._event(
                s,
                "breaker_tripped",
                None,
                drawdown_pct=round(state.drawdown_pct, 2),
                limit_pct=self.rules.max_drawdown_pct,
            )
            log.warning("paper_trading.breaker_tripped", drawdown_pct=state.drawdown_pct)
            s.flush()
            state = self.breaker(s)
        return state

    def reset_breaker(self, engine: Engine) -> BreakerState:
        """Owner action (CLI): clear the breaker; the current equity becomes the new peak."""
        with Session(engine) as s:
            current = self.breaker(s)
            equity = current.equity
            if self.client is not None:
                equity = self._api().account().equity
            self._event(s, "breaker_reset", None, equity=equity)
            s.commit()
            return self.breaker(s)

    # -- daily run ----------------------------------------------------------------------------

    def on_published(self, engine: Engine, run_id: str, trade_date: dt.date) -> TradeResult:
        """Called after a run reaches `published`. Never raises; failures become events."""
        result = TradeResult(gate=self.gate)
        if result.gate == "off":
            return result
        with Session(engine) as s:
            if result.gate == "key_missing":
                self._event(s, "error", None, reason="key_missing", run_id=run_id)
                s.commit()
                log.warning("paper_trading.key_missing")
                return result
            try:
                self._sync(s, trade_date, result, writes=True)
                state = self._record_equity(s)
                result.breaker_tripped = state.tripped
                picks = s.scalars(
                    select(Recommendation)
                    .where(Recommendation.run_id == run_id)
                    .order_by(Recommendation.side, Recommendation.rank)
                ).all()
                self._exits(s, trade_date, picks, result)
                self._entries(s, run_id, trade_date, picks, state, result)
                s.commit()
            except (TradingError, LiveEndpointRefused) as exc:
                s.rollback()
                result.errors.append(type(exc).__name__)
                self._event(s, "error", None, reason=type(exc).__name__, run_id=run_id)
                s.commit()
                log.warning("paper_trading.failed", error=type(exc).__name__)
        return result

    def _held(self, s: Session) -> Sequence[PaperOrder]:
        return s.scalars(select(PaperOrder).where(PaperOrder.status.in_(HELD_STATUSES))).all()

    def _exits(
        self,
        s: Session,
        as_of: dt.date,
        picks: Sequence[Recommendation],
        result: TradeResult,
    ) -> None:
        sells = {p.symbol for p in picks if p.side == "sell"}
        buys_short = {p.symbol for p in picks if p.side == "buy"}
        for order in self._held(s):
            if order.status != "filled":
                continue
            side = cast(tr.Side, order.side)
            trend = self._trend(s, order.symbol, as_of)
            reason = tr.exit_reason(
                side,
                as_of=as_of,
                exit_due_date=order.exit_due_date,
                trend=trend,
                opposite_signal=order.symbol in (sells if side == "buy" else buys_short),
            )
            if reason is not None:
                self._submit_exit(s, order, reason)
                result.exits += 1
            elif self.rules.trail_stop and order.stop_alpaca_id and trend is not None:
                self._trail(s, order, trend, as_of, result)

    def _trail(
        self,
        s: Session,
        order: PaperOrder,
        trend: tr.DailyTrend,
        as_of: dt.date,
        result: TradeResult,
    ) -> None:
        current = current_stops(s, [order.id]).get(order.id, order.stop_price)
        if current is None:
            return
        new = tr.raised_stop(
            cast(tr.Side, order.side), current=current, trend=trend, rules=self.rules
        )
        if new is not None and not self._raise_stop(s, order, new, as_of):
            result.errors.append(f"{order.symbol}:stop_not_raised")

    def _stop_order(self, order: PaperOrder, price: float, cid: str) -> OrderRequest:
        return OrderRequest(
            symbol=order.symbol,
            side="sell" if order.side == "buy" else "buy",
            qty=int(order.filled_shares or order.shares),
            type="stop",
            time_in_force="gtc",
            client_order_id=cid,
            stop_price=price,
        )

    def _raise_stop(self, s: Session, order: PaperOrder, new: float, as_of: dt.date) -> bool:
        """Replace the resting stop with a GTC stop at `new`. True when the new stop rests.

        Alpaca cannot replace an OTO leg, so: cancel the old stop and wait for the cancel, then
        send the new one. The client id is fixed per trade and day, so a retried run adopts the
        stop it already sent. The old stop filling first is not an error: sync closes the trade.
        """
        api = self._api()
        previous = current_stops(s, [order.id]).get(order.id, order.stop_price)
        role = f"stop-{as_of:%Y%m%d}"
        cid = client_order_id(order.trade_date, order.symbol, order.side, role)
        sent = api.get_by_client_order_id(cid)
        if sent is not None and sent.status not in TERMINAL_ALPACA:
            self._stop_moved(s, order, sent.id, new, previous, cid, "trail")
            return True
        if order.stop_alpaca_id:
            old = api.cancel_and_wait(order.stop_alpaca_id)
            if old.status == "filled":
                return False
            if old.status not in TERMINAL_ALPACA:
                self._event(s, "error", order, reason="stop_cancel_unconfirmed")
                return False
        try:
            placed = api.submit_order(self._stop_order(order, new, cid))
        except TradingRequestError as exc:
            if exc.status is None:
                raise
            self._event(s, "error", order, reason="stop_not_raised", status=exc.status)
        else:
            self._stop_moved(s, order, placed.id, new, previous, cid, "trail")
            return True
        if previous is not None:
            try:
                placed = api.submit_order(self._stop_order(order, previous, f"{cid}-restore"))
            except TradingRequestError as exc:
                if exc.status is None:
                    raise
            else:
                self._stop_moved(
                    s, order, placed.id, previous, previous, f"{cid}-restore", "restore"
                )
                return False
        order.stop_alpaca_id = None
        self._touch(order)
        self._event(s, "error", order, reason="unprotected")
        log.warning("paper_trading.unprotected", symbol=order.symbol)
        return False

    def _stop_moved(  # noqa: PLR0913, PLR0917 (one audit record)
        self,
        s: Session,
        order: PaperOrder,
        alpaca_id: str,
        price: float,
        previous: float | None,
        cid: str,
        reason: str,
    ) -> None:
        order.stop_alpaca_id = alpaca_id
        self._touch(order)
        self._event(
            s,
            "stop_submitted",
            order,
            stop_price=price,
            previous_stop=previous,
            reason=reason,
            client_order_id=cid,
        )

    def _submit_exit(self, s: Session, order: PaperOrder, reason: str) -> None:
        if order.stop_alpaca_id:
            self._api().cancel_order(order.stop_alpaca_id)
        qty = int(order.filled_shares or order.shares)
        cid = client_order_id(order.trade_date, order.symbol, order.side, "exit")
        existing = self._api().get_by_client_order_id(cid)
        placed = existing or self._api().submit_order(
            OrderRequest(
                symbol=order.symbol,
                side="sell" if order.side == "buy" else "buy",
                qty=qty,
                type="market",
                time_in_force="day",
                client_order_id=cid,
            )
        )
        order.status = "closing"
        order.exit_reason = reason
        order.exit_alpaca_id = placed.id
        self._touch(order)
        self._event(s, "exit_submitted", order, reason=reason, qty=qty, client_order_id=cid)

    def _skip(
        self,
        s: Session,
        run_id: str,
        pick: Recommendation,
        reason: str,
        result: TradeResult,
    ) -> None:
        order = PaperOrder(
            run_id=run_id,
            recommendation_id=pick.id,
            trade_date=pick.trade_date,
            symbol=pick.symbol,
            side=pick.side,
            notional_usd=self.rules.notional_per_pick_usd,
            shares=0,
            client_order_id=client_order_id(pick.trade_date, pick.symbol, pick.side, "entry"),
            status="skipped",
            skip_reason=reason,
            created_at=self.now(),
            updated_at=self.now(),
        )
        s.add(order)
        s.flush()
        self._event(s, "skipped", order, reason=reason)
        result.skipped += 1

    def _entries(  # noqa: PLR0913, PLR0912, PLR0917 (one pass over the picks, one branch per rule)
        self,
        s: Session,
        run_id: str,
        trade_date: dt.date,
        picks: Sequence[Recommendation],
        state: BreakerState,
        result: TradeResult,
    ) -> None:
        held = {o.symbol: o for o in self._held(s)}
        new_today = 0
        for pick in sorted(picks, key=lambda p: (p.side != "buy", p.rank)):
            exists = s.scalar(
                select(PaperOrder).where(
                    PaperOrder.trade_date == pick.trade_date,
                    PaperOrder.symbol == pick.symbol,
                    PaperOrder.side == pick.side,
                )
            )
            if exists is not None:
                if exists.status == "pending":
                    self._place(s, exists, result)
                if exists.status in HELD_STATUSES and exists.trade_date == trade_date:
                    new_today += 1
                continue
            side = cast(tr.Side, pick.side)
            holding = held.get(pick.symbol)
            if side == "sell" and holding is not None and holding.side == "buy":
                self._skip(s, run_id, pick, "closes_held_long", result)
                continue
            if side == "sell" and not self.rules.allow_short:
                self._skip(s, run_id, pick, "not_held_short_disabled", result)
                continue
            if holding is not None:
                self._skip(s, run_id, pick, "already_held", result)
                continue
            if state.tripped:
                self._skip(s, run_id, pick, "drawdown_breaker", result)
                continue
            if len(held) >= self.rules.max_open_positions:
                self._skip(s, run_id, pick, "max_open_positions", result)
                continue
            if side == "buy" and new_today >= self.rules.max_daily_new_positions:
                self._skip(s, run_id, pick, "max_daily_new_positions", result)
                continue
            level = (pick.evidence.get("invalidation") or {}).get("level")
            trend = self._trend(s, pick.symbol, trade_date)
            if level is None or trend is None:
                self._skip(s, run_id, pick, "no_price", result)
                continue
            stop = tr.stop_price(side, float(level), trend.atr14, self.rules)
            limit = tr.limit_price(side, trend.close, trend.atr14, self.rules)
            sizing = tr.size_shares(
                side, equity=state.equity or 0.0, entry=trend.close, stop=stop, rules=self.rules
            )
            if sizing.reason is not None:
                self._skip(s, run_id, pick, sizing.reason, result)
                continue
            order = PaperOrder(
                run_id=run_id,
                recommendation_id=pick.id,
                trade_date=pick.trade_date,
                symbol=pick.symbol,
                side=pick.side,
                notional_usd=round(sizing.shares * trend.close, 2),
                shares=sizing.shares,
                reference_price=trend.close,
                limit_price=limit,
                invalidation_level=float(level),
                atr=trend.atr14,
                stop_price=stop,
                client_order_id=client_order_id(pick.trade_date, pick.symbol, pick.side, "entry"),
                status="pending",
                created_at=self.now(),
                updated_at=self.now(),
            )
            s.add(order)
            s.flush()
            self._event(
                s,
                "intent",
                order,
                shares=sizing.shares,
                limit_price=limit,
                stop_price=stop,
                sizing=self.rules.sizing,
            )
            self._place(s, order, result)
            if order.status in HELD_STATUSES:
                held[pick.symbol] = order
                if side == "buy":
                    new_today += 1

    def _place(self, s: Session, order: PaperOrder, result: TradeResult) -> None:
        """Submit an OTO entry: GTC limit at the gap guard plus a GTC catastrophic stop leg.

        A day entry would make the stop leg a day order too, so the entry is GTC and the next
        daily run cancels it if the entry session passed without a fill.
        """
        placed = self._api().get_by_client_order_id(order.client_order_id)
        if placed is None:
            try:
                placed = self._api().submit_order(
                    OrderRequest(
                        symbol=order.symbol,
                        side=cast(tr.Side, order.side),
                        qty=order.shares,
                        type="limit",
                        time_in_force="gtc",
                        client_order_id=order.client_order_id,
                        limit_price=order.limit_price,
                        stop_loss_price=order.stop_price,
                    )
                )
            except TradingRequestError as exc:
                if exc.status is None:
                    raise
                order.status = "rejected"
                order.error = f"http_{exc.status}"
                self._touch(order)
                self._event(s, "error", order, status=exc.status)
                result.errors.append(f"{order.symbol}:http_{exc.status}")
                return
        order.status = "submitted"
        order.alpaca_order_id = placed.id
        order.alpaca_status = placed.status
        order.submitted_at = _parse_ts(placed.submitted_at) or self.now()
        self._touch(order)
        self._event(s, "submitted", order, alpaca_status=placed.status)
        result.submitted += 1

    # -- sync ---------------------------------------------------------------------------------

    def sync(self, engine: Engine, as_of: dt.date) -> TradeResult:
        """Refresh statuses, fills and P&L. Writes to Alpaca only when trading is on."""
        result = TradeResult(gate=self.gate)
        if self.client is None:
            return result
        with Session(engine) as s:
            try:
                self._sync(s, as_of, result, writes=self.enabled)
                self._record_equity(s)
                s.commit()
            except (TradingError, LiveEndpointRefused) as exc:
                s.rollback()
                result.errors.append(type(exc).__name__)
                self._event(s, "error", None, reason=type(exc).__name__)
                s.commit()
        return result

    def _sync(self, s: Session, as_of: dt.date, result: TradeResult, *, writes: bool) -> None:
        for order in self._held(s):
            if order.status == "submitted":
                self._sync_entry(s, order, as_of, writes=writes)
            elif order.status == "filled" and order.stop_alpaca_id:
                stop = self._api().get_order(order.stop_alpaca_id)
                if stop.status == "filled" and stop.filled_avg_price is not None:
                    self._close(s, order, stop, "stop")
            elif order.status == "closing" and order.exit_alpaca_id:
                exit_order = self._api().get_order(order.exit_alpaca_id)
                if exit_order.status == "filled" and exit_order.filled_avg_price is not None:
                    self._close(s, order, exit_order, order.exit_reason or "manual")
            result.updated += 1
        prices = {p.symbol: p for p in self._api().positions()}
        for order in s.scalars(select(PaperOrder).where(PaperOrder.status == "filled")).all():
            pos = prices.get(order.symbol)
            if pos is None or pos.current_price is None or order.filled_avg_price is None:
                continue
            order.last_price = pos.current_price
            order.unrealized_pl = tr.pnl(
                cast(tr.Side, order.side),
                order.filled_avg_price,
                pos.current_price,
                order.filled_shares or 0.0,
            )
            self._touch(order)
        self._event(s, "sync", None, as_of=as_of.isoformat(), orders=result.updated)

    def _sync_entry(self, s: Session, order: PaperOrder, as_of: dt.date, *, writes: bool) -> None:
        if order.alpaca_order_id is None:
            return
        remote = self._api().get_order(order.alpaca_order_id)
        if remote.status != order.alpaca_status:
            order.alpaca_status = remote.status
            self._event(s, "status", order, alpaca_status=remote.status)
        if remote.status == "filled" and remote.filled_avg_price is not None:
            order.status = "filled"
            order.filled_shares = remote.filled_qty
            order.filled_avg_price = remote.filled_avg_price
            order.filled_at = _parse_ts(remote.filled_at) or self.now()
            order.exit_due_date = nth_session(order.trade_date, self.rules.max_hold_sessions)
            leg = next((g for g in remote.legs or [] if g.status not in TERMINAL_ALPACA), None)
            order.stop_alpaca_id = None if leg is None else leg.id
            self._event(
                s,
                "fill",
                order,
                filled_qty=remote.filled_qty,
                filled_avg_price=remote.filled_avg_price,
            )
        elif remote.status in TERMINAL_ALPACA:
            order.status = "rejected" if remote.status == "rejected" else "canceled"
        elif writes and as_of >= nth_session(order.trade_date, 1):
            # The entry session passed without a fill: the gap guard kept the limit unfilled.
            self._api().cancel_order(order.alpaca_order_id)
            order.status = "canceled"
            order.skip_reason = "gap_limit_not_filled"
            self._event(s, "status", order, alpaca_status="canceled", reason="gap_limit_not_filled")
        self._touch(order)

    def _close(self, s: Session, order: PaperOrder, fill: AlpacaOrder, reason: str) -> None:
        if fill.filled_avg_price is None:
            return
        order.status = "closed"
        order.exit_reason = reason
        order.exit_price = fill.filled_avg_price
        order.exit_at = _parse_ts(fill.filled_at) or self.now()
        order.realized_pl = tr.pnl(
            cast(tr.Side, order.side),
            order.filled_avg_price or 0.0,
            fill.filled_avg_price,
            order.filled_shares or 0.0,
        )
        order.unrealized_pl = None
        self._touch(order)
        self._event(s, "closed", order, reason=reason, realized_pl=order.realized_pl)

    # -- owner close --------------------------------------------------------------------------

    def close_all(self, engine: Engine) -> TradeResult:
        """Cancel open entries and exit every position this app opened. Works while disabled."""
        result = TradeResult(gate=self.gate)
        if self.client is None:
            return result
        with Session(engine) as s:
            for order in self._held(s):
                if order.status == "submitted" and order.alpaca_order_id:
                    self._api().cancel_order(order.alpaca_order_id)
                    order.status = "canceled"
                    order.skip_reason = "manual"
                    self._touch(order)
                    self._event(s, "status", order, alpaca_status="canceled", reason="manual")
                elif order.status == "filled":
                    self._submit_exit(s, order, "manual")
                    result.exits += 1
            s.commit()
        return result


def build_paper_trader(
    settings: Settings,
    *,
    st_atr_length: int = 10,
    st_factor: float = 3.0,
    client: AlpacaPaperClient | None = None,
) -> PaperTrader:
    """Build the trader from settings. No client (and so no request) without the key pair."""
    if client is None and settings.trading_key_configured:
        from supertrends.data.providers.recording import database_call_recorder  # noqa: PLC0415

        client = AlpacaPaperClient(
            settings.alpaca_trading_key_id,
            settings.alpaca_trading_secret_key,
            recorder=database_call_recorder(),
        )
    return PaperTrader(
        enabled=settings.trading_enabled,
        client=client,
        rules=tr.TradingRules.from_settings(settings),
        st_atr_length=st_atr_length,
        st_factor=st_factor,
    )


def build_identity_source(settings: Settings) -> AlpacaIdentity | None:
    """Read-only asset lookups on the paper host (FR-1527). None without the paper key pair.

    Uses the paper trading key whether or not trading is enabled: it only reads the public
    asset catalog and never places an order.
    """
    if not settings.trading_key_configured:
        return None
    from supertrends.data.providers.recording import database_call_recorder  # noqa: PLC0415

    return AlpacaIdentity(
        AlpacaPaperClient(
            settings.alpaca_trading_key_id,
            settings.alpaca_trading_secret_key,
            recorder=database_call_recorder(),
        )
    )


__all__ = [
    "PAPER_BASE_URL",
    "PaperTrader",
    "TradeResult",
    "build_identity_source",
    "build_paper_trader",
    "client_order_id",
    "current_stops",
]
