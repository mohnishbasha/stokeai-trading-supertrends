# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""The backtest engine against real Postgres (S6-T03, TEST_PLAN section 10.10).

Runs only when SUPERTRENDS_IT_DATABASE_URL is set. The data is the synthetic fixture dataset.
The parity test runs the live daily loop over a range of sessions, then the backtest over the
same range, and compares the picks: both use the same scoring and selection code.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from alembic import command
from sqlalchemy import Engine

from supertrends.data import db
from supertrends.data.calendar import sessions_between
from supertrends.data.db import session_scope
from supertrends.data.fundamentals_store import load_fundamentals_context
from supertrends.data.ingest import BENCHMARKS, ingest
from supertrends.data.models import (
    BacktestEquity,
    BacktestOutcome,
    BacktestPick,
    BacktestRun,
    Fundamental,
    Outcome,
    Recommendation,
    Run,
)
from supertrends.data.providers.fixture import FixtureFundamentals, FixtureProvider, FixtureUniverse
from supertrends.runs import service
from supertrends.runs.orchestrator import RunDeps, execute_run
from supertrends.scoring.config import ScoringConfig, config_hash, load_scoring_config
from supertrends.scoring.snapshot import compute_snapshot
from supertrends.trackrecord.backtest_store import run_backtest

URL = os.environ.get("SUPERTRENDS_IT_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="set SUPERTRENDS_IT_DATABASE_URL to run")

ROOT = Path(__file__).resolve().parents[2]
SEED = 20261114
END = date(2026, 11, 13)
SYMBOLS = [f"FX{c}" for c in "ABCDEFGHIJKL"]
RANGE = sessions_between(date(2026, 10, 26), END)
PERF_BUDGET_SECONDS = 180.0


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
def universe() -> FixtureUniverse:
    return FixtureUniverse(seed=SEED, end_date=END)


@pytest.fixture(scope="module")
def config() -> ScoringConfig:
    return load_scoring_config(ROOT / "config" / "scoring.yaml")


def _deps(universe: FixtureUniverse, config: ScoringConfig) -> RunDeps:
    return RunDeps(
        market=FixtureProvider(universe),
        fundamentals=FixtureFundamentals(universe),
        config=config,
        symbols=SYMBOLS,
    )


def _ingest(engine: Engine, universe: FixtureUniverse) -> None:
    """Store the fixture bars, fundamentals and earnings without any run."""
    result = ingest(
        engine,
        FixtureProvider(universe),
        FixtureFundamentals(universe),
        sorted({*SYMBOLS, *BENCHMARKS}),
        as_of=END,
    )
    assert all(r.status != "error" for r in result.results)


def _live(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> dict[date, list[Any]]:
    """Run the live daily loop over RANGE and return the published picks per date."""
    out: dict[date, list[Any]] = {}
    for day in RANGE:
        outcome = execute_run(engine, _deps(universe, config), trade_date=day)
        assert outcome.status == "published", outcome.error_detail
        out[day] = service.recommendations_for_run(engine, str(outcome.run_id))
    return out


def _table_counts(engine: Engine) -> dict[str, int]:
    with engine.connect() as conn:
        return {
            t.__tablename__: int(conn.scalar(sa.select(sa.func.count()).select_from(t)) or 0)
            for t in (Run, Recommendation, Outcome)
        }


def test_it_backtest_fixture_dataset_reproduces_live_run_picks_for_same_dates(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> None:
    """TS-BKT-001: same dates, same picks, evidence included."""
    live = _live(engine, universe, config)
    assert sum(len(v) for v in live.values()) > 0, "the fixture range has no live pick to compare"
    result = run_backtest(
        engine, config=config, from_date=RANGE[0], to_date=RANGE[-1], symbols=SYMBOLS
    )
    assert result.state == "completed", result.error_detail
    expected = {
        (d, r.side, r.rank): (r.symbol, r.display_score, r.confidence, r.band, r.evidence)
        for d, recs in live.items()
        for r in recs
    }
    got = {
        (p.trade_date, p.side, p.rank): (
            p.symbol,
            float(p.display_score),
            p.confidence,
            p.band,
            p.evidence,
        )
        for p in result.picks
    }
    assert got == expected
    assert {p.trade_date for p in result.picks} <= set(RANGE)


def test_it_backtest_writes_only_to_backtests_schema_never_published_recommendations(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> None:
    """TS-BKT-006: the live tables are unchanged and the run advisory lock is not taken."""
    _live(engine, universe, config)
    before = _table_counts(engine)
    from supertrends.runs.repo import run_lock  # noqa: PLC0415

    with run_lock(engine) as lock:  # a daily run holds the lock: the backtest must not need it
        assert lock is not None
        result = run_backtest(
            engine, config=config, from_date=RANGE[-3], to_date=RANGE[-1], symbols=SYMBOLS
        )
    assert result.state == "completed", result.error_detail
    assert _table_counts(engine) == before
    with engine.connect() as conn:
        run = conn.execute(sa.select(BacktestRun)).one()
        assert run.state == "completed"
        assert run.config_hash == config_hash(config)
        assert run.tickers == len(SYMBOLS)
        assert run.summary["hypothetical"] is True
        assert run.finished_at is not None
        picks = conn.scalar(sa.select(sa.func.count()).select_from(BacktestPick))
        assert picks == len(result.picks)
        outcomes = conn.scalar(sa.select(sa.func.count()).select_from(BacktestOutcome))
        assert outcomes == sum(len(p.outcomes) for p in result.picks)
        curve = conn.scalar(sa.select(sa.func.count()).select_from(BacktestEquity))
        assert curve == len(result.equity_curve)


def test_it_backtest_fundamentals_use_value_known_at_t(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> None:
    """TS-BKT-004: a quarter first known after a session never reaches that session's score."""
    _ingest(engine, universe)
    d1, d2 = RANGE[-3], RANGE[-2]
    baseline = run_backtest(engine, config=config, from_date=d1, to_date=d2, symbols=SYMBOLS)
    with session_scope(engine) as session:
        latest = {
            f.symbol: f
            for f in session.scalars(sa.select(Fundamental).order_by(Fundamental.period_end))
        }
        known_at = datetime.combine(d2, time(12), tzinfo=UTC)  # after d1 ends, during d2
        for symbol, row in latest.items():
            metrics = {k: v * 3 if isinstance(v, float) else v for k, v in row.metrics.items()}
            session.add(
                Fundamental(
                    symbol=symbol,
                    period_end=row.period_end + timedelta(days=90),
                    known_at=known_at,
                    metrics=metrics,
                    provider=row.provider,
                )
            )
    with session_scope(engine) as session:
        on_d1 = load_fundamentals_context(session, SYMBOLS, d1)
        on_d2 = load_fundamentals_context(session, SYMBOLS, d2)
    assert any(on_d1[s].fundamentals != on_d2[s].fundamentals for s in SYMBOLS), "not sensitive"
    again = run_backtest(engine, config=config, from_date=d1, to_date=d2, symbols=SYMBOLS)
    on_first = lambda r: [p for p in r.picks if p.trade_date == d1]  # noqa: E731
    assert on_first(again) == on_first(baseline)


def test_it_backtest_leaky_indicator_injected_is_caught_by_lookahead_check(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> None:
    """TS-BKT-005: a snapshot that reads the last bar it is given fails the run."""
    _ingest(engine, universe)

    def leaky(bundle: Any, cfg: ScoringConfig, as_of: date) -> dict[str, Any]:
        # looks past `as_of`: uses the newest bar in the bundle instead of the session's bar
        newest = bundle.dates[-1].item()
        doc = compute_snapshot(bundle, cfg, newest)
        doc["as_of"] = as_of.isoformat()
        return doc

    result = run_backtest(
        engine,
        config=config,
        from_date=RANGE[-4],
        to_date=RANGE[-1],
        symbols=SYMBOLS,
        snapshot_fn=leaky,
    )
    assert result.state == "failed"
    assert result.error_detail is not None
    assert "look-ahead" in result.error_detail
    with engine.connect() as conn:
        state = conn.scalar(sa.select(BacktestRun.state))
        assert state == "failed"
        assert conn.scalar(sa.select(sa.func.count()).select_from(BacktestPick)) == 0
    # the honest snapshot passes the same check
    ok = run_backtest(
        engine, config=config, from_date=RANGE[-4], to_date=RANGE[-1], symbols=SYMBOLS
    )
    assert ok.state == "completed", ok.error_detail


def test_it_backtest_read_api_returns_what_the_writer_stored(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> None:
    """TS-BKT-009: the S6-T02 readers see the run, its picks, outcomes and curve."""
    from supertrends.trackrecord import queries  # noqa: PLC0415
    from supertrends.trackrecord.backtest_store import pick_records  # noqa: PLC0415

    _ingest(engine, universe)
    result = run_backtest(
        engine, config=config, from_date=RANGE[-8], to_date=RANGE[-1], symbols=SYMBOLS
    )
    assert result.state == "completed", result.error_detail
    (listed,) = queries.backtest_list(engine, 10)
    assert (listed.id, listed.state, listed.tickers) == (result.id, "completed", len(SYMBOLS))
    detail = queries.backtest_detail(engine, result.id)
    assert detail is not None
    assert len(detail.picks) == len(result.picks) > 0
    assert len(detail.equity_curve) == len(result.equity_curve) > 0
    stored = {p.recommendation_id: p for p in detail.picks}
    for want in pick_records(result.id, result.config_hash, result.picks):
        got = stored[want.recommendation_id]
        assert (got.symbol, got.band, got.entry_date) == (want.symbol, want.band, want.entry_date)
        assert {h: o.excess_return for h, o in got.outcomes.items()} == pytest.approx(
            {h: o.excess_return for h, o in want.outcomes.items()}
        )


def test_it_backtest_rules_comparison_is_stored_in_the_summary(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> None:
    """TS-BKT-993: run_backtest(rules=...) stores the variant table; the API query reads it."""
    from supertrends.trackrecord import queries  # noqa: PLC0415
    from supertrends.trackrecord import rules_backtest as rb  # noqa: PLC0415

    _ingest(engine, universe)
    rules = rb.load_rules_config(ROOT / "config" / "backtest_rules.yaml")
    result = run_backtest(
        engine,
        config=config,
        from_date=RANGE[-8],
        to_date=RANGE[-1],
        symbols=SYMBOLS,
        rules=rules,
        variants=["E0X0", "E12X2"],
    )
    assert result.state == "completed", result.error_detail
    assert [r.variant for r in result.rule_results] == ["E0X0", "E12X2"]
    detail = queries.backtest_detail(engine, result.id)
    assert detail is not None
    assert detail.rule_variants is not None
    assert detail.rule_variants["hypothetical"] is True
    assert [v["variant"] for v in detail.rule_variants["variants"]] == ["E0X0", "E12X2"]
    assert "trade_list" not in detail.rule_variants["variants"][0]


def test_it_backtest_other_config_records_its_own_hash(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> None:
    """TS-BKT-012: a non-default config is hashed and stored with the run."""
    other = config.model_copy(
        update={"track_record": config.track_record.model_copy(update={"small_sample": 7})}
    )
    assert config_hash(other) != config_hash(config)
    _ingest(engine, universe)
    result = run_backtest(
        engine, config=other, from_date=RANGE[-3], to_date=RANGE[-1], symbols=SYMBOLS[:4]
    )
    assert result.state == "completed", result.error_detail
    with engine.connect() as conn:
        assert conn.scalar(sa.select(BacktestRun.config_hash)) == config_hash(other)


def _traced() -> bool:
    import coverage  # noqa: PLC0415

    return coverage.Coverage.current() is not None or sys.gettrace() is not None


def test_it_backtest_perf_two_years_twenty_tickers_under_three_minutes(
    engine: Engine, config: ScoringConfig
) -> None:
    """TS-BKT-010 (NFR): 2 years (504 sessions) and 20 tickers, one process, under 180 s.

    Skipped under coverage: line tracing slows pure Python 2 to 3 times (about 225 s), so the run
    proves nothing there and pushed the CI coverage job past its timeout. The untraced
    `integration-tests` job asserts the budget.
    """
    import time  # noqa: PLC0415

    if _traced():
        pytest.skip("TS-BKT-010 budget is measured untraced (integration-tests job)")

    big = FixtureUniverse(seed=SEED, end_date=END, permissive=True)
    symbols = [f"PF{i:02d}" for i in range(20)]
    ingest(
        engine,
        FixtureProvider(big),
        FixtureFundamentals(big),
        sorted({*symbols, *BENCHMARKS}),
        as_of=END,
    )
    sessions = sessions_between(date(2024, 1, 1), END)[-504:]
    start = time.perf_counter()
    result = run_backtest(
        engine,
        config=config,
        from_date=sessions[0],
        to_date=sessions[-1],
        symbols=symbols,
    )
    elapsed = time.perf_counter() - start
    print(  # noqa: T201
        f"TS-BKT-010 benchmark: {len(symbols)} tickers x {len(sessions)} sessions, "
        f"{len(result.picks)} picks, {elapsed:.1f} s"
    )
    assert result.state == "completed", result.error_detail
    assert result.summary["sessions"] == 504
    assert elapsed < PERF_BUDGET_SECONDS
