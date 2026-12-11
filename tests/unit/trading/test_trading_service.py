# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""PaperTrader: gate, entries, caps, breaker, exits, sync (TS-TRD-020 to TS-TRD-039, ADR-136)."""

from __future__ import annotations

import datetime as dt

from pydantic import SecretStr
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from supertrends.data.models import PaperOrder, PaperOrderEvent
from supertrends.settings import Settings
from supertrends.trading import rules as tr
from supertrends.trading.service import PaperTrader, build_paper_trader, client_order_id
from tests.unit.trading.conftest import TRADE_DATE, add_bars, add_pick
from tests.unit.trading.fake_alpaca import FakeAlpaca

RUN = "01JRUN00000000000000000000"
NEXT = dt.date(2026, 12, 11)


def _trader(fake: FakeAlpaca | None, *, enabled: bool = True, **rules: object) -> PaperTrader:
    return PaperTrader(
        enabled=enabled,
        client=None if fake is None else fake.client(),
        rules=tr.TradingRules(**rules),  # type: ignore[arg-type]
        now=lambda: dt.datetime(2026, 12, 10, 21, 0, tzinfo=dt.UTC),
    )


def _orders(engine: Engine) -> list[PaperOrder]:
    with Session(engine) as s:
        return list(s.scalars(select(PaperOrder).order_by(PaperOrder.id)).all())


def _events(engine: Engine, kind: str) -> list[PaperOrderEvent]:
    with Session(engine) as s:
        return list(s.scalars(select(PaperOrderEvent).where(PaperOrderEvent.kind == kind)).all())


def _entry(engine: Engine, fake: FakeAlpaca, symbol: str = "AAPL") -> PaperTrader:
    add_bars(engine, symbol)
    add_pick(engine, symbol, level=123.0)
    trader = _trader(fake)
    trader.on_published(engine, RUN, TRADE_DATE)
    return trader


def test_unit_trading_disabled_is_a_no_op(trading_engine: Engine, fake: FakeAlpaca) -> None:
    """TS-TRD-020: trading off sends nothing and writes nothing, even with a key."""
    add_bars(trading_engine, "AAPL")
    add_pick(trading_engine, "AAPL")
    result = _trader(fake, enabled=False).on_published(trading_engine, RUN, TRADE_DATE)
    assert result.gate == "off"
    assert fake.requests == []
    assert _orders(trading_engine) == []


def test_unit_trading_enabled_without_key_records_key_missing(trading_engine: Engine) -> None:
    """TS-TRD-021: enabled but no key pair: no request, one account-level key_missing event."""
    add_pick(trading_engine, "AAPL")
    result = _trader(None).on_published(trading_engine, RUN, TRADE_DATE)
    assert result.gate == "key_missing"
    errors = _events(trading_engine, "error")
    assert [e.detail["reason"] for e in errors] == ["key_missing"]
    assert errors[0].paper_order_id is None


def test_unit_trading_builder_needs_both_flag_and_key() -> None:
    """TS-TRD-021: the builder makes no client without the separate paper key pair."""
    off = build_paper_trader(Settings(_env_file=None))
    assert (off.gate, off.client) == ("off", None)
    no_key = build_paper_trader(Settings(_env_file=None, trading_enabled=True))
    assert no_key.gate == "key_missing"
    keyed = Settings(
        _env_file=None,
        trading_enabled=True,
        alpaca_trading_key_id=SecretStr("PK"),
        alpaca_trading_secret_key=SecretStr("paper-secret-zz9"),
    )
    assert keyed.trading_key_configured
    assert "paper-secret-zz9" not in repr(keyed)


def test_unit_trading_entry_is_risk_sized_oto_limit(
    trading_engine: Engine, fake: FakeAlpaca
) -> None:
    """TS-TRD-022: a buy pick becomes a GTC OTO limit with the catastrophic stop leg."""
    _entry(trading_engine, fake)
    [post] = fake.posts()
    assert post["client_order_id"] == "st-20261210-AAPL-buy-entry"
    assert post["type"] == "limit"
    assert post["time_in_force"] == "gtc"
    assert post["order_class"] == "oto"
    assert post["qty"] == "58"
    assert post["limit_price"] == "132.50"
    assert post["stop_loss"] == {"stop_price": "121.00"}
    [order] = _orders(trading_engine)
    assert (order.status, order.shares, order.stop_price) == ("submitted", 58, 121.0)
    assert len(_events(trading_engine, "intent")) == 1


def test_unit_trading_rerun_is_idempotent(trading_engine: Engine, fake: FakeAlpaca) -> None:
    """TS-TRD-023: a second pass for the same run sends no second entry."""
    trader = _entry(trading_engine, fake)
    trader.on_published(trading_engine, RUN, TRADE_DATE)
    assert len(fake.posts()) == 1
    assert len(_orders(trading_engine)) == 1


def test_unit_trading_pending_row_resolves_by_client_order_id(
    trading_engine: Engine, fake: FakeAlpaca
) -> None:
    """TS-TRD-023: a crash after submit leaves `pending`; the retry finds the order, no re-POST."""
    add_bars(trading_engine, "AAPL")
    add_pick(trading_engine, "AAPL", level=123.0)
    fake._create(
        {
            "client_order_id": "st-20261210-AAPL-buy-entry",
            "symbol": "AAPL",
            "side": "buy",
            "qty": "58",
            "type": "limit",
            "time_in_force": "gtc",
        }
    )
    with Session(trading_engine) as s:
        s.add(
            PaperOrder(
                run_id=RUN,
                trade_date=TRADE_DATE,
                symbol="AAPL",
                side="buy",
                notional_usd=1.0,
                shares=58,
                client_order_id="st-20261210-AAPL-buy-entry",
                status="pending",
            )
        )
        s.commit()
    _trader(fake).on_published(trading_engine, RUN, TRADE_DATE)
    assert fake.posts() == []
    assert _orders(trading_engine)[0].status == "submitted"


def test_unit_trading_sell_pick_not_held_is_skipped(
    trading_engine: Engine, fake: FakeAlpaca
) -> None:
    """TS-TRD-024: shorting is off by default; a sell on a ticker not held is recorded skipped."""
    add_bars(trading_engine, "TSLA")
    add_pick(trading_engine, "TSLA", "sell")
    _trader(fake).on_published(trading_engine, RUN, TRADE_DATE)
    [order] = _orders(trading_engine)
    assert (order.status, order.skip_reason) == ("skipped", "not_held_short_disabled")
    assert fake.posts() == []


def test_unit_trading_short_when_allowed_mirrors_the_rules(
    trading_engine: Engine, fake: FakeAlpaca
) -> None:
    """TS-TRD-024: with allow_short, a sell opens a short with the stop above invalidation."""
    add_bars(trading_engine, "TSLA", step=-0.5, start_price=160.0)
    add_pick(trading_engine, "TSLA", "sell", level=137.0)
    _trader(fake, allow_short=True).on_published(trading_engine, RUN, TRADE_DATE)
    [post] = fake.posts()
    assert post["side"] == "sell"
    assert float(post["stop_loss"]["stop_price"]) > 137.0


def test_unit_trading_caps_and_no_pyramiding(trading_engine: Engine, fake: FakeAlpaca) -> None:
    """TS-TRD-025: 3 new buys a day at most, max open positions, no pyramiding."""
    for rank, sym in enumerate(["AAA", "BBB", "CCC", "DDD"], start=1):
        add_bars(trading_engine, sym)
        add_pick(trading_engine, sym, rank=rank, level=123.0)
    _trader(fake).on_published(trading_engine, RUN, TRADE_DATE)
    reasons = {o.symbol: o.skip_reason for o in _orders(trading_engine)}
    assert reasons["DDD"] == "max_daily_new_positions"
    assert len(fake.posts()) == 3
    # next day a fresh buy on a held ticker is skipped; max_open=3 blocks a new one
    run2 = "01JRUN00000000000000000002"
    add_pick(trading_engine, "AAA", run_id=run2, trade_date=NEXT, level=123.0)
    add_bars(trading_engine, "EEE", end=NEXT)
    add_pick(trading_engine, "EEE", rank=2, run_id=run2, trade_date=NEXT, level=123.0)
    for o in list(fake.orders.values()):
        if o["type"] == "limit":
            fake.fill(o["id"], 130.0)
    _trader(fake, max_open_positions=3).on_published(trading_engine, run2, NEXT)
    day2 = {o.symbol: o.skip_reason for o in _orders(trading_engine) if o.trade_date == NEXT}
    assert day2 == {"AAA": "already_held", "EEE": "max_open_positions"}


def test_unit_trading_drawdown_breaker_blocks_entries_until_reset(
    trading_engine: Engine, fake: FakeAlpaca
) -> None:
    """TS-TRD-026: equity 16% below its peak trips the breaker; only the owner reset clears it."""
    trader = _trader(fake)
    trader.sync(trading_engine, TRADE_DATE)  # peak 100k
    fake.equity = 84_000.0
    add_bars(trading_engine, "AAPL")
    add_pick(trading_engine, "AAPL", level=123.0)
    result = trader.on_published(trading_engine, RUN, TRADE_DATE)
    assert result.breaker_tripped
    assert _orders(trading_engine)[0].skip_reason == "drawdown_breaker"
    fake.equity = 90_000.0
    trader.sync(trading_engine, TRADE_DATE)
    with Session(trading_engine) as s:
        assert trader.breaker(s).tripped  # recovery alone does not reset it
    state = trader.reset_breaker(trading_engine)
    assert not state.tripped
    assert state.peak_equity == 90_000.0


def test_unit_trading_unfilled_entry_is_cancelled_next_run(
    trading_engine: Engine, fake: FakeAlpaca
) -> None:
    """TS-TRD-027: if the open gapped past the limit, the next run cancels the GTC entry."""
    _entry(trading_engine, fake)
    _trader(fake).sync(trading_engine, NEXT)
    [order] = _orders(trading_engine)
    assert (order.status, order.skip_reason) == ("canceled", "gap_limit_not_filled")


def test_unit_trading_sync_is_read_only_when_disabled(
    trading_engine: Engine, fake: FakeAlpaca
) -> None:
    """TS-TRD-028: kill switch: sync reads but sends no cancel or order while disabled."""
    _entry(trading_engine, fake)
    fake.requests.clear()
    _trader(fake, enabled=False).sync(trading_engine, NEXT)
    assert {r.method for r in fake.requests} == {"GET"}
    assert _orders(trading_engine)[0].status == "submitted"


def _filled(engine: Engine, fake: FakeAlpaca) -> PaperTrader:
    trader = _entry(engine, fake)
    fake.fill(fake.by_cid("st-20261210-AAPL-buy-entry")["id"], 130.0)
    fake.positions["AAPL"] = {
        "symbol": "AAPL",
        "qty": "58",
        "side": "long",
        "avg_entry_price": "130",
        "current_price": "131",
    }
    trader.sync(engine, TRADE_DATE)
    return trader


def test_unit_trading_fill_sets_stop_leg_exit_due_and_unrealized(
    trading_engine: Engine, fake: FakeAlpaca
) -> None:
    """TS-TRD-029: a fill records the stop leg, the time-exit session and unrealized P&L."""
    _filled(trading_engine, fake)
    [order] = _orders(trading_engine)
    assert order.status == "filled"
    assert order.stop_alpaca_id is not None
    assert order.exit_due_date == dt.date(2026, 12, 17)  # 5th session after 2026-12-10
    assert order.unrealized_pl == 58.0


def test_unit_trading_stop_fill_closes_with_reason_stop(
    trading_engine: Engine, fake: FakeAlpaca
) -> None:
    """TS-TRD-030: the catastrophic stop leg filling closes the trade (exit_reason stop)."""
    trader = _filled(trading_engine, fake)
    [order] = _orders(trading_engine)
    assert order.stop_alpaca_id is not None
    fake.orders[order.stop_alpaca_id].update(
        status="filled", filled_qty="58", filled_avg_price="120"
    )
    trader.sync(trading_engine, NEXT)
    [order] = _orders(trading_engine)
    assert (order.status, order.exit_reason, order.realized_pl) == ("closed", "stop", -580.0)


def test_unit_trading_daily_close_below_line_exits_invalidated(
    trading_engine: Engine, fake: FakeAlpaca
) -> None:
    """TS-TRD-031: a daily close below the Supertrend line exits at the next open."""
    trader = _filled(trading_engine, fake)
    add_bars(trading_engine, "AAPL", end=NEXT, days=1, last_close=110.0)
    trader.on_published(trading_engine, "01JRUN00000000000000000002", NEXT)
    [order] = _orders(trading_engine)
    assert (order.status, order.exit_reason) == ("closing", "invalidated")
    exit_post = fake.posts()[-1]
    assert (exit_post["side"], exit_post["type"], exit_post["time_in_force"]) == (
        "sell",
        "market",
        "day",
    )
    assert fake.orders[order.stop_alpaca_id or ""]["status"] == "canceled"


def test_unit_trading_sell_pick_on_held_long_exits_sell_signal(
    trading_engine: Engine, fake: FakeAlpaca
) -> None:
    """TS-TRD-032: FR-403: a sell pick on a held long closes it (exit_reason sell_signal)."""
    trader = _filled(trading_engine, fake)
    add_bars(trading_engine, "AAPL", end=NEXT, days=1, last_close=131.0)
    run2 = "01JRUN00000000000000000002"
    add_pick(trading_engine, "AAPL", "sell", run_id=run2, trade_date=NEXT)
    trader.on_published(trading_engine, run2, NEXT)
    orders = {(o.trade_date, o.side): o for o in _orders(trading_engine)}
    assert orders[(TRADE_DATE, "buy")].exit_reason == "sell_signal"
    assert orders[(NEXT, "sell")].skip_reason == "closes_held_long"


def test_unit_trading_time_exit_and_exit_fill_realizes_pnl(
    trading_engine: Engine, fake: FakeAlpaca
) -> None:
    """TS-TRD-033: at max_hold_sessions the run exits (time), even if still a buy; fill closes."""
    trader = _filled(trading_engine, fake)
    due = dt.date(2026, 12, 17)
    add_bars(trading_engine, "AAPL", end=due, days=1, last_close=131.0)
    add_pick(trading_engine, "AAPL", run_id="01JRUN00000000000000000003", trade_date=due)
    trader.on_published(trading_engine, "01JRUN00000000000000000003", due)
    held = next(o for o in _orders(trading_engine) if o.trade_date == TRADE_DATE)
    assert held.exit_reason == "time"
    fake.fill(held.exit_alpaca_id or "", 133.0)
    trader.sync(trading_engine, due)
    held = next(o for o in _orders(trading_engine) if o.trade_date == TRADE_DATE)
    assert (held.status, held.realized_pl) == ("closed", 174.0)


def test_unit_trading_close_all_only_touches_own_orders(
    trading_engine: Engine, fake: FakeAlpaca
) -> None:
    """TS-TRD-034: close --all exits app-opened positions (manual), even while disabled."""
    _filled(trading_engine, fake)
    result = _trader(fake, enabled=False).close_all(trading_engine)
    assert result.exits == 1
    [order] = _orders(trading_engine)
    assert (order.status, order.exit_reason) == ("closing", "manual")
    assert not [r for r in fake.requests if r.url.path.startswith("/v2/positions/")]


def test_unit_trading_api_failure_never_raises(trading_engine: Engine, fake: FakeAlpaca) -> None:
    """TS-TRD-035: an Alpaca outage becomes an error event; the run is not failed."""
    add_bars(trading_engine, "AAPL")
    add_pick(trading_engine, "AAPL", level=123.0)
    fake.fail_post_status = 403
    result = _trader(fake).on_published(trading_engine, RUN, TRADE_DATE)
    assert result.errors == ["AAPL:http_403"]
    assert _orders(trading_engine)[0].status == "rejected"


def test_unit_trading_client_order_id_is_deterministic() -> None:
    """TS-TRD-023: one id per (trade date, ticker, side, role), within Alpaca's 128 chars."""
    cid = client_order_id(TRADE_DATE, "BRK.B", "buy", "entry")
    assert cid == "st-20261210-BRK.B-buy-entry"
    assert len(cid) <= 128
