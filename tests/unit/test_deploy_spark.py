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
import shutil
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
  "kubectl "*"get secret supertrends-api-token"*) printf 'YmFvLXRva2Vu' ;;
  "docker buildx imagetools inspect"*) printf '{"digest":"%s"}' "$STUB_DIGEST" ;;
  "helm "*"upgrade"*) [ -z "${STUB_HELM_FAIL:-}" ] || exit 1 ;;
  "helm pull"*)
    while [ $# -gt 0 ]; do [ "$1" = "--untardir" ] && dir="$2"; shift; done
    mkdir -p "$dir" && cp -R "$STUB_CHART" "$dir/" ;;
  "cosign verify"*) [ -z "${STUB_COSIGN_FAIL:-}" ] || exit 1 ;;
  "uv run pytest"*)
    printf "SMOKE_BASE_URL=%s TOKEN=%s EXPECTED=%s\n" "$SMOKE_BASE_URL" \
      "$SUPERTRENDS_API_TOKEN" "${SMOKE_EXPECTED_VERSION:-}" >> "$STUB_LOG" ;;
esac
exit 0
"""


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for tool in ("kubectl", "helm", "docker", "curl", "uv", "cosign"):
        p = bindir / tool
        p.write_text(STUB)
        p.chmod(0o755)
    return {
        **os.environ,
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "STUB_LOG": str(tmp_path / "calls.log"),
        "STUB_DIGEST": DIGEST,
        "STUB_CHART": str(REPO / "deploy" / "helm" / "stokeai-supertrends"),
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


@pytest.mark.parametrize("target", ["stokeai-deploy-spark", "stokeai-deploy-prod"])
def test_make_targets_pass_chart_version_only_when_given(target: str) -> None:
    """TS-DEP-978: the Makefile's Chart.yaml default (x.y.z-dev) never reaches the script.

    Found 2026-12-10: plain `make stokeai-deploy-spark` failed with "CHART_VERSION must be a
    released chart version" because the global default was forwarded, so REF mode was unreachable.
    """
    env = {k: v for k, v in os.environ.items() if k != "CHART_VERSION"}

    def dry(*args: str) -> str:
        cmd = ["make", "-n", "-C", str(REPO), target, *args]
        return subprocess.run(cmd, env=env, capture_output=True, text=True, check=True).stdout

    assert 'CHART_VERSION=""' in dry()
    assert 'CHART_VERSION="1.0.0"' in dry("CHART_VERSION=1.0.0")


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
    assert re.search(r"deployedAt=\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", upgrade)  # TS-DEP-997
    assert "values-stoke.yaml" in upgrade
    assert "deploy/spark/values.yaml" in upgrade
    assert "deploy/spark/values-alpaca.yaml" in upgrade
    assert re.search(r"helm .*test supertrends", calls)
    assert "port-forward svc/supertrends 18092:8080" in calls
    assert "deploy/spark/values-api-token.yaml" in upgrade
    # the smoke uses the token synced from OpenBao, the one the API accepts (ADR-141)
    assert "SMOKE_BASE_URL=http://127.0.0.1:18092 TOKEN=bao-token" in calls
    # smoke expects the VERSION at REF, not the local checkout's (TS-DEP-977)
    version = subprocess.run(
        ["git", "-C", str(REPO), "show", "HEAD:VERSION"], capture_output=True, text=True, check=True
    ).stdout.strip()
    assert f"EXPECTED={version}\n" in calls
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


def test_generated_api_token_skips_the_openbao_layer(env: dict[str, str]) -> None:
    """TS-DEP-996: API_TOKEN=generated keeps the chart's token and smokes with it."""
    result = _run(env, API_TOKEN="generated")  # noqa: S106
    assert result.returncode == 0, result.stdout + result.stderr
    calls = _calls(env)
    upgrade = next(line for line in calls.splitlines() if " upgrade " in line)
    assert "values-api-token.yaml" not in upgrade
    assert "TOKEN=spark-token" in calls


def test_openbao_api_token_needs_a_chart_that_supports_it(
    env: dict[str, str], tmp_path: Path
) -> None:
    """TS-DEP-996: an older chart without secrets.apiTokenSecret stops in the resolve step."""
    old = tmp_path / "chart" / "stokeai-supertrends"
    shutil.copytree(env["STUB_CHART"], old)
    values = old / "values.yaml"
    values.write_text(values.read_text().replace("  apiTokenSecret:", "  oldTokenSecret:"))
    result = _run(env, CHART_VERSION="1.0.0", STUB_CHART=str(old))
    assert result.returncode == 1
    assert "API_TOKEN=generated" in result.stderr
    assert " upgrade " not in _calls(env)


def test_a_chart_without_deployed_at_gets_no_deploy_time(
    env: dict[str, str], tmp_path: Path
) -> None:
    """TS-DEP-997: an older chart, whose schema has no deployedAt, still deploys."""
    old = tmp_path / "chart" / "stokeai-supertrends"
    shutil.copytree(env["STUB_CHART"], old)
    values = old / "values.yaml"
    values.write_text(values.read_text().replace("\ndeployedAt:", "\n# deployedAt:"))
    result = _run(env, CHART_VERSION="1.0.0", STUB_CHART=str(old))
    assert result.returncode == 0, result.stdout + result.stderr
    upgrade = next(line for line in _calls(env).splitlines() if " upgrade " in line)
    assert "deployedAt=" not in upgrade


def test_fixture_provider_skips_the_alpaca_layer(env: dict[str, str]) -> None:
    result = _run(env, PROVIDER="fixture", SMOKE="0")
    assert result.returncode == 0, result.stdout + result.stderr
    upgrade = next(line for line in _calls(env).splitlines() if " upgrade " in line)
    assert "deploy/spark/values.yaml" in upgrade
    assert "values-alpaca.yaml" not in upgrade


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ({"NAMESPACE": "supertrends"}, "production needs CHART_VERSION"),
        ({"NAMESPACE": "supertrends", "CHART_VERSION": "1.0.0"}, "CONFIRM_PRODUCTION=supertrends"),
        (
            {"NAMESPACE": "supertrends", "CHART_VERSION": "1.0.0", "CONFIRM_PRODUCTION": "yes"},
            "CONFIRM_PRODUCTION=supertrends",
        ),
        ({"CHART_VERSION": "1.0.1-dev-sha-abc1234"}, "released chart version"),
        ({"CHART_VERSION": "1.0.0", "VERIFY_SIGNATURES": "0"}, "signatures"),
        ({"PROVIDER": "massive"}, "fixture or alternate"),
        ({"API_TOKEN": "vault"}, "openbao or generated"),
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


# ------------------------------------------------- production from the release (TS-DEP-976)

PROD = {"NAMESPACE": "supertrends", "CHART_VERSION": "1.0.0", "CONFIRM_PRODUCTION": "supertrends"}


def test_prod_make_targets_pin_the_namespace_and_pass_the_confirmation() -> None:
    phony = re.search(r"^\.PHONY:((?:.*\\\n)*.*)$", MAKEFILE, re.MULTILINE)
    assert phony
    names = phony.group(1).split()
    assert {"stokeai-deploy-prod", "stokeai-deploy-prod-routes"} <= set(names)
    deploy = re.search(r"^stokeai-deploy-prod:.*##.*\n((?:\t.*\n)+)", MAKEFILE, re.MULTILINE)
    assert deploy
    body = deploy.group(1)
    assert "scripts/deploy-spark.sh" in body
    assert "NAMESPACE=supertrends " in body
    assert "$(GIVEN_CHART_VERSION)" in body
    assert "$(CONFIRM_PRODUCTION)" in body
    assert "deploy-prod.log" in body
    routes = re.search(r"^stokeai-deploy-prod-routes:.*##.*\n((?:\t.*\n)+)", MAKEFILE, re.MULTILINE)
    assert routes
    assert "scripts/deploy-spark-routes.sh" in routes.group(1)
    assert "supertrends.openstoke.com" in routes.group(1)
    assert "$(CONFIRM_PRODUCTION)" in routes.group(1)


def test_prod_values_serve_the_production_host_only() -> None:
    values = yaml.safe_load((REPO / "deploy" / "spark" / "values-prod.yaml").read_text())
    hosts = values["api"]["allowedHosts"]
    assert "supertrends.openstoke.com" in hosts
    assert "supertrends-stage.openstoke.com" not in hosts


def test_prod_installs_the_signed_release_chart_and_image(env: dict[str, str]) -> None:
    result = _run(env, **PROD)
    assert result.returncode == 0, result.stdout + result.stderr
    calls = _calls(env)
    assert "git " not in calls
    assert re.search(
        r"helm pull oci://ghcr.io/mohnishbasha/charts/stokeai-supertrends --version 1.0.0", calls
    )
    assert "imagetools inspect ghcr.io/mohnishbasha/stokeai-supertrends:1.0.0" in calls
    verifies = [line for line in calls.splitlines() if line.startswith("cosign verify")]
    assert len(verifies) == 2
    assert all("token.actions.githubusercontent.com" in v for v in verifies)
    assert all("release-(images|chart)" in v and "refs/tags/v1\\.0\\.0$" in v for v in verifies)
    assert any(v.endswith(f"ghcr.io/mohnishbasha/stokeai-supertrends@{DIGEST}") for v in verifies)
    chart_ref = "ghcr.io/mohnishbasha/charts/stokeai-supertrends:1.0.0"
    assert any(v.endswith(chart_ref) for v in verifies)
    upgrade = next(line for line in calls.splitlines() if " upgrade " in line)
    assert "-n supertrends " in upgrade
    assert f"image.digest={DIGEST}" in upgrade
    assert "deploy/spark/values.yaml" in upgrade
    assert "deploy/spark/values-alpaca.yaml" in upgrade
    assert upgrade.index("values-alpaca.yaml") < upgrade.index("deploy/spark/values-prod.yaml")
    # production overrides the OpenBao property, so it is layered after the token layer
    assert upgrade.index("values-api-token.yaml") < upgrade.index("deploy/spark/values-prod.yaml")
    # every step runs only after the signatures check out
    assert calls.index("cosign verify") < calls.index(" upgrade ")
    assert re.search(r"helm .*test supertrends", calls)
    assert "SMOKE_BASE_URL=http://127.0.0.1:18092" in calls
    # smoke expects the released version, not the checkout's x.y.z-dev (TS-DEP-977)
    assert "EXPECTED=1.0.0\n" in calls


def test_release_mode_on_staging_smokes_the_released_version(env: dict[str, str]) -> None:
    """TS-DEP-977: CHART_VERSION on supertrends-stage tests the release before production."""
    result = _run(env, CHART_VERSION="1.0.0")
    assert result.returncode == 0, result.stdout + result.stderr
    calls = _calls(env)
    upgrade = next(line for line in calls.splitlines() if " upgrade " in line)
    assert "-n supertrends-stage" in upgrade
    assert "values-prod.yaml" not in upgrade
    assert calls.count("cosign verify") == 2
    assert "EXPECTED=1.0.0\n" in calls


def test_staging_does_not_take_the_prod_layer(env: dict[str, str]) -> None:
    result = _run(env, SMOKE="0")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "values-prod.yaml" not in _calls(env)
    assert "cosign" not in _calls(env)


def test_a_bad_signature_stops_before_install(env: dict[str, str]) -> None:
    result = _run(env, STUB_COSIGN_FAIL="1", **PROD)
    assert result.returncode == 1
    assert "resolve" in result.stderr
    assert " upgrade " not in _calls(env)
