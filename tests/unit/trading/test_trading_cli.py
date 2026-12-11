# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""`supertrends trades` (TS-TRD-050 to TS-TRD-054, FR-1519)."""

from __future__ import annotations

import datetime as dt
import json

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from supertrends.cli import trades as cli
from supertrends.cli.main import app
from supertrends.data.models import PaperOrderEvent
from supertrends.runs.narrator import DISCLAIMER
from supertrends.trading.rules import TradingRules
from supertrends.trading.service import PaperTrader
from tests.unit.trading.conftest import TRADE_DATE, add_bars, add_pick
from tests.unit.trading.fake_alpaca import FakeAlpaca

RUN = "01JRUN00000000000000000000"
runner = CliRunner()


@pytest.fixture
def wired(monkeypatch: pytest.MonkeyPatch, trading_engine: Engine, fake: FakeAlpaca) -> PaperTrader:
    trader = PaperTrader(
        enabled=True,
        client=fake.client(),
        rules=TradingRules(),
        now=lambda: dt.datetime(2026, 12, 10, 21, 0, tzinfo=dt.UTC),
    )
    monkeypatch.setattr(cli, "_engine", lambda: trading_engine)
    monkeypatch.setattr(cli, "_trader", lambda: trader)
    return trader


def test_unit_trades_cli_list_and_status(wired: PaperTrader, trading_engine: Engine) -> None:
    """TS-TRD-050: list prints trades with the paper notice and disclaimer; status the gate."""
    add_bars(trading_engine, "AAPL")
    add_pick(trading_engine, "AAPL", level=123.0)
    wired.on_published(trading_engine, RUN, TRADE_DATE)
    out = runner.invoke(app, ["trades", "list"])
    assert out.exit_code == 0, out.output
    assert "AAPL" in out.output
    assert "submitted" in out.output
    assert DISCLAIMER in out.output
    assert "paper" in out.output.lower()
    as_json = json.loads(runner.invoke(app, ["trades", "list", "--json"]).output)
    assert as_json["total"] == 1
    status = runner.invoke(app, ["trades", "status"])
    assert status.exit_code == 0
    assert "paper trading: off" in status.output  # no env opt-in in the test process
    assert "paper-api.alpaca.markets" in status.output


def test_unit_trades_cli_owner_actions_need_yes(wired: PaperTrader) -> None:
    """TS-TRD-051: close and reset-breaker refuse without --yes; close needs --all."""
    assert runner.invoke(app, ["trades", "close", "--all"]).exit_code == 2
    assert runner.invoke(app, ["trades", "close", "--yes"]).exit_code == 2
    assert runner.invoke(app, ["trades", "reset-breaker"]).exit_code == 2


def test_unit_trades_cli_close_all_and_reset(
    wired: PaperTrader, trading_engine: Engine, fake: FakeAlpaca
) -> None:
    """TS-TRD-052: close --all --yes exits held trades; reset-breaker records the reset."""
    add_bars(trading_engine, "AAPL")
    add_pick(trading_engine, "AAPL", level=123.0)
    wired.on_published(trading_engine, RUN, TRADE_DATE)
    fake.fill(fake.by_cid("st-20261210-AAPL-buy-entry")["id"], 130.0)
    wired.sync(trading_engine, TRADE_DATE)
    out = runner.invoke(app, ["trades", "close", "--all", "--yes"])
    assert out.exit_code == 0, out.output
    assert "closing 1 paper trades" in out.output
    reset = runner.invoke(app, ["trades", "reset-breaker", "--yes"])
    assert reset.exit_code == 0, reset.output
    with Session(trading_engine) as s:
        kinds = s.scalars(select(PaperOrderEvent.kind)).all()
    assert "breaker_reset" in kinds


def test_unit_trades_cli_sync_without_key_exits_3(
    monkeypatch: pytest.MonkeyPatch, trading_engine: Engine
) -> None:
    """TS-TRD-053: sync and close without a key pair exit 3 and make no request."""
    trader = PaperTrader(enabled=True, client=None, rules=TradingRules())
    monkeypatch.setattr(cli, "_engine", lambda: trading_engine)
    monkeypatch.setattr(cli, "_trader", lambda: trader)
    assert runner.invoke(app, ["trades", "sync"]).exit_code == 3
    assert runner.invoke(app, ["trades", "close", "--all", "--yes"]).exit_code == 3
