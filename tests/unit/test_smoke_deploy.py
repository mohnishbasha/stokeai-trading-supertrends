# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Deployment wiring the smoke suite relies on: worker, token, Makefile, CI (S3-T12, ADR-075).

TS-DEP-134 to 138. The smoke suite itself (tests/smoke) runs against a live deployment.
"""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path
from typing import Any

import yaml

from tests.unit.test_chart import REPO, one, render
from tests.unit.test_kind_loop import ci_jobs, make_dry_run, step_index

COMPOSE = REPO / "deploy" / "compose" / "docker-compose.local.yml"


def test_compose_has_a_hardened_single_worker_on_the_fixture_provider() -> None:
    """TS-DEP-134: Compose runs `supertrends worker` so POST /api/v1/runs executes (ADR-020)."""
    services: dict[str, Any] = yaml.safe_load(COMPOSE.read_text())["services"]
    worker = services["worker"]
    assert worker["command"] == ["worker"]
    assert worker["image"] == services["app"]["image"]
    assert worker["read_only"] is True
    assert worker["user"] == "10001:10001"
    assert worker["cap_drop"] == ["ALL"]
    assert worker["depends_on"]["migrate"]["condition"] == "service_completed_successfully"
    assert "ports" not in worker
    for name in ("app", "worker"):
        env = services[name]["environment"]
        assert env["SUPERTRENDS_MARKET_PROVIDER"] == "fixture"
        assert env["SUPERTRENDS_FUNDAMENTALS_PROVIDER"] == "fixture"
        assert "SUPERTRENDS_API_TOKEN" in env


def test_chart_renders_a_single_replica_worker_deployment_in_every_profile() -> None:
    """TS-DEP-135: Deployment `supertrends-worker`, one replica, Recreate, runs the worker."""
    for profile in (None, "kind"):
        docs = render(profile)
        dep = one(docs, "Deployment", "worker")
        assert dep["spec"]["replicas"] == 1
        assert dep["spec"]["strategy"]["type"] == "Recreate"
        container = dep["spec"]["template"]["spec"]["containers"][0]
        assert container["args"] == ["worker"]
        assert container["envFrom"]
        env = {e["name"]: e.get("value") for e in container["env"]}
        assert env["SUPERTRENDS_MARKET_PROVIDER"] == ("fixture" if profile else "massive")
    assert [
        d for d in render("kind", "worker.enabled=false") if "worker" in d["metadata"]["name"]
    ] == []


def test_smoke_token_script_prefers_the_kind_secret_then_the_environment_then_dev_token(
    tmp_path: Path,
) -> None:
    """TS-DEP-136: scripts/smoke-token.sh resolves the write token without ever echoing a secret."""
    script = REPO / "scripts" / "smoke-token.sh"
    fake = tmp_path / "kubectl"
    fake.write_text('#!/bin/sh\nprintf %s "c2VjcmV0LXRva2Vu"\n')  # base64 of secret-token
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "KIND_CLUSTER": "x", "NAMESPACE": "n"}
    out = subprocess.run([str(script)], env=env, capture_output=True, text=True, check=False)
    assert out.stdout.strip() == "secret-token"
    bare = {"PATH": "/usr/bin:/bin", "SUPERTRENDS_API_TOKEN": "from-env"}
    out = subprocess.run([str(script)], env=bare, capture_output=True, text=True, check=False)
    assert out.stdout.strip() == "from-env"
    out = subprocess.run(
        [str(script)], env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True, check=False
    )
    assert out.stdout.strip() == "dev-token"


def test_make_smoke_passes_the_resolved_token_in_the_environment_not_the_command_line() -> None:
    """TS-DEP-137: the token reaches pytest through the environment only."""
    out = make_dry_run("smoke")
    assert "scripts/smoke-token.sh" in out
    assert "SUPERTRENDS_API_TOKEN=" in out
    assert "tests/smoke" in out


def test_ci_kind_e2e_smoke_step_runs_after_helm_test() -> None:
    """TS-DEP-138: the cluster smoke (with the triggered run) follows the Helm tests."""
    job = ci_jobs()["kind-e2e"]
    assert step_index(job, "make helm-test") < step_index(job, "make smoke")


def test_compose_worker_heartbeat_healthcheck_and_fixture_watchlist() -> None:
    """TS-DEP-153: the Compose worker checks its heartbeat, not HTTP, and the app and worker
    seed the fixture watchlist the fixture provider knows (ADR-075)."""
    services: dict[str, Any] = yaml.safe_load(COMPOSE.read_text())["services"]
    test = services["worker"]["healthcheck"]["test"]
    assert test[:4] == ["CMD", "supertrends", "healthcheck", "--heartbeat"]
    assert Path(test[4]).parent.as_posix() in services["worker"]["tmpfs"]  # writable tmpfs
    for name in ("app", "worker"):
        env = services[name]["environment"]
        assert (
            env["SUPERTRENDS_WATCHLIST_SEED"]
            == "${SUPERTRENDS_WATCHLIST_SEED:-config/watchlist.fixture.yaml}"
        )


def test_chart_kind_profile_seeds_the_fixture_watchlist_only() -> None:
    """TS-DEP-154: kind sets SUPERTRENDS_WATCHLIST_SEED on the API and the worker; the default
    profile leaves it unset (config/watchlist.seed.yaml)."""

    def seed_env(docs: list[dict[str, Any]], part: str) -> str | None:
        container = one(docs, "Deployment", part)["spec"]["template"]["spec"]["containers"][0]
        env = {e["name"]: e.get("value") for e in container["env"]}
        return env.get("SUPERTRENDS_WATCHLIST_SEED")

    kind, default = render("kind"), render(None)
    assert seed_env(kind, "worker") == "config/watchlist.fixture.yaml"
    assert seed_env(default, "worker") is None


def test_ci_e2e_stack_seeds_the_demo_matrix_watchlist_and_expects_exact_counts() -> None:
    """TS-DEP-036 (GD-025): the CI stack seeds config/watchlist.demo.yaml through the Compose
    override, so `us001-today.spec.ts` asserts exactly 3 buys and 2 sells."""
    job = ci_jobs()["e2e-tests"]
    up = job["steps"][step_index(job, "make up")]["run"]
    assert "SUPERTRENDS_WATCHLIST_SEED=config/watchlist.demo.yaml make up" in up
    e2e = job["steps"][step_index(job, "Playwright stories")]["run"]
    assert "E2E_EXPECT_DEMO_CASES=1" in e2e
