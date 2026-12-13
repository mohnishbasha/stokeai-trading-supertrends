# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Optional stop raise for paper trades (TS-TRD-091 to TS-TRD-097, FR-1526, ADR-136).

Off by default. When on, each daily run moves the resting stop of a held trade to the current
Supertrend line minus `catastrophic_stop_atr` x ATR14, only ever toward profit. Alpaca does not
support replacing an OTO stop leg, so the run cancels it, waits for the cancel, and sends a
standalone GTC stop.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from supertrends.data.models import PaperOrder, PaperOrderEvent
from supertrends.settings import Settings
from supertrends.trading import journal
from supertrends.trading import rules as tr
from supertrends.trading.service import PaperTrader, current_stops, trend_as_of
from tests.unit.trading.conftest import TRADE_DATE, add_bars
from tests.unit.trading.fake_alpaca import FakeAlpaca

RUN = "01JRUN00000000000000000001"
AT = dt.datetime(2026, 12, 10, 21, 0, tzinfo=dt.UTC)
RULES = tr.TradingRules()
ON = tr.TradingRules(trail_stop=True)


def _held(engine: Engine, fake: FakeAlpaca, symbol: str = "AAPL", stop: float = 94.0) -> int:
    """A filled long whose OTO stop leg rests at Alpaca."""
    leg = fake._create(
        {
            "client_order_id": f"st-20261203-{symbol}-buy-entry",
            "symbol": symbol,
            "side": "buy",
            "qty": "10",
            "type": "limit",
            "time_in_force": "gtc",
            "order_class": "oto",
            "stop_loss": {"stop_price": f"{stop:.2f}"},
        }
    )
    fake.fill(leg["id"], 100.5)
    leg_id = fake.orders[leg["id"]]["leg_ids"][0]
    with Session(engine) as s:
        order = PaperOrder(
            run_id="01JRUN00000000000000000000",
            trade_date=dt.date(2026, 12, 3),
            symbol=symbol,
            side="buy",
            notional_usd=1000.0,
            shares=10,
            reference_price=100.0,
            limit_price=103.0,
            invalidation_level=96.0,
            atr=2.0,
            stop_price=stop,
            client_order_id=f"st-20261203-{symbol}-buy-entry",
            status="filled",
            alpaca_order_id=leg["id"],
            stop_alpaca_id=leg_id,
            filled_at=dt.datetime(2026, 12, 4, 14, 31, tzinfo=dt.UTC),
            filled_shares=10.0,
            filled_avg_price=100.5,
            exit_due_date=dt.date(2026, 12, 31),
            created_at=AT,
            updated_at=AT,
        )
        s.add(order)
        s.commit()
        return order.id


def _trader(fake: FakeAlpaca, rules: tr.TradingRules = ON) -> PaperTrader:
    return PaperTrader(enabled=True, client=fake.client(), rules=rules, now=lambda: AT)


def _stop_posts(fake: FakeAlpaca) -> list[dict[str, Any]]:
    return [p for p in fake.posts() if p["type"] == "stop"]


def _expected(engine: Engine, symbol: str = "AAPL") -> float:
    with Session(engine) as s:
        trend = trend_as_of(s, symbol, TRADE_DATE, atr_length=10, factor=3.0)
    assert trend is not None
    return tr.stop_price("buy", trend.line, trend.atr14, RULES)


# -- pure rule ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("side", "current", "trend", "expected"),
    [
        ("buy", 94.0, tr.DailyTrend(close=110.0, line=104.0, direction=1.0, atr14=2.0), 102.0),
        ("buy", 102.0, tr.DailyTrend(close=110.0, line=104.0, direction=1.0, atr14=2.0), None),
        ("buy", 103.0, tr.DailyTrend(close=110.0, line=104.0, direction=1.0, atr14=2.0), None),
        ("buy", 94.0, tr.DailyTrend(close=101.0, line=104.0, direction=1.0, atr14=2.0), None),
        ("buy", 94.0, tr.DailyTrend(close=110.0, line=104.0, direction=-1.0, atr14=2.0), None),
        ("sell", 106.0, tr.DailyTrend(close=90.0, line=96.0, direction=-1.0, atr14=2.0), 98.0),
        ("sell", 97.0, tr.DailyTrend(close=90.0, line=96.0, direction=-1.0, atr14=2.0), None),
        ("sell", 106.0, tr.DailyTrend(close=99.0, line=96.0, direction=-1.0, atr14=2.0), None),
    ],
)
def test_unit_trading_raised_stop_only_moves_toward_profit(
    side: tr.Side, current: float, trend: tr.DailyTrend, expected: float | None
) -> None:
    """TS-TRD-091: the new stop is the line minus 1 x ATR14 (plus, short), only when it is
    tighter than the current stop by a tick, still on the far side of the last close, and the
    trend still points the trade's way. It never loosens.
    """
    assert tr.raised_stop(side, current=current, trend=trend, rules=RULES) == expected


# -- default off --------------------------------------------------------------------------------


def test_unit_trail_stop_is_off_by_default(trading_engine: Engine, fake: FakeAlpaca) -> None:
    """TS-TRD-092: off in the rules and the settings; a run with it off sends no stop."""
    assert RULES.trail_stop is False
    assert Settings().trading_trail_stop is False
    assert tr.TradingRules.from_settings(Settings(trading_trail_stop=True)).trail_stop is True
    add_bars(trading_engine, "AAPL")
    _held(trading_engine, fake)
    _trader(fake, RULES).on_published(trading_engine, RUN, TRADE_DATE)
    assert _stop_posts(fake) == []
    assert not [r for r in fake.requests if r.method == "DELETE"]


# -- on -----------------------------------------------------------------------------------------


def test_unit_trail_stop_replaces_the_leg_with_a_higher_gtc_stop(
    trading_engine: Engine, fake: FakeAlpaca
) -> None:
    """TS-TRD-093: the run cancels the OTO leg, then sends a GTC stop (regular hours only) at the
    new level with a deterministic client id. The planned stop stays on the order, so the
    journal's risk and R multiple do not change; the move is an audit event.
    """
    add_bars(trading_engine, "AAPL")
    oid = _held(trading_engine, fake)
    with Session(trading_engine) as s:
        old_leg = s.get(PaperOrder, oid).stop_alpaca_id  # type: ignore[union-attr]
    assert old_leg is not None
    new_stop = _expected(trading_engine)
    assert new_stop > 94.0
    _trader(fake).on_published(trading_engine, RUN, TRADE_DATE)

    assert fake.orders[old_leg]["status"] == "canceled"
    (post,) = _stop_posts(fake)
    assert post == {
        "symbol": "AAPL",
        "side": "sell",
        "qty": "10",
        "type": "stop",
        "time_in_force": "gtc",
        "client_order_id": f"st-20261203-AAPL-buy-stop-{TRADE_DATE:%Y%m%d}",
        "stop_price": f"{new_stop:.2f}",
        "extended_hours": False,
    }
    with Session(trading_engine) as s:
        order = s.get(PaperOrder, oid)
        assert order is not None
        assert order.stop_price == 94.0
        assert order.status == "filled"
        assert order.stop_alpaca_id == fake.by_cid(post["client_order_id"])["id"]
        (ev,) = s.scalars(
            select(PaperOrderEvent).where(PaperOrderEvent.kind == "stop_submitted")
        ).all()
        assert ev.detail is not None
        assert ev.detail["stop_price"] == new_stop
        assert ev.detail["previous_stop"] == 94.0
        assert ev.detail["reason"] == "trail"


def test_unit_trail_stop_runs_once_per_day_and_never_loosens(
    trading_engine: Engine, fake: FakeAlpaca
) -> None:
    """TS-TRD-094: a retried run sends nothing new, and a later, lower line leaves the stop."""
    add_bars(trading_engine, "AAPL")
    _held(trading_engine, fake)
    _trader(fake).on_published(trading_engine, RUN, TRADE_DATE)
    _trader(fake).on_published(trading_engine, RUN, TRADE_DATE)
    assert len(_stop_posts(fake)) == 1
    with Session(trading_engine) as s:
        assert current_stops(s, [1]) == {1: _expected(trading_engine)}


def test_unit_trail_stop_skips_trades_that_exit_this_run(
    trading_engine: Engine, fake: FakeAlpaca
) -> None:
    """TS-TRD-095: a trade the run exits gets its exit, not a stop move."""
    add_bars(trading_engine, "AAPL", last_close=60.0)
    _held(trading_engine, fake)
    _trader(fake).on_published(trading_engine, RUN, TRADE_DATE)
    assert _stop_posts(fake) == []
    assert [p["type"] for p in fake.posts()] == ["market"]


def test_unit_trail_stop_failures_keep_the_position_protected(
    trading_engine: Engine, fake: FakeAlpaca
) -> None:
    """TS-TRD-096: if the old stop already filled, no new stop goes out (sync closes the trade);
    if the new stop is refused, the old level is sent again; if that fails too, the trade is
    marked unprotected in the audit trail and the run goes on.
    """
    add_bars(trading_engine, "AAPL")
    add_bars(trading_engine, "MSFT")
    a = _held(trading_engine, fake, "AAPL")
    with Session(trading_engine) as s:
        leg = s.get(PaperOrder, a).stop_alpaca_id  # type: ignore[union-attr]
    assert leg is not None
    fake.orders[leg].update(status="filled", filled_qty="10", filled_avg_price="94.0")
    trader = _trader(fake)
    with Session(trading_engine) as s:
        order = s.get(PaperOrder, a)
        assert order is not None
        assert trader._raise_stop(s, order, 120.0, TRADE_DATE) is False
    assert _stop_posts(fake) == []

    m = _held(trading_engine, fake, "MSFT")
    fake.fail_post_status = 403
    with Session(trading_engine) as s:
        order = s.get(PaperOrder, m)
        assert order is not None
        assert trader._raise_stop(s, order, 120.0, TRADE_DATE) is False
        s.commit()
    stops = _stop_posts(fake)
    assert [p["stop_price"] for p in stops] == ["120.00", "94.00"]
    with Session(trading_engine) as s:
        order = s.get(PaperOrder, m)
        assert order is not None
        assert order.stop_alpaca_id is None
        reasons = [
            (e.detail or {}).get("reason")
            for e in s.scalars(
                select(PaperOrderEvent).where(
                    PaperOrderEvent.paper_order_id == m, PaperOrderEvent.kind == "error"
                )
            ).all()
        ]
        assert reasons == ["stop_not_raised", "unprotected"]


def test_unit_trail_stop_shown_on_active_trades_and_closes_as_stop(
    trading_engine: Engine, fake: FakeAlpaca
) -> None:
    """TS-TRD-097: Active trades shows the resting stop (raised), and a raised stop that fills
    closes the trade with reason `stop` on the next sync.
    """
    add_bars(trading_engine, "AAPL")
    oid = _held(trading_engine, fake)
    trader = _trader(fake)
    trader.on_published(trading_engine, RUN, TRADE_DATE)
    new_stop = _expected(trading_engine)
    (item,) = journal.active_trades(trading_engine, st_atr_length=10, st_factor=3.0).items
    assert item.current_stop == new_stop
    assert item.order.stop_price == 94.0

    with Session(trading_engine) as s:
        stop_id = s.get(PaperOrder, oid).stop_alpaca_id  # type: ignore[union-attr]
    assert stop_id is not None
    fake.orders[stop_id].update(
        status="filled",
        filled_qty="10",
        filled_avg_price=f"{new_stop:.2f}",
        filled_at="2026-12-11T15:00:00Z",
    )
    trader.sync(trading_engine, TRADE_DATE)
    with Session(trading_engine) as s:
        order = s.get(PaperOrder, oid)
        assert order is not None
        assert order.status == "closed"
        assert order.exit_reason == "stop"
        assert order.exit_price == new_stop
