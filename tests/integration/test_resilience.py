# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Fault injection for the daily run (S9-T02, TEST_PLAN TS-OPS-005 and TS-OPS-013 to 020).

Acceptance: every scenario ends in either a correct published run or a clean failed run with
the previous published run still latest, and none ends in a partial publication. The run is
driven through `execute_run` with providers, narrators and database faults injected through
`RunDeps` and monkeypatching. No network is used: the "LLM" that times out is a local socket
that never answers, and the "database restart" terminates this database's backends with
`pg_terminate_backend` (the shared Postgres server itself keeps running).

Runs only when SUPERTRENDS_IT_DATABASE_URL is set.
"""

from __future__ import annotations

import os
import socket
import threading
from collections.abc import Iterator, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
import sqlalchemy as sa
from alembic import command
from sqlalchemy import Engine

import supertrends.runs.publish as publish_module
from supertrends.data import db
from supertrends.data.models import (
    BarDaily,
    BarIntraday,
    FactorScore,
    MetricCounter,
    Narrative,
    Recommendation,
    Run,
    TickerScore,
)
from supertrends.data.providers.base import Bar, CorporateAction, SymbolInfo
from supertrends.data.providers.fixture import (
    SPLIT_RATIO,
    FixtureFundamentals,
    FixtureProvider,
    FixtureUniverse,
)
from supertrends.data.providers.massive import MassiveProvider
from supertrends.errors import ProviderRateLimited, ProviderUnavailable
from supertrends.narrative.provider import OpenAICompatibleProvider
from supertrends.runs import pipeline, service
from supertrends.runs.dates import SESSION_NOT_COMPLETE, TradeDateError, resolve_trade_date
from supertrends.runs.narrator import LlmNarrator
from supertrends.runs.orchestrator import RunDeps, RunOutcome, execute_run
from supertrends.scoring.config import ScoringConfig, load_scoring_config
from tests.contract.massive_support import FakeClock, make_client

URL = os.environ.get("SUPERTRENDS_IT_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="set SUPERTRENDS_IT_DATABASE_URL to run")

ROOT = Path(__file__).resolve().parents[2]
SEED = 20261114
END = date(2026, 11, 13)
HALF_DAY = date(2026, 11, 27)  # the day after Thanksgiving closes at 13:00 New York time
SYMBOLS = [f"FX{c}" for c in "ABCDEFGHIJKL"]


def _downgrade(engine: Engine) -> None:
    config = db.alembic_config()
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "base")


def _reset(engine: Engine) -> None:
    _downgrade(engine)
    db.migrate(engine)


@pytest.fixture
def engine() -> Iterator[Engine]:
    eng = db.create_db_engine(url=URL)
    _reset(eng)
    yield eng
    _downgrade(eng)
    eng.dispose()


@pytest.fixture(scope="module")
def universe() -> FixtureUniverse:
    return FixtureUniverse(seed=SEED, end_date=END)


@pytest.fixture(scope="module")
def config() -> ScoringConfig:
    return load_scoring_config(ROOT / "config" / "scoring.yaml")


def _deps(
    universe: FixtureUniverse, config: ScoringConfig, *, market: Any = None, **kw: Any
) -> RunDeps:
    return RunDeps(
        market=market or Faulty(universe),
        fundamentals=FixtureFundamentals(universe),
        config=config,
        symbols=SYMBOLS,
        **kw,
    )


# ------------------------------------------------------------------ invariants


def _assert_no_partial_publication(engine: Engine) -> None:
    """Database-wide: unpublished runs own no picks; a published run owns exactly its summary."""
    with engine.connect() as conn:
        runs = conn.execute(sa.select(Run.id, Run.state, Run.published_at, Run.summary)).all()
        counts = dict(
            conn.execute(
                sa.select(Recommendation.run_id, sa.func.count()).group_by(Recommendation.run_id)
            ).all()
        )
        narratives = conn.scalar(
            sa.select(sa.func.count())
            .select_from(Narrative)
            .join(Recommendation, Recommendation.id == Narrative.recommendation_id)
            .join(Run, Run.id == Recommendation.run_id)
            .where(Run.published_at.is_(None))
        )
    assert narratives == 0
    for run in runs:
        n = counts.get(run.id, 0)
        if run.published_at is None:
            assert run.state != "published"
            assert n == 0, f"unpublished run {run.id} ({run.state}) owns {n} recommendations"
        else:
            assert run.state == "published"
            assert n == len(run.summary["buys"]) + len(run.summary["sells"])


def _assert_clean_failure(
    engine: Engine, out: RunOutcome, previous: str | None, code: str | None = None
) -> None:
    assert out.status == "failed", out
    assert out.run_id is not None
    if code is not None:
        assert out.error_code == code, out.error_detail
    view = service.get_run(engine, out.run_id)
    assert view is not None
    assert view.state == "failed"
    assert view.published_at is None
    assert view.error_code == out.error_code
    assert view.error_detail
    assert service.recommendations_for_run(engine, out.run_id) == []
    latest = service.latest_published_run(engine)
    assert (latest.id if latest else None) == previous
    _assert_no_partial_publication(engine)


def _assert_published(engine: Engine, out: RunOutcome) -> list[Any]:
    assert out.status == "published", out.error_detail
    assert out.run_id is not None
    latest = service.latest_published_run(engine)
    assert latest is not None
    assert latest.id == out.run_id
    recs = service.recommendations_for_run(engine, out.run_id)
    assert recs
    assert all(r.disclaimer for r in recs)
    _assert_no_partial_publication(engine)
    return recs


def _provider_errors(summary: Any) -> dict[str, list[str]]:
    return {e["ticker"]: list(e["errors"]) for e in summary["provider_errors"]}


def _previous(engine: Engine, universe: FixtureUniverse, config: ScoringConfig) -> str:
    """Publish the prior session with healthy dependencies; return its run id."""
    first = execute_run(engine, _deps(universe, config), trade_date=universe.sessions[-2])
    assert first.status == "published", first.error_detail
    assert first.run_id is not None
    return first.run_id


# ------------------------------------------------------------------ fault-injecting providers


class Faulty(FixtureProvider):
    """The fixture provider with switchable faults.

    `rate_limited`: symbols whose every call raises ProviderRateLimited (what the vendor
    client raises once a 429 storm exhausts its retry budget). `outage_after`: after that many
    per-ticker calls every call raises ProviderUnavailable. `no_intraday`: 5-minute bars come
    back empty; `intraday_error` makes them raise. `delisted`: symbol -> last traded session.
    `unadjusted`: symbol -> factor applied to prices (and divided out of volume), the view of a
    vendor before it adjusts for a split. `splits`: extra corporate actions. Intraday
    capability is off unless asked for, which keeps cold ingests short in CI.
    """

    def __init__(self, universe: FixtureUniverse, *, intraday: bool = False) -> None:
        super().__init__(universe)
        # 5-minute ingest is most of a cold run's cost; only the intraday scenarios need it
        self.capabilities = replace(FixtureProvider.capabilities, intraday=intraday)
        self.rate_limited: set[str] = set()
        self.outage_after: int | None = None
        self.no_intraday = False
        self.intraday_error = False
        self.delisted: dict[str, date] = {}
        self.unadjusted: dict[str, float] = {}
        self.splits: dict[str, CorporateAction] = {}
        self.served = 0

    def _gate(self, symbol: str) -> None:
        if symbol in self.rate_limited:
            msg = "rate limited (429) after 4 attempts"
            raise ProviderRateLimited(msg, 1.0)
        if self.outage_after is not None and self.served >= self.outage_after:
            msg = "unavailable (status 503) after 4 attempts"
            raise ProviderUnavailable(msg)
        self.served += 1

    def daily_bars(self, symbol: str, start: date, end: date) -> Sequence[Bar]:
        self._gate(symbol)
        bars = list(super().daily_bars(symbol, start, end))
        if symbol in self.delisted:
            bars = [b for b in bars if b.ts.date() <= self.delisted[symbol]]
        k = self.unadjusted.get(symbol)
        if k is not None:
            bars = [
                replace(
                    b,
                    open=b.open * k,
                    high=b.high * k,
                    low=b.low * k,
                    close=b.close * k,
                    volume=int(b.volume / k),
                )
                for b in bars
            ]
        return bars

    def intraday_bars(self, symbol: str, start: date, end: date, minutes: Any = 5) -> Sequence[Bar]:
        self._gate(symbol)
        if self.intraday_error:
            msg = "intraday endpoint unavailable"
            raise ProviderUnavailable(msg)
        if self.no_intraday or symbol in self.delisted:
            return []
        return super().intraday_bars(symbol, start, end)

    def corporate_actions(self, symbol: str, start: date, end: date) -> Sequence[CorporateAction]:
        self._gate(symbol)
        actions = list(super().corporate_actions(symbol, start, end))
        extra = self.splits.get(symbol)
        if extra is not None and start <= extra.ex_date <= end:
            actions.append(extra)
        return sorted(actions, key=lambda a: a.ex_date)

    def resolve_symbol(self, symbol: str) -> SymbolInfo | None:
        self._gate(symbol)
        info = super().resolve_symbol(symbol)
        if info is not None and symbol in self.delisted:
            return replace(info, active=False)
        return info


# ------------------------------------------------------------------ TS-OPS-013 429 storm


def test_it_runs_fault_provider_429_storm_ends_in_correct_publish_or_clean_failure(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> None:
    """A storm on some tickers publishes without them; a storm on every call fails cleanly."""
    previous = _previous(engine, universe, config)

    # 1. Every vendor request answers 429: the real Massive client spends its retry budget
    #    (fake clock, Retry-After honoured) and the run fails without touching the old picks.
    clock = FakeClock()

    def storm(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "2"}, json={"status": "ERROR"})

    client, recorder, _ = make_client(storm, clock=clock)
    out = execute_run(
        engine, _deps(universe, config, market=MassiveProvider(client)), trade_date=END
    )
    _assert_clean_failure(engine, out, previous, "provider_unavailable")
    assert out.error_detail is not None
    assert "429" in out.error_detail
    assert recorder.calls
    assert {c.status for c in recorder.calls} == {429}
    assert clock.sleeps
    assert all(s == 2.0 for s in clock.sleeps)  # Retry-After honoured, no hot loop
    assert client.status().health == "degraded"

    # 2. The storm hits a third of the watchlist: the run publishes, the rate-limited tickers
    #    keep yesterday's bars, are excluded as stale and named in the summary.
    market = Faulty(universe)
    market.rate_limited = {"FXB", "FXF", "FXJ", "FXK"}
    out = execute_run(engine, _deps(universe, config, market=market), trade_date=END)
    recs = _assert_published(engine, out)
    assert not {r.symbol for r in recs} & market.rate_limited
    view = service.get_run(engine, out.run_id or "")
    assert view is not None
    excluded = {e["ticker"]: e["reason"] for e in view.summary["excluded"]}
    assert {s: excluded.get(s) for s in market.rate_limited} == dict.fromkeys(
        market.rate_limited, "stale"
    )
    errors = _provider_errors(view.summary)
    assert set(errors) == market.rate_limited
    assert all("ProviderRateLimited" in e[0] for e in errors.values())


# ------------------------------------------------------------------ TS-OPS-014 outage mid-run


def test_it_runs_fault_provider_outage_midrun_clean_failure_previous_latest(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> None:
    previous = _previous(engine, universe, config)
    with engine.connect() as conn:
        bars_before = conn.scalar(sa.select(sa.func.count()).select_from(BarDaily))
    market = Faulty(universe)
    market.outage_after = 8  # the vendor goes down a few tickers into ingestion
    out = execute_run(engine, _deps(universe, config, market=market), trade_date=END)
    # SPY and QQQ are ingested last (sorted), so the benchmarks are lost and the run fails
    _assert_clean_failure(engine, out, previous, "benchmark_unavailable")
    assert out.error_detail is not None
    assert "QQQ" in out.error_detail
    assert "SPY" in out.error_detail
    with engine.connect() as conn:
        # the tickers ingested before the outage keep their new bars; nothing else changed
        assert (conn.scalar(sa.select(sa.func.count()).select_from(BarDaily)) or 0) >= (
            bars_before or 0
        )
        assert (
            conn.scalar(
                sa.select(sa.func.count())
                .select_from(TickerScore)
                .where(TickerScore.run_id == out.run_id)
            )
            == 0
        )
    # the provider recovers: the next trigger publishes the date normally
    redo = execute_run(engine, _deps(universe, config), trade_date=END)
    _assert_published(engine, redo)


# ------------------------------------------------------------------ TS-OPS-015 / 005 database


def _terminate_others(keep_pid: int | None = None) -> int:
    """Terminate every backend of the test database except this one (a database restart)."""
    killer = sa.create_engine(db.normalize_database_url(URL), poolclass=sa.pool.NullPool)
    try:
        with killer.connect() as conn:
            me = conn.scalar(sa.select(sa.func.pg_backend_pid()))
            killed = conn.execute(
                sa.text(
                    "SELECT count(*) FILTER (WHERE pg_terminate_backend(pid)) FROM "
                    "pg_stat_activity WHERE datname = current_database() AND pid <> :me "
                    "AND (CAST(:keep AS int) IS NULL OR pid <> CAST(:keep AS int))"
                ),
                {"me": me, "keep": keep_pid},
            ).scalar_one()
    finally:
        killer.dispose()
    return int(killed)


def test_it_runs_fault_database_restart_midrun_clean_failure_previous_latest(
    engine: Engine,
    universe: FixtureUniverse,
    config: ScoringConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every connection (the lock holder included) dies inside the scoring transaction."""
    previous = _previous(engine, universe, config)
    real_row = pipeline.ticker_score_row
    fired: list[int] = []

    def restart_then_row(*args: Any, **kwargs: Any) -> Any:
        if not fired:
            fired.append(_terminate_others())
        return real_row(*args, **kwargs)

    monkeypatch.setattr(pipeline, "ticker_score_row", restart_then_row)
    out = execute_run(engine, _deps(universe, config), trade_date=END)
    assert fired
    assert fired[0] >= 2  # the scoring session and the advisory-lock session at least
    _assert_clean_failure(engine, out, previous, "internal")
    assert out.error_detail is not None
    assert "OperationalError" in out.error_detail
    with engine.connect() as conn:
        assert (
            conn.scalar(
                sa.select(sa.func.count())
                .select_from(TickerScore)
                .where(TickerScore.run_id == out.run_id)
            )
            == 0
        )
    monkeypatch.undo()
    # after the restart the pool reconnects, the lock is free, and the next run publishes
    redo = execute_run(engine, _deps(universe, config), trade_date=END)
    _assert_published(engine, redo)


def test_it_runs_publish_failure_during_commit_rolls_back_all_rows(
    engine: Engine,
    universe: FixtureUniverse,
    config: ScoringConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TS-OPS-005: the publishing connection dies after the picks are inserted, before commit."""
    previous = _previous(engine, universe, config)
    with engine.connect() as conn:
        recs_before = conn.scalar(sa.select(sa.func.count()).select_from(Recommendation))
        narr_before = conn.scalar(sa.select(sa.func.count()).select_from(Narrative))
    real_transition = getattr(publish_module, "transition")  # noqa: B009 - not re-exported
    inserted: list[int] = []

    def die_then_transition(session: Any, run_id: str, *args: Any, **kwargs: Any) -> Any:
        inserted.append(
            int(
                session.scalar(
                    sa.select(sa.func.count())
                    .select_from(Recommendation)
                    .where(Recommendation.run_id == run_id)
                )
                or 0
            )
        )
        pid = session.scalar(sa.select(sa.func.pg_backend_pid()))
        killer = sa.create_engine(db.normalize_database_url(URL), poolclass=sa.pool.NullPool)
        with killer.connect() as conn:
            conn.execute(sa.select(sa.func.pg_terminate_backend(pid)))
        killer.dispose()
        return real_transition(session, run_id, *args, **kwargs)

    monkeypatch.setattr(publish_module, "transition", die_then_transition)
    out = execute_run(engine, _deps(universe, config), trade_date=END)
    assert inserted
    assert inserted[0] > 0  # the picks were written inside the doomed transaction
    _assert_clean_failure(engine, out, previous, "internal")
    with engine.connect() as conn:
        assert conn.scalar(sa.select(sa.func.count()).select_from(Recommendation)) == recs_before
        assert conn.scalar(sa.select(sa.func.count()).select_from(Narrative)) == narr_before


# ------------------------------------------------------------------ TS-OPS-016 LLM timeout


class SilentServer:
    """A local TCP endpoint that accepts connections and never answers (a hung LLM)."""

    def __init__(self) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(64)
        self.port = self.sock.getsockname()[1]
        self.held: list[socket.socket] = []
        self.accepted = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        self.sock.settimeout(0.2)
        while not self._stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            self.accepted += 1
            self.held.append(conn)  # read nothing, answer nothing

    def close(self) -> None:
        self._stop.set()
        self._thread.join(timeout=5)
        for conn in self.held:
            conn.close()
        self.sock.close()


def test_it_runs_fault_llm_timeout_publishes_with_template_narratives(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> None:
    server = SilentServer()
    try:
        provider = OpenAICompatibleProvider(
            base_url=f"http://127.0.0.1:{server.port}/v1", model="mock-1"
        )
        narrator = LlmNarrator(provider, timeout_s=0.3)
        started = datetime.now(UTC)
        out = execute_run(engine, _deps(universe, config, narrator=narrator), trade_date=END)
        elapsed = (datetime.now(UTC) - started).total_seconds()
    finally:
        server.close()
    recs = _assert_published(engine, out)
    assert all(r.narrative is not None and r.narrative.source == "template" for r in recs)
    assert out.summary["narrative_template"] == len(recs)
    assert out.summary["narrative_llm"] == 0
    assert server.accepted == 2 * len(recs)  # two bounded attempts per pick, then template
    with engine.connect() as conn:
        rows = conn.execute(sa.select(Narrative.attempts, Narrative.rejection_reasons)).all()
        counters = {
            (r.labels["source"], r.labels["result"]): r.value
            for r in conn.execute(
                sa.select(MetricCounter.labels, MetricCounter.value).where(
                    MetricCounter.name == "supertrends_narrative_total"
                )
            )
        }
    assert all(r.attempts == 2 for r in rows)
    assert all(any(x.startswith("timeout") for x in r.rejection_reasons) for r in rows)
    n = float(len(recs))
    assert counters == {("llm", "timeout"): 2 * n, ("template", "fallback"): n}
    assert elapsed < 300  # bounded: the timeout, not the hung endpoint, decides


# ------------------------------------------------------------------ TS-OPS-017 half day


def test_it_runs_fault_half_day_session_publishes_correctly(
    engine: Engine, config: ScoringConfig
) -> None:
    half = FixtureUniverse(seed=SEED, end_date=HALF_DAY)
    before_close = datetime(2026, 11, 27, 18, 10, tzinfo=UTC)  # 13:10 New York, grace pending
    with pytest.raises(TradeDateError) as info:
        resolve_trade_date(None, now=before_close)
    assert info.value.code == SESSION_NOT_COMPLETE
    after_close = datetime(2026, 11, 27, 18, 31, tzinfo=UTC)  # 13:31, past close plus grace
    trade_date = resolve_trade_date(None, now=after_close)
    assert trade_date == HALF_DAY
    deps = RunDeps(
        market=FixtureProvider(half),
        fundamentals=FixtureFundamentals(half),
        config=config,
        symbols=SYMBOLS,
        now=after_close,
    )
    first = execute_run(engine, deps, trade_date=half.sessions[-2])  # Wednesday 25 November
    _assert_published(engine, first)
    out = execute_run(engine, deps, trade_date=trade_date)
    recs = _assert_published(engine, out)
    view = service.get_run(engine, out.run_id or "")
    assert view is not None
    assert view.summary["trade_date"] == HALF_DAY.isoformat()
    assert view.summary["excluded"] == []  # a half day never makes a ticker stale
    with engine.connect() as conn:
        last_bar, bars = conn.execute(
            sa.select(sa.func.max(BarIntraday.ts), sa.func.count()).where(
                BarIntraday.symbol == "FXA",
                BarIntraday.ts >= datetime(2026, 11, 27, 14, 30, tzinfo=UTC),
            )
        ).one()
        daily = conn.scalar(
            sa.select(sa.func.count()).select_from(BarDaily).where(BarDaily.date == HALF_DAY)
        )
        flows = set(
            conn.scalars(
                sa.select(FactorScore.quality).where(
                    FactorScore.run_id == out.run_id, FactorScore.factor_id == "flow"
                )
            )
        )
    assert last_bar == datetime(2026, 11, 27, 17, 55, tzinfo=UTC)  # last bar before 13:00
    assert bars == 42  # 3.5 hours of 5-minute bars
    assert daily == len(SYMBOLS) + 2
    assert flows == {"ok"}  # the half day counts as an intraday session
    assert {r.symbol for r in recs} <= set(SYMBOLS)


# ------------------------------------------------------------------ TS-OPS-018 intraday


def test_it_runs_fault_missing_intraday_data_uses_daily_estimate_and_flags(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> None:
    for variant in ("empty", "error"):
        if variant == "error":
            _reset(engine)
        market = Faulty(universe, intraday=True)
        market.no_intraday = variant == "empty"
        market.intraday_error = variant == "error"
        out = execute_run(engine, _deps(universe, config, market=market), trade_date=END)
        recs = _assert_published(engine, out)
        with engine.connect() as conn:
            assert conn.scalar(sa.select(sa.func.count()).select_from(BarIntraday)) == 0
            flows = dict(
                conn.execute(
                    sa.select(FactorScore.symbol, FactorScore.quality).where(
                        FactorScore.run_id == out.run_id, FactorScore.factor_id == "flow"
                    )
                ).all()
            )
        assert flows
        assert set(flows.values()) == {"daily_estimate"}
        for rec in recs:
            flow = next(f for f in rec.evidence["factors"] if f["id"] == "flow")
            assert flow["quality"] == "daily_estimate"
        view = service.get_run(engine, out.run_id or "")
        assert view is not None
        if variant == "error":
            errors = _provider_errors(view.summary)
            assert set(errors) == {*SYMBOLS, "QQQ", "SPY"}
            assert all(e[0].startswith("intraday:") for e in errors.values())
            assert view.summary["excluded"] == []


# ------------------------------------------------------------------ TS-OPS-019 delisted


def test_it_runs_fault_ticker_delisted_mid_history_excluded_run_publishes(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> None:
    market = Faulty(universe)
    gone = universe.sessions[400]  # trading stopped about a year and a half ago
    market.delisted = {"FXC": gone}
    out = execute_run(engine, _deps(universe, config, market=market), trade_date=END)
    recs = _assert_published(engine, out)
    assert "FXC" not in {r.symbol for r in recs}
    view = service.get_run(engine, out.run_id or "")
    assert view is not None
    assert {e["ticker"]: e["reason"] for e in view.summary["excluded"]} == {"FXC": "stale"}
    with engine.connect() as conn:
        row = conn.execute(
            sa.select(
                TickerScore.status, TickerScore.exclusion_reason, TickerScore.data_quality
            ).where(TickerScore.run_id == out.run_id, TickerScore.symbol == "FXC")
        ).one()
        last = conn.scalar(sa.select(sa.func.max(BarDaily.date)).where(BarDaily.symbol == "FXC"))
        active = conn.scalar(sa.text("SELECT active FROM tickers WHERE symbol = 'FXC'"))
    assert tuple(row) == ("excluded", "stale", "stale")
    assert last == gone
    assert active is False


# ------------------------------------------------------------------ TS-OPS-020 split


def _scores(engine: Engine, run_id: str) -> dict[str, tuple[Any, ...]]:
    with engine.connect() as conn:
        rows = conn.execute(
            sa.select(
                TickerScore.symbol,
                TickerScore.status,
                TickerScore.composite,
                TickerScore.display_score,
                TickerScore.st_line,
            ).where(TickerScore.run_id == run_id)
        ).all()
    return {r.symbol: tuple(r[1:]) for r in rows}


def test_it_runs_fault_split_on_run_day_refetches_and_scores_adjusted(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> None:
    """FXA splits 4:1 with the ex-date on the run day; history stored the day before is raw."""
    ex = END
    yesterday = Faulty(universe)
    yesterday.unadjusted = {"FXA": SPLIT_RATIO}  # before the split nothing is adjusted yet
    first = execute_run(
        engine, _deps(universe, config, market=yesterday), trade_date=universe.sessions[-2]
    )
    _assert_published(engine, first)
    with engine.connect() as conn:
        raw_close = conn.scalar(
            sa.select(BarDaily.close).where(
                BarDaily.symbol == "FXA", BarDaily.date == universe.sessions[-2]
            )
        )
    today = Faulty(universe)
    today.splits = {"FXA": CorporateAction("FXA", ex, "split", SPLIT_RATIO, None)}
    out = execute_run(engine, _deps(universe, config, market=today), trade_date=END)
    _assert_published(engine, out)
    with engine.connect() as conn:
        stored = conn.execute(
            sa.select(BarDaily.date, BarDaily.open, BarDaily.close, BarDaily.volume)
            .where(BarDaily.symbol == "FXA")
            .order_by(BarDaily.date)
        ).all()
        split_rows = conn.scalar(
            sa.text(
                "SELECT count(*) FROM corporate_actions WHERE symbol = 'FXA' AND kind = 'split'"
            )
        )
    adjusted = list(FixtureProvider(universe).daily_bars("FXA", stored[0].date, END))
    assert [(r.date, r.open, r.close, r.volume) for r in stored] == [
        (b.ts.date(), b.open, b.close, b.volume) for b in adjusted
    ]  # the whole history was replaced by the adjusted series
    assert raw_close is not None
    assert stored[-2].close == pytest.approx(raw_close / SPLIT_RATIO)
    assert abs(stored[-1].open / stored[-2].close - 1) < 0.1  # no 75% gap on the ex-date
    assert split_rows == 1
    # scores equal a clean database that only ever saw the adjusted series
    scored_after_split = _scores(engine, out.run_id or "")
    _reset(engine)
    clean = execute_run(engine, _deps(universe, config), trade_date=END)
    assert clean.status == "published", clean.error_detail
    assert scored_after_split == _scores(engine, clean.run_id or "")
