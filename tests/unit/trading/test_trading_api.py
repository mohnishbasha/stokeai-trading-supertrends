# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Paper-trade API and run hook (TS-TRD-040 to TS-TRD-049, FR-1517 and FR-1518, ADR-136)."""

from __future__ import annotations

import datetime as dt
from typing import Any

from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from supertrends.api import deps
from supertrends.api.app import create_app
from supertrends.api.schemas.trades import PAPER_NOTICE
from supertrends.data.models import Outcome, PaperOrder, PaperOrderEvent
from supertrends.runs import orchestrator
from supertrends.runs.narrator import DISCLAIMER
from supertrends.settings import Settings
from supertrends.trading.service import PaperTrader
from tests.unit.trading.conftest import TRADE_DATE, add_pick

RUN = "01JRUN00000000000000000000"
AT = dt.datetime(2026, 12, 10, 21, 0, tzinfo=dt.UTC)


def _client(engine: Engine, **settings: Any) -> TestClient:
    app = create_app(settings=Settings(api_token="t", **settings))  # type: ignore[arg-type]  # noqa: S106
    app.dependency_overrides[deps.get_engine] = lambda: engine
    return TestClient(app, base_url="http://localhost")


def _order(engine: Engine, symbol: str, **kw: Any) -> None:
    base: dict[str, Any] = {
        "run_id": RUN,
        "trade_date": TRADE_DATE,
        "symbol": symbol,
        "side": "buy",
        "notional_usd": 1000.0,
        "shares": 10,
        "client_order_id": f"st-{TRADE_DATE:%Y%m%d}-{symbol}-buy-entry",
        "status": "filled",
        "created_at": AT,
        "updated_at": AT,
    }
    base.update(kw)
    with Session(engine) as s:
        s.add(PaperOrder(**base))
        s.commit()


def test_unit_trades_api_lists_with_filters_and_disclaimer(trading_engine: Engine) -> None:
    """TS-TRD-040: list filters by run date, status, and symbol; disclaimer and paper notice."""
    _order(trading_engine, "AAPL")
    _order(trading_engine, "MSFT", status="skipped", skip_reason="max_daily_new_positions")
    _order(
        trading_engine,
        "NVDA",
        trade_date=dt.date(2026, 12, 9),
        client_order_id="st-20261209-NVDA-buy-entry",
    )
    client = _client(trading_engine)
    body = client.get("/api/v1/trades").json()
    assert body["total"] == 3
    assert body["disclaimer"] == DISCLAIMER
    assert body["paper_notice"] == PAPER_NOTICE
    assert [i["symbol"] for i in body["items"]] == ["AAPL", "MSFT", "NVDA"]
    assert body["items"][0]["client_ref"] == "st-20261210-AAPL-buy-entry"
    dated = client.get("/api/v1/trades", params={"run_date": "2026-12-09"}).json()
    assert [i["symbol"] for i in dated["items"]] == ["NVDA"]
    skipped = client.get("/api/v1/trades", params={"status": "skipped"}).json()
    assert skipped["items"][0]["skip_reason"] == "max_daily_new_positions"
    assert client.get("/api/v1/trades", params={"symbol": "MSFT"}).json()["total"] == 1
    page = client.get("/api/v1/trades", params={"limit": 1, "offset": 1}).json()
    assert [i["symbol"] for i in page["items"]] == ["MSFT"]


def test_unit_trades_api_rejects_unknown_and_bad_query(trading_engine: Engine) -> None:
    """TS-TRD-041: unknown query parameters, bad status, and bad symbols are 422."""
    client = _client(trading_engine)
    assert client.get("/api/v1/trades", params={"key_id": "x"}).status_code == 422
    assert client.get("/api/v1/trades", params={"status": "open"}).status_code == 422
    assert client.get("/api/v1/trades", params={"symbol": "aapl;"}).status_code == 422
    assert client.get("/api/v1/trading/status", params={"x": "1"}).status_code == 422


def test_unit_trades_api_has_no_write_route(trading_engine: Engine) -> None:
    """TS-TRD-042: no endpoint places, closes, or accepts a key; writes are refused.

    The route table has GET only for the trading paths. Over HTTP a write gets 405, or 404 when a
    built UI bundle is mounted and answers first; either way nothing is written.
    """
    client = _client(trading_engine)
    paths = ("/api/v1/trades", "/api/v1/trading/status", "/api/v1/trades/summary")
    methods = {
        m
        for r in getattr(client.app, "routes", [])
        if getattr(r, "path", "") in paths
        for m in getattr(r, "methods", set())
    }
    assert methods <= {"GET", "HEAD"}
    for url in paths:
        assert client.post(url, json={"key": "x"}).status_code in (404, 405)
        assert client.delete(url).status_code in (404, 405)


def test_unit_trades_summary_stats_exits_and_track_record(trading_engine: Engine) -> None:
    """TS-TRD-043: realized and unrealized P&L, win rate, expectancy, n, small sample, exits."""
    for i, (pl, reason) in enumerate([(100.0, "time"), (-50.0, "stop"), (30.0, "invalidated")]):
        _order(
            trading_engine,
            f"T{i}",
            status="closed",
            realized_pl=pl,
            exit_reason=reason,
            exit_at=AT + dt.timedelta(days=i),
        )
    _order(trading_engine, "OPEN", unrealized_pl=12.5)
    rec = add_pick(trading_engine, "AAPL")
    with trading_engine.begin() as conn:
        conn.execute(
            text("INSERT INTO runs VALUES (:id, '2026-12-10 21:00:00', NULL)"), {"id": RUN}
        )
    with Session(trading_engine) as s:
        s.add(
            Outcome(
                recommendation_id=rec,
                horizon_days=5,
                exit_date=dt.date(2026, 12, 17),
                pick_return=0.02,
                benchmark_return=0.01,
                excess_return=0.01,
            )
        )
        s.commit()
    body = _client(trading_engine).get("/api/v1/trades/summary").json()
    stats = body["stats"]
    assert stats["n"] == 3
    assert stats["small_sample"] is True
    assert stats["realized_pl"] == 80.0
    assert abs(stats["win_rate"] - 2 / 3) < 1e-9
    assert stats["avg_win"] == 65.0
    assert stats["avg_loss"] == -50.0
    assert stats["expectancy"] == 26.67
    assert stats["max_drawdown"] == 50.0
    assert body["unrealized_pl"] == 12.5
    assert body["open_positions"] == 1
    assert body["exits_by_reason"] == {
        "invalidated": 1,
        "stop": 1,
        "sell_signal": 0,
        "time": 1,
        "manual": 0,
    }
    assert body["track_record"] == {
        "horizon_days": 5,
        "n": 1,
        "hit_rate": 1.0,
        "small_sample": True,
    }
    assert body["disclaimer"] == DISCLAIMER


def test_unit_trading_status_gate_rules_breaker_never_leaks_key(trading_engine: Engine) -> None:
    """TS-TRD-044: status reports off, key_missing, on; rules; breaker; the key never appears."""
    client = _client(trading_engine)
    off = client.get("/api/v1/trading/status").json()
    assert off["gate"] == "off"
    assert off["paper_only"] is True
    assert off["base_url"] == "https://paper-api.alpaca.markets"
    assert off["rules"]["max_hold_sessions"] == 5
    assert off["breaker"]["tripped"] is False
    assert off["breaker"]["limit_pct"] == 15.0
    missing = _client(trading_engine, trading_enabled=True).get("/api/v1/trading/status")
    assert missing.json()["gate"] == "key_missing"
    with Session(trading_engine) as s:
        for kind, detail in (
            ("equity", {"equity": 100000.0}),
            ("equity", {"equity": 80000.0}),
            ("breaker_tripped", {"drawdown_pct": 20.0}),
            ("error", {"reason": "TradingRequestError"}),
        ):
            s.add(PaperOrderEvent(kind=kind, at=AT, detail=detail))
        s.commit()
    on = _client(
        trading_engine,
        trading_enabled=True,
        alpaca_trading_key_id=SecretStr("PKPAPERKEYID"),
        alpaca_trading_secret_key=SecretStr("paper-secret-zz9"),
    ).get("/api/v1/trading/status")
    body = on.json()
    assert body["gate"] == "on"
    assert body["key_configured"] is True
    assert body["breaker"]["tripped"] is True
    assert body["breaker"]["drawdown_pct"] == 20.0
    assert body["last_error"] == "TradingRequestError"
    assert "PKPAPERKEYID" not in on.text
    assert "paper-secret-zz9" not in on.text


class _Boom(PaperTrader):
    def on_published(self, *_: Any, **__: Any) -> Any:
        msg = "boom"
        raise RuntimeError(msg)


def test_unit_trading_run_hook_never_fails_the_run(trading_engine: Engine) -> None:
    """TS-TRD-045: the post-publish hook swallows any trading failure (FR-1504)."""
    from supertrends.trading.rules import TradingRules  # noqa: PLC0415

    called: list[str] = []

    class _Spy(PaperTrader):
        def on_published(self, engine: Engine, run_id: str, trade_date: dt.date) -> Any:
            called.append(run_id)

    def _deps(trader: PaperTrader | None) -> orchestrator.RunDeps:
        return orchestrator.RunDeps(
            market=None,  # type: ignore[arg-type]
            fundamentals=None,
            config=None,  # type: ignore[arg-type]
            paper_trader=trader,
        )

    rules = TradingRules()
    orchestrator._paper_trade(trading_engine, _deps(None), RUN, TRADE_DATE)
    orchestrator._paper_trade(
        trading_engine, _deps(_Spy(enabled=True, client=None, rules=rules)), RUN, TRADE_DATE
    )
    assert called == [RUN]
    orchestrator._paper_trade(
        trading_engine, _deps(_Boom(enabled=True, client=None, rules=rules)), RUN, TRADE_DATE
    )
