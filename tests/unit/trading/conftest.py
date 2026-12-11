# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""SQLite stand-in for the paper trading tables plus picks and daily bars (no Postgres)."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import CheckConstraint, Engine, create_engine, event, text
from sqlalchemy.orm import Session

from supertrends.data.models import (
    BarDaily,
    Base,
    Outcome,
    PaperOrder,
    PaperOrderEvent,
    Recommendation,
)
from tests.unit.trading.fake_alpaca import FakeAlpaca

TABLES = (BarDaily, Recommendation, Outcome, PaperOrder, PaperOrderEvent)
TRADE_DATE = dt.date(2026, 12, 10)


@pytest.fixture
def trading_engine(tmp_path: Path) -> Iterator[Engine]:
    engine = create_engine(
        f"sqlite:///{tmp_path / 'trading.db'}", connect_args={"check_same_thread": False}
    )

    @event.listens_for(engine, "connect")
    def _now(dbapi_connection: Any, _record: object) -> None:
        dbapi_connection.create_function("now", 0, lambda: "2026-12-10 21:00:00")

    tables = [m.__table__ for m in TABLES]
    saved = {t: set(t.constraints) for t in tables}
    for table in tables:
        for constraint in [c for c in table.constraints if isinstance(c, CheckConstraint)]:
            table.constraints.discard(constraint)
    try:
        Base.metadata.create_all(engine, tables=tables)
    finally:
        for table, constraints in saved.items():
            table.constraints.update(constraints)
    with engine.begin() as conn:  # the columns the track-record comparison reads
        conn.execute(
            text(
                "CREATE TABLE runs (id TEXT PRIMARY KEY, published_at TIMESTAMP,"
                " superseded_by TEXT)"
            )
        )
    yield engine
    engine.dispose()


@pytest.fixture
def fake() -> FakeAlpaca:
    return FakeAlpaca()


def add_bars(
    engine: Engine,
    symbol: str,
    end: dt.date = TRADE_DATE,
    *,
    days: int = 60,
    start_price: float = 100.0,
    step: float = 0.5,
    last_close: float | None = None,
) -> None:
    """A steady uptrend (Supertrend direction +1) ending on `end`; `last_close` overrides."""
    with Session(engine) as s:
        for i in range(days):
            day = end - dt.timedelta(days=days - 1 - i)
            close = start_price + step * i
            if last_close is not None and i == days - 1:
                close = last_close
            s.add(
                BarDaily(
                    symbol=symbol,
                    date=day,
                    open=close,
                    high=close + 1.0,
                    low=close - 1.0,
                    close=close,
                    volume=1_000_000,
                    provider="fixture",
                )
            )
        s.commit()


def add_pick(
    engine: Engine,
    symbol: str,
    side: str = "buy",
    *,
    rank: int = 1,
    run_id: str = "01JRUN00000000000000000000",
    trade_date: dt.date = TRADE_DATE,
    level: float | None = 120.0,
) -> str:
    rec_id = f"01J{symbol:0<6}{rank:02d}{side[0]}{trade_date:%Y%m%d}".ljust(26, "0")[:26]
    evidence: dict[str, Any] = {"invalidation": {"level": level, "rule": "close below line"}}
    with Session(engine) as s:
        s.add(
            Recommendation(
                id=rec_id,
                run_id=run_id,
                symbol=symbol,
                trade_date=trade_date,
                side=side,
                rank=rank,
                display_score=80,
                confidence=70.0,
                band="High",
                evidence=evidence,
            )
        )
        s.commit()
    return rec_id
