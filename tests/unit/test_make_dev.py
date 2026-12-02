# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""`make dev` (ARCHITECTURE 10.4, TS-DEP-227): Postgres in Compose, LLM mock, API with reload
and the UI dev server on the host, fixture providers, nothing bound beyond localhost."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "dev.sh"
COMPOSE = REPO / "deploy" / "compose" / "docker-compose.dev.yml"
MAKEFILE = (REPO / "Makefile").read_text()


def _target(name: str) -> str:
    match = re.search(rf"^{name}:.*\n((?:\t.*\n)+)", MAKEFILE, re.MULTILINE)
    assert match, name
    return match.group(1)


def test_make_dev_runs_the_dev_script_not_a_notice() -> None:
    body = _target("dev")
    assert "scripts/dev.sh" in body
    assert "not available" not in body
    assert "docker-compose.dev.yml" in _target("dev-down")


def test_dev_script_is_strict_executable_and_shellcheck_clean() -> None:
    text = SCRIPT.read_text()
    assert "set -euo pipefail" in text
    assert os.access(SCRIPT, os.X_OK)
    if shutil.which("shellcheck"):
        result = subprocess.run(
            ["shellcheck", str(SCRIPT)], capture_output=True, text=True, check=False
        )
        assert result.returncode == 0, result.stdout


def test_dev_script_migrates_then_starts_mock_api_with_reload_and_ui() -> None:
    text = SCRIPT.read_text()
    migrate = text.index("supertrends db migrate")
    for later in ("supertrends llm-mock", "--reload", "npm --prefix ui run dev"):
        assert text.index(later) > migrate, later
    assert "SUPERTRENDS_MARKET_PROVIDER=fixture" in text
    assert "SUPERTRENDS_FUNDAMENTALS_PROVIDER=fixture" in text
    assert "127.0.0.1" in text
    assert "0.0.0" + ".0" not in text, "nothing binds to all interfaces"
    assert re.search(r"trap .*EXIT", text), "child processes stop with the script"


def test_dev_compose_runs_only_a_pinned_localhost_postgres() -> None:
    data = yaml.safe_load(COMPOSE.read_text())
    assert set(data["services"]) == {"postgres"}
    pg = data["services"]["postgres"]
    assert "@sha256:" in pg["image"]
    assert all(str(p).startswith("127.0.0.1:") for p in pg["ports"])


def test_vite_proxy_target_follows_the_dev_api_port() -> None:
    text = (REPO / "ui" / "vite.config.ts").read_text()
    assert "SUPERTRENDS_DEV_API_URL" in text
    assert "SUPERTRENDS_DEV_API_URL" in SCRIPT.read_text()
