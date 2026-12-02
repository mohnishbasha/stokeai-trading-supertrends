# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""`GET /api/v1/tickers/{symbol}/history` against real Postgres (TS-API-915, FR-804).

Runs only when SUPERTRENDS_IT_DATABASE_URL is set. A superseded run of the first day carries a
different score and a pick that must never be served.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import sessionmaker

from supertrends.api.app import create_app
from supertrends.data import db
from supertrends.data.models import Outcome, Recommendation, Run, Ticker, TickerScore
from supertrends.runs.narrator import DISCLAIMER
from supertrends.runs.repo import ensure_config_version
from supertrends.scoring.config import load_scoring_config
from supertrends.settings import Settings

URL = os.environ.get("SUPERTRENDS_IT_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="set SUPERTRENDS_IT_DATABASE_URL to run")

CONFIG = Path(__file__).resolve().parents[2] / "config" / "scoring.yaml"
START = date(2026, 3, 2)
DAYS = 5
HISTORY = "/api/v1/tickers/ORCL/history"


def _ulid(prefix: str, n: int) -> str:
    return f"{prefix}{n:021d}"


def _downgrade(engine: Engine) -> None:
    config = db.alembic_config()
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "base")


def _score(run_id: str, symbol: str, score: float | None) -> TickerScore:
    if score is None:
        return TickerScore(
            run_id=run_id,
            symbol=symbol,
            status="excluded",
            exclusion_reason="stale",
            data_quality="stale",
        )
    return TickerScore(
        run_id=run_id,
        symbol=symbol,
        status="scored",
        data_quality="ok",
        composite=50.0,
        display_score=score,
        band="Buy",
        confidence=71.0,
        regime="trending",
    )


def _seed(engine: Engine) -> None:
    with sessionmaker(bind=engine, expire_on_commit=False)() as s, s.begin():
        digest = ensure_config_version(s, load_scoring_config(CONFIG))
        for sym in ("ORCL", "NVDA"):
            s.add(Ticker(symbol=sym, name=sym))
        s.flush()
        published = datetime(2026, 3, 2, 22, tzinfo=UTC)
        # first day: an old published run, later superseded by the current one
        old_id = _ulid("01JCQ", 0)
        for i in range(DAYS):
            run_id = _ulid("01JCR", i)
            day = START + timedelta(days=i)
            if i == 0:
                s.add(
                    Run(
                        id=old_id,
                        trade_date=day,
                        state="published",
                        trigger="schedule",
                        config_hash=digest,
                        code_version="t",
                        published_at=published,
                        summary={},
                    )
                )
                s.flush()
            s.add(
                Run(
                    id=run_id,
                    trade_date=day,
                    state="narrating" if i == 0 else "published",
                    trigger="schedule",
                    config_hash=digest,
                    code_version="t",
                    published_at=None if i == 0 else published + timedelta(days=i),
                    summary={},
                )
            )
            s.flush()
            if i == 0:
                s.execute(
                    Run.__table__.update().where(Run.id == old_id).values(superseded_by=run_id)
                )
                s.execute(
                    Run.__table__.update()
                    .where(Run.id == run_id)
                    .values(state="published", published_at=published + timedelta(hours=1))
                )
                s.add(_score(old_id, "ORCL", 11.1))
                s.add(
                    Recommendation(
                        id=_ulid("01JCO", 0),
                        run_id=old_id,
                        symbol="ORCL",
                        trade_date=day,
                        side="buy",
                        rank=1,
                        display_score=11.1,
                        confidence=60.0,
                        band="Buy",
                        evidence={},
                    )
                )
            s.add(_score(run_id, "ORCL", None if i == 2 else 60.0 + i))
            s.add(_score(run_id, "NVDA", 90.0))
            s.flush()
        rec_id = _ulid("01JCP", 1)
        s.add(
            Recommendation(
                id=rec_id,
                run_id=_ulid("01JCR", 1),
                symbol="ORCL",
                trade_date=START + timedelta(days=1),
                side="buy",
                rank=2,
                display_score=61.0,
                confidence=60.0,
                band="Buy",
                entry_price=100.5,
                evidence={},
            )
        )
        s.flush()
        s.add(
            Outcome(
                recommendation_id=rec_id,
                horizon_days=1,
                exit_date=START + timedelta(days=2),
                pick_return=0.02,
                benchmark_return=0.01,
                excess_return=0.01,
            )
        )


@pytest.fixture
def client() -> Iterator[TestClient]:
    engine = db.create_db_engine(url=URL)
    _downgrade(engine)
    db.migrate(engine)
    _seed(engine)
    app = create_app(settings=Settings(scoring_config=str(CONFIG)))  # type: ignore[arg-type]
    app.state.engine = engine
    yield TestClient(app, base_url="http://localhost")
    _downgrade(engine)
    engine.dispose()


def test_it_api_ticker_history_excludes_superseded_runs_and_reports_outcomes(
    client: TestClient,
) -> None:
    r = client.get(HISTORY)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["disclaimer"] == DISCLAIMER
    scores = body["scores"]
    assert [s["date"] for s in scores] == [
        (START + timedelta(days=i)).isoformat() for i in range(DAYS - 1, -1, -1)
    ]
    first = scores[-1]
    assert first["run_id"] == _ulid("01JCR", 0)
    assert first["display_score"] == 60.0  # never the superseded run's 11.1
    excluded = scores[2]
    assert excluded["status"] == "excluded"
    assert excluded["display_score"] is None
    assert scores[0]["confidence"] == 71
    # the superseded run's pick is never served; the current run's pick carries its outcomes
    assert [p["recommendation_id"] for p in body["picks"]] == [_ulid("01JCP", 1)]
    pick = body["picks"][0]
    assert pick["entry_price"] == 100.5
    assert pick["outcomes"]["1"] == {"pick_pct": 2.0, "benchmark_pct": 1.0, "excess_pct": 1.0}
    assert pick["outcomes"]["5"] is None
    assert pick["outcomes"]["20"] is None


def test_it_api_ticker_history_limit_and_date_bounds(client: TestClient) -> None:
    two = client.get(HISTORY, params={"limit": 2}).json()["scores"]
    assert len(two) == 2
    day = (START + timedelta(days=1)).isoformat()
    one = client.get(HISTORY, params={"from": day, "to": day}).json()
    assert [s["date"] for s in one["scores"]] == [day]
    assert len(one["picks"]) == 1
    assert client.get("/api/v1/tickers/ZZZZ/history").status_code == 404
