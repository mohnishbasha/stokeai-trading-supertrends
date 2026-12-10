# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""The worker loop and `supertrends worker` (ADR-020, ADR-075; S3-T12; TS-DEP-131 to 133)."""

from __future__ import annotations

import threading
from datetime import date
from typing import Any

import pytest
from sqlalchemy.exc import OperationalError
from typer.testing import CliRunner

from supertrends.cli.main import app
from supertrends.runs import service, worker
from supertrends.runs.orchestrator import RunOutcome

DAY = date(2026, 11, 13)
OUTCOME = RunOutcome("published", DAY, run_id="01JA0000000000000000000001", summary={})


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUPERTRENDS_DATABASE_URL", "postgresql://u:p@127.0.0.1:1/none")
    monkeypatch.setenv("SUPERTRENDS_MARKET_PROVIDER", "fixture")
    monkeypatch.setenv("SUPERTRENDS_FUNDAMENTALS_PROVIDER", "fixture")


def test_unit_worker_once_executes_the_next_queued_run_and_exits_0(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TS-DEP-131: `worker --once` runs one queued run through the shared service call."""
    calls: list[Any] = []

    def fake(_engine: Any, deps: Any, **_kw: Any) -> RunOutcome:
        calls.append(deps)
        return OUTCOME

    monkeypatch.setattr(service, "run_next_queued", fake)
    result = CliRunner().invoke(app, ["worker", "--once"])
    assert result.exit_code == 0, result.output
    assert len(calls) == 1
    assert f"published {OUTCOME.run_id}" in result.output


def test_unit_worker_once_with_nothing_queued_prints_idle_and_exits_0(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TS-DEP-132: an empty queue is not an error."""
    monkeypatch.setattr(service, "run_next_queued", lambda *_a, **_k: None)
    result = CliRunner().invoke(app, ["worker", "--once"])
    assert result.exit_code == 0, result.output
    assert "idle" in result.output


def test_unit_worker_loop_polls_until_stopped_and_survives_a_database_error() -> None:
    """TS-DEP-133: the loop runs queued work back to back, sleeps when idle, outlives DB errors."""
    stop = threading.Event()
    script: list[Any] = [OUTCOME, None, OperationalError("s", {}, Exception("down")), OUTCOME]
    seen: list[int] = []

    def next_queued() -> RunOutcome | None:
        seen.append(len(seen))
        if not script:
            stop.set()
            return None
        item = script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    executed = worker.run_worker(next_queued, poll_seconds=0.01, stop=stop)
    assert executed == 2
    assert len(seen) == 5


def test_unit_worker_loop_beats_before_every_poll() -> None:
    """TS-DEP-152: `beat` runs before each poll, so the heartbeat stays fresh while idle."""
    stop = threading.Event()
    events: list[str] = []

    def next_queued() -> RunOutcome | None:
        events.append("poll")
        if events.count("poll") == 3:
            stop.set()
        return None

    worker.run_worker(next_queued, poll_seconds=0.0, stop=stop, beat=lambda: events.append("beat"))
    assert events == ["beat", "poll"] * 3
