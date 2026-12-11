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
  "kubectl "*" apply "*) echo "---" >> "$STUB_MANIFEST"; cat >> "$STUB_MANIFEST" ;;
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


def _all_docs(env: dict[str, str]) -> list[dict]:
    return [d for d in yaml.safe_load_all(Path(env["STUB_MANIFEST"]).read_text()) if d]


def _docs(env: dict[str, str]) -> dict[str, dict]:
    """The objects applied on the home context (the first HTTPRoute and its NetworkPolicy)."""
    out: dict[str, dict] = {}
    for d in _all_docs(env):
        out.setdefault(d["kind"], d)
    return out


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
        MIRROR_CONTEXTS="",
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


GLOBAL = "service.cilium.io/global"
SHARED = "service.cilium.io/shared"


def test_home_service_is_shared_and_mirrors_route_to_it_on_the_other_gateways(
    env: dict[str, str],
) -> None:
    """TS-DEP-971: every gateway behind the tailnet entry point serves the host."""
    result = _run(env)
    assert result.returncode == 0, result.stdout + result.stderr
    calls = Path(env["STUB_LOG"]).read_text()
    assert re.search(
        rf"kubectl --context stoke-bundle1-1 -n supertrends-stage annotate --overwrite "
        rf"service/supertrends {GLOBAL}=true {SHARED}=true",
        calls,
    )
    docs = _all_docs(env)
    mirrors = [d for d in docs if d["kind"] == "Service"]
    assert len(mirrors) == 2
    for svc in mirrors:
        assert svc["metadata"]["name"] == "supertrends"
        assert svc["metadata"]["namespace"] == "supertrends-stage"
        assert svc["metadata"]["annotations"] == {GLOBAL: "true", SHARED: "false"}
        assert "selector" not in svc["spec"]
        assert svc["spec"]["ports"] == [
            {"name": "http", "port": 8080, "protocol": "TCP", "targetPort": 8080}
        ]
    routes = [d for d in docs if d["kind"] == "HTTPRoute"]
    assert len(routes) == 3
    assert {r["spec"]["hostnames"][0] for r in routes} == {"supertrends-stage.openstoke.com"}
    assert [d["kind"] for d in docs].count("Namespace") == 2
    for ctx in ("stoke-bundle2-1", "stoke-bundle3-1"):
        assert re.search(rf"kubectl --context {ctx} -n supertrends-stage apply", calls)
        assert re.search(rf"kubectl --context {ctx} -n supertrends-stage wait .*httproute/", calls)
    assert not re.search(r"kubectl --context stoke-bundle[23]-1 .*annotate", calls)


def test_gateway_policy_admits_the_mirror_gateways_across_the_clustermesh(
    env: dict[str, str],
) -> None:
    """TS-DEP-974: Cilium scopes a bare namespaceSelector to the local cluster
    (policy-default-local-cluster), so the policy must also admit the Envoy pods of the
    other bundles' gateways, which reach the home pod through the global service."""
    result = _run(env)
    assert result.returncode == 0, result.stdout + result.stderr
    peers = _docs(env)["NetworkPolicy"]["spec"]["ingress"][0]["from"]
    proxy_ns = {"kubernetes.io/metadata.name": "envoy-gateway-system"}
    assert {"namespaceSelector": {"matchLabels": proxy_ns}} in peers
    assert {
        "namespaceSelector": {"matchLabels": proxy_ns},
        "podSelector": {
            "matchExpressions": [{"key": "io.cilium.k8s.policy.cluster", "operator": "Exists"}]
        },
    } in peers


def test_mirror_contexts_can_be_turned_off(env: dict[str, str]) -> None:
    result = _run(env, MIRROR_CONTEXTS="", VERIFY="0")
    assert result.returncode == 0, result.stdout + result.stderr
    calls = Path(env["STUB_LOG"]).read_text()
    assert "stoke-bundle2-1" not in calls
    assert [d["kind"] for d in _all_docs(env)].count("HTTPRoute") == 1


def test_a_mirror_on_the_home_context_is_refused(env: dict[str, str]) -> None:
    result = _run(env, MIRROR_CONTEXTS="stoke-bundle1-1 stoke-bundle2-1")
    assert result.returncode == 2
    assert "MIRROR_CONTEXTS" in result.stderr
    assert not Path(env["STUB_LOG"]).exists()


def test_chart_service_takes_annotations_and_spark_values_share_it() -> None:
    template = (
        REPO / "deploy" / "helm" / "stokeai-supertrends" / "templates" / "service.yaml"
    ).read_text()
    assert ".Values.service.annotations" in template
    values = yaml.safe_load((REPO / "deploy" / "spark" / "values.yaml").read_text())
    assert values["service"]["annotations"] == {GLOBAL: "true", SHARED: "true"}


def test_production_needs_the_confirmation(env: dict[str, str]) -> None:
    """TS-DEP-976: the routes target serves production only with CONFIRM_PRODUCTION."""
    refused = _run(env, NAMESPACE="supertrends", ROUTE_HOST="supertrends.openstoke.com")
    assert refused.returncode == 2
    assert "CONFIRM_PRODUCTION=supertrends" in refused.stderr
    ok = _run(
        env,
        NAMESPACE="supertrends",
        ROUTE_HOST="supertrends.openstoke.com",
        CONFIRM_PRODUCTION="supertrends",
    )
    assert ok.returncode == 0, ok.stdout + ok.stderr
    route = _docs(env)["HTTPRoute"]
    assert route["metadata"]["namespace"] == "supertrends"
    assert route["spec"]["hostnames"] == ["supertrends.openstoke.com"]
