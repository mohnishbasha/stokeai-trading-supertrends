# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""`make stokeai-deploy-spark`: Super Trends staging on one Spark node with Helm (TS-DEP-967).

The script takes the chart from a git ref, resolves the image digest for that ref's commit,
runs `helm upgrade --install` with the Stoke profile and deploy/spark/values.yaml, then
`helm test` and the smoke suite through a port-forward. These tests run it against stub
`kubectl`, `helm`, `docker`, `curl`, and `uv` binaries; git is real.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "deploy-spark.sh"
MAKEFILE = (REPO / "Makefile").read_text()
DIGEST = "sha256:" + "c" * 64

STUB = r"""#!/usr/bin/env bash
name="$(basename "$0")"
printf '%s %s\n' "$name" "$*" >> "$STUB_LOG"
case "$name $*" in
  "kubectl "*"get secret supertrends-credentials"*) printf 'c3BhcmstdG9rZW4=' ;;
  "docker buildx imagetools inspect"*) printf '{"digest":"%s"}' "$STUB_DIGEST" ;;
  "helm "*"upgrade"*) [ -z "${STUB_HELM_FAIL:-}" ] || exit 1 ;;
  "uv run pytest"*)
    printf "SMOKE_BASE_URL=%s TOKEN=%s\n" "$SMOKE_BASE_URL" "$SUPERTRENDS_API_TOKEN" \
      >> "$STUB_LOG" ;;
esac
exit 0
"""


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for tool in ("kubectl", "helm", "docker", "curl", "uv"):
        p = bindir / tool
        p.write_text(STUB)
        p.chmod(0o755)
    return {
        **os.environ,
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "STUB_LOG": str(tmp_path / "calls.log"),
        "STUB_DIGEST": DIGEST,
        "REF": "HEAD",
        "LOG_FILE": str(tmp_path / "deploy.log"),
    }


def _run(env: dict[str, str], **extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(SCRIPT)], env={**env, **extra}, capture_output=True, text=True, cwd=REPO, check=False
    )


def _calls(env: dict[str, str]) -> str:
    return Path(env["STUB_LOG"]).read_text()


def test_make_target_wraps_the_script() -> None:
    phony = re.search(r"^\.PHONY:((?:.*\\\n)*.*)$", MAKEFILE, re.MULTILINE)
    assert phony
    assert "stokeai-deploy-spark" in phony.group(1).split()
    target = re.search(r"^stokeai-deploy-spark:.*##.*\n((?:\t.*\n)+)", MAKEFILE, re.MULTILINE)
    assert target
    assert "scripts/deploy-spark.sh" in target.group(1)
    # The Makefile defaults KUBE_CONTEXT and NAMESPACE to kind and production; never inherit them.
    assert "$(KUBE_CONTEXT)" not in target.group(1)
    assert "$(NAMESPACE)" not in target.group(1)


def test_spark_values_are_fixture_with_bundled_postgres() -> None:
    values = yaml.safe_load((REPO / "deploy" / "spark" / "values.yaml").read_text())
    assert values["providers"] == {"market": "fixture", "fundamentals": "fixture"}
    assert values["postgres"]["enabled"] is True
    assert values["secrets"]["existingSecret"] == ""
    assert values["llm"]["narrativeProvider"] == "template"


def test_alpaca_layer_reads_the_key_pair_from_openbao_on_the_market_data_host() -> None:
    """TS-DEP-970: PROVIDER=alternate layers values-alpaca.yaml; no trading endpoint is set."""
    text = (REPO / "deploy" / "spark" / "values-alpaca.yaml").read_text()
    values = yaml.safe_load(text)
    assert values["providers"]["market"] == "alternate"
    assert values["providers"]["alternateSecret"] == {
        "enabled": True,
        "remoteKey": "stoke/applications/supertrends",
        "keyIdProperty": "ALPACA_PAPER_API_KEY",
        "secretProperty": "ALPACA_PAPER_API_SECRET",
    }
    assert "paper-api" not in json.dumps(values)
    assert not [k for k in values["providers"] if "url" in k.lower()]


def test_deploy_installs_tests_and_smokes(env: dict[str, str]) -> None:
    result = _run(env)
    assert result.returncode == 0, result.stdout + result.stderr
    calls = _calls(env)
    sha = subprocess.run(
        ["git", "-C", str(REPO), "rev-parse", "--short=7", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert f"stokeai-supertrends:sha-{sha}" in calls
    upgrade = next(line for line in calls.splitlines() if " upgrade " in line)
    assert "--install supertrends" in upgrade
    assert "--kube-context stoke-bundle1-1" in upgrade
    assert "-n supertrends-stage" in upgrade
    assert "--create-namespace" in upgrade
    assert f"image.digest={DIGEST}" in upgrade
    assert "values-stoke.yaml" in upgrade
    assert "deploy/spark/values.yaml" in upgrade
    assert "deploy/spark/values-alpaca.yaml" in upgrade
    assert re.search(r"helm .*test supertrends", calls)
    assert "port-forward svc/supertrends 18092:8080" in calls
    assert "SMOKE_BASE_URL=http://127.0.0.1:18092 TOKEN=spark-token" in calls
    assert "deployed" in result.stdout


def test_explicit_digest_skips_lookup_and_smoke_can_be_skipped(env: dict[str, str]) -> None:
    other = "sha256:" + "d" * 64
    result = _run(env, IMAGE_DIGEST=other, SMOKE="0", KUBE_CONTEXT="stoke-bundle1-2")
    assert result.returncode == 0, result.stdout + result.stderr
    calls = _calls(env)
    assert "imagetools" not in calls
    assert f"image.digest={other}" in calls
    assert "--kube-context stoke-bundle1-2" in calls
    assert "pytest" not in calls


def test_fixture_provider_skips_the_alpaca_layer(env: dict[str, str]) -> None:
    result = _run(env, PROVIDER="fixture", SMOKE="0")
    assert result.returncode == 0, result.stdout + result.stderr
    upgrade = next(line for line in _calls(env).splitlines() if " upgrade " in line)
    assert "deploy/spark/values.yaml" in upgrade
    assert "values-alpaca.yaml" not in upgrade


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ({"NAMESPACE": "supertrends"}, "production namespace"),
        ({"PROVIDER": "massive"}, "fixture or alternate"),
    ],
)
def test_refuses_unsafe_inputs(env: dict[str, str], extra: dict[str, str], message: str) -> None:
    result = _run(env, **extra)
    assert result.returncode == 2
    assert message in result.stderr
    assert not Path(env["STUB_LOG"]).exists()


def test_failure_names_the_step_and_log(env: dict[str, str]) -> None:
    result = _run(env, STUB_HELM_FAIL="1")
    assert result.returncode == 1
    assert "install" in result.stderr
    assert env["LOG_FILE"] in result.stderr
