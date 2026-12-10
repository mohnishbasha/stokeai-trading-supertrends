# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Retention and backup against real Postgres (S6-T06, TEST_PLAN Data retention and backup).

Runs only when SUPERTRENDS_IT_DATABASE_URL is set. The backup test needs `pg_dump` and
`pg_restore` on PATH and creates (then drops) a second database on the same server.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from sqlalchemy import Engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from supertrends.data import db, retention
from supertrends.data.backup import backup, libpq_env
from supertrends.data.models import (
    BarDaily,
    BarIntraday,
    ProviderCall,
    Recommendation,
    Run,
)
from supertrends.data.providers.fixture import FixtureFundamentals, FixtureProvider, FixtureUniverse
from supertrends.runs import orchestrator
from supertrends.runs.orchestrator import RunDeps, execute_run
from supertrends.scoring.config import ScoringConfig, load_scoring_config

URL = os.environ.get("SUPERTRENDS_IT_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="set SUPERTRENDS_IT_DATABASE_URL to run")

ROOT = Path(__file__).resolve().parents[2]
SEED = 20261114
END = date(2026, 11, 13)
SYMBOLS = [f"FX{c}" for c in "ABCDEFGHIJKL"]
NOW = datetime(2027, 3, 1, 12, 0, tzinfo=UTC)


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


@pytest.fixture(scope="module")
def config() -> ScoringConfig:
    return load_scoring_config(ROOT / "config" / "scoring.yaml")


def _deps(config: ScoringConfig) -> RunDeps:
    universe = FixtureUniverse(seed=SEED, end_date=END)
    return RunDeps(
        market=FixtureProvider(universe),
        fundamentals=FixtureFundamentals(universe),
        config=config,
        symbols=SYMBOLS,
    )


def _published(engine: Engine, config: ScoringConfig) -> str:
    out = execute_run(engine, _deps(config), trade_date=END)
    assert out.status == "published", out.error_detail
    assert out.run_id is not None
    return out.run_id


def _pick_symbol(engine: Engine) -> str:
    with Session(engine) as s:
        return s.scalars(sa.select(Recommendation.symbol).limit(1)).one()


def _unpicked_symbol(engine: Engine) -> str:
    with Session(engine) as s:
        picked = set(s.scalars(sa.select(Recommendation.symbol)))
        known = set(s.scalars(sa.select(sa.text("symbol FROM tickers"))))
    return sorted(k for k in known if k in SYMBOLS and k not in picked)[0]


def _bar(symbol: str, ts: datetime) -> BarIntraday:
    return BarIntraday(
        symbol=symbol, ts=ts, open=1.0, high=2.0, low=0.5, close=1.5, volume=10, provider="fixture"
    )


def _clear_intraday(engine: Engine) -> None:
    with engine.begin() as c:
        c.execute(sa.delete(BarIntraday))


def _count(engine: Engine, model: type) -> int:
    with Session(engine) as s:
        return s.scalar(sa.select(sa.func.count()).select_from(model)) or 0


def test_it_retention_intraday_older_than_90_days_deleted_daily_kept(
    engine: Engine, config: ScoringConfig
) -> None:
    _published(engine, config)
    _clear_intraday(engine)
    symbol = _unpicked_symbol(engine)  # no recommendation, so no evidence window
    with Session(engine) as s, s.begin():
        s.add(_bar(symbol, NOW - timedelta(days=91)))
        s.add(_bar(symbol, NOW - timedelta(days=89)))
        s.add(
            ProviderCall(
                provider="fixture",
                endpoint="e",
                status="ok",
                duration_ms=1,
                ts=NOW - timedelta(days=31),
            )
        )
        s.add(
            ProviderCall(
                provider="fixture",
                endpoint="e",
                status="ok",
                duration_ms=1,
                ts=NOW - timedelta(days=29),
            )
        )
    daily_before = _count(engine, BarDaily)
    recs_before = _count(engine, Recommendation)

    dry = retention.prune(engine, now=NOW, dry_run=True)
    assert (dry.bars_intraday, dry.provider_calls) == (1, 1)
    assert _count(engine, BarIntraday) == 2

    done = retention.prune(engine, now=NOW)
    assert (done.bars_intraday, done.provider_calls) == (1, 1)
    assert _count(engine, BarIntraday) == 1
    assert _count(engine, ProviderCall) == 1
    assert _count(engine, BarDaily) == daily_before
    assert _count(engine, Recommendation) == recs_before


def test_it_retention_never_deletes_rows_in_a_recommendation_evidence_window(
    engine: Engine, config: ScoringConfig
) -> None:
    _published(engine, config)
    _clear_intraday(engine)
    symbol = _pick_symbol(engine)
    other = _unpicked_symbol(engine)
    lo, hi = retention.evidence_window(END)
    inside = [lo, lo + timedelta(hours=3), datetime(2026, 11, 13, 20, 55, tzinfo=UTC)]
    outside_before = lo - timedelta(minutes=5)  # previous session's last bar region
    with Session(engine) as s, s.begin():
        for ts in inside:
            s.add(_bar(symbol, ts))
        s.add(_bar(symbol, outside_before))
        s.add(_bar(symbol, hi))  # first instant after the trade date
        s.add(_bar(other, lo + timedelta(hours=1)))  # same time, but no pick for this symbol
    assert NOW - inside[0] > timedelta(days=90)

    result = retention.prune(engine, now=NOW)

    with Session(engine) as s:
        kept = {(b.symbol, b.ts) for b in s.scalars(sa.select(BarIntraday))}
    for ts in inside:
        assert (symbol, ts) in kept  # protected although older than 90 days
    assert (symbol, outside_before) not in kept
    assert (symbol, hi) not in kept
    assert (other, lo + timedelta(hours=1)) not in kept
    assert result.bars_intraday == 3


def test_it_retention_protects_windows_of_recommendations_older_than_ten_sessions(
    engine: Engine, config: ScoringConfig
) -> None:
    _published(engine, config)
    _clear_intraday(engine)
    symbol = _pick_symbol(engine)
    ts = datetime(2026, 11, 2, 15, 0, tzinfo=UTC)  # inside the window, ~120 days old at NOW
    with Session(engine) as s, s.begin():
        s.add(_bar(symbol, ts))
    retention.prune(engine, now=NOW + timedelta(days=400))
    with Session(engine) as s:
        assert s.get(BarIntraday, (symbol, ts)) is not None


def test_it_runs_published_run_applies_retention_and_a_retention_failure_does_not_fail_it(
    engine: Engine, config: ScoringConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []
    real = retention.prune

    def counting(e: Engine, **kw: object) -> retention.PruneResult:
        calls.append(1)
        return real(e, **kw)  # type: ignore[arg-type]

    monkeypatch.setattr(orchestrator, "prune", counting)
    _published(engine, config)
    assert calls == [1]

    def boom(_e: Engine, **_k: object) -> retention.PruneResult:
        raise RuntimeError("disk full")

    monkeypatch.setattr(orchestrator, "prune", boom)
    out = execute_run(engine, _deps(config), trade_date=END)
    assert out.status == "published"
    with Session(engine) as s:
        state = s.scalar(sa.select(Run.state).where(Run.id == out.run_id))
        value = s.scalar(
            sa.text(
                "SELECT value FROM metric_counters "
                "WHERE name = 'supertrends_retention_failed_total'"
            )
        )
    assert state == "published"
    assert value == 1


@pytest.mark.skipif(
    shutil.which("pg_dump") is None or shutil.which("pg_restore") is None,
    reason="pg_dump and pg_restore are required",
)
def test_it_backup_pg_dump_restore_roundtrip_preserves_recommendations(
    engine: Engine, config: ScoringConfig, tmp_path: Path
) -> None:
    _published(engine, config)
    with Session(engine) as s:
        expected = sorted(
            (r.id, r.symbol, r.side, r.rank, r.evidence["ticker"])
            for r in s.scalars(sa.select(Recommendation))
        )
        outcomes_before = s.scalar(sa.text("SELECT count(*) FROM outcomes"))
    assert expected

    dump = tmp_path / "t.dump"
    assert backup(URL, dump) > 0
    assert dump.stat().st_mode & 0o777 == 0o600

    target = "supertrends_restore_it"
    admin = sa.create_engine(URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(sa.text(f'DROP DATABASE IF EXISTS "{target}"'))
        c.execute(sa.text(f'CREATE DATABASE "{target}"'))
    restore_url = make_url(URL).set(database=target).render_as_string(hide_password=False)
    try:
        proc = subprocess.run(
            [
                "pg_restore",
                "--no-owner",
                "--exit-on-error",
                "--no-password",
                "-d",
                target,
                str(dump),
            ],
            env=libpq_env(restore_url),
            capture_output=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr.decode()
        restored = sa.create_engine(restore_url)
        try:
            with Session(restored) as s:
                got = sorted(
                    (r.id, r.symbol, r.side, r.rank, r.evidence["ticker"])
                    for r in s.scalars(sa.select(Recommendation))
                )
                assert got == expected
                assert s.scalar(sa.text("SELECT count(*) FROM outcomes")) == outcomes_before
                assert db.migrations_at_head(restored)
        finally:
            restored.dispose()
    finally:
        with admin.connect() as c:
            c.execute(sa.text(f'DROP DATABASE IF EXISTS "{target}" WITH (FORCE)'))
        admin.dispose()
