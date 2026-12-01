# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Flux manifest tests (ARCHITECTURE section 10.6 "Stoke through Flux", S8-T04, ADR-115).

Builds deploy/flux/overlays/{stage,prod} with `kustomize build` (no cluster, no network).
Skipped when kustomize is missing and CI is unset. CI runs these in the flux-validate workflow,
which installs a pinned kustomize; the unit-tests job has no kustomize and skips them.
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
FLUX = REPO / "deploy" / "flux"
WORKFLOW = REPO / ".github" / "workflows" / "flux-validate.yml"

needs_kustomize = pytest.mark.skipif(
    shutil.which("kustomize") is None,
    reason="kustomize is not installed; install kustomize 5.x to run Flux build tests",
)

Doc = dict[str, Any]
SUBJECT = "^https://github.com/mohnishbasha/stokeai-trading-supertrends/.github/workflows/release-chart.yml@.*$"


def build(path: str) -> list[Doc]:
    out = subprocess.run(
        ["kustomize", "build", str(FLUX / path)], capture_output=True, text=True, check=False
    )
    assert out.returncode == 0, out.stderr
    return [d for d in yaml.safe_load_all(out.stdout) if d]


def one(docs: list[Doc], kind: str) -> Doc:
    found = [d for d in docs if d["kind"] == kind]
    assert len(found) == 1, (kind, [d["kind"] for d in docs])
    return found[0]


@needs_kustomize
@pytest.mark.parametrize(
    ("overlay", "namespace"),
    [("overlays/stage", "supertrends-stage"), ("overlays/prod", "supertrends")],
)
def test_flux_kustomize_build_succeeds_for_stage_and_prod_overlays(
    overlay: str, namespace: str
) -> None:
    """TS-DEP-023, TS-DEP-180: both overlays build; every object lands in the right namespace."""
    docs = build(overlay)
    assert sorted(d["kind"] for d in docs) == ["HelmRelease", "Namespace", "OCIRepository"]
    assert one(docs, "Namespace")["metadata"]["name"] == namespace
    for kind in ("HelmRelease", "OCIRepository"):
        assert one(docs, kind)["metadata"]["namespace"] == namespace


@needs_kustomize
@pytest.mark.parametrize("overlay", ["overlays/stage", "overlays/prod"])
def test_flux_ocirepository_has_cosign_keyless_verification_for_release_chart_workflow(
    overlay: str,
) -> None:
    """TS-DEP-181: chart source is the GHCR OCI chart, verified by cosign keyless identity."""
    repo = one(build(overlay), "OCIRepository")
    assert repo["apiVersion"] == "source.toolkit.fluxcd.io/v1"
    spec = repo["spec"]
    assert spec["url"] == "oci://ghcr.io/mohnishbasha/charts/stokeai-supertrends"
    assert spec["verify"]["provider"] == "cosign"
    assert spec["verify"]["matchOIDCIdentity"] == [
        {"issuer": "^https://token.actions.githubusercontent.com$", "subject": SUBJECT}
    ]


@needs_kustomize
@pytest.mark.parametrize("overlay", ["overlays/stage", "overlays/prod"])
def test_flux_helmrelease_image_by_digest_and_rollback_remediation_enabled(overlay: str) -> None:
    """TS-DEP-025, TS-DEP-182: digest placeholder, remediation, tests, chartRef."""
    rel = one(build(overlay), "HelmRelease")
    assert rel["apiVersion"] == "helm.toolkit.fluxcd.io/v2"
    spec = rel["spec"]
    assert spec["chartRef"] == {"kind": "OCIRepository", "name": "stokeai-supertrends"}
    assert spec["install"]["remediation"]["retries"] >= 1
    assert spec["upgrade"]["remediation"]["strategy"] == "rollback"
    assert spec["upgrade"]["remediation"]["retries"] >= 1
    assert spec["test"]["enable"] is True
    assert spec["rollback"]["cleanupOnFail"] is True
    values = spec["values"]
    assert values["image"]["digest"].startswith("sha256:REPLACE_WITH_RELEASE_DIGEST")
    assert values["llm"]["baseUrl"] == "REPLACE_FROM_STOKE_INVENTORY"
    assert values["llm"]["model"] == "REPLACE_FROM_STOKE_INVENTORY"
    assert values["secrets"]["existingSecret"] == "supertrends-secrets"
    assert "tag" not in values["image"]


@needs_kustomize
def test_flux_stage_pins_sha_chart_tag_and_prod_uses_semver() -> None:
    """TS-DEP-183: stage pins an exact sha- chart tag placeholder; prod follows released semver."""
    stage = one(build("overlays/stage"), "OCIRepository")["spec"]["ref"]
    assert stage == {"tag": "REPLACE_WITH_SHA_CHART_VERSION"}
    prod = one(build("overlays/prod"), "OCIRepository")["spec"]["ref"]
    assert "tag" not in prod
    assert re.fullmatch(r"\d+\.\d+\.\d+|\d+\.x|>=\s*\d.*", prod["semver"]), prod


@needs_kustomize
@pytest.mark.parametrize("overlay", ["overlays/stage", "overlays/prod"])
def test_flux_manifests_carry_no_secret_values_and_no_foreign_hostnames(overlay: str) -> None:
    """TS-DEP-184, TS-DEP-185: no Secret objects, no literal tokens, only allowed hostnames."""
    docs = build(overlay)
    assert all(d["kind"] != "Secret" for d in docs)
    text = yaml.safe_dump(docs)
    assert not re.search(
        r"(?i)(password|token|apikey|api_key)\s*:\s*[^\s{]",
        text.replace("SUPERTRENDS_API_TOKEN", ""),
    )
    hosts = set(re.findall(r"(?:https?|oci)://([A-Za-z0-9.-]+)", text))
    assert hosts <= {"ghcr.io", "github.com", "token.actions.githubusercontent.com"}, hosts
    assert not re.search(r"\b[a-z0-9-]+\.(openstoke|tailscale|ts)\.(com|net)\b", text)


def test_flux_sources_in_git_have_no_secret_kind_or_inline_data() -> None:
    """TS-DEP-184: no file under deploy/flux declares kind Secret or base64 data."""
    for path in FLUX.rglob("*.yaml"):
        if "components" in path.parts:
            continue  # ExternalSecret objects have a `data:` list of remote references, not values
        text = path.read_text()
        assert not re.search(r"(?m)^kind:\s*Secret\s*$", text), path
        assert not re.search(r"(?m)^\s*(data|stringData):", text), path


@needs_kustomize
def test_flux_external_secrets_component_builds_and_references_placeholder_store() -> None:
    """TS-DEP-186: the optional component renders two ExternalSecrets with a placeholder store."""
    docs = build("components/external-secrets")
    assert [d["kind"] for d in docs] == ["ExternalSecret", "ExternalSecret"]
    names = sorted(d["spec"]["target"]["name"] for d in docs)
    assert names == ["supertrends-postgres", "supertrends-secrets"]
    for d in docs:
        assert d["spec"]["secretStoreRef"]["name"] == "replace-from-stoke-inventory"
        assert d["spec"]["secretStoreRef"]["kind"] == "ClusterSecretStore"
        for item in d["spec"]["data"]:
            assert item["remoteRef"]["key"].startswith("REPLACE_")


def test_flux_validate_workflow_is_pinned_and_runs_on_pull_request() -> None:
    """TS-DEP-187: pull_request on deploy/flux, push to develop and staging, pinned tools."""
    data = yaml.safe_load(WORKFLOW.read_text())
    triggers = data.get("on", data.get(True))
    assert "pull_request_target" not in triggers
    assert "deploy/flux/**" in triggers["pull_request"]["paths"]
    assert ".github/workflows/flux-validate.yml" in triggers["pull_request"]["paths"]
    assert triggers["push"]["branches"] == ["develop", "staging"]
    assert data["permissions"] == {"contents": "read"}
    text = WORKFLOW.read_text()
    assert "make flux-validate" in text
    for step in data["jobs"]["flux-validate"]["steps"]:
        uses = step.get("uses")
        if uses:
            assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", uses), uses
    assert re.search(r"KUSTOMIZE_VERSION:\s*\"?v?\d+\.\d+\.\d+", text)
    assert re.search(r"KUBECONFORM_VERSION:\s*\"?v?\d+\.\d+\.\d+", text)


def test_flux_validate_make_target_exists_and_uses_strict_kubeconform() -> None:
    """TS-DEP-024, TS-DEP-188: make flux-validate builds both overlays into kubeconform -strict."""
    makefile = (REPO / "Makefile").read_text()
    assert re.search(r"^flux-validate:.*## ", makefile, re.M)
    script = (REPO / "scripts" / "flux-validate.sh").read_text()
    for needle in ("kubeconform", "-strict", "-summary"):
        assert needle in script
    for overlay in ("overlays/stage", "overlays/prod"):
        assert overlay in script
    assert "{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json" in script  # Flux CRD schemas
    assert "components/external-secrets" in script
    assert re.search(r"CRD_CATALOG_REF:-[0-9a-f]{40}", script), "pin the schema catalog by commit"


@pytest.mark.skipif(
    shutil.which("kustomize") is None
    or shutil.which("kubeconform") is None
    or not os.environ.get("FLUX_SCHEMA_TEST"),
    reason="set FLUX_SCHEMA_TEST=1 with kustomize and kubeconform (needs network)",
)
def test_flux_manifests_validate_with_kubeconform_and_flux_crd_schemas() -> None:
    """TS-DEP-024, TS-DEP-189: scripts/flux-validate.sh passes (flux-validate workflow)."""
    out = subprocess.run(
        [str(REPO / "scripts" / "flux-validate.sh")], capture_output=True, text=True, check=False
    )
    assert out.returncode == 0, out.stdout + out.stderr
