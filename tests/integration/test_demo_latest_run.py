# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""The demo latest run holds every demo-matrix case by construction (TS-DEP-036, TS-DEP-650;
S9, GATE_DEBT GD-021, GD-025, GD-026).

`supertrends demo seed --days 1` against real Postgres with the demo watchlist, the fixture
providers and the in-process LLM mock (forced failure for DAB). The fixture values depend only on
the seed and the session index counted back from the end date, so the latest run is the same as
the last day of the 60-day replay `make demo` runs. Runs only when SUPERTRENDS_IT_DATABASE_URL is
set.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from alembic import command
from sqlalchemy import Engine
from typer.testing import CliRunner

from supertrends.cli.main import app
from supertrends.data import db
from supertrends.data.models import FactorScore, Narrative, Recommendation, Run, TickerScore
from supertrends.narrative.mock_server import MOCK_MODEL, make_server
from supertrends.runs.reads import PgStore
from supertrends.scoring.config import load_scoring_config

URL = os.environ.get("SUPERTRENDS_IT_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="set SUPERTRENDS_IT_DATABASE_URL to run")

END_DATE = "2026-12-01"
FORCED_FAILURE = "DAB"


def _downgrade(engine: Engine) -> None:
    config = db.alembic_config()
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "base")


@pytest.fixture
def engine() -> Iterator[Engine]:
    eng = db.create_db_engine(url=URL)
    _downgrade(eng)
    db.migrate(eng)
    yield eng
    _downgrade(eng)
    eng.dispose()


@pytest.fixture
def llm_mock() -> Iterator[str]:
    server = make_server("127.0.0.1", 0, [FORCED_FAILURE])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/v1"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def seeded(engine: Engine, llm_mock: str, monkeypatch: pytest.MonkeyPatch) -> str:
    env = {
        "SUPERTRENDS_DATABASE_URL": URL,
        "SUPERTRENDS_DEMO": "1",
        "SUPERTRENDS_MARKET_PROVIDER": "fixture",
        "SUPERTRENDS_FUNDAMENTALS_PROVIDER": "fixture",
        "SUPERTRENDS_WATCHLIST_SEED": "config/watchlist.demo.yaml",
        "SUPERTRENDS_FIXTURE_END_DATE": END_DATE,
        "SUPERTRENDS_NARRATIVE_PROVIDER": "openai_compatible",
        "SUPERTRENDS_LLM_BASE_URL": llm_mock,
        "SUPERTRENDS_LLM_MODEL": MOCK_MODEL,
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    result = CliRunner().invoke(app, ["demo", "seed", "--days", "1"])
    assert result.exit_code == 0, result.output
    with engine.connect() as conn:
        run_id = conn.scalar(sa.select(Run.id).where(Run.state == "published"))
    assert run_id is not None
    return str(run_id)


def _rows(engine: Engine, stmt: Any) -> list[Any]:
    with engine.connect() as conn:
        return list(conn.execute(stmt))


def test_it_demo_latest_run_has_3_buys_2_sells_by_construction(engine: Engine, seeded: str) -> None:
    """TS-DEP-036: exactly 3 buys and 2 sells, one buy inside the earnings window (event_risk)."""
    picks = _rows(
        engine,
        sa.select(Recommendation.symbol, Recommendation.side).where(
            Recommendation.run_id == seeded
        ),
    )
    buys = sorted(s for s, side in picks if side == "buy")
    sells = sorted(s for s, side in picks if side == "sell")
    assert buys == ["DBA", "DEH", "DMF"]
    assert sells == ["DAB", "DFJ"]
    flags = dict(
        _rows(
            engine,
            sa.select(TickerScore.symbol, TickerScore.flags).where(TickerScore.run_id == seeded),
        )
    )
    assert "event_risk" in flags["DEH"]


def test_it_demo_latest_run_holds_every_matrix_case(engine: Engine, seeded: str) -> None:
    """TS-DEP-650: one ticker per regime, a fresh flip, a divergence, a Fibonacci hold, a
    breakout and one excluded ticker in the latest run."""
    scores = _rows(
        engine,
        sa.select(
            TickerScore.symbol,
            TickerScore.status,
            TickerScore.regime,
            TickerScore.bars_since_flip,
            TickerScore.exclusion_reason,
        ).where(TickerScore.run_id == seeded),
    )
    assert {r.regime for r in scores if r.status == "scored"} >= {
        "trending",
        "ranging",
        "transitional",
    }
    assert any(r.bars_since_flip is not None and r.bars_since_flip <= 5 for r in scores)
    assert [(r.symbol, r.exclusion_reason) for r in scores if r.status == "excluded"] == [
        ("FXZ", "no_data")
    ]
    reasons: dict[str, list[str]] = {}
    for factor_id, evidence in _rows(
        engine,
        sa.select(FactorScore.factor_id, FactorScore.evidence).where(FactorScore.run_id == seeded),
    ):
        items = evidence.get("items") or []
        reasons.setdefault(factor_id, []).extend(str(i.get("reason") or "") for i in items)
    assert any("divergence:" in r for r in reasons["divergence"])
    assert any("retracement at" in r and "and holding" in r for r in reasons["fibonacci"])
    assert any(r.startswith("Close broke above resistance") for r in reasons["levels"])


def test_it_demo_llm_mock_gives_llm_narratives_and_one_forced_template_fallback(
    engine: Engine, seeded: str
) -> None:
    """TS-NAR-650: the mock writes accepted LLM narratives; DAB gets HTTP 500 twice and falls
    back to the template with no model named (demo matrix narrative row)."""
    rows = _rows(
        engine,
        sa.select(Recommendation.symbol, Narrative.source, Narrative.model, Narrative.attempts)
        .join(Narrative, Narrative.recommendation_id == Recommendation.id)
        .where(Recommendation.run_id == seeded),
    )
    by_symbol = {r.symbol: r for r in rows}
    assert len(by_symbol) == 5
    fallback = by_symbol.pop(FORCED_FAILURE)
    assert (fallback.source, fallback.model, fallback.attempts) == ("template", None, 2)
    assert {(r.source, r.model) for r in by_symbol.values()} == {("llm", MOCK_MODEL)}


def test_it_demo_read_store_gives_names_earnings_relative_volume_and_data_quality(
    engine: Engine, seeded: str
) -> None:
    """TS-API-650, TS-API-651 over Postgres (GD-024): `PgStore` fills the new pick and ranking
    fields from the stored run."""
    store = PgStore(engine, load_scoring_config(Path("config/scoring.yaml")))
    extras = store.pick_extras(seeded, ["DEH", "DBA"], [])
    assert extras.names["DEH"] == "Demo Earnings Co"
    assert extras.days_to_earnings["DEH"] <= 5
    assert extras.earnings_date["DEH"] > date.fromisoformat(END_DATE)
    assert "DBA" not in extras.days_to_earnings or extras.days_to_earnings["DBA"] > 5
    page = store.rankings(seeded, 200, 0, None)
    assert page is not None
    rows = {r.ticker: r for r in page.rows}
    assert rows["DMF"].name == "Demo Breakout Inc"
    assert rows["DMF"].rel_volume is not None
    assert rows["DMF"].rel_volume > 2
    assert all(r.data_quality for r in page.rows)
