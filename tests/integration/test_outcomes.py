# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Outcome tracker against real Postgres (S6-T01, TEST_PLAN section 10.9).

Runs only when SUPERTRENDS_IT_DATABASE_URL is set. Prices are the hand-computable fixture of
`tests/unit/trackrecord/test_returns.py`: the pick closes at 100 + n and SPY at 400 + 2 n on
session n, with the entry session (2026-11-03) as session 1.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from alembic import command
from sqlalchemy import Engine
from sqlalchemy.exc import DBAPIError

from supertrends.data import db
from supertrends.data.calendar import sessions_between
from supertrends.data.db import session_scope
from supertrends.data.models import BarDaily, Outcome, Recommendation, Run, Ticker
from supertrends.data.providers.fixture import FixtureFundamentals, FixtureProvider, FixtureUniverse
from supertrends.runs import orchestrator
from supertrends.runs.ids import new_ulid
from supertrends.runs.orchestrator import RunDeps, execute_run
from supertrends.runs.repo import ensure_config_version
from supertrends.scoring.config import ScoringConfig, load_scoring_config
from supertrends.trackrecord.outcomes import compute_outcomes, fill_entry_prices, refresh_outcomes

URL = os.environ.get("SUPERTRENDS_IT_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="set SUPERTRENDS_IT_DATABASE_URL to run")

ROOT = Path(__file__).resolve().parents[2]
TRADE_DATE = date(2026, 11, 2)
ENTRY = date(2026, 11, 3)
SESSIONS = sessions_between(ENTRY, date(2026, 12, 4))
LAST = SESSIONS[-1]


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


def _bars(symbol: str, base: float, step: float, *, until: date = LAST) -> list[BarDaily]:
    return [
        BarDaily(
            symbol=symbol,
            date=day,
            open=base,
            high=base + step * (i + 1) + 1,
            low=base - 1,
            close=base + step * (i + 1),
            volume=1000,
            provider="fixture",
        )
        for i, day in enumerate(SESSIONS)
        if day <= until
    ]


def _seed(engine: Engine, config: ScoringConfig, *, until: date = LAST) -> str:
    """One published run on TRADE_DATE with one buy pick FXA; returns the recommendation id."""
    rec_id = new_ulid()
    with session_scope(engine) as session:
        digest = ensure_config_version(session, config)
        session.add_all([Ticker(symbol="FXA"), Ticker(symbol="SPY", is_benchmark=True)])
        session.flush()
        run_id = new_ulid()
        session.add(
            Run(
                id=run_id,
                trade_date=TRADE_DATE,
                state="published",
                trigger="cli",
                config_hash=digest,
                code_version="test",
                published_at=datetime.now(UTC),
            )
        )
        session.flush()
        session.add(
            Recommendation(
                id=rec_id,
                run_id=run_id,
                symbol="FXA",
                trade_date=TRADE_DATE,
                side="buy",
                rank=1,
                display_score=75.0,
                confidence=0.7,
                band="strong",
                evidence={},
            )
        )
        session.add_all(
            _bars("FXA", 100.0, 1.0, until=until) + _bars("SPY", 400.0, 2.0, until=until)
        )
    return rec_id


def _entry(engine: Engine, rec_id: str) -> tuple[Any, Any]:
    with engine.connect() as conn:
        row = conn.execute(
            sa.select(Recommendation.entry_price, Recommendation.entry_date).where(
                Recommendation.id == rec_id
            )
        ).one()
    return row[0], row[1]


def _outcomes(engine: Engine) -> dict[int, Any]:
    with engine.connect() as conn:
        rows = conn.execute(sa.select(Outcome).order_by(Outcome.horizon_days)).all()
    return {r.horizon_days: r for r in rows}


def test_it_outcomes_entry_price_is_next_session_open(
    engine: Engine, config: ScoringConfig
) -> None:
    rec_id = _seed(engine, config)
    result = refresh_outcomes(engine, as_of=LAST)
    assert result.entries_filled == 1
    assert _entry(engine, rec_id) == (100.0, ENTRY)


def test_it_outcomes_entry_price_not_set_before_next_session_opens(
    engine: Engine, config: ScoringConfig
) -> None:
    rec_id = _seed(engine, config, until=TRADE_DATE)  # no bar for the entry session yet
    assert refresh_outcomes(engine, as_of=TRADE_DATE).entries_filled == 0
    assert _entry(engine, rec_id) == (None, None)
    # The bar exists but the session is after `as_of`: still not filled.
    _seed_bars_only = _bars("FXA", 100.0, 1.0) + _bars("SPY", 400.0, 2.0)
    with session_scope(engine) as session:
        session.add_all(_seed_bars_only)
    assert refresh_outcomes(engine, as_of=TRADE_DATE).entries_filled == 0
    assert _entry(engine, rec_id) == (None, None)
    assert refresh_outcomes(engine, as_of=LAST).entries_filled == 1


def test_it_outcomes_only_closed_horizons_are_written(
    engine: Engine, config: ScoringConfig
) -> None:
    _seed(engine, config)
    refresh_outcomes(engine, as_of=date(2026, 11, 13))  # session 9: horizons 1 and 5 closed
    assert sorted(_outcomes(engine)) == [1, 5]
    refresh_outcomes(engine, as_of=LAST)
    got = _outcomes(engine)
    assert sorted(got) == [1, 5, 10, 20]
    assert got[20].exit_date == date(2026, 12, 1)
    assert got[5].pick_return == pytest.approx(0.05)
    assert got[5].benchmark_return == pytest.approx(0.025)
    assert got[5].excess_return == pytest.approx(0.025)
    assert got[20].excess_return == pytest.approx(0.10)


def test_it_outcomes_append_only_per_recommendation_and_horizon(
    engine: Engine, config: ScoringConfig
) -> None:
    _seed(engine, config)
    refresh_outcomes(engine, as_of=LAST)
    with pytest.raises(DBAPIError, match="append_only_violation"), session_scope(engine) as s:
        s.execute(sa.update(Outcome).values(pick_return=9.9))
    with pytest.raises(DBAPIError, match="append_only_violation"), session_scope(engine) as s:
        s.execute(sa.delete(Outcome))
    # A recomputation with different prices cannot replace an existing row either.
    with session_scope(engine) as s:
        s.execute(sa.update(BarDaily).where(BarDaily.symbol == "FXA").values(close=1.0))
        assert compute_outcomes(s, LAST) == 0
    assert _outcomes(engine)[5].pick_return == pytest.approx(0.05)


def test_it_outcomes_rerun_is_idempotent_no_duplicate_rows(
    engine: Engine, config: ScoringConfig
) -> None:
    rec_id = _seed(engine, config)
    first = refresh_outcomes(engine, as_of=LAST)
    assert (first.entries_filled, first.outcomes_inserted) == (1, 4)
    second = refresh_outcomes(engine, as_of=LAST)
    assert (second.entries_filled, second.outcomes_inserted) == (0, 0)
    assert len(_outcomes(engine)) == 4
    assert _entry(engine, rec_id) == (100.0, ENTRY)


def test_it_outcomes_entry_price_is_set_once(engine: Engine, config: ScoringConfig) -> None:
    rec_id = _seed(engine, config)
    with session_scope(engine) as s:
        assert fill_entry_prices(s, LAST) == 1
    with session_scope(engine) as s:
        s.execute(sa.update(BarDaily).where(BarDaily.symbol == "FXA").values(open=55.0))
        assert fill_entry_prices(s, LAST) == 0
    assert _entry(engine, rec_id)[0] == 100.0


def test_it_outcomes_split_after_fill_rescales_entry_and_records_factor(
    engine: Engine, config: ScoringConfig
) -> None:
    rec_id = _seed(engine, config)
    refresh_outcomes(engine, as_of=date(2026, 11, 4))  # entry filled at 100, horizon 1 done
    with session_scope(engine) as s:  # 2-for-1 split: history refetched adjusted
        for table_row in s.scalars(sa.select(BarDaily).where(BarDaily.symbol == "FXA")):
            table_row.open /= 2
            table_row.high /= 2
            table_row.low /= 2
            table_row.close /= 2
    refresh_outcomes(engine, as_of=LAST)
    got = _outcomes(engine)
    assert _entry(engine, rec_id)[0] == 100.0
    assert got[5].adjustment_factor == pytest.approx(0.5)
    assert got[5].pick_return == pytest.approx(0.05)
    assert got[20].pick_return == pytest.approx(0.20)


def test_it_outcomes_daily_run_measures_outcomes_after_publication(
    engine: Engine, config: ScoringConfig
) -> None:
    end = date(2026, 11, 13)
    universe = FixtureUniverse(seed=20261114, end_date=end)
    symbols = [f"FX{c}" for c in "ABCDEFGHIJKL"]

    def deps() -> RunDeps:
        return RunDeps(
            market=FixtureProvider(universe),
            fundamentals=FixtureFundamentals(universe),
            config=config,
            symbols=symbols,
        )

    out = execute_run(engine, deps(), trade_date=end)
    assert out.status == "published", out.error_detail
    with engine.connect() as conn:
        picks = conn.scalar(sa.select(sa.func.count()).select_from(Recommendation))
        filled = conn.scalar(
            sa.select(sa.func.count()).where(Recommendation.entry_price.is_not(None))
        )
    # The run's own trade date has no next session in the data, so nothing is filled yet and
    # the post-publication step must not have failed the run.
    assert picks
    assert filled == 0


def test_it_outcomes_run_calls_tracker_and_survives_its_failure(
    engine: Engine, config: ScoringConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    end = date(2026, 11, 13)
    universe = FixtureUniverse(seed=20261114, end_date=end)
    calls: list[datetime | None] = []

    def boom(_engine: Engine, *, now: datetime | None = None, **_kw: Any) -> None:
        calls.append(now)
        msg = "tracker down"
        raise RuntimeError(msg)

    monkeypatch.setattr(orchestrator, "refresh_outcomes", boom)
    deps = RunDeps(
        market=FixtureProvider(universe),
        fundamentals=FixtureFundamentals(universe),
        config=config,
        symbols=[f"FX{c}" for c in "ABCDEFGHIJKL"],
    )
    out = execute_run(engine, deps, trade_date=end)
    assert out.status == "published"
    assert calls == [None]
