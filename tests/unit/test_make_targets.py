# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Makefile shape (TS-DEP-968): grouped help, `stokeai-` names, and no kind context on Stoke.

Every target that acts on StokeAI is named `stokeai-*`, the convention the other StokeAI
products follow. The old names fail with a pointer to the new one. Stoke targets take
KUBE_CONTEXT and NAMESPACE only when the caller gives them: the Makefile's own defaults
(kind-supertrends, the production namespace) belong to the kind loop.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
MAKEFILE = (REPO / "Makefile").read_text()
RENAMED = {
    "deploy-stoke": "stokeai-deploy",
    "deploy-spark": "stokeai-deploy-spark",
    "stoke-gitops-bundle": "stokeai-gitops-bundle",
    "stoke-stage-verify": "stokeai-stage-verify",
    "stoke-perf-verify": "stokeai-perf-verify",
}
SECTIONS = [
    "Build and check",
    "Run locally",
    "Image",
    "Chart and manifests",
    "kind loop",
    "StokeAI",
]


def _make(*args: str) -> subprocess.CompletedProcess[str]:
    env = {
        k: v for k, v in os.environ.items() if k not in ("KUBE_CONTEXT", "NAMESPACE", "MAKEFLAGS")
    }
    return subprocess.run(
        ["make", "--no-print-directory", *args],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_help_is_grouped_and_lists_every_documented_target() -> None:
    out = _make("help").stdout
    headers = [line for line in out.splitlines() if line and not line.startswith(" ")]
    for section in SECTIONS:
        assert any(h.startswith(section) for h in headers), (section, headers)
    for target in re.findall(r"^([a-z][a-z0-9-]*):.*## ", MAKEFILE, re.M):
        assert re.search(rf"^  {target}\s", out, re.M), target
    stoke = out.split("\nStokeAI", 1)[1]
    assert all(f"  {new} " in stoke for new in RENAMED.values())


@pytest.mark.parametrize(("old", "new"), RENAMED.items())
def test_stoke_targets_are_prefixed_and_old_names_point_at_them(old: str, new: str) -> None:
    assert re.search(rf"^{new}:.* ## \S", MAKEFILE, re.M), new
    phony = re.search(r"^\.PHONY:((?:.*\\\n)*.*)$", MAKEFILE, re.M)
    assert phony
    assert new in phony.group(1).split()
    result = _make(old)
    assert result.returncode != 0
    assert f"make {old} was renamed: run make {new}" in result.stderr
    assert old not in _make("help").stdout.split()


@pytest.mark.parametrize(
    "target", ["stokeai-deploy", "stokeai-stage-verify", "stokeai-perf-verify"]
)
def test_stoke_targets_never_inherit_the_kind_context(target: str) -> None:
    assert 'KUBE_CONTEXT=""' in _make("-n", target).stdout
    assert 'KUBE_CONTEXT="stoke-x"' in _make("-n", target, "KUBE_CONTEXT=stoke-x").stdout


def test_spark_target_defaults_to_the_platform_node_and_staging() -> None:
    plain = _make("-n", "stokeai-deploy-spark").stdout
    assert 'KUBE_CONTEXT="stoke-bundle1-1"' in plain
    assert 'NAMESPACE="supertrends-stage"' in plain
    given = _make(
        "-n", "stokeai-deploy-spark", "KUBE_CONTEXT=stoke-bundle1-2", "NAMESPACE=st-2"
    ).stdout
    assert 'KUBE_CONTEXT="stoke-bundle1-2"' in given
    assert 'NAMESPACE="st-2"' in given


def test_kind_loop_keeps_its_kind_default() -> None:
    assert "--kube-context kind-supertrends" in _make("-n", "helm-test").stdout
