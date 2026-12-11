# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""`supertrends watchlist` commands and the seed-on-start hook (SQLite stand-in)."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest
from sqlalchemy import Engine
from sqlalchemy.exc import OperationalError
from typer.testing import CliRunner

from supertrends.cli import main as cli
from supertrends.data import db
from supertrends.data import watchlist as wl


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch, watchlist_url: str, watchlist_engine: Engine) -> None:
    monkeypatch.setenv("SUPERTRENDS_DATABASE_URL", watchlist_url)
    db.reset_engine()


def _run(*args: str) -> tuple[int, str]:
    result = CliRunner().invoke(cli.app, ["watchlist", *args])
    return result.exit_code, result.output


@pytest.mark.usefixtures("env")
def test_unit_cli_watchlist_seed_list_add_remove_round_trip() -> None:
    code, out = _run("seed")
    assert code == 0
    assert "7 groups and 189 symbols" in out
    assert _run("seed")[1].startswith("watchlist already exists")
    code, out = _run("list")
    assert code == 0
    assert "watchlist default: 189 of 300 tickers" in out
    assert "mega-cap-ai (Mega-cap & AI): " in out
    assert "needs_review" not in out
    code, out = _run("list", "--json")
    assert json.loads(out)["count"] == 189
    assert _run("add", "zzco", "--group", "mega-cap-ai") == (0, "added ZZCO\n")
    code, out = _run("add", "zzco")
    assert code == 2
    assert "already" in out
    assert _run("remove", "zzco") == (0, "removed ZZCO\n")
    assert _run("remove", "ZZCO")[0] == 2


@pytest.mark.usefixtures("env")
def test_unit_cli_watchlist_reseed_dry_run_writes_nothing_and_replace_applies(
    watchlist_engine: Engine,
) -> None:
    """TS-WL-955 (FR-726): `reseed` prints the plan only; `reseed --replace` applies it."""
    from sqlalchemy.orm import Session  # noqa: PLC0415

    assert _run("seed")[0] == 0
    assert _run("add", "zzco") == (0, "added ZZCO\n")
    with Session(watchlist_engine) as session:
        wl.create_group(session, "fab-7", "FAB7")
        session.commit()
    code, out = _run("reseed")
    assert code == 0
    assert "plan (dry run, nothing written)" in out
    assert "groups removed (1): fab-7" in out
    assert "tickers not in the seed that --replace will remove (1): ZZCO" in out
    assert "owner-added tickers are removed too" in out
    assert "reseed --replace" in out
    assert "watchlist default: 190 of 300 tickers" in _run("list")[1]
    code, out = _run("reseed", "--replace")
    assert code == 0
    assert "watchlist reseed applied" in out
    assert "tickers not in the seed removed (1): ZZCO" in out
    listed = _run("list")[1]
    assert "watchlist default: 189 of 300 tickers" in listed
    assert "fab-7" not in listed
    code, out = _run("reseed")
    assert "groups removed (0): none" in out
    assert "symbols added (0): none" in out


@pytest.mark.usefixtures("env")
def test_unit_cli_watchlist_reseed_before_any_seed_creates_the_list() -> None:
    """TS-WL-955: on an empty database `reseed --replace` creates the seeded watchlist."""
    code, out = _run("reseed")
    assert code == 0
    assert "groups added (7)" in out
    assert _run("list")[0] != 0  # the dry run created nothing
    assert _run("reseed", "--replace")[0] == 0
    assert "watchlist default: 189 of 300 tickers" in _run("list")[1]


@pytest.mark.usefixtures("env")
def test_unit_cli_watchlist_unreachable_database_exits_3(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_a: object, **_k: object) -> None:
        raise OperationalError("SELECT 1", {}, Exception("password=hunter2"))

    monkeypatch.setattr(wl, "read_watchlist", boom)
    code, out = _run("list")
    assert code == 3
    assert "hunter2" not in out


def test_unit_cli_serve_seeds_first_start_and_survives_database_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uvicorn = MagicMock()
    monkeypatch.setitem(__import__("sys").modules, "uvicorn", uvicorn)
    seen = iter(
        [wl.SeedResult(groups=7, symbols=189), None, OperationalError("x", {}, Exception())]
    )

    def fake(_resolver: object) -> wl.SeedResult | None:
        value = next(seen)
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(wl, "seed_if_empty", fake)
    for _ in range(3):
        assert CliRunner().invoke(cli.app, ["serve"]).exit_code == 0
    assert uvicorn.run.call_count == 3
