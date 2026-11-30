# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""`supertrends demo seed` (ARCHITECTURE section 10 Demo mode; TS-DEP-034, TS-DEP-035; S3-T13).

The orchestrator is faked; the replay through the real orchestrator runs in `make demo` (CI job
`demo`), which `make demo-verify` checks.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date
from types import SimpleNamespace
from typing import Any

import pytest
import typer
from typer.testing import CliRunner

from supertrends.cli import main as cli_main
from supertrends.cli.main import app
from supertrends.data import calendar, db
from supertrends.data import watchlist as wl
from supertrends.runs import orchestrator, service
from supertrends.runs.orchestrator import RunOutcome
from supertrends.trackrecord import backtest_store as store

END = date(2026, 11, 13)


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUPERTRENDS_DATABASE_URL", "postgresql://u:p@127.0.0.1:1/none")
    monkeypatch.setenv("SUPERTRENDS_MARKET_PROVIDER", "fixture")
    monkeypatch.setenv("SUPERTRENDS_FUNDAMENTALS_PROVIDER", "fixture")
    monkeypatch.setenv("SUPERTRENDS_FIXTURE_END_DATE", END.isoformat())
    monkeypatch.setenv("SUPERTRENDS_DEMO", "1")


def _fake(
    monkeypatch: pytest.MonkeyPatch, *, published: set[date] = frozenset(), fail: date | None = None
) -> dict[str, list[Any]]:
    seen: dict[str, list[Any]] = {"runs": [], "triggers": [], "seeded": [], "backtests": []}

    def fake_execute(_engine: Any, _deps: Any, *, trade_date: date, trigger: str = "cli",
                     progress: Any = None) -> RunOutcome:  # fmt: skip
        seen["runs"].append(trade_date)
        seen["triggers"].append(trigger)
        if trade_date == fail:
            return RunOutcome("failed", trade_date, run_id="R", error_code="ingest_failed")
        return RunOutcome("published", trade_date, run_id=f"R{trade_date:%m%d}")

    def fake_published(_engine: Any, day: date) -> object | None:
        return object() if day in published else None

    def fake_seed(resolver: Any = None) -> None:
        seen["seeded"].append(type(resolver).__name__)

    def fake_backtest(_engine: Any, sessions: list[date]) -> str:
        seen["backtests"].append(sessions)
        return "Backtest (hypothetical): B 3 picks"

    monkeypatch.setattr(cli_main, "_demo_backtest", fake_backtest)
    monkeypatch.setattr(orchestrator, "execute_run", fake_execute)
    monkeypatch.setattr(service, "published_run_for_date", fake_published)
    monkeypatch.setattr(wl, "seed_if_empty", fake_seed)
    return seen


def test_unit_demo_seed_replays_the_last_60_sessions_in_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TS-DEP-035: 60 XNYS sessions ending at the fixture end date, oldest first, trigger demo."""
    seen = _fake(monkeypatch)
    result = CliRunner().invoke(app, ["demo", "seed"])
    assert result.exit_code == 0, result.output
    expected = calendar.sessions_between(date(2026, 1, 1), END)[-60:]
    assert seen["runs"] == expected
    assert set(seen["triggers"]) == {"demo"}
    assert seen["seeded"] == ["PermissiveResolver"]  # the watchlist exists before the first run
    assert seen["backtests"] == [expected]  # the short hypothetical run follows the replay
    assert "Backtest (hypothetical)" in result.output
    assert result.output.splitlines()[-1] == f"demo seeded: 60 runs published, latest {END}"


def test_unit_demo_seed_skips_published_dates_and_honours_days(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TS-DEP-035: a restarted seed does not run a published date twice; `--days` sets N."""
    last5 = calendar.sessions_between(date(2026, 10, 1), END)[-5:]
    seen = _fake(monkeypatch, published={last5[0], last5[1]})
    result = CliRunner().invoke(app, ["demo", "seed", "--days", "5"])
    assert result.exit_code == 0, result.output
    assert seen["runs"] == last5[2:]
    assert f"{last5[0]} already published" in result.output
    assert result.output.splitlines()[-1] == f"demo seeded: 3 runs published, latest {END}"


def test_unit_demo_seed_failed_run_exits_1(monkeypatch: pytest.MonkeyPatch) -> None:
    """TS-DEP-035: a failed replayed run is reported with its code and the seed exits 1."""
    seen = _fake(monkeypatch, fail=END)
    result = CliRunner().invoke(app, ["demo", "seed", "--days", "2"])
    assert result.exit_code == 1, result.output
    assert len(seen["runs"]) == 2
    assert seen["backtests"] == []
    assert f"{END} failed (ingest_failed)" in result.output


def test_unit_demo_seed_requires_demo_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """TS-DEP-034: the seed refuses to run outside demo mode, so it never fills a real database."""
    seen = _fake(monkeypatch)
    monkeypatch.setenv("SUPERTRENDS_DEMO", "0")
    result = CliRunner().invoke(app, ["demo", "seed"])
    assert result.exit_code == 2
    assert "SUPERTRENDS_DEMO=1" in result.output
    assert seen["runs"] == []


def test_unit_demo_mode_cannot_use_a_real_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    """TS-DEP-034: demo mode with a real market provider is a configuration error."""
    _fake(monkeypatch)
    monkeypatch.setenv("SUPERTRENDS_MARKET_PROVIDER", "massive")
    result = CliRunner().invoke(app, ["demo", "seed"])
    assert result.exit_code != 0
    assert "demo seeded" not in result.output


def test_unit_demo_backtest_runs_the_last_ten_sessions_and_is_idempotent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S6-T03: the seed adds one completed backtest over the last 10 sessions, once."""

    sessions = calendar.sessions_between(date(2026, 10, 1), END)[-20:]
    calls: list[tuple[date, date]] = []

    class FakeSession:
        def __init__(self, done: int) -> None:
            self.done = done

        def scalar(self, _stmt: Any) -> int:
            return self.done

    def scope(done: int) -> Any:
        @contextmanager
        def _scope(_engine: Any) -> Any:
            yield FakeSession(done)

        return _scope

    def fake_run(_engine: Any, *, config: Any, from_date: date, to_date: date) -> Any:
        calls.append((from_date, to_date))
        return SimpleNamespace(state="completed", id="B1", picks=[1, 2], error_detail=None)

    monkeypatch.setattr(store, "run_backtest", fake_run)
    monkeypatch.setattr(db, "session_scope", scope(0))
    line = cli_main._demo_backtest(object(), sessions)  # type: ignore[arg-type]
    assert calls == [(sessions[-10], sessions[-1])]
    assert line == "Backtest (hypothetical): B1 2 picks"
    monkeypatch.setattr(db, "session_scope", scope(1))
    assert cli_main._demo_backtest(object(), sessions) == "backtest already seeded"  # type: ignore[arg-type]
    assert len(calls) == 1


def test_unit_demo_backtest_failure_exits_1(monkeypatch: pytest.MonkeyPatch) -> None:

    @contextmanager
    def scope(_engine: Any) -> Any:
        yield SimpleNamespace(scalar=lambda _s: 0)

    monkeypatch.setattr(db, "session_scope", scope)
    monkeypatch.setattr(
        store,
        "run_backtest",
        lambda *_a, **_k: SimpleNamespace(state="failed", error_detail="boom", id="B", picks=[]),
    )
    with pytest.raises(typer.Exit) as exc:
        cli_main._demo_backtest(object(), [END])  # type: ignore[arg-type]
    assert exc.value.exit_code == 1
