# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""`db backup` and `db prune` units (PRD FR-910, FR-911; ADR-105)."""

import stat
import subprocess
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from supertrends.cli.main import app
from supertrends.data import backup as backup_mod
from supertrends.data import db, retention

URL = "postgresql+psycopg://alice:s3cret%21@dbhost:5544/trading"


def test_unit_backup_libpq_env_carries_password_not_argv() -> None:
    env = backup_mod.libpq_env(URL, {})
    assert env == {
        "PGHOST": "dbhost",
        "PGPORT": "5544",
        "PGUSER": "alice",
        "PGPASSWORD": "s3cret!",
        "PGDATABASE": "trading",
    }


def test_unit_backup_runs_pg_dump_without_password_in_argv(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: dict[str, Any] = {}

    def fake_run(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[bytes]:
        seen.update(argv=argv, env=kw["env"])
        import os  # noqa: PLC0415

        os.write(kw["stdout"], b"PGDMP")
        return subprocess.CompletedProcess(argv, 0, stderr=b"")

    monkeypatch.setattr(backup_mod.shutil, "which", lambda _n: "/usr/bin/pg_dump")
    monkeypatch.setattr(backup_mod.subprocess, "run", fake_run)
    out = tmp_path / "b.dump"
    assert backup_mod.backup(URL, out) == 5
    assert "s3cret!" not in " ".join(seen["argv"])
    assert seen["env"]["PGPASSWORD"] == "s3cret!"
    assert "--format=custom" in seen["argv"]
    assert stat.S_IMODE(out.stat().st_mode) == 0o600


def test_unit_backup_missing_pg_dump_is_a_clear_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(backup_mod.shutil, "which", lambda _n: None)
    with pytest.raises(backup_mod.BackupError, match="pg_dump not found"):
        backup_mod.backup(URL, tmp_path / "b.dump")


def test_unit_backup_failure_removes_file_and_hides_password(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(backup_mod.shutil, "which", lambda _n: "/usr/bin/pg_dump")
    monkeypatch.setattr(
        backup_mod.subprocess,
        "run",
        lambda argv, **_k: subprocess.CompletedProcess(
            argv, 1, stderr=b"pg_dump: connection failed\n"
        ),
    )
    out = tmp_path / "b.dump"
    with pytest.raises(
        backup_mod.BackupError, match=r"\(exit 1\): pg_dump: connection failed"
    ) as err:
        backup_mod.backup(URL, out)
    assert "s3cret" not in str(err.value)
    assert not out.exists()


def test_unit_cli_db_backup_invokes_backup_and_prints_size(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[tuple[str, Path]] = []
    monkeypatch.setenv("SUPERTRENDS_DATABASE_URL", URL)
    monkeypatch.setattr(backup_mod, "backup", lambda url, out: calls.append((url, out)) or 42)
    out = tmp_path / "x.dump"
    result = CliRunner().invoke(app, ["db", "backup", "--out", str(out)])
    assert result.exit_code == 0
    assert result.output.strip() == f"{out} 42 bytes"
    assert calls == [(URL, out)]
    assert "s3cret" not in result.output


def test_unit_cli_db_backup_failure_exits_1(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def boom(_u: str, _o: Path) -> int:
        raise backup_mod.BackupError("pg_dump not found on PATH")

    monkeypatch.setenv("SUPERTRENDS_DATABASE_URL", URL)
    monkeypatch.setattr(backup_mod, "backup", boom)
    result = CliRunner().invoke(app, ["db", "backup", "--out", str(tmp_path / "x")])
    assert result.exit_code == 1
    assert "pg_dump not found" in result.output


def test_unit_cli_db_prune_prints_counts_and_honors_dry_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[bool] = []

    def fake_prune(_e: Any, *, now: datetime | None = None, dry_run: bool = False) -> Any:
        seen.append(dry_run)
        return retention.PruneResult(bars_intraday=7, provider_calls=2)

    monkeypatch.setenv("SUPERTRENDS_DATABASE_URL", "sqlite://")
    monkeypatch.setattr(retention, "prune", fake_prune)
    monkeypatch.setattr(
        db, "create_db_engine", lambda *_a, **_k: type("E", (), {"dispose": lambda s: None})()
    )
    run = CliRunner().invoke(app, ["db", "prune"])
    dry = CliRunner().invoke(app, ["db", "prune", "--dry-run"])
    assert run.output.strip() == "deleted bars_intraday=7 provider_calls=2"
    assert dry.output.strip() == "would delete bars_intraday=7 provider_calls=2"
    assert seen == [False, True]


def test_unit_retention_evidence_window_is_the_ten_sessions_ending_at_the_trade_date() -> None:
    lo, hi = retention.evidence_window(date(2026, 11, 13))  # Friday
    assert lo.isoformat() == "2026-11-02T14:30:00+00:00"  # 10th session back, Mon Nov 2, 09:30 EST
    assert hi.isoformat() == "2026-11-14T00:00:00+00:00"
