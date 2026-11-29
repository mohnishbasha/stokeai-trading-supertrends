# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""`supertrends worker` (ADR-020, TS-OPS-141 to TS-OPS-145; S3-T12).

`service.run_next_queued` is faked; the real claim and drive run in tests/integration/test_runs.py.
"""

from __future__ import annotations

import signal
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.exc import OperationalError
from typer.testing import CliRunner

from supertrends.cli import main as cli
from supertrends.cli.main import app
from supertrends.runs import service
from supertrends.runs.orchestrator import RunOutcome
from supertrends.runs.state import RunState

DAY = date(2026, 11, 13)
RUN_ID = "01JA0000000000000000000002"


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(cli, "WORKER_HEARTBEAT", tmp_path / "worker.heartbeat")
    monkeypatch.setenv("SUPERTRENDS_DATABASE_URL", "postgresql://u:p@127.0.0.1:1/none")
    monkeypatch.setenv("SUPERTRENDS_MARKET_PROVIDER", "fixture")
    monkeypatch.setenv("SUPERTRENDS_FUNDAMENTALS_PROVIDER", "fixture")
    monkeypatch.setenv("SUPERTRENDS_FIXTURE_END_DATE", "2026-11-13")


def _fake_next(monkeypatch: pytest.MonkeyPatch, results: list[Any]) -> list[Any]:
    """Each call pops the next result: None (idle), a RunOutcome, or an exception to raise."""
    calls: list[Any] = []

    def fake(_engine: Any, deps: Any, *, progress: Any = None) -> RunOutcome | None:
        calls.append(deps)
        result = results.pop(0)
        if isinstance(result, BaseException):
            raise result
        if isinstance(result, RunOutcome) and result.run_id and progress:
            progress(result.run_id, RunState.INGESTING)
            progress(result.run_id, RunState(result.status))
        return result

    monkeypatch.setattr(service, "run_next_queued", fake)
    return calls


def test_unit_cli_worker_once_idle_exits_0(monkeypatch: pytest.MonkeyPatch) -> None:
    """TS-OPS-141: `--once` with no queued run reports idle and exits 0."""
    calls = _fake_next(monkeypatch, [None])
    result = CliRunner().invoke(app, ["worker", "--once"])
    assert result.exit_code == 0, result.output
    assert len(calls) == 1
    assert calls[0].symbols is None  # the scored watchlist, as for the CronJob
    assert calls[0].queued_timeout_seconds == 600
    assert "no queued run" in result.output


def test_unit_cli_worker_once_executes_one_queued_run(monkeypatch: pytest.MonkeyPatch) -> None:
    """TS-OPS-142: `--once` drives one queued run, prints its states, exits 0 when published."""
    _fake_next(monkeypatch, [RunOutcome("published", DAY, run_id=RUN_ID)])
    result = CliRunner().invoke(app, ["worker", "--once"])
    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    assert f"{RUN_ID} ingesting" in lines
    assert f"{RUN_ID} published" in lines
    assert lines[-1] == f"run {RUN_ID} for 2026-11-13: published"


def test_unit_cli_worker_once_failed_run_exits_1(monkeypatch: pytest.MonkeyPatch) -> None:
    """TS-OPS-142: a failed run is reported with its error code and `--once` exits 1."""
    _fake_next(
        monkeypatch,
        [RunOutcome("failed", DAY, run_id=RUN_ID, error_code="benchmark_unavailable")],
    )
    result = CliRunner().invoke(app, ["worker", "--once"])
    assert result.exit_code == 1, result.output
    assert result.output.splitlines()[-1] == (
        f"run {RUN_ID} for 2026-11-13: failed (benchmark_unavailable)"
    )


def test_unit_cli_worker_loop_polls_until_sigterm(monkeypatch: pytest.MonkeyPatch) -> None:
    """TS-OPS-143: the loop sleeps the poll interval when idle, keeps polling after a run,
    and SIGTERM while idle stops it with exit 0."""
    monkeypatch.setenv("SUPERTRENDS_WORKER_POLL_SECONDS", "7")
    calls = _fake_next(monkeypatch, [None, RunOutcome("published", DAY, run_id=RUN_ID), None])
    sleeps: list[float] = []

    def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) == 2:
            signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)  # type: ignore[operator]

    monkeypatch.setattr(cli.time, "sleep", fake_sleep)
    result = CliRunner().invoke(app, ["worker"])
    assert result.exit_code == 0, result.output
    assert len(calls) == 3
    assert sleeps == [7, 7]  # no sleep right after a run: the next queued run starts at once
    assert "worker stopped" in result.output


def test_unit_cli_worker_poll_seconds_flag_overrides_setting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TS-OPS-143: `--poll-seconds` wins over SUPERTRENDS_WORKER_POLL_SECONDS."""
    monkeypatch.setenv("SUPERTRENDS_WORKER_POLL_SECONDS", "7")
    _fake_next(monkeypatch, [None])
    sleeps: list[float] = []

    def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)  # type: ignore[operator]

    monkeypatch.setattr(cli.time, "sleep", fake_sleep)
    result = CliRunner().invoke(app, ["worker", "--poll-seconds", "2"])
    assert result.exit_code == 0, result.output
    assert sleeps == [2]


def test_unit_cli_worker_database_error_is_retried_in_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TS-OPS-144: an unreachable database does not crash the loop; `--once` exits 3."""
    error = OperationalError("select", {}, Exception("connection refused"))
    calls = _fake_next(monkeypatch, [error, None])
    sleeps: list[float] = []

    def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) == 2:
            signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)  # type: ignore[operator]

    monkeypatch.setattr(cli.time, "sleep", fake_sleep)
    result = CliRunner().invoke(app, ["worker", "--poll-seconds", "1"])
    assert result.exit_code == 0, result.output
    assert len(calls) == 2
    assert "database error: OperationalError" in result.output

    _fake_next(monkeypatch, [error])
    once = CliRunner().invoke(app, ["worker", "--once"])
    assert once.exit_code == 3, once.output


def test_unit_cli_worker_sigterm_during_a_run_exits_1(monkeypatch: pytest.MonkeyPatch) -> None:
    """TS-OPS-145: SIGTERM during a run stops it (the next executor fails it as abandoned)."""

    def fake(_engine: Any, _deps: Any, *, progress: Any = None) -> RunOutcome | None:
        signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)  # type: ignore[operator]
        return None

    monkeypatch.setattr(service, "run_next_queued", fake)
    result = CliRunner().invoke(app, ["worker"])
    assert result.exit_code == 1, result.output
    assert "run terminated" in result.output


def test_unit_cli_worker_touches_the_heartbeat_every_poll(monkeypatch: pytest.MonkeyPatch) -> None:
    """TS-OPS-146: the worker touches its heartbeat file before each poll and on each state."""
    _fake_next(monkeypatch, [None])
    beat: Path = cli.WORKER_HEARTBEAT
    assert not beat.exists()
    result = CliRunner().invoke(app, ["worker", "--once"])
    assert result.exit_code == 0, result.output
    assert beat.is_file()
