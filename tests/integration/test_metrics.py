# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Run-side metrics on /metrics against real Postgres (S6-T05, TS-OPS-022, TS-NAR-013).

Runs only when SUPERTRENDS_IT_DATABASE_URL is set. The data is the synthetic fixture dataset.
"""

from __future__ import annotations

import os
from collections.abc import Iterator, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from fastapi.testclient import TestClient
from prometheus_client import CollectorRegistry
from prometheus_client.exposition import generate_latest
from prometheus_client.parser import text_string_to_metric_families
from sqlalchemy import Engine

from supertrends.api.app import create_app
from supertrends.api.collector import RunMetricsCollector
from supertrends.data import db
from supertrends.data.call_recorder import DbCallRecorder
from supertrends.data.providers.fixture import FixtureFundamentals, FixtureProvider, FixtureUniverse
from supertrends.data.providers.recording import CallRecord
from supertrends.narrative.provider import NarrativeProviderError
from supertrends.runs.narrator import LlmNarrator
from supertrends.runs.orchestrator import RunDeps, execute_run
from supertrends.scoring.config import load_scoring_config
from supertrends.settings import Settings

URL = os.environ.get("SUPERTRENDS_IT_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="set SUPERTRENDS_IT_DATABASE_URL to run")

ROOT = Path(__file__).resolve().parents[2]
END = date(2026, 11, 13)
SYMBOLS = [f"FX{c}" for c in "ABCDEFGHIJKL"]
AFTER_CLOSE = datetime(2026, 11, 13, 23, 30, tzinfo=UTC)  # 18:30 ET on the session date
AFTER_DEADLINE = datetime(2026, 11, 14, 0, 30, tzinfo=UTC)  # 19:30 ET
NEXT_EVENING = datetime(2026, 11, 17, 1, 0, tzinfo=UTC)  # 20:00 ET, Mon 16 Nov: no run yet

Samples = dict[tuple[str, tuple[tuple[str, str], ...]], float]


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


def _scrape(engine: Engine, now: datetime) -> Samples:
    registry = CollectorRegistry()
    registry.register(RunMetricsCollector(lambda: engine, now=lambda: now, ttl=0))
    text = generate_latest(registry).decode()
    out: Samples = {}
    for family in text_string_to_metric_families(text):
        for s in family.samples:
            out[(s.name, tuple(sorted(s.labels.items())))] = s.value
    return out


def _value(samples: Samples, name: str, **labels: str) -> float:
    return samples[(name, tuple(sorted(labels.items())))]


class ShortProvider(FixtureProvider):
    """Fixture data where FXA keeps only 60 bars (excluded: insufficient_history)."""

    def daily_bars(self, symbol: str, start: date, end: date) -> Sequence[Any]:
        bars = list(super().daily_bars(symbol, start, end))
        return bars[-60:] if symbol == "FXA" else bars


@pytest.fixture
def published(engine: Engine) -> Engine:
    universe = FixtureUniverse(seed=20261114, end_date=END)
    deps = RunDeps(
        market=ShortProvider(universe),
        fundamentals=FixtureFundamentals(universe),
        config=load_scoring_config(ROOT / "config" / "scoring.yaml"),
        symbols=SYMBOLS,
    )
    out = execute_run(engine, deps, trade_date=END)
    assert out.status == "published", out.error_detail
    return engine


def test_it_ops_metrics_emitted_run_duration_state_total_excluded_freshness_picks(
    published: Engine,
) -> None:
    """TS-OPS-022, TS-NAR-013: every run-side series is present with plausible values."""
    s = _scrape(published, AFTER_CLOSE)
    assert _value(s, "supertrends_run_duration_seconds") >= 0
    assert _value(s, "supertrends_run_state_total", state="published") == 1
    assert _value(s, "supertrends_run_state_total", state="queued") == 1
    assert _value(s, "supertrends_tickers_scored") == len(SYMBOLS) - 1
    assert _value(s, "supertrends_tickers_excluded", reason="insufficient_history") == 1
    assert _value(s, "supertrends_tickers_excluded", reason="unresolved") == 0
    assert _value(s, "supertrends_data_freshness_seconds") == 0
    buys = _value(s, "supertrends_picks_published", side="buy")
    sells = _value(s, "supertrends_picks_published", side="sell")
    assert buys + sells > 0
    assert _value(s, "supertrends_narrative_total", source="template", result="accepted") == (
        buys + sells
    )
    assert _value(s, "supertrends_narrative_tokens", kind="prompt") == 0  # template: no LLM
    assert _value(s, "supertrends_narrative_tokens", kind="completion") == 0
    # GD-030: the template provider is not a fallback.
    assert _value(s, "supertrends_run_narrative_fallback_ratio") == 0.0
    assert _value(s, "supertrends_last_published_run_timestamp_seconds") > 0
    assert _value(s, "supertrends_publication_overdue") == 0
    assert _value(s, "supertrends_collector_errors_total") == 0


class _FailingLlm:
    """An LLM provider whose endpoint is down: every attempt errors, so the writer falls back."""

    name = "openai_compatible"

    def generate(self, evidence: Any, *, temperature: float, timeout_s: float) -> Any:
        raise NarrativeProviderError("error", "endpoint down")

    def status(self) -> Any:  # pragma: no cover - not used by the writer
        raise NotImplementedError


def test_it_ops_narrative_fallback_ratio_counts_real_fallbacks_when_llm_fails(
    engine: Engine,
) -> None:
    """TS-OPS-850 (GD-030): a configured LLM that fails makes every narrative a real fallback."""
    universe = FixtureUniverse(seed=20261114, end_date=END)
    deps = RunDeps(
        market=ShortProvider(universe),
        fundamentals=FixtureFundamentals(universe),
        config=load_scoring_config(ROOT / "config" / "scoring.yaml"),
        symbols=SYMBOLS,
        narrator=LlmNarrator(_FailingLlm(), timeout_s=1.0),  # type: ignore[arg-type]
    )
    out = execute_run(engine, deps, trade_date=END)
    assert out.status == "published", out.error_detail
    s = _scrape(engine, AFTER_CLOSE)
    assert _value(s, "supertrends_run_narrative_fallback_ratio") == 1.0
    assert _value(s, "supertrends_narrative_total", source="template", result="fallback") > 0


def test_it_ops_publication_overdue_and_freshness_when_next_session_has_no_run(
    published: Engine,
) -> None:
    """The overdue and stale gauges that drive the alerts (TS-OPS-025)."""
    s = _scrape(published, NEXT_EVENING)
    assert _value(s, "supertrends_publication_overdue") == 1
    assert _value(s, "supertrends_data_freshness_seconds") > 0


def test_it_ops_publication_not_overdue_before_deadline_on_an_empty_database(
    engine: Engine,
) -> None:
    before = datetime(2026, 11, 13, 22, 0, tzinfo=UTC)  # 17:00 ET
    s = _scrape(engine, before)
    assert _value(s, "supertrends_publication_overdue") == 0
    s = _scrape(engine, AFTER_DEADLINE)
    assert _value(s, "supertrends_publication_overdue") == 1
    assert ("supertrends_tickers_scored", ()) not in s  # no published run, no run gauges


def test_it_ops_provider_calls_increment_request_and_rate_limited_counters(
    engine: Engine,
) -> None:
    recorder = DbCallRecorder(engine)
    for status, cache in ((200, False), (200, False), (429, False), (503, False), (None, False)):
        recorder.record(CallRecord("massive", "/v2/x", {}, status, 12.0, cache))
    recorder.record(CallRecord("massive", "/v2/x", {}, 200, 0.0, True))
    s = _scrape(engine, AFTER_CLOSE)
    req = "supertrends_provider_requests_total"
    assert _value(s, req, provider="massive", status="2xx") == 2
    assert _value(s, req, provider="massive", status="429") == 1
    assert _value(s, req, provider="massive", status="5xx") == 1
    assert _value(s, req, provider="massive", status="error") == 1
    assert _value(s, req, provider="massive", status="cache") == 1
    assert _value(s, "supertrends_provider_rate_limited_total", provider="massive") == 1


def test_it_ops_metrics_endpoint_serves_run_metrics_and_survives_unreachable_database(
    published: Engine,
) -> None:
    settings = Settings(_env_file=None, database_url=URL)  # type: ignore[arg-type]
    with TestClient(create_app(settings=settings), base_url="http://localhost") as client:
        body = client.get("/metrics").text
    assert "supertrends_run_state_total" in body
    assert "supertrends_publication_overdue" in body
    assert URL not in body
    assert "FXA" not in body  # no ticker ever reaches a label
    dead = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://u:p@127.0.0.1:1/none",  # type: ignore[arg-type]
    )
    with TestClient(create_app(settings=dead), base_url="http://localhost") as client:
        response = client.get("/metrics")
    assert response.status_code == 200
    assert "supertrends_collector_errors_total 1.0" in response.text
    assert (
        "supertrends_http_requests_total" in response.text
        or "supertrends_build_info" in response.text
    )


def test_it_ops_collector_reads_are_cached_between_scrapes(engine: Engine) -> None:
    calls: list[int] = []

    def factory() -> Engine:
        calls.append(1)
        return engine

    collector = RunMetricsCollector(factory, now=lambda: AFTER_CLOSE, ttl=60)
    first = list(collector.collect())
    second = list(collector.collect())
    assert len(first) == len(second)
    assert len(calls) == 1
    assert collector.errors == 0
