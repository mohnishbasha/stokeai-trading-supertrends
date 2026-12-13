# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Trade journal, active trades and their exit checks (TS-TRD-081 to TS-TRD-090, FR-1522 to
FR-1525, ADR-136).
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session

from supertrends.api import deps
from supertrends.api.app import create_app
from supertrends.api.schemas.trades import PAPER_NOTICE
from supertrends.data.calendar import in_regular_hours
from supertrends.data.models import PaperOrder, PaperOrderEvent
from supertrends.runs.narrator import DISCLAIMER
from supertrends.settings import Settings
from supertrends.trading import journal
from supertrends.trading import rules as tr
from supertrends.trading.alpaca import OrderRequest
from supertrends.trading.service import PaperTrader
from tests.unit.trading.conftest import TRADE_DATE, add_bars, add_pick
from tests.unit.trading.fake_alpaca import FakeAlpaca

RUN = "01JRUN00000000000000000000"
NEXT_RUN = "01JRUN00000000000000000001"
AT = dt.datetime(2026, 12, 10, 21, 0, tzinfo=dt.UTC)
FILLED_AT = dt.datetime(2026, 12, 4, 14, 31, tzinfo=dt.UTC)
TREND = tr.DailyTrend(close=110.0, line=100.0, direction=1.0, atr14=2.0)


def _order(engine: Engine, symbol: str, **kw: Any) -> int:
    base: dict[str, Any] = {
        "run_id": RUN,
        "trade_date": dt.date(2026, 12, 3),
        "symbol": symbol,
        "side": "buy",
        "notional_usd": 1000.0,
        "shares": 10,
        "reference_price": 100.0,
        "limit_price": 103.0,
        "invalidation_level": 96.0,
        "atr": 2.0,
        "stop_price": 94.0,
        "client_order_id": f"st-20261203-{symbol}-buy-entry",
        "status": "filled",
        "filled_at": FILLED_AT,
        "filled_shares": 10.0,
        "filled_avg_price": 100.5,
        "exit_due_date": dt.date(2026, 12, 11),
        "created_at": AT,
        "updated_at": AT,
    }
    base.update(kw)
    with Session(engine) as s:
        order = PaperOrder(**base)
        s.add(order)
        s.commit()
        return order.id


def _publish(engine: Engine, run_id: str = RUN) -> None:
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO runs (id, published_at, superseded_by) VALUES (:id, :at, NULL)"),
            {"id": run_id, "at": AT},
        )


def _client(engine: Engine) -> TestClient:
    app = create_app(settings=Settings(api_token="t"))  # noqa: S106
    app.dependency_overrides[deps.get_engine] = lambda: engine
    return TestClient(app, base_url="http://localhost")


# -- pure rules ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("side", "as_of", "trend", "opposite", "expected"),
    [
        ("buy", dt.date(2026, 12, 11), TREND, False, "time"),
        ("buy", dt.date(2026, 12, 12), None, True, "time"),
        ("buy", dt.date(2026, 12, 10), tr.DailyTrend(99.0, 100.0, 1.0, 2.0), True, "invalidated"),
        (
            "buy",
            dt.date(2026, 12, 10),
            tr.DailyTrend(110.0, 100.0, -1.0, 2.0),
            False,
            "invalidated",
        ),
        ("buy", dt.date(2026, 12, 10), TREND, True, "sell_signal"),
        ("buy", dt.date(2026, 12, 10), None, True, "sell_signal"),
        ("buy", dt.date(2026, 12, 10), TREND, False, None),
        ("sell", dt.date(2026, 12, 10), tr.DailyTrend(90.0, 100.0, -1.0, 2.0), False, None),
        (
            "sell",
            dt.date(2026, 12, 10),
            tr.DailyTrend(101.0, 100.0, -1.0, 2.0),
            False,
            "invalidated",
        ),
    ],
)
def test_unit_trading_exit_reason_precedence(
    side: tr.Side,
    as_of: dt.date,
    trend: tr.DailyTrend | None,
    opposite: bool,
    expected: str | None,
) -> None:
    """TS-TRD-081: one exit check for the run and the Active trades page: time, then
    invalidation (daily close through the line or a flip), then an opposite published pick.
    """
    got = tr.exit_reason(
        side,
        as_of=as_of,
        exit_due_date=dt.date(2026, 12, 11),
        trend=trend,
        opposite_signal=opposite,
    )
    assert got == expected


def test_unit_trading_r_multiple_and_return() -> None:
    """TS-TRD-082: R multiple is P&L per share over the planned risk per share, else None."""
    assert tr.r_multiple("buy", entry=100.0, stop=95.0, exit_price=110.0) == 2.0
    assert tr.r_multiple("buy", entry=100.0, stop=95.0, exit_price=95.0) == -1.0
    assert tr.r_multiple("sell", entry=100.0, stop=105.0, exit_price=90.0) == 2.0
    assert tr.r_multiple("buy", entry=100.0, stop=100.0, exit_price=110.0) is None
    assert tr.return_pct("buy", entry=100.0, exit_price=110.0) == 10.0
    assert tr.return_pct("sell", entry=100.0, exit_price=110.0) == -10.0


# -- active trades ------------------------------------------------------------------------------


def test_unit_active_trades_lists_open_trades_with_their_exit_check(
    trading_engine: Engine,
) -> None:
    """TS-TRD-083: every open trade (entry sent, filled, or exit sent), and nothing closed or
    skipped. A filled trade shows the exit the next run will send, or none.
    """
    add_bars(trading_engine, "AAPL")  # steady uptrend: no exit
    add_bars(trading_engine, "MSFT", last_close=60.0)  # last daily close through the line
    _order(trading_engine, "AAPL")
    _order(trading_engine, "MSFT")
    _order(trading_engine, "NVDA", status="submitted", filled_at=None, filled_avg_price=None)
    _order(trading_engine, "AMD", status="closing", exit_reason="invalidated")
    _order(trading_engine, "TSLA", status="closed", exit_reason="stop", realized_pl=-65.0)
    _order(trading_engine, "META", status="skipped", skip_reason="max_open_positions", shares=0)
    book = journal.active_trades(trading_engine, st_atr_length=10, st_factor=3.0)
    assert book.as_of == TRADE_DATE
    by = {a.order.symbol: a for a in book.items}
    assert sorted(by) == ["AAPL", "AMD", "MSFT", "NVDA"]
    assert by["AAPL"].exit_signal is None
    assert by["AAPL"].last_close == pytest.approx(129.5)
    assert by["AAPL"].supertrend_line is not None
    assert by["AAPL"].supertrend_line < by["AAPL"].last_close
    assert by["AAPL"].sessions_held == 4  # Dec 4 fill: Dec 7, 8, 9, 10
    assert by["AAPL"].stop_distance_pct == pytest.approx((129.5 - 94.0) / 129.5 * 100, abs=0.01)
    assert by["MSFT"].exit_signal == "invalidated"
    assert by["AMD"].exit_signal == "invalidated"  # the exit order is already sent
    assert by["AMD"].exit_sent is True
    assert by["NVDA"].exit_signal is None
    assert by["NVDA"].sessions_held is None


def test_unit_active_trades_flags_a_held_long_with_a_published_sell_pick(
    trading_engine: Engine,
) -> None:
    """TS-TRD-084: a held long whose ticker is a sell pick of the latest published run is flagged
    `sell_signal`, so the position the next run exits is visible before it happens.
    """
    add_bars(trading_engine, "AAPL")
    _order(trading_engine, "AAPL")
    add_pick(trading_engine, "AAPL", "sell", run_id=NEXT_RUN)
    book = journal.active_trades(trading_engine, st_atr_length=10, st_factor=3.0)
    assert book.items[0].exit_signal is None  # the run is not published yet
    _publish(trading_engine, NEXT_RUN)
    book = journal.active_trades(trading_engine, st_atr_length=10, st_factor=3.0)
    assert book.items[0].exit_signal == "sell_signal"


def test_unit_daily_run_sends_every_exit_the_active_page_shows(
    trading_engine: Engine, fake: FakeAlpaca
) -> None:
    """TS-TRD-085: the run's executions include an exit for every active trade whose check
    fails, with the same reason, before any new entry.
    """
    add_bars(trading_engine, "AAPL")
    add_bars(trading_engine, "MSFT", last_close=60.0)
    add_bars(trading_engine, "NVDA")
    for sym in ("AAPL", "MSFT", "NVDA"):
        _order(trading_engine, sym, client_order_id=f"st-20261203-{sym}-buy-entry")
    add_pick(trading_engine, "NVDA", "sell", run_id=NEXT_RUN)
    _publish(trading_engine, NEXT_RUN)
    shown = {
        a.order.symbol: a.exit_signal
        for a in journal.active_trades(trading_engine, st_atr_length=10, st_factor=3.0).items
    }
    assert shown == {"AAPL": None, "MSFT": "invalidated", "NVDA": "sell_signal"}
    trader = PaperTrader(
        enabled=True, client=fake.client(), rules=tr.TradingRules(), now=lambda: AT
    )
    trader.on_published(trading_engine, NEXT_RUN, TRADE_DATE)
    with Session(trading_engine) as s:
        sent = {
            o.symbol: o.exit_reason
            for o in s.scalars(select(PaperOrder).where(PaperOrder.status == "closing")).all()
        }
    assert sent == {k: v for k, v in shown.items() if v is not None}


# -- journal ------------------------------------------------------------------------------------


def _timeline(engine: Engine, order_id: int) -> None:
    rows = [
        ("intent", dt.datetime(2026, 12, 3, 21, 0), {"shares": 10, "limit_price": 103.0}),
        ("submitted", dt.datetime(2026, 12, 3, 21, 1), {"alpaca_status": "accepted"}),
        ("fill", dt.datetime(2026, 12, 4, 14, 31), {"filled_qty": 10, "filled_avg_price": 100.5}),
        ("exit_submitted", dt.datetime(2026, 12, 9, 21, 0), {"reason": "invalidated", "qty": 10}),
        (
            "closed",
            dt.datetime(2026, 12, 10, 14, 31),
            {"reason": "invalidated", "realized_pl": 45.0},
        ),
    ]
    with Session(engine) as s:
        for kind, at, detail in rows:
            s.add(
                PaperOrderEvent(
                    paper_order_id=order_id, kind=kind, at=at.replace(tzinfo=dt.UTC), detail=detail
                )
            )
        s.commit()


def test_unit_journal_has_one_entry_per_executed_trade(trading_engine: Engine) -> None:
    """TS-TRD-086: the journal holds every trade that filled (open or closed), newest fill first;
    entries that never filled, were skipped or rejected are not journal entries.
    """
    _order(trading_engine, "AAPL")
    _order(
        trading_engine,
        "MSFT",
        filled_at=dt.datetime(2026, 12, 7, 14, 31, tzinfo=dt.UTC),
        client_order_id="st-20261204-MSFT-buy-entry",
        trade_date=dt.date(2026, 12, 4),
    )
    _order(trading_engine, "NVDA", status="submitted", filled_at=None, filled_avg_price=None)
    _order(trading_engine, "AMD", status="canceled", filled_at=None, filled_avg_price=None)
    _order(trading_engine, "META", status="skipped", shares=0, filled_at=None)
    entries, total = journal.journal(trading_engine, journal.JournalFilters())
    assert total == 2
    assert [e.order.symbol for e in entries] == ["MSFT", "AAPL"]
    closed, n = journal.journal(trading_engine, journal.JournalFilters(outcome="closed"))
    assert (closed, n) == ([], 0)
    only, n = journal.journal(trading_engine, journal.JournalFilters(symbol="AAPL"))
    assert [e.order.symbol for e in only] == ["AAPL"]


def test_unit_journal_entry_records_setup_plan_execution_and_outcome(
    trading_engine: Engine,
) -> None:
    """TS-TRD-087: a closed trade's entry has the pick it followed, the plan (risk per share,
    risk in USD, hold limit), the fill and slippage, the outcome (R multiple, return, sessions
    held) and the event timeline in order. No narrative text is read.
    """
    rec = add_pick(trading_engine, "AAPL", trade_date=dt.date(2026, 12, 3), rank=2)
    oid = _order(
        trading_engine,
        "AAPL",
        recommendation_id=rec,
        status="closed",
        exit_reason="invalidated",
        exit_at=dt.datetime(2026, 12, 10, 14, 31, tzinfo=dt.UTC),
        exit_price=105.0,
        realized_pl=45.0,
    )
    _timeline(trading_engine, oid)
    [e], _ = journal.journal(trading_engine, journal.JournalFilters(outcome="closed"))
    assert (e.pick_rank, e.pick_score, e.pick_confidence, e.pick_band) == (2, 80.0, 70.0, "High")
    assert e.risk_per_share == pytest.approx(6.5)  # fill 100.5 - stop 94.0
    assert e.initial_risk_usd == pytest.approx(65.0)
    assert e.slippage == pytest.approx(0.5)  # paid 0.50 over the signal close
    assert e.r_multiple == pytest.approx(round(4.5 / 6.5, 2))
    assert e.return_pct == pytest.approx(round(4.5 / 100.5 * 100, 2))
    assert e.sessions_held == 4  # Dec 4 to Dec 10: Dec 7, 8, 9, 10
    assert [ev.kind for ev in e.events] == [
        "intent",
        "submitted",
        "fill",
        "exit_submitted",
        "closed",
    ]
    assert e.events[3].detail == {"reason": "invalidated", "qty": 10}


def test_unit_journal_event_detail_keeps_only_known_keys(trading_engine: Engine) -> None:
    """TS-TRD-087: event details are allowlisted, so nothing unexpected reaches the API."""
    oid = _order(trading_engine, "AAPL")
    with Session(trading_engine) as s:
        s.add(
            PaperOrderEvent(
                paper_order_id=oid,
                kind="submitted",
                at=AT,
                detail={"alpaca_status": "new", "client_order_id": "x", "body": "secret?"},
            )
        )
        s.commit()
    [e], _ = journal.journal(trading_engine, journal.JournalFilters())
    assert e.events[0].detail == {"alpaca_status": "new"}


# -- API ----------------------------------------------------------------------------------------


def test_unit_trades_api_active_and_journal(trading_engine: Engine) -> None:
    """TS-TRD-088: GET /trades/active and /trades/journal, read only, with the paper notice and
    the disclaimer; unknown parameters are rejected.
    """
    add_bars(trading_engine, "AAPL")
    oid = _order(trading_engine, "AAPL")
    _timeline(trading_engine, oid)
    client = _client(trading_engine)
    active = client.get("/api/v1/trades/active").json()
    assert active["as_of"] == TRADE_DATE.isoformat()
    assert active["disclaimer"] == DISCLAIMER
    assert active["paper_notice"] == PAPER_NOTICE
    [item] = active["items"]
    assert item["trade"]["symbol"] == "AAPL"
    assert item["exit_signal"] is None
    assert item["exit_sent"] is False
    assert item["sessions_held"] == 4
    body = client.get("/api/v1/trades/journal", params={"outcome": "open"}).json()
    assert body["total"] == 1
    assert body["disclaimer"] == DISCLAIMER
    assert body["paper_notice"] == PAPER_NOTICE
    entry = body["items"][0]
    assert entry["trade"]["symbol"] == "AAPL"
    assert entry["risk_per_share"] == pytest.approx(6.5)
    assert [ev["kind"] for ev in entry["events"]][:3] == ["intent", "submitted", "fill"]
    assert client.get("/api/v1/trades/journal", params={"outcome": "nope"}).status_code == 422
    assert client.get("/api/v1/trades/active", params={"x": "1"}).status_code == 422
    assert client.post("/api/v1/trades/journal").status_code in (404, 405)


# -- regular market hours only ------------------------------------------------------------------


def test_unit_trading_orders_are_regular_hours_only(
    trading_engine: Engine, fake: FakeAlpaca
) -> None:
    """TS-TRD-089: every order sent to Alpaca (entry with its stop leg, and exits) carries
    `extended_hours: false` and a day or GTC time in force, so it can execute only in the regular
    session; an order sent after the close waits for the next session.
    """
    add_bars(trading_engine, "AAPL")
    add_bars(trading_engine, "MSFT", last_close=60.0)
    _order(trading_engine, "MSFT")
    add_pick(trading_engine, "AAPL", run_id=NEXT_RUN)
    _publish(trading_engine, NEXT_RUN)
    trader = PaperTrader(
        enabled=True, client=fake.client(), rules=tr.TradingRules(), now=lambda: AT
    )
    trader.on_published(trading_engine, NEXT_RUN, TRADE_DATE)
    posts = fake.posts()
    assert {p["type"] for p in posts} == {"limit", "market"}
    for body in posts:
        assert body["extended_hours"] is False
        assert body["time_in_force"] in {"day", "gtc"}
    with pytest.raises(ValueError, match="extended_hours"):
        OrderRequest(
            symbol="AAPL",
            side="buy",
            qty=1,
            type="limit",
            time_in_force="day",
            client_order_id="x",
            extended_hours=True,  # type: ignore[arg-type]
        )


@pytest.mark.parametrize(
    ("at", "expected"),
    [
        (dt.datetime(2026, 12, 4, 14, 31, tzinfo=dt.UTC), True),  # 09:31 ET
        (dt.datetime(2026, 12, 4, 14, 29, tzinfo=dt.UTC), False),  # 09:29 ET, pre-market
        (dt.datetime(2026, 12, 4, 21, 0, tzinfo=dt.UTC), True),  # 16:00 ET, the close
        (dt.datetime(2026, 12, 4, 21, 5, tzinfo=dt.UTC), False),  # after hours
        (dt.datetime(2026, 12, 5, 15, 0, tzinfo=dt.UTC), False),  # Saturday
        (dt.datetime(2026, 11, 27, 19, 0, tzinfo=dt.UTC), False),  # 14:00 ET, half-day close 13:00
    ],
)
def test_unit_calendar_in_regular_hours(at: dt.datetime, expected: bool) -> None:
    """TS-TRD-090: regular hours are the XNYS session open to close, half days included."""
    assert in_regular_hours(at) is expected


def test_unit_journal_flags_a_fill_outside_regular_hours(trading_engine: Engine) -> None:
    """TS-TRD-090: the journal checks each fill and exit time against regular hours, so a fill
    outside them (which the order flags should make impossible) is visible.
    """
    _order(trading_engine, "AAPL")
    _order(
        trading_engine,
        "MSFT",
        filled_at=dt.datetime(2026, 12, 4, 22, 0, tzinfo=dt.UTC),
        client_order_id="st-20261203-MSFT-buy-entry",
    )
    entries, _ = journal.journal(trading_engine, journal.JournalFilters())
    by = {e.order.symbol: e for e in entries}
    assert by["AAPL"].fill_in_regular_hours is True
    assert by["MSFT"].fill_in_regular_hours is False
    assert by["AAPL"].exit_in_regular_hours is None  # still open
