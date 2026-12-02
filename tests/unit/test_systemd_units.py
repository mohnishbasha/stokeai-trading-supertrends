# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""TS-DEP-037 and TS-DEP-960..965: single-host systemd units and scripts/install.sh."""

from __future__ import annotations

import configparser
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
UNIT_DIR = REPO / "deploy" / "systemd"
INSTALL = REPO / "scripts" / "install.sh"
UNIT_NAMES = ["supertrends.service", "supertrends-daily.service", "supertrends-daily.timer"]
HARDENING = {
    "NoNewPrivileges": "true",
    "ProtectSystem": "strict",
    "ProtectHome": "true",
    "PrivateTmp": "true",
    "PrivateDevices": "true",
    "ProtectKernelTunables": "true",
    "ProtectKernelModules": "true",
    "ProtectControlGroups": "true",
    "RestrictSUIDSGID": "true",
    "LockPersonality": "true",
    "MemoryDenyWriteExecute": "true",
}


def _unit(name: str) -> configparser.ConfigParser:
    cp = configparser.ConfigParser(strict=False, interpolation=None)
    cp.optionxform = str  # type: ignore[assignment, method-assign]
    cp.read(UNIT_DIR / name)
    return cp


def test_unit_systemd_api_service_runs_serve_as_unprivileged_user_from_env_file() -> None:
    svc = _unit("supertrends.service")["Service"]
    assert svc["ExecStart"] == "/opt/supertrends/venv/bin/supertrends serve"
    assert svc["ExecStartPre"] == "/opt/supertrends/venv/bin/supertrends db migrate"
    assert svc["User"] == "supertrends"
    assert svc["EnvironmentFile"] == "/etc/supertrends/supertrends.env"
    assert svc["Restart"] == "on-failure"
    assert _unit("supertrends.service")["Install"]["WantedBy"] == "multi-user.target"


def test_unit_systemd_daily_service_is_oneshot_run_daily() -> None:
    svc = _unit("supertrends-daily.service")["Service"]
    assert svc["Type"] == "oneshot"
    assert svc["ExecStart"] == "/opt/supertrends/venv/bin/supertrends run daily"
    assert svc["EnvironmentFile"] == "/etc/supertrends/supertrends.env"
    assert svc["User"] == "supertrends"


def test_unit_systemd_timer_matches_publication_schedule() -> None:
    timer = _unit("supertrends-daily.timer")
    assert timer["Timer"]["OnCalendar"] == "Mon..Fri 17:30 America/New_York"
    assert timer["Timer"]["Persistent"] == "true"
    assert timer["Timer"]["Unit"] == "supertrends-daily.service"
    assert timer["Install"]["WantedBy"] == "timers.target"
    # Same schedule as the CronJob in the PRD (FR-905) and the Helm chart.
    prd = (REPO / "docs" / "PRD.md").read_text()
    assert "`30 17 * * 1-5` in time zone `America/New_York`" in prd


@pytest.mark.parametrize("name", ["supertrends.service", "supertrends-daily.service"])
def test_unit_systemd_services_carry_the_hardening_directives(name: str) -> None:
    svc = _unit(name)["Service"]
    for key, value in HARDENING.items():
        assert svc.get(key) == value, f"{name}: {key}"
    assert svc["CapabilityBoundingSet"] == ""


@pytest.mark.parametrize("name", UNIT_NAMES)
def test_unit_systemd_units_hold_no_secrets_and_have_spdx(name: str) -> None:
    text = (UNIT_DIR / name).read_text()
    assert "SPDX-License-Identifier" in text.splitlines()[0]
    assert not re.search(r"(?i)(password|api[_-]?key|token|postgresql\+)", text)
    assert "Environment=" not in text.replace("EnvironmentFile=", "")


def _run_install(tmp: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "SUPERTRENDS_PREFIX": str(tmp / "opt"),
        "SUPERTRENDS_ETC": str(tmp / "etc"),
        "SUPERTRENDS_UNIT_DIR": str(tmp / "units"),
    }
    return subprocess.run(
        [str(INSTALL), "--no-wheel", "--no-user", "--no-systemctl", *args],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_unit_install_script_writes_0600_env_file_units_and_is_idempotent(tmp_path: Path) -> None:
    first = _run_install(tmp_path)
    assert first.returncode == 0, first.stderr
    env_file = tmp_path / "etc" / "supertrends.env"
    assert stat.S_IMODE(env_file.stat().st_mode) == 0o600
    for name in UNIT_NAMES:
        assert (tmp_path / "units" / name).is_file()
    # ExecStart paths follow the prefix, so they match the install location.
    svc = (tmp_path / "units" / "supertrends.service").read_text()
    assert f"ExecStart={tmp_path}/opt/venv/bin/supertrends serve" in svc
    assert f"EnvironmentFile={tmp_path}/etc/supertrends.env" in svc
    # A second run keeps operator edits to the env file.
    env_file.write_text("SUPERTRENDS_DATABASE_URL=edited\n")
    second = _run_install(tmp_path)
    assert second.returncode == 0, second.stderr
    assert env_file.read_text() == "SUPERTRENDS_DATABASE_URL=edited\n"
    assert stat.S_IMODE(env_file.stat().st_mode) == 0o600


def test_unit_install_script_uninstall_keeps_env_and_removes_units(tmp_path: Path) -> None:
    assert _run_install(tmp_path).returncode == 0
    assert _run_install(tmp_path, "--uninstall").returncode == 0
    assert not (tmp_path / "units" / "supertrends.service").exists()
    assert not (tmp_path / "opt").exists()
    assert (tmp_path / "etc" / "supertrends.env").exists()


def test_unit_install_script_without_wheel_fails_clearly(tmp_path: Path) -> None:
    env = {**os.environ, "SUPERTRENDS_PREFIX": str(tmp_path / "opt")}
    res = subprocess.run(
        [str(INSTALL), "--wheel", str(tmp_path / "missing.whl"), "--no-user", "--no-systemctl"],
        env={
            **env,
            "SUPERTRENDS_ETC": str(tmp_path / "etc"),
            "SUPERTRENDS_UNIT_DIR": str(tmp_path / "u"),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode != 0
    assert not (tmp_path / "opt" / "venv").exists()


@pytest.mark.skipif(shutil.which("shellcheck") is None, reason="shellcheck not installed")
def test_unit_install_script_passes_shellcheck() -> None:
    res = subprocess.run(["shellcheck", str(INSTALL)], capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stdout


@pytest.mark.skipif(shutil.which("systemd-analyze") is None, reason="systemd-analyze not available")
def test_unit_systemd_analyze_verify_passes_on_installed_units(tmp_path: Path) -> None:
    assert _run_install(tmp_path).returncode == 0
    bindir = tmp_path / "opt" / "venv" / "bin"
    bindir.mkdir(parents=True)
    exe = bindir / "supertrends"
    exe.write_text("#!/bin/sh\nexit 0\n")
    exe.chmod(0o755)
    units = [str(tmp_path / "units" / n) for n in UNIT_NAMES]
    res = subprocess.run(
        ["systemd-analyze", "verify", *units], capture_output=True, text=True, check=False
    )
    # The service user does not exist on a CI runner; that is the only tolerated complaint.
    problems = [
        line
        for line in (res.stdout + res.stderr).splitlines()
        if line.strip() and not re.search(r"Failed to resolve (user|group)|supertrends'", line)
    ]
    assert not problems, "\n".join(problems)
