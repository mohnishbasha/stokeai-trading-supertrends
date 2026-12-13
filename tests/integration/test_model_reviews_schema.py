# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Migration 0006 against real Postgres (TS-REV-050, FR-1529, ADR-138).

Runs only when SUPERTRENDS_IT_DATABASE_URL is set. The fixture downgrades to base and upgrades
to head, so `model_reviews` comes from the migration, not from the models.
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

HASH = "sha256:" + "c" * 64
RUN_ID = "0" * 25 + "8"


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


def _seed(connection: Connection, kind: str = "run", status: str = "accepted") -> None:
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
            "published_at) VALUES (:id, '2026-12-10', 'published', 'cli', :h, 'test', now()) "
            "ON CONFLICT DO NOTHING"
        ),
        {"id": RUN_ID, "h": HASH},
    )
    connection.execute(
        text(
            "INSERT INTO model_reviews (kind, run_id, status, model, prompt_version, body) "
            "VALUES (:kind, :run, :status, 'qwen-test', 'review-v1', "
            '\'{"summary": "ok"}\'::jsonb)'
        ),
        {"kind": kind, "run": RUN_ID, "status": status},
    )


def test_it_model_reviews_defaults_and_checks(engine: Engine) -> None:
    """TS-REV-050: defaults fill in; an unknown kind or status is refused."""
    with engine.begin() as connection:
        _seed(connection)
        row = connection.execute(
            text("SELECT rejection_reasons, created_at FROM model_reviews")
        ).one()
    assert row.rejection_reasons == []
    assert row.created_at is not None
    for kind, status in (("orders", "accepted"), ("pick", "applied")):
        with pytest.raises(IntegrityError), engine.begin() as connection:
            _seed(connection, kind=kind, status=status)


def test_it_model_reviews_are_append_only(engine: Engine) -> None:
    """TS-REV-050: reviews reject UPDATE and DELETE, like the other audit tables."""
    with engine.begin() as connection:
        _seed(connection)
    for sql in ("UPDATE model_reviews SET status = 'rejected'", "DELETE FROM model_reviews"):
        with pytest.raises(DBAPIError, match="append-only"), engine.begin() as connection:
            connection.execute(text(sql))
