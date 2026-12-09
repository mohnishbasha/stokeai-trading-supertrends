# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Static checks for the upgrade, rollback, and air-gap tests (S8-T06, ADR-117).

TS-DEP-021 and TS-DEP-022 run on kind (`make helm-upgrade-test`, `make airgap-test`, and the
`kind-upgrade` workflow); these tests pin the wiring that does not need a cluster.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
UPGRADE = REPO / "scripts" / "upgrade-rollback-test.sh"
AIRGAP = REPO / "scripts" / "airgap-install-test.sh"
WORKFLOW = REPO / ".github" / "workflows" / "kind-upgrade.yml"
MAKEFILE = (REPO / "Makefile").read_text()


def _workflow() -> dict[Any, Any]:
    data = yaml.safe_load(WORKFLOW.read_text())
    assert isinstance(data, dict)
    return data


@pytest.mark.parametrize("path", [UPGRADE, AIRGAP], ids=lambda p: p.name)
def test_scripts_are_strict_executable_and_shellcheck_clean(path: Path) -> None:
    assert "set -euo pipefail" in path.read_text()
    assert os.access(path, os.X_OK)
    if shutil.which("shellcheck"):
        result = subprocess.run(
            ["shellcheck", str(path)], capture_output=True, text=True, check=False
        )
        assert result.returncode == 0, result.stdout


@pytest.mark.parametrize("target", ["helm-upgrade-test", "airgap-test"])
def test_makefile_targets_exist_with_help_comment_and_phony(target: str) -> None:
    assert re.search(rf"^{target}:.* ## \S", MAKEFILE, re.MULTILINE), target
    assert re.search(rf"^\.PHONY:.*\b{target}\b|^\s+.*\b{target}\b.*$", MAKEFILE, re.MULTILINE)


def test_upgrade_script_only_acts_on_a_kind_context() -> None:
    text = UPGRADE.read_text()
    assert "kind-*)" in text
    assert "exit 2" in text
    assert "git worktree" not in text, "the previous ref is exported with git archive"
    assert "git archive" in text
    assert "sprint-*-complete" in text
    assert "PREV_REF" in text


def test_upgrade_script_covers_install_upgrade_rollback_with_smoke() -> None:
    text = UPGRADE.read_text()
    order = [
        text.index('helm --kube-context "${KUBE_CONTEXT}" upgrade --install'),
        text.index('smoke "previous version"'),
        text.index("upgrade to the current chart"),
        text.index('smoke "current version"'),
        text.index('hm rollback "${RELEASE}"'),
        text.index('smoke "rolled back'),
    ]
    assert order == sorted(order)
    assert "migrate hook Job did not report Completed" in text


def test_each_smoke_run_expects_the_version_of_the_pods_it_hits() -> None:
    """TS-DEP-972: the previous image reports the previous ref's VERSION, not the current one.

    Smoke defaults to the current VERSION file, which only matched while both refs were 0.1.0.
    """
    text = UPGRADE.read_text()
    assert 'PREV_VERSION="$(tr -d \'[:space:]\' < "${WORK}/prev/VERSION")"' in text
    assert '--build-arg "VERSION=${PREV_VERSION}"' in text
    assert 'SMOKE_EXPECTED_VERSION="$2"' in text
    calls = dict(re.findall(r'^\s*smoke "([^"]+)" "([^"]+)"$', text, re.MULTILINE))
    assert calls == {
        "previous version": "${PREV_VERSION}",
        "current version": "${VERSION}",
        "rolled back (strict previous readiness: the current pods keep serving)": "${VERSION}",
        "rolled back (old code, new schema)": "${PREV_VERSION}",
    }
    unversioned = re.search(r'^\s*smoke "[^"]+"$', text, re.MULTILINE)
    assert not unversioned, "every smoke call names a version"


def test_airgap_registry_is_pinned_by_digest_and_chart_goes_through_oci() -> None:
    text = AIRGAP.read_text()
    assert re.search(r'REGISTRY_IMAGE="registry:2@sha256:[0-9a-f]{64}"', text)
    for needle in ("helm push", "--plain-http", "global.imageRegistry", "oras copy"):
        assert needle in text, needle
    assert "kind load" not in text, "images must come from the registry, not preloaded"


def test_airgap_cluster_config_adds_certs_d_and_default_cluster_is_unchanged() -> None:
    airgap = yaml.safe_load((REPO / "deploy" / "kind" / "cluster-airgap.yaml").read_text())
    assert "config_path" in airgap["containerdConfigPatches"][0]
    default = yaml.safe_load((REPO / "deploy" / "kind" / "cluster.yaml").read_text())
    assert "containerdConfigPatches" not in default
    assert airgap["nodes"] == default["nodes"]


def test_kind_upgrade_workflow_triggers_history_pins_and_timeouts() -> None:
    data = _workflow()
    triggers = data.get("on", data.get(True))
    assert "pull_request" in triggers
    assert "pull_request_target" not in triggers
    paths = triggers["pull_request"]["paths"]
    for needle in ("src/**", "deploy/helm/**", "Dockerfile", "migrations/**"):
        assert needle in paths, needle
    assert triggers["push"]["branches"] == ["staging"]
    jobs = data["jobs"]
    assert set(jobs) == {"upgrade-rollback", "airgap"}
    for job in jobs.values():
        assert isinstance(job["timeout-minutes"], int)
    checkout = jobs["upgrade-rollback"]["steps"][0]
    assert checkout["with"]["fetch-depth"] == 0
    runs = "\n".join(str(s.get("run", "")) for s in jobs["upgrade-rollback"]["steps"])
    assert "make helm-upgrade-test" in runs
    assert "make airgap-test" in "\n".join(str(s.get("run", "")) for s in jobs["airgap"]["steps"])
    assert re.search(r"[0-9a-f]{64}", WORKFLOW.read_text()), "oras is checksum verified"


def test_upgrade_script_asserts_safe_rollback_when_previous_readiness_is_strict() -> None:
    """TS-DEP-901 (ADR-133). A previous ref without `schema_ahead` handling cannot become Ready on
    a newer schema; the script then asserts the safe outcome instead of waiting for readiness."""
    text = UPGRADE.read_text()
    detect = text.index("grep -qs 'schema_ahead' \"${WORK}/prev/src/supertrends/api/app.py\"")
    branch = text.index('if [ "${strict_prev}" = "1" ] && [ "${prev_head}" != "${new_head}" ]')
    strict = text[branch : text.index("\nelse\n", branch)]
    full = text[text.index("\nelse\n", branch) : text.index("\nfi\n", branch)]
    assert detect < branch
    assert "ADR-133" in strict
    rollback = next(line for line in strict.splitlines() if 'hm rollback "${RELEASE}"' in line)
    assert "--wait" not in rollback, "the old pods are expected never to become Ready"
    for needle in (
        '"503 "*migrations_behind*',  # the old pod's own /readyz
        '$3 == "true"',  # startup probe on /healthz passed
        "$5 == 0",  # no liveness restart
        'img="${IMAGE}:${VERSION}" \'$2 == img && $4 == "true"',  # current pods still Ready
        '[ "${rolled_head}" = "${new_head}" ]',  # schema unchanged
        'smoke "rolled back',
    ):
        assert needle in strict, needle
    assert "--wait --timeout 5m" in full
    assert 'smoke "rolled back (old code, new schema)"' in full


def test_current_readiness_carries_the_marker_the_upgrade_script_detects() -> None:
    """TS-DEP-901: later runs use this tree as PREV_REF; the marker keeps the full rollback path."""
    app = (REPO / "src" / "supertrends" / "api" / "app.py").read_text()
    assert "schema_ahead" in app


def test_upgrade_script_waits_for_readyz_to_settle_before_each_smoke() -> None:
    """TS-DEP-226: after `helm upgrade --wait` a pod of the previous ReplicaSet can stay in the
    Service endpoints for a probe period and answer `/readyz` with 503 (strict readiness on the
    migrated schema). Smoke must start only after several consecutive 200 responses."""
    text = UPGRADE.read_text()
    body = text[text.index("smoke() {") : text.index("\n}\n", text.index("smoke() {"))]
    assert "settle_readyz" in body, "smoke() must call settle_readyz before pytest"
    assert body.index("settle_readyz") < body.index("pytest")
    helper = text[text.index("settle_readyz() {") :]
    helper = helper[: helper.index("\n}\n")]
    assert "/readyz" in helper
    assert re.search(r"SETTLE_OK:-\d+", helper), "consecutive successes are configurable"
    assert re.search(r"SETTLE_TIMEOUT:-\d+", helper), "the wait is bounded"
    assert "exit 1" in helper or "return 1" in helper, "a stack that never settles fails"
