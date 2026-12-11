# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Migration 0004 against real Postgres (TS-TRD-080, FR-1505, FR-1516, ADR-136).

Runs only when SUPERTRENDS_IT_DATABASE_URL is set. The fixture downgrades to base and upgrades
to head, so the paper tables come from the migration, not from the models.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from alembic import command
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from supertrends.data import db

URL = os.environ.get("SUPERTRENDS_IT_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="set SUPERTRENDS_IT_DATABASE_URL to run")

HASH = "sha256:" + "b" * 64
RUN_ID = "0" * 25 + "9"


def _downgrade(engine: Engine, target: str) -> None:
    config = db.alembic_config()
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, target)


@pytest.fixture
def engine() -> Iterator[Engine]:
    eng = db.create_db_engine(url=URL)
    _downgrade(eng, "base")
    db.migrate(eng)
    yield eng
    _downgrade(eng, "base")
    eng.dispose()


def _seed_order(connection: Connection, client_order_id: str = "st-20261113-AAPL-buy-entry") -> int:
    connection.execute(
        text(
            "INSERT INTO config_versions (hash, version, document) VALUES (:h, 1, '{}') "
            "ON CONFLICT DO NOTHING"
        ),
        {"h": HASH},
    )
    connection.execute(
        text(
            "INSERT INTO runs (id, trade_date, state, trigger, config_hash, code_version, "
            "published_at) VALUES (:id, '2026-11-13', 'published', 'cli', :h, 'test', now()) "
            "ON CONFLICT DO NOTHING"
        ),
        {"id": RUN_ID, "h": HASH},
    )
    row = connection.execute(
        text(
            "INSERT INTO paper_orders (run_id, trade_date, symbol, side, notional_usd, "
            "client_order_id, status) VALUES (:run, '2026-11-13', 'AAPL', 'buy', 1000, :cid, "
            "'pending') RETURNING id"
        ),
        {"run": RUN_ID, "cid": client_order_id},
    ).scalar_one()
    return int(row)


def test_it_paper_orders_unique_client_order_id_and_date_symbol_side(engine: Engine) -> None:
    """TS-TRD-080: one order per client id and per (trade date, symbol, side)."""
    with engine.begin() as connection:
        _seed_order(connection)
    with (
        pytest.raises(IntegrityError, match="uq_paper_orders_date_symbol_side"),
        engine.begin() as connection,
    ):
        _seed_order(connection, "st-20261113-AAPL-buy-other")
    with (
        pytest.raises(IntegrityError, match="uq_paper_orders_client_order_id"),
        engine.begin() as connection,
    ):
        connection.execute(
            text(
                "INSERT INTO paper_orders (run_id, trade_date, symbol, side, notional_usd, "
                "client_order_id, status) VALUES (:run, '2026-11-14', 'AAPL', 'buy', 1000, "
                "'st-20261113-AAPL-buy-entry', 'pending')"
            ),
            {"run": RUN_ID},
        )


def test_it_paper_orders_status_and_exit_reason_are_checked(engine: Engine) -> None:
    """TS-TRD-080: an unknown status or exit reason is refused by the database."""
    with engine.begin() as connection:
        order_id = _seed_order(connection)
    for sql in (
        "UPDATE paper_orders SET status = 'live' WHERE id = :id",
        "UPDATE paper_orders SET exit_reason = 'hunch' WHERE id = :id",
    ):
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.execute(text(sql), {"id": order_id})
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE paper_orders SET status = 'closed', exit_reason = 'time' WHERE id = :id"),
            {"id": order_id},
        )


def test_it_paper_order_events_are_append_only(engine: Engine) -> None:
    """TS-TRD-080: the audit trail rejects UPDATE and DELETE (FR-1516)."""
    with engine.begin() as connection:
        order_id = _seed_order(connection)
        connection.execute(
            text("INSERT INTO paper_order_events (paper_order_id, kind) VALUES (:id, 'intent')"),
            {"id": order_id},
        )
    for sql in ("UPDATE paper_order_events SET kind = 'fill'", "DELETE FROM paper_order_events"):
        with pytest.raises(DBAPIError) as caught, engine.begin() as connection:
            connection.execute(text(sql))
        assert getattr(caught.value.orig, "sqlstate", None) == "P0001"
        assert "paper_order_events" in str(caught.value.orig)


def test_it_migration_0004_downgrades_to_0003_and_back(engine: Engine) -> None:
    """TS-TRD-080: expand-only; downgrade to 0003 drops only the two paper tables."""
    _downgrade(engine, "0003")
    with engine.connect() as connection:
        names = set(
            connection.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = current_schema()")
            ).scalars()
        )
    assert "paper_orders" not in names
    assert "paper_order_events" not in names
    assert {"runs", "recommendations"} <= names
    db.migrate(engine)
