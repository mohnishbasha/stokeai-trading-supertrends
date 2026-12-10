# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Static wiring of the owner-run staging performance check (S9-T03, TS-OPS-752 to 755, ADR-119).

The agent cannot reach Stoke, so the script runs against stub `kubectl` and `uv`.
"""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "stoke-perf-verify.sh"
MAKEFILE = (REPO / "Makefile").read_text()

STUB = """#!/usr/bin/env bash
printf '%s %s\\n' "$(basename "$0")" "$*" >> "$STUB_LOG"
case "$(basename "$0") $*" in
  *"get secret"*) printf 'c3RhZ2UtdG9rZW4=' ;;
  *"top pods"*) printf '%s\\n' "$STUB_TOP" ;;
  *"calendar"*) printf '2026-11-13\\n' ;;
esac
case "$*" in *"stoke_perf.py"*) exit "${STUB_LATENCY_RC:-0}" ;; esac
exit 0
"""

TOP_OK = (
    "supertrends-api-abc 40m 210Mi\\nsupertrends-worker-xyz 900m 800Mi\\n"
    "supertrends-postgres-0 20m 3000Mi"
)
TOP_BIG_API = "supertrends-api-abc 40m 600Mi\\nsupertrends-worker-xyz 900m 800Mi"
TOP_BIG_RUN = "supertrends-api-abc 40m 210Mi\\nsupertrends-worker-xyz 900m 1700Mi"


def _env(tmp_path: Path, top: str = TOP_OK, **extra: str) -> dict[str, str]:
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    for tool in ("kubectl", "uv"):
        p = bindir / tool
        p.write_text(STUB)
        p.chmod(0o755)
    env = {
        "PATH": f"{bindir}:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "STUB_LOG": str(tmp_path / "calls.log"),
        "STUB_TOP": top.replace("\\n", "\n"),
        "RECORD_FILE": str(tmp_path / "record.md"),
        "KUBE_CONTEXT": "stoke-admin",
        "SMOKE_BASE_URL": "https://stage.example.test",
    }
    env.update(extra)
    return env


def _run(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(SCRIPT)], capture_output=True, text=True, check=False, cwd=REPO, env=env
    )


@pytest.mark.parametrize(
    "env",
    [{"KUBE_CONTEXT": ""}, {"SMOKE_BASE_URL": ""}, {"NAMESPACE": "supertrends"}],
    ids=["no-context", "no-url", "prod-namespace"],
)
def test_stoke_perf_verify_refuses_without_context_url_or_in_production(
    tmp_path: Path, env: dict[str, str]
) -> None:
    r = _run(_env(tmp_path, **env))
    assert r.returncode == 2, r.stdout + r.stderr
    assert not (tmp_path / "calls.log").exists()


def test_stoke_perf_verify_records_latency_run_and_memory_passes(tmp_path: Path) -> None:
    r = _run(_env(tmp_path))
    assert r.returncode == 0, r.stdout + r.stderr
    calls = (tmp_path / "calls.log").read_text()
    assert "stoke_perf.py --url https://stage.example.test --budget-ms 200" in calls
    assert "supertrends --api-url https://stage.example.test run daily --date" in calls
    assert all(
        "--context stoke-admin" in line for line in calls.splitlines() if line.startswith("kubectl")
    )
    assert "stage-token" not in calls, "the token travels in the environment, never argv"
    record = (tmp_path / "record.md").read_text()
    for word in ("NFR-004", "NFR-001", "NFR-010", "210 Mi", "800 Mi"):
        assert word in record
    assert "FAIL" not in record


@pytest.mark.parametrize(
    ("kind", "extra", "top"),
    [
        ("api memory", {}, TOP_BIG_API),
        ("run job memory", {}, TOP_BIG_RUN),
        ("latency", {"STUB_LATENCY_RC": "1"}, TOP_OK),
        ("run", {"RUN_BUDGET_S": "-1"}, TOP_OK),
    ],
)
def test_stoke_perf_verify_fails_when_a_budget_is_missed(
    tmp_path: Path, kind: str, extra: dict[str, str], top: str
) -> None:
    r = _run(_env(tmp_path, top, **extra))
    assert r.returncode == 1, r.stdout + r.stderr
    fails = [x for x in (tmp_path / "record.md").read_text().splitlines() if x.endswith("FAIL")]
    assert any(kind in x for x in fails), fails


def test_stoke_perf_makefile_target_and_p95_helper() -> None:
    assert "stokeai-perf-verify:" in MAKEFILE
    assert "scripts/stoke-perf-verify.sh" in MAKEFILE
    spec = importlib.util.spec_from_file_location("stoke_perf", REPO / "scripts" / "stoke_perf.py")
    assert spec is not None
    assert spec.loader is not None
    mod: Any = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.p95([float(i) for i in range(1, 101)]) == 95.0
    assert mod.p95([7.0]) == 7.0
