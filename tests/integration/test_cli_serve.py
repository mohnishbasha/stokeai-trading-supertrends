# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""`supertrends ingest` and `supertrends serve` against real Postgres (TS-CLI-011, TS-CLI-023).

Runs only when SUPERTRENDS_IT_DATABASE_URL is set.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import Engine, text
from typer.testing import CliRunner

from supertrends.cli.main import app
from supertrends.data import db
from supertrends.data.providers.fixture import DAILY_SESSIONS

URL = os.environ.get("SUPERTRENDS_IT_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="set SUPERTRENDS_IT_DATABASE_URL to run")
END = date(2026, 11, 13)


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


def _env() -> dict[str, str]:
    return {
        **os.environ,
        "SUPERTRENDS_DATABASE_URL": URL,
        "SUPERTRENDS_MARKET_PROVIDER": "fixture",
        "SUPERTRENDS_FUNDAMENTALS_PROVIDER": "fixture",
        "SUPERTRENDS_FIXTURE_END_DATE": END.isoformat(),
    }


def test_it_cli_ingest_fixture_provider_fills_database(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TS-CLI-011: `supertrends ingest` with the fixture provider fills the database."""
    for key, value in _env().items():
        monkeypatch.setenv(key, value)
    result = CliRunner().invoke(app, ["ingest", "--symbols", "FXA,SPY", "--date", END.isoformat()])
    assert result.exit_code == 0, result.output
    with engine.connect() as conn:
        bars = conn.execute(text("SELECT count(*) FROM bars_daily")).scalar_one()
        tickers = conn.execute(text("SELECT count(*) FROM tickers")).scalar_one()
    assert (tickers, bars) == (2, 2 * DAILY_SESSIONS)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_it_cli_serve_binds_address_and_healthcheck_passes(engine: Engine) -> None:
    """TS-CLI-023: `serve` binds the requested address; `healthcheck` polls it to ready."""
    port = _free_port()
    cli = [str(Path(sys.executable).parent / "supertrends")]
    server = subprocess.Popen(
        [*cli, "serve", "--bind", f"127.0.0.1:{port}"],
        env=_env(),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        code = 1
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and server.poll() is None:
            probe = subprocess.run(
                [*cli, "healthcheck", "--url", f"http://127.0.0.1:{port}", "--timeout", "2"],
                env=_env(),
                capture_output=True,
                check=False,
            )
            code = probe.returncode
            if code == 0:
                break
            time.sleep(0.5)
        assert server.poll() is None, "serve exited early"
        assert code == 0
    finally:
        server.terminate()
        try:
            server.wait(timeout=15)
        except subprocess.TimeoutExpired:
            server.kill()
