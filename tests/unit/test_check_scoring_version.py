# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""TS-TRK-023: the scoring.version CI check (FR-331, S5-T07)."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "check_scoring_version.py"
CONFIG = (REPO / "config" / "scoring.yaml").read_text()


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


def _check(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], cwd=cwd, capture_output=True, text=True, check=False
    )


def _bump_version(text: str) -> str:
    return re.sub(r"(?m)^(  version: )(\d+)", lambda m: f"{m[1]}{int(m[2]) + 1}", text, count=1)


def _change_weight(text: str) -> str:
    # move one point between two weights so the sum stays 100
    out = re.sub(r"(?m)^(  supertrend: )(\d+)", lambda m: f"{m[1]}{int(m[2]) + 1}", text, count=1)
    return re.sub(r"(?m)^(  sma: )(\d+)", lambda m: f"{m[1]}{int(m[2]) - 1}", out, count=1)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "scoring.yaml").write_text(CONFIG)
    _git(tmp_path, "init", "-q", "-b", "develop")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "base")
    return tmp_path


def _write(repo: Path, text: str) -> None:
    (repo / "config" / "scoring.yaml").write_text(text)


def test_unit_unchanged_config_passes(repo: Path) -> None:
    result = _check(repo, "--base-ref", "develop")
    assert result.returncode == 0, result.stderr


def test_unit_comment_only_change_passes(repo: Path) -> None:
    _write(repo, CONFIG + "\n# a comment only\n")
    assert _check(repo, "--base-ref", "develop").returncode == 0


def test_unit_weight_change_without_bump_fails(repo: Path) -> None:
    changed = _change_weight(CONFIG)
    assert changed != CONFIG
    _write(repo, changed)
    result = _check(repo, "--base-ref", "develop")
    assert result.returncode == 1
    assert "scoring.version" in result.stderr


def test_unit_weight_change_with_bump_passes(repo: Path) -> None:
    _write(repo, _bump_version(_change_weight(CONFIG)))
    assert _check(repo, "--base-ref", "develop").returncode == 0


def test_unit_bump_that_lowers_version_fails(repo: Path) -> None:
    _write(repo, _change_weight(CONFIG).replace("version: 2", "version: 1", 1))
    assert _check(repo, "--base-ref", "develop").returncode == 1


def test_unit_missing_base_file_passes_as_new_config(repo: Path) -> None:
    _git(repo, "rm", "-q", "config/scoring.yaml")
    _git(repo, "commit", "-q", "-m", "drop")
    (repo / "config").mkdir(exist_ok=True)
    _write(repo, CONFIG)
    assert _check(repo, "--base-ref", "develop").returncode == 0


def test_unit_unknown_base_ref_is_an_error(repo: Path) -> None:
    result = _check(repo, "--base-ref", "nope/develop")
    assert result.returncode == 2
