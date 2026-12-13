# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""SQLite stand-in for runs, picks, outcomes and model reviews (no Postgres)."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import CheckConstraint, Engine, create_engine, event, text
from sqlalchemy.orm import Session

from supertrends.data.models import Base, ModelReview, Outcome, Recommendation, Run
from tests.unit.narrative.test_prompt_provider import _docs

TABLES = (Recommendation, Outcome, ModelReview)
_RUNS = ", ".join(
    f"{c.name} {'TEXT PRIMARY KEY' if c.primary_key else 'JSON' if c.name == 'summary' else 'TEXT'}"
    for c in Run.__table__.columns
)
TRADE_DATE = dt.date(2026, 12, 10)
RUN_ID = "01KC0000000000000000000000"


@pytest.fixture
def review_engine(tmp_path: Path) -> Iterator[Engine]:
    engine = create_engine(
        f"sqlite:///{tmp_path / 'review.db'}", connect_args={"check_same_thread": False}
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
    with engine.begin() as conn:  # hand-made: the Postgres JSONB default does not run on SQLite
        conn.execute(text(f"CREATE TABLE runs ({_RUNS.replace('trigger ', '"trigger" ')})"))
    yield engine
    engine.dispose()


def seed_run(engine: Engine, *, picks: int = 2, run_id: str = RUN_ID) -> list[str]:
    """One published run with `picks` buy recommendations built from fixture evidence."""
    ids = []
    with Session(engine) as s:
        s.add(
            Run(
                id=run_id,
                trade_date=TRADE_DATE,
                state="published",
                trigger="manual",
                config_hash="h" * 16,
                code_version="test",
                published_at=dt.datetime(2026, 12, 10, 21, tzinfo=dt.UTC),
                summary={"tickers_total": 40, "tickers_scored": 38, "tickers_excluded": 2},
            )
        )
        docs = list({d["ticker"]: d for d in _docs()}.values())
        for i in range(picks):
            doc = docs[i]
            rec_id = f"{run_id}-buy-{i + 1}"
            ids.append(rec_id)
            s.add(
                Recommendation(
                    id=rec_id,
                    run_id=run_id,
                    symbol=doc["ticker"],
                    trade_date=TRADE_DATE,
                    side="buy",
                    rank=i + 1,
                    display_score=Decimal(str(doc["display_score"])),
                    confidence=float(doc["confidence"]),
                    band=str(doc["band"]),
                    evidence=doc,
                )
            )
        s.commit()
    return ids
