# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Point-in-time fundamentals reads against real Postgres (TS-SCR-176 to TS-SCR-179, FR-115)."""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import date

import pytest
from alembic import command
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from supertrends.data import db
from supertrends.data.fundamentals_store import (
    load_fundamentals_context,
    load_quarter_rows,
    trading_days_until,
)
from supertrends.data.ingest import ingest
from supertrends.data.providers.fixture import (
    FixtureFundamentals,
    FixtureProvider,
    FixtureUniverse,
)

URL = os.environ.get("SUPERTRENDS_IT_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="set SUPERTRENDS_IT_DATABASE_URL to run")

END = date(2026, 11, 13)
SYMBOLS = ["FXA", "FXH", "FXK", "SPY"]


@pytest.fixture
def engine() -> Iterator[Engine]:
    eng = db.create_db_engine(url=URL)
    config = db.alembic_config()
    with eng.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "base")
    db.migrate(eng)
    universe = FixtureUniverse(seed=20261114, end_date=END)
    ingest(eng, FixtureProvider(universe), FixtureFundamentals(universe), SYMBOLS, as_of=END)
    yield eng
    with eng.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "base")
    eng.dispose()


def test_it_scr_176_etf_context_is_flagged_and_stock_has_inputs(engine: Engine) -> None:
    with Session(engine) as session:
        ctx = load_fundamentals_context(session, SYMBOLS, END)
    assert ctx["FXK"].fundamentals == {"etf": True}
    stock = ctx["FXA"].fundamentals
    assert stock is not None
    assert stock["age_days"] <= 120
    assert stock["valuation_basis"] in ("trailing_pe", "ev_sales")


def test_it_scr_177_as_of_before_known_at_does_not_see_the_row(engine: Engine) -> None:
    with Session(engine) as session:
        first = session.execute(
            text("SELECT min(known_at) FROM fundamentals WHERE symbol='FXA'")
        ).scalar_one()
        day = first.date()
        before = load_quarter_rows(session, ["FXA"], date.fromordinal(day.toordinal() - 1))
        on_day = load_quarter_rows(session, ["FXA"], day)
    assert before["FXA"] == []
    assert len(on_day["FXA"]) == 1


def test_it_scr_178_days_to_earnings_counts_trading_days(engine: Engine) -> None:
    with Session(engine) as session:
        ctx = load_fundamentals_context(session, SYMBOLS, END)
        nxt = session.execute(
            text("SELECT min(date) FROM earnings_calendar WHERE symbol='FXH' AND date >= :d"),
            {"d": END},
        ).scalar_one()
    assert ctx["FXH"].days_to_earnings == trading_days_until(END, nxt)
    assert ctx["FXK"].days_to_earnings is None or ctx["FXK"].days_to_earnings >= 0


def test_it_scr_178_trading_days_until_skips_weekends() -> None:
    assert trading_days_until(date(2026, 11, 13), date(2026, 11, 16)) == 1  # Fri to Mon
    assert trading_days_until(date(2026, 11, 13), date(2026, 11, 13)) == 0
