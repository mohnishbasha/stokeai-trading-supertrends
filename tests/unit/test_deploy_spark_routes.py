# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""`make stokeai-deploy-routes`: HTTPRoute and Gateway NetworkPolicy for Spark staging (TS-DEP-969).

The script applies an HTTPRoute on the Stoke Gateway and a NetworkPolicy that lets the Envoy
proxy namespace reach the API, waits for the route to be accepted, then checks /healthz and
/api/v1/status on the hostname. These tests run it against stub `kubectl` and `curl`.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "deploy-spark-routes.sh"
MAKEFILE = (REPO / "Makefile").read_text()

STUB = r"""#!/usr/bin/env bash
name="$(basename "$0")"
printf '%s %s\n' "$name" "$*" >> "$STUB_LOG"
case "$name $*" in
  "kubectl "*" apply "*) cat >> "$STUB_MANIFEST" ;;
  "curl "*) printf '%s' "${STUB_HTTP:-200}" ;;
esac
exit 0
"""


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for tool in ("kubectl", "curl"):
        p = bindir / tool
        p.write_text(STUB)
        p.chmod(0o755)
    return {
        **os.environ,
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "STUB_LOG": str(tmp_path / "calls.log"),
        "STUB_MANIFEST": str(tmp_path / "manifest.yaml"),
        "VERIFY_TRIES": "1",
    }


def _run(env: dict[str, str], **extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(SCRIPT)], env={**env, **extra}, capture_output=True, text=True, cwd=REPO, check=False
    )


def _docs(env: dict[str, str]) -> dict[str, dict]:
    docs = [d for d in yaml.safe_load_all(Path(env["STUB_MANIFEST"]).read_text()) if d]
    return {d["kind"]: d for d in docs}


def test_make_target_wraps_the_script_without_the_kind_context() -> None:
    phony = re.search(r"^\.PHONY:((?:.*\\\n)*.*)$", MAKEFILE, re.MULTILINE)
    assert phony
    assert "stokeai-deploy-routes" in phony.group(1).split()
    target = re.search(r"^stokeai-deploy-routes:.* ## \S.*\n((?:\t.*\n)+)", MAKEFILE, re.MULTILINE)
    assert target
    assert "scripts/deploy-spark-routes.sh" in target.group(1)
    assert "$(KUBE_CONTEXT)" not in target.group(1)
    assert "$(NAMESPACE)" not in target.group(1)


def test_spark_values_allow_the_route_host() -> None:
    values = yaml.safe_load((REPO / "deploy" / "spark" / "values.yaml").read_text())
    assert "supertrends-stage.openstoke.com" in values["api"]["allowedHosts"]


def test_applies_route_and_gateway_policy_then_checks_the_host(env: dict[str, str]) -> None:
    result = _run(env)
    assert result.returncode == 0, result.stdout + result.stderr
    calls = Path(env["STUB_LOG"]).read_text()
    assert "--context stoke-bundle1-1" in calls
    docs = _docs(env)
    route = docs["HTTPRoute"]
    assert route["metadata"]["namespace"] == "supertrends-stage"
    assert route["spec"]["hostnames"] == ["supertrends-stage.openstoke.com"]
    assert route["spec"]["parentRefs"][0] | {} == {
        "group": "gateway.networking.k8s.io",
        "kind": "Gateway",
        "name": "stoke-gw",
        "namespace": "gateway",
    }
    assert route["spec"]["rules"][0]["backendRefs"][0] == {
        "kind": "Service",
        "name": "supertrends",
        "port": 8080,
    }
    policy = docs["NetworkPolicy"]
    assert policy["spec"]["podSelector"]["matchLabels"]["app.kubernetes.io/component"] == "api"
    peer = policy["spec"]["ingress"][0]["from"][0]["namespaceSelector"]["matchLabels"]
    assert peer == {"kubernetes.io/metadata.name": "envoy-gateway-system"}
    assert re.search(r"kubectl .*wait .*httproute/supertrends", calls)
    assert "https://supertrends-stage.openstoke.com/healthz" in calls
    assert "https://supertrends-stage.openstoke.com/api/v1/status" in calls
    assert "https://supertrends-stage.openstoke.com" in result.stdout


def test_inputs_override_and_verify_can_be_skipped(env: dict[str, str]) -> None:
    result = _run(
        env,
        KUBE_CONTEXT="stoke-bundle1-2",
        NAMESPACE="st-2",
        ROUTE_HOST="st-2.openstoke.com",
        VERIFY="0",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    calls = Path(env["STUB_LOG"]).read_text()
    assert "--context stoke-bundle1-2" in calls
    assert _docs(env)["HTTPRoute"]["spec"]["hostnames"] == ["st-2.openstoke.com"]
    assert _docs(env)["NetworkPolicy"]["metadata"]["namespace"] == "st-2"
    assert "curl" not in calls


def test_a_rejected_host_header_names_the_fix(env: dict[str, str]) -> None:
    result = _run(env, STUB_HTTP="421")
    assert result.returncode == 1
    assert "api.allowedHosts" in result.stderr


@pytest.mark.parametrize(
    ("extra", "message"),
    [({"NAMESPACE": "supertrends"}, "production namespace"), ({"ROUTE_HOST": ""}, "ROUTE_HOST")],
)
def test_refuses_unsafe_inputs(env: dict[str, str], extra: dict[str, str], message: str) -> None:
    result = _run(env, **extra)
    assert result.returncode == 2
    assert message in result.stderr
    assert not Path(env["STUB_LOG"]).exists()
