# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""The daily run orchestrator end to end against real Postgres (S3-T07, TEST_PLAN section 10.15).

Runs only when SUPERTRENDS_IT_DATABASE_URL is set. Every test migrates in its own fixture and
downgrades to base afterwards. The data is the synthetic fixture dataset; no network is used.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import textwrap
import threading
import time
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import jsonschema
import pytest
import sqlalchemy as sa
from alembic import command
from sqlalchemy import Engine

from supertrends.data import db
from supertrends.data.models import MetricCounter, Narrative, Recommendation, Run
from supertrends.data.providers.fixture import FixtureFundamentals, FixtureProvider, FixtureUniverse
from supertrends.narrative.evidence import evidence_schema
from supertrends.narrative.provider import OpenAICompatibleProvider
from supertrends.runs import orchestrator, service
from supertrends.runs.narrator import LlmNarrator, MinimalNarrator, NarratedPick, PickContext
from supertrends.runs.orchestrator import RunDeps, RunOutcome, execute_run
from supertrends.runs.state import RunState
from supertrends.scoring.config import ScoringConfig, load_scoring_config

URL = os.environ.get("SUPERTRENDS_IT_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="set SUPERTRENDS_IT_DATABASE_URL to run")

ROOT = Path(__file__).resolve().parents[2]
SEED = 20261114
END = date(2026, 11, 13)
SYMBOLS = [f"FX{c}" for c in "ABCDEFGHIJKL"]
ORDER = ["queued", "ingesting", "computing", "scoring", "selecting", "narrating", "published"]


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


class ShapedProvider(FixtureProvider):
    """Fixture data with a few symbols cut short: `short` keeps 60 bars, `stale` stops early."""

    def __init__(self, universe: FixtureUniverse, *, short: str, stale: str) -> None:
        super().__init__(universe)
        self.short = short
        self.stale = stale

    def daily_bars(self, symbol: str, start: date, end: date) -> Sequence[Any]:
        bars = list(super().daily_bars(symbol, start, end))
        if symbol == self.short:
            return bars[-60:]
        if symbol == self.stale:
            return bars[:-5]
        return bars

    def grouped_daily(self, session: date) -> Sequence[Any]:
        return [b for b in super().grouped_daily(session) if b.symbol != self.stale]


class JumpProvider(FixtureProvider):
    """Fixture data where `symbol` jumps 78 percent from `cut` on, with no split recorded."""

    def __init__(self, universe: FixtureUniverse, *, symbol: str, cut: date) -> None:
        super().__init__(universe)
        self.symbol = symbol
        self.cut = cut

    def _scaled(self, bars: Sequence[Any]) -> list[Any]:
        return [
            replace(
                b, open=b.open * 1.78, high=b.high * 1.78, low=b.low * 1.78, close=b.close * 1.78
            )
            if b.symbol == self.symbol and b.ts.date() >= self.cut
            else b
            for b in bars
        ]

    def daily_bars(self, symbol: str, start: date, end: date) -> Sequence[Any]:
        return self._scaled(super().daily_bars(symbol, start, end))

    def grouped_daily(self, session: date) -> Sequence[Any]:
        return self._scaled(super().grouped_daily(session))


def _deps(
    universe: FixtureUniverse, config: ScoringConfig, *, market: Any = None, **kw: Any
) -> RunDeps:
    return RunDeps(
        market=market or FixtureProvider(universe),
        fundamentals=FixtureFundamentals(universe),
        config=config,
        symbols=SYMBOLS,
        **kw,
    )


def _picks(engine: Engine, run_id: str) -> list[tuple[Any, ...]]:
    return [
        (r.side, r.rank, r.symbol, r.display_score, r.confidence, r.band, dict(r.evidence))
        for r in service.recommendations_for_run(engine, run_id)
    ]


def _run_count(engine: Engine) -> int:
    with engine.connect() as conn:
        return int(conn.scalar(sa.select(sa.func.count()).select_from(Run)) or 0)


class Probe:
    """A narrator that runs a callback (against the database) before delegating."""

    def __init__(self, callback: Any) -> None:
        self.callback = callback

    def narrate(self, ctx: PickContext) -> NarratedPick:
        self.callback()
        return MinimalNarrator().narrate(ctx)


def test_it_runs_state_machine_transitions_queued_to_published_in_order(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> None:
    seen: list[str] = []
    out = execute_run(
        engine, _deps(universe, config), trade_date=END, progress=lambda _r, s: seen.append(s.value)
    )
    assert out.status == "published", out.error_detail
    assert out.run_id is not None
    view = service.get_run(engine, out.run_id)
    assert view is not None
    assert [t.to_state for t in view.transitions] == ORDER
    assert [t.from_state for t in view.transitions] == [None, *ORDER[:-1]]
    assert view.state == "published"
    assert seen == ORDER
    assert view.summary["trade_date"] == END.isoformat()


def test_it_runs_publish_writes_recommendations_and_published_at_in_single_transaction(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> None:
    during: dict[str, Any] = {}

    def look() -> None:
        with engine.connect() as conn:
            during["recs"] = conn.scalar(sa.select(sa.func.count()).select_from(Recommendation))
            during["published"] = conn.scalar(
                sa.select(sa.func.count()).select_from(Run).where(Run.published_at.is_not(None))
            )

    out = execute_run(engine, _deps(universe, config, narrator=Probe(look)), trade_date=END)
    assert out.status == "published", out.error_detail
    assert during == {"recs": 0, "published": 0}  # nothing visible before the publish commit
    assert out.run_id is not None
    recs = service.recommendations_for_run(engine, out.run_id)
    assert recs
    view = service.get_run(engine, out.run_id)
    assert view is not None
    assert view.published_at is not None
    assert len(view.summary["buys"]) + len(view.summary["sells"]) == len(recs)
    assert service.latest_published_run(engine) is not None


def test_it_runs_publish_stores_full_evidence_and_template_narrative(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> None:
    out = execute_run(engine, _deps(universe, config), trade_date=END)
    assert out.run_id is not None
    recs = service.recommendations_for_run(engine, out.run_id)
    assert recs
    validator = jsonschema.Draft202012Validator(evidence_schema())
    for rec in recs:
        validator.validate(dict(rec.evidence))
        assert rec.narrative is not None
        assert rec.narrative.source == "template"
        assert rec.symbol in rec.narrative.text
        assert rec.disclaimer
    assert out.summary["narrative_template"] == len(recs)
    assert out.summary["narrative_errors"] == 0
    with engine.connect() as conn:
        assert conn.scalar(sa.select(sa.func.count()).select_from(Narrative)) == len(recs)


def test_it_runs_narrator_failure_falls_back_to_minimal_and_run_publishes(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> None:
    class Boom:
        def narrate(self, ctx: PickContext) -> NarratedPick:
            raise RuntimeError("narrator broke")

    out = execute_run(engine, _deps(universe, config, narrator=Boom()), trade_date=END)
    assert out.status == "published"
    assert out.run_id is not None
    recs = service.recommendations_for_run(engine, out.run_id)
    assert out.summary["narrative_errors"] == len(recs) > 0
    assert all(r.narrative is None and r.evidence["disclaimer"] for r in recs)


_CHILD = (
    textwrap.dedent(
        """
    import sys, time
    from datetime import date
    from pathlib import Path
    from supertrends.data import db
    from supertrends.data.providers.fixture import FixtureFundamentals, FixtureProvider
    from supertrends.data.providers.fixture import FixtureUniverse
    from supertrends.runs.orchestrator import RunDeps, execute_run
    from supertrends.scoring.config import load_scoring_config

    class Hang:
        def narrate(self, ctx):
            Path(sys.argv[3]).write_text("narrating")
            time.sleep(120)

    url, root, flag = sys.argv[1], sys.argv[2], sys.argv[3]
    u = FixtureUniverse(seed=__SEED__, end_date=date(2026, 11, 13))
    deps = RunDeps(
        market=FixtureProvider(u),
        fundamentals=FixtureFundamentals(u),
        config=load_scoring_config(root + "/config/scoring.yaml"),
        symbols=__SYMBOLS__,
        narrator=Hang(),
    )
    execute_run(db.create_db_engine(url=url), deps, trade_date=date(2026, 11, 13))
    """
    )
    .replace("__SEED__", str(SEED))
    .replace("__SYMBOLS__", repr(SYMBOLS))
)


def test_it_runs_publish_midrun_process_kill_previous_run_stays_latest(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig, tmp_path: Path
) -> None:
    previous_date = universe.sessions[-2]
    first = execute_run(engine, _deps(universe, config), trade_date=previous_date)
    assert first.status == "published"
    before = service.latest_published_run(engine)
    assert before is not None
    assert before.id == first.run_id
    flag = tmp_path / "narrating.flag"
    proc = subprocess.Popen(
        [sys.executable, "-c", _CHILD, URL, str(ROOT), str(flag)],
        env={**os.environ, "SUPERTRENDS_IT_DATABASE_URL": URL},
    )
    try:
        deadline = time.monotonic() + 90
        while not flag.exists():
            assert proc.poll() is None, "the run process exited before narrating"
            assert time.monotonic() < deadline, "the run never reached narrating"
            time.sleep(0.1)
        proc.send_signal(signal.SIGKILL)  # no cleanup handler can run
        proc.wait(timeout=30)
    finally:
        if proc.poll() is None:
            proc.kill()
    after = service.latest_published_run(engine)
    assert after is not None
    assert after.id == before.id  # the previous run is still the latest
    with engine.connect() as conn:
        orphan = conn.execute(
            sa.select(Run.id, Run.state, Run.published_at).where(Run.id != first.run_id)
        ).one()
        assert orphan.state == RunState.NARRATING.value
        assert orphan.published_at is None
        assert conn.scalar(sa.select(sa.func.count()).select_from(Recommendation)) == len(
            service.recommendations_for_run(engine, first.run_id or "")
        )
    # the next executor reaps the orphan as abandoned and publishes normally
    redo = execute_run(engine, _deps(universe, config), trade_date=END)
    assert redo.status == "published"
    reaped = service.get_run(engine, orphan.id)
    assert reaped is not None
    assert reaped.state == "failed"


def test_it_runs_failed_run_leaves_previous_published_run_as_latest(
    engine: Engine,
    universe: FixtureUniverse,
    config: ScoringConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = execute_run(engine, _deps(universe, config), trade_date=universe.sessions[-2])
    assert first.status == "published"

    def boom(*_a: Any, **_k: Any) -> None:
        raise RuntimeError("selection exploded")

    monkeypatch.setattr(orchestrator, "_select", boom)
    bad = execute_run(engine, _deps(universe, config), trade_date=END)
    assert bad.status == "failed"
    assert bad.error_code == "internal"
    assert bad.run_id is not None
    failed = service.get_run(engine, bad.run_id)
    assert failed is not None
    assert failed.state == "failed"
    assert failed.published_at is None
    assert failed.error_detail
    assert "selection exploded" in failed.error_detail
    latest = service.latest_published_run(engine)
    assert latest is not None
    assert latest.id == first.run_id
    assert service.recommendations_for_run(engine, bad.run_id) == []


def test_it_runs_two_simultaneous_triggers_one_run_one_already_running_response(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> None:
    gate = threading.Event()
    started = threading.Event()

    def hold() -> None:
        started.set()
        assert gate.wait(timeout=60)

    deps = _deps(universe, config, narrator=Probe(hold))
    barrier = threading.Barrier(2)

    def trigger() -> RunOutcome:
        barrier.wait(timeout=30)
        return execute_run(engine, deps, trade_date=END)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(trigger), pool.submit(trigger)]
        assert started.wait(timeout=90)  # the winner is mid-run, holding the lock
        loser = next(f for f in futures if f.done()).result(timeout=30)
        assert loser.status == "already_running"
        assert loser.run_id is None
        gate.set()
        outcomes = [f.result(timeout=90) for f in futures]
    assert sorted(o.status for o in outcomes) == ["already_running", "published"]
    assert _run_count(engine) == 1
    # the API path also refuses a second active run
    queued = service.trigger_run(engine, config, trade_date=universe.sessions[-3])
    assert queued.status == "queued"
    again = service.trigger_run(engine, config, trade_date=universe.sessions[-4])
    assert again.status == "already_running"
    assert again.active_run_id == queued.run_id


def test_it_runs_rerun_same_date_new_row_supersedes_only_on_success_both_stored(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> None:
    one = execute_run(engine, _deps(universe, config), trade_date=END)
    two = execute_run(engine, _deps(universe, config), trade_date=END)
    assert one.status == two.status == "published"
    assert one.run_id
    assert two.run_id
    assert one.run_id != two.run_id
    old = service.get_run(engine, one.run_id)
    new = service.get_run(engine, two.run_id)
    assert old is not None
    assert new is not None
    assert old.superseded_by == new.id
    assert new.superseded_by is None
    latest = service.latest_published_run(engine)
    assert latest is not None
    assert latest.id == new.id
    current = service.published_run_for_date(engine, END)
    assert current is not None
    assert current.id == new.id
    # both runs keep their recommendations
    assert service.recommendations_for_run(engine, one.run_id)
    assert service.recommendations_for_run(engine, two.run_id)


def test_it_runs_rerun_same_date_failing_keeps_old_run_published(
    engine: Engine,
    universe: FixtureUniverse,
    config: ScoringConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    one = execute_run(engine, _deps(universe, config), trade_date=END)
    assert one.status == "published"
    assert one.run_id is not None
    kept = _picks(engine, one.run_id)

    def boom(*_a: Any, **_k: Any) -> None:
        raise RuntimeError("scoring exploded")

    monkeypatch.setattr(orchestrator, "_select", boom)
    two = execute_run(engine, _deps(universe, config), trade_date=END)
    assert two.status == "failed"
    old = service.get_run(engine, one.run_id)
    assert old is not None
    assert old.superseded_by is None
    assert old.published_at is not None
    current = service.published_run_for_date(engine, END)
    assert current is not None
    assert current.id == one.run_id
    assert _picks(engine, one.run_id) == kept


def test_it_runs_summary_lists_stale_and_insufficient_history_exclusions_with_reasons(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> None:
    market = ShapedProvider(universe, short="FXK", stale="FXL")
    out = execute_run(engine, _deps(universe, config, market=market), trade_date=END)
    assert out.status == "published", out.error_detail
    assert out.run_id is not None
    view = service.get_run(engine, out.run_id)
    assert view is not None
    excluded = {e["ticker"]: e["reason"] for e in view.summary["excluded"]}
    assert excluded == {"FXK": "insufficient_history", "FXL": "stale"}
    assert view.summary["quality_counts"]["stale"] == 1
    assert view.summary["quality_counts"]["insufficient_history"] == 1
    picked = {r.symbol for r in service.recommendations_for_run(engine, out.run_id)}
    assert not picked & {"FXK", "FXL"}


def test_it_runs_inconsistent_history_is_excluded_and_never_picked(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> None:
    # TS-ING-913 (ADR-140): an unexplained recent jump excludes the ticker with its own reason.
    market = JumpProvider(universe, symbol="FXC", cut=universe.sessions[-3])
    out = execute_run(engine, _deps(universe, config, market=market), trade_date=END)
    assert out.status == "published", out.error_detail
    assert out.run_id is not None
    view = service.get_run(engine, out.run_id)
    assert view is not None
    excluded = {e["ticker"]: e["reason"] for e in view.summary["excluded"]}
    assert excluded == {"FXC": "inconsistent"}
    assert view.summary["quality_counts"]["inconsistent"] == 1
    picked = {r.symbol for r in service.recommendations_for_run(engine, out.run_id)}
    assert "FXC" not in picked


def test_it_runs_inconsistent_benchmark_history_fails_the_run(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> None:
    # TS-ING-913: a benchmark on a broken series would skew the market regime for every ticker.
    market = JumpProvider(universe, symbol="SPY", cut=universe.sessions[-3])
    out = execute_run(engine, _deps(universe, config, market=market), trade_date=END)
    assert out.status == "failed"
    assert out.error_code == "benchmark_unavailable"
    assert out.error_detail is not None
    assert "SPY" in out.error_detail
    assert "jump" in out.error_detail


def test_it_runs_daily_twice_from_clean_databases_identical_picks(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> None:
    results = []
    for _ in range(2):
        _downgrade(engine)
        db.migrate(engine)
        out = execute_run(engine, _deps(universe, config), trade_date=END)
        assert out.status == "published", out.error_detail
        assert out.run_id is not None
        picks = _picks(engine, out.run_id)
        assert picks
        results.append((picks, out.summary["config_hash"]))
    assert results[0] == results[1]


def test_it_runs_market_regime_computed_from_benchmarks_and_adjustments_stored(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> None:
    """TS-REG-030: SPY and QQQ are not in the run's symbols yet set `runs.market_regime`."""
    assert "SPY" not in SYMBOLS
    assert "QQQ" not in SYMBOLS
    out = execute_run(engine, _deps(universe, config), trade_date=END)
    assert out.status == "published", out.error_detail
    with engine.connect() as conn:
        regime = conn.scalar(sa.select(Run.market_regime).where(Run.id == out.run_id))
        rows = conn.execute(
            sa.text(
                "SELECT symbol, regime, adjustments, buy_threshold, sell_threshold "
                "FROM ticker_scores WHERE run_id = :r AND adjustments IS NOT NULL"
            ),
            {"r": out.run_id},
        ).all()
    assert regime in {"risk_on", "risk_off", "neutral"}
    assert rows
    fired = [a for r in rows for a in r.adjustments]
    assert any("regime" in a for a in fired)
    for r in rows:
        buy = float(r.buy_threshold)
        assert buy == 65 + 5 * sum("buy threshold +5" in a for a in r.adjustments)
        assert float(r.sell_threshold) == 35 - 5 * sum(
            "sell threshold -5" in a for a in r.adjustments
        )


_VALID_LLM_TEXT = (
    "The daily Supertrend leads this pick and the close sits against the 34/50 EMA cloud. "
    "The largest contributions come from the trend factors in the pick's direction. "
    "The invalidation rule is stated in the evidence."
)


def _llm_narrator(handler: Any) -> Any:
    provider = OpenAICompatibleProvider(
        base_url="http://llm.test/v1", model="mock-1", transport=httpx.MockTransport(handler)
    )
    return LlmNarrator(provider, timeout_s=2.0)


def _ok_handler(request: Any) -> Any:
    body = {
        "model": "mock-1",
        "choices": [{"message": {"content": _VALID_LLM_TEXT}}],
        "usage": {"prompt_tokens": 500, "completion_tokens": 60},
    }
    return httpx.Response(200, json=body)


def _counters(engine: Engine) -> dict[tuple[str, str], float]:
    with engine.connect() as conn:
        rows = conn.execute(
            sa.select(MetricCounter.labels, MetricCounter.value).where(
                MetricCounter.name == "supertrends_narrative_total"
            )
        ).all()
    return {(r.labels["source"], r.labels["result"]): r.value for r in rows}


def test_it_narrative_mock_endpoint_run_publishes_llm_narratives(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> None:
    """TS-NAR-036, TS-NAR-030, TS-NAR-031 (accepted)."""
    out = execute_run(
        engine, _deps(universe, config, narrator=_llm_narrator(_ok_handler)), trade_date=END
    )
    assert out.status == "published", out.error_detail
    assert out.run_id is not None
    recs = service.recommendations_for_run(engine, out.run_id)
    assert recs
    assert out.summary["narrative_llm"] == len(recs)
    with engine.connect() as conn:
        rows = conn.execute(sa.select(Narrative)).all()
    assert len(rows) == len(recs)
    for row in rows:
        assert (row.source, row.model, row.prompt_version) == ("llm", "mock-1", "v1")
        assert (row.tokens_in, row.tokens_out, row.attempts) == (500, 60, 1)
    assert _counters(engine) == {("llm", "accepted"): float(len(recs))}


def test_it_narrative_endpoint_unreachable_publishes_with_source_template(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> None:
    """S5-T02 acceptance, TS-NAR-027, TS-OPS-016 shape, TS-NAR-031 (fallback)."""

    def refused(request: Any) -> Any:
        raise httpx.ConnectError("refused", request=request)

    out = execute_run(
        engine, _deps(universe, config, narrator=_llm_narrator(refused)), trade_date=END
    )
    assert out.status == "published", out.error_detail
    assert out.run_id is not None
    recs = service.recommendations_for_run(engine, out.run_id)
    assert all(r.narrative is not None and r.narrative.source == "template" for r in recs)
    assert out.summary["narrative_template"] == len(recs)
    n = float(len(recs))
    assert _counters(engine) == {("llm", "error"): 2 * n, ("template", "fallback"): n}


def test_it_narrative_rejected_twice_counts_rejected_and_stores_reasons(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> None:
    """TS-NAR-029 and TS-NAR-031 (rejected)."""

    def bad(request: Any) -> Any:
        body = {"model": "mock-1", "choices": [{"message": {"content": "It will rise 999.5."}}]}
        return httpx.Response(200, json=body)

    out = execute_run(engine, _deps(universe, config, narrator=_llm_narrator(bad)), trade_date=END)
    assert out.status == "published", out.error_detail
    with engine.connect() as conn:
        rows = conn.execute(sa.select(Narrative)).all()
    assert rows
    for row in rows:
        assert (row.source, row.model, row.attempts) == ("template", "mock-1", 2)
        assert "banned:will" in row.rejection_reasons
    n = float(len(rows))
    assert _counters(engine) == {("llm", "rejected"): 2 * n, ("template", "fallback"): n}


def test_it_narrative_failure_never_changes_score_rank_or_selection(
    engine: Engine, universe: FixtureUniverse, config: ScoringConfig
) -> None:
    """TS-NAR-032: template, valid LLM, invalid LLM and a timeout give identical picks."""

    def timeout(request: Any) -> Any:
        raise httpx.ReadTimeout("slow", request=request)

    def bad(request: Any) -> Any:
        return httpx.Response(200, json={"choices": [{"message": {"content": "Guaranteed."}}]})

    seen = []
    for narrator in (
        None,
        _llm_narrator(_ok_handler),
        _llm_narrator(bad),
        _llm_narrator(timeout),
    ):
        if seen:  # one published run per date: start each variant from a clean schema
            _downgrade(engine)
            db.migrate(engine)
        kw = {} if narrator is None else {"narrator": narrator}
        out = execute_run(engine, _deps(universe, config, **kw), trade_date=END)
        assert out.status == "published", out.error_detail
        assert out.run_id is not None
        seen.append([(p[0], p[1], p[2], p[3], p[4], p[5]) for p in _picks(engine, out.run_id)])
    assert seen[0]
    assert all(s == seen[0] for s in seen[1:])
