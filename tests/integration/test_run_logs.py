# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""A run writes structured log lines that carry its run_id and no secret (TS-OPS-030, S9-T03).

The request_id half is TS-API-027 (`tests/unit/test_logging_scrubber.py`). Runs only when
SUPERTRENDS_IT_DATABASE_URL is set.
"""

from __future__ import annotations

import io
import json
import os
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import Engine

from supertrends.data import db
from supertrends.data.providers.fixture import FixtureFundamentals, FixtureProvider, FixtureUniverse
from supertrends.logs import configure_logging
from supertrends.runs.orchestrator import RunDeps, execute_run
from supertrends.scoring.config import load_scoring_config
from supertrends.settings import Settings

URL = os.environ.get("SUPERTRENDS_IT_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="set SUPERTRENDS_IT_DATABASE_URL to run")

ROOT = Path(__file__).resolve().parents[2]
END = date(2026, 11, 13)
TOKEN = "tok-run-log-abcdef-123456"  # noqa: S105  # gitleaks:allow
PROVIDER_KEY = "pk_live_RUNLOG987654321"  # gitleaks:allow
DSN_PASSWORD = "runLogDsnPassw0rd"  # noqa: S105  # gitleaks:allow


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


def test_it_ops_structured_logs_include_run_id_and_no_secret_values(engine: Engine) -> None:
    stream = io.StringIO()
    settings = Settings(
        _env_file=None,
        database_url=f"postgresql+psycopg://svc:{DSN_PASSWORD}@db.internal:5432/st",  # type: ignore[arg-type]
        api_token=TOKEN,  # type: ignore[arg-type]
        massive_api_key=PROVIDER_KEY,  # type: ignore[arg-type]
        log_level="info",
    )
    configure_logging(settings, stream=stream)
    universe = FixtureUniverse(seed=20261114, end_date=END)
    deps = RunDeps(
        market=FixtureProvider(universe),
        fundamentals=FixtureFundamentals(universe),
        config=load_scoring_config(ROOT / "config" / "scoring.yaml"),
        symbols=[f"FX{c}" for c in "ABCDEFGHIJKL"],
    )
    out = execute_run(engine, deps, trade_date=END)
    assert out.status == "published", out.error_detail
    out_text = stream.getvalue()
    records = [json.loads(line) for line in out_text.strip().splitlines()]
    states = [r for r in records if r["event"] == "run_state"]
    assert [r["state"] for r in states] == [
        "ingesting",
        "computing",
        "scoring",
        "selecting",
        "narrating",
    ]
    assert {r["run_id"] for r in states} == {out.run_id}
    for secret in (TOKEN, PROVIDER_KEY, DSN_PASSWORD):
        assert secret not in out_text
