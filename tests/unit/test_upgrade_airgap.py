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
