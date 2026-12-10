# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Stoke profile tests (ARCHITECTURE section 10.6, S8-T02, ADR-116).

TS-DEP-014, TS-DEP-015, TS-DEP-190 to TS-DEP-194. Uses `helm template` and `kustomize build`
(no cluster, no network). The helm tests skip without helm and CI; the overlay test also skips
without kustomize and CI.
"""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
CHART = REPO / "deploy" / "helm" / "stokeai-supertrends"
FLUX = REPO / "deploy" / "flux"
POSTGRES_REF = (
    "postgres:17-bookworm@sha256:40865bc877a289da75963d97d72b59633f639fc5af7a4e856bfa3714cae5b536"
)
# Multi-arch set: the app image is built for linux/amd64 and linux/arm64 (Makefile PLATFORMS,
# ci.yml); the postgres manifest list holds linux/arm64/v8 (ADR-116, checked 2026-12-01).
MULTI_ARCH_IMAGES = {
    f"ghcr.io/mohnishbasha/stokeai-supertrends:{(REPO / 'VERSION').read_text().strip()}",
    POSTGRES_REF,
}

needs_helm = pytest.mark.skipif(
    shutil.which("helm") is None and not os.environ.get("CI"),
    reason="helm is not installed; install helm 3.16+ to run chart render tests (CI always has it)",
)
needs_kustomize = pytest.mark.skipif(
    shutil.which("kustomize") is None and not os.environ.get("CI"),
    reason="kustomize is not installed; install kustomize 5.x to run Flux overlay tests",
)

Doc = dict[str, Any]


def helm_render(*values_files: Path) -> list[Doc]:
    cmd = ["helm", "template", "supertrends", str(CHART), "-n", "supertrends"]
    for f in values_files:
        cmd += ["-f", str(f)]
    out = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert out.returncode == 0, out.stderr
    return [d for d in yaml.safe_load_all(out.stdout) if d]


def pod_specs(docs: list[Doc]) -> list[tuple[str, Doc]]:
    specs: list[tuple[str, Doc]] = []
    for d in docs:
        name = f"{d['kind']}/{d['metadata']['name']}"
        if d["kind"] in ("Deployment", "StatefulSet", "Job"):
            specs.append((name, d["spec"]["template"]["spec"]))
        elif d["kind"] == "CronJob":
            specs.append((name, d["spec"]["jobTemplate"]["spec"]["template"]["spec"]))
        elif d["kind"] == "Pod":
            specs.append((name, d["spec"]))
    return specs


def containers(spec: Doc) -> list[Doc]:
    return [*spec.get("initContainers", []), *spec["containers"]]


@needs_helm
def test_chart_stoke_profile_renders_only_arm64_compatible_images_no_gpu() -> None:
    """TS-DEP-014: images are the known multi-arch set, every pod selects arm64, no GPU."""
    docs = helm_render(CHART / "values-stoke.yaml")
    specs = pod_specs(docs)
    assert specs
    images: set[str] = set()
    for name, spec in specs:
        assert spec.get("nodeSelector", {}).get("kubernetes.io/arch") == "arm64", name
        assert "runtimeClassName" not in spec, name
        for c in containers(spec):
            images.add(c["image"])
            res = c.get("resources", {})
            for section in ("requests", "limits"):
                assert not [k for k in res.get(section, {}) if k.endswith("/gpu")], (name, res)
    assert images == MULTI_ARCH_IMAGES
    rendered = yaml.safe_dump(docs)
    assert "nvidia" not in rendered
    assert not re.search(r"\b\w+(\.\w+)*/gpu\b", rendered)


@needs_helm
def test_chart_stoke_profile_resources_are_set_for_every_workload() -> None:
    """TS-DEP-190: a shared node needs requests and limits on every container, CPU and memory."""
    for name, spec in pod_specs(helm_render(CHART / "values-stoke.yaml")):
        for c in containers(spec):
            res = c["resources"]
            for section in ("requests", "limits"):
                assert {"cpu", "memory"} <= set(res[section]), (name, c["name"])


def test_chart_stoke_values_contain_no_cluster_identifiers_or_hostnames() -> None:
    """TS-DEP-015: no hostnames, IPs, or cluster identifiers in the profile or deploy/flux."""
    files = [CHART / "values-stoke.yaml", *sorted(FLUX.rglob("*.yaml"))]
    host = re.compile(
        r"\b(?:[a-z0-9-]+\.)+(?:com|net|org|io|dev|local|lan|internal|ts\.net)\b", re.I
    )
    allowed_hosts = {
        "ghcr.io",
        "github.com",
        "token.actions.githubusercontent.com",
        "kubernetes.io",
    }
    api_group_suffixes = (".fluxcd.io", ".k8s.io", ".kubernetes.io", "external-secrets.io")
    banned = re.compile(
        r"openstoke|\.ts\.net|\bspark\b|\bdgx\b|\b\d{1,3}(?:\.\d{1,3}){3}\b|\blocal-path\b"
        r"|\bllama|\bqwen|\bmistral|\bgemma|\bnvidia",
        re.I,
    )
    for f in files:
        text = f.read_text()
        code = "\n".join(line.split("#", 1)[0] for line in text.splitlines())
        found = {
            h
            for m in host.finditer(code)
            if (h := m.group(0)) not in allowed_hosts and not h.endswith(api_group_suffixes)
        }
        assert not found, (f.name, found)
        assert not banned.search(code), (f.name, banned.search(code))
    values = yaml.safe_load((CHART / "values-stoke.yaml").read_text())
    assert values["ingress"] == {"enabled": False}
    assert values["postgres"]["storage"]["storageClass"] == ""
    assert "className" not in values["ingress"]


def test_chart_stoke_values_cluster_specific_keys_are_placeholders() -> None:
    """TS-DEP-191: cluster-specific keys in the profile are placeholders, not real values."""
    values = yaml.safe_load((CHART / "values-stoke.yaml").read_text())
    assert "REPLACE_FROM_STOKE_INVENTORY" in values["llm"]["baseUrl"]
    assert values["llm"]["model"] == "REPLACE_FROM_STOKE_INVENTORY"
    for key in ("ingressFrom", "metricsFrom", "llmEgress"):
        sel = values["networkPolicy"][key][0]["namespaceSelector"]["matchLabels"]
        assert list(sel.values()) == ["REPLACE_FROM_STOKE_INVENTORY"]


def test_stoke_inventory_script_maps_every_row_to_values_keys() -> None:
    """TS-DEP-192: the inventory output tells the owner which values keys each row resolves."""
    script = (REPO / "scripts" / "stoke-inventory.sh").read_text()
    for key in (
        "llm.baseUrl",
        "llm.model",
        "networkPolicy.llmEgress",
        "metrics.serviceMonitor.labels",
        "metrics.prometheusRule.labels",
        "metrics.dashboard.labels",
        "networkPolicy.metricsFrom",
        "postgres.storage.storageClass",
        "ingress.className",
        "ingress.host",
        "networkPolicy.ingressFrom",
        "secrets.existingSecret",
    ):
        assert key in script, key


def _dummy(value: str, path: tuple[str, ...]) -> str:
    if "REPLACE_WITH_RELEASE_DIGEST" in value:
        return value.replace("REPLACE_WITH_RELEASE_DIGEST", "a" * 64)
    if path[-2:] == ("llm", "baseUrl"):
        return "http://gateway.example.test/v1"
    return re.sub(r"REPLACE_[A-Z_]+", "dummy", value)


def _fill(node: Any, path: tuple[str, ...] = ()) -> Any:
    if isinstance(node, dict):
        return {k: _fill(v, (*path, str(k))) for k, v in node.items()}
    if isinstance(node, list):
        return [_fill(v, path) for v in node]
    if isinstance(node, str):
        return _dummy(node, path)
    return node


def _merge(base: Doc, patch: Doc) -> Doc:
    out = copy.deepcopy(base)
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


@needs_helm
@needs_kustomize
@pytest.mark.parametrize("overlay", ["stage", "prod"])
def test_flux_overlay_values_over_stoke_profile_pass_schema_and_render(
    overlay: str, tmp_path: Path
) -> None:
    """TS-DEP-193: overlay spec.values (placeholders filled with dummies) over values-stoke.yaml."""
    built = subprocess.run(
        ["kustomize", "build", str(FLUX / "overlays" / overlay)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert built.returncode == 0, built.stderr
    release = next(d for d in yaml.safe_load_all(built.stdout) if d and d["kind"] == "HelmRelease")
    patch = _fill(release["spec"]["values"])
    assert "REPLACE_" not in json.dumps(patch)
    merged = _merge(yaml.safe_load((CHART / "values-stoke.yaml").read_text()), patch)
    merged_file = tmp_path / "merged.yaml"
    merged_file.write_text(yaml.safe_dump(merged))
    docs = helm_render(merged_file)
    assert docs
    for name, spec in pod_specs(docs):
        assert spec["nodeSelector"] == {"kubernetes.io/arch": "arm64"}, name
    assert any(
        c["image"].endswith("@sha256:" + "a" * 64)
        for _, s in pod_specs(docs)
        for c in s["containers"]
    )


def test_private_directory_is_git_ignored() -> None:
    """TS-DEP-194: files under private/ are ignored and none is tracked."""
    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    ignored = subprocess.run(
        ["git", "check-ignore", "private/stoke-values.yaml", "private/STOKE_INVENTORY.md"],
        cwd=REPO,
        check=False,
    )
    assert ignored.returncode == 0
    tracked = subprocess.run(
        ["git", "ls-files", "private"], cwd=REPO, capture_output=True, text=True, check=False
    )
    assert tracked.stdout.strip() == ""
