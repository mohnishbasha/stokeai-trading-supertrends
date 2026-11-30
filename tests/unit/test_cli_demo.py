# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""`supertrends demo seed` (ARCHITECTURE section 10 Demo mode; TS-DEP-034, TS-DEP-035; S3-T13).

The orchestrator is faked; the replay through the real orchestrator runs in `make demo` (CI job
`demo`), which `make demo-verify` checks.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from typer.testing import CliRunner

from supertrends.cli.main import app
from supertrends.data import calendar
from supertrends.data import watchlist as wl
from supertrends.runs import orchestrator, service
from supertrends.runs.orchestrator import RunOutcome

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
    seen: dict[str, list[Any]] = {"runs": [], "triggers": [], "seeded": []}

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
