# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Release workflows, Makefile publishing targets, and the seeded CVE fixture (S8-T03, ADR-113)."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
WF = REPO / ".github" / "workflows"
PINNED = re.compile(r"^[^@\s]+@[0-9a-f]{40}$")
IMAGES = WF / "release-images.yml"
CHART = WF / "release-chart.yml"
SEEDED = WF / "seeded-cve-check.yml"
ALL = [IMAGES, CHART, SEEDED]


def _load(path: Path) -> dict[Any, Any]:
    data = yaml.safe_load(path.read_text())
    assert isinstance(data, dict)
    return data


def _on(path: Path) -> dict[str, Any]:
    data = _load(path)
    raw = data.get("on", data.get(True))
    assert isinstance(raw, dict)
    return raw


def _steps(path: Path) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = []
    for job in _load(path)["jobs"].values():
        steps.extend(job["steps"])
    return steps


def _runs(path: Path) -> str:
    return "\n".join(s.get("run", "") for s in _steps(path))


def _make_dry(*args: str) -> str:
    out = subprocess.run(
        ["make", "-n", *args], cwd=REPO, capture_output=True, text=True, check=False
    )
    assert out.returncode == 0, out.stderr
    return out.stdout


@pytest.mark.parametrize("path", [IMAGES, CHART], ids=lambda p: p.name)
def test_release_workflows_trigger_on_staging_push_version_tags_and_dispatch(path: Path) -> None:
    """TS-DEP-170."""
    on = _on(path)
    assert on["push"]["branches"] == ["staging"]
    assert on["push"]["tags"] == ["v*"]
    assert "workflow_dispatch" in on
    assert "pull_request_target" not in on
    assert "pull_request" not in on


@pytest.mark.parametrize("path", ALL, ids=lambda p: p.name)
def test_release_workflows_pin_actions_by_sha_and_set_least_privilege_permissions(
    path: Path,
) -> None:
    """TS-DEP-171."""
    data = _load(path)
    assert data["permissions"] == {"contents": "read"}
    for step in _steps(path):
        uses = step.get("uses")
        if uses:
            assert PINNED.match(uses), uses
    for name, job in data["jobs"].items():
        perms = job.get("permissions", data["permissions"])
        if path == SEEDED:
            assert perms == {"contents": "read"}, name
        else:
            assert perms == {"contents": "read", "packages": "write", "id-token": "write"}, name


@pytest.mark.parametrize("path", [IMAGES, CHART], ids=lambda p: p.name)
def test_release_workflows_use_a_concurrency_group_per_ref_without_cancelling(
    path: Path,
) -> None:
    """TS-DEP-172."""
    conc = _load(path)["concurrency"]
    assert "${{ github.ref }}" in conc["group"]
    assert conc["cancel-in-progress"] is False


def test_release_images_builds_both_architectures_with_sbom_and_max_provenance() -> None:
    """TS-DEP-028 and TS-DEP-173."""
    steps = _steps(IMAGES)
    assert any(s.get("uses", "").startswith("docker/setup-qemu-action@") for s in steps)
    assert any(s.get("uses", "").startswith("docker/setup-buildx-action@") for s in steps)
    pushes = [s for s in steps if s.get("with", {}).get("push") is True]
    assert len(pushes) == 1
    w = pushes[0]["with"]
    assert w["platforms"] == "linux/amd64,linux/arm64"
    assert w["sbom"] is True
    assert w["provenance"] == "mode=max"
    meta = next(s["run"] for s in steps if s.get("id") == "meta")
    assert "latest" not in meta
    assert "${IMAGE}:sha-${short}" in meta


def test_release_images_signs_by_digest_only_after_the_digest_scan() -> None:
    """TS-DEP-174."""
    steps = _steps(IMAGES)
    names = [s.get("name", "") for s in steps]
    sign = next(i for i, s in enumerate(steps) if "cosign sign" in s.get("run", ""))
    scan = next(i for i, n in enumerate(names) if n.startswith("Trivy scan of the pushed"))
    assert scan < sign
    cmd = steps[sign]["run"]
    assert "--yes" in cmd
    assert '${IMAGE}@${DIGEST}"' in cmd
    assert "steps.build.outputs.digest" in steps[sign]["env"]["DIGEST"]
    job = next(iter(_load(IMAGES)["jobs"].values()))
    assert job["outputs"]["digest"] == "${{ steps.build.outputs.digest }}"
    summary = next(s for s in steps if s.get("name") == "Job summary")
    assert "GITHUB_STEP_SUMMARY" in summary["run"]


def test_release_images_scans_before_push_and_again_by_digest_for_each_platform() -> None:
    """TS-DEP-175."""
    steps = _steps(IMAGES)
    scans = [i for i, s in enumerate(steps) if "make image-scan" in s.get("run", "")]
    push = next(i for i, s in enumerate(steps) if s.get("with", {}).get("push") is True)
    assert len(scans) == 2
    assert scans[0] < push < scans[1]
    assert "linux/amd64" in steps[scans[1]]["run"]
    assert "linux/arm64" in steps[scans[1]]["run"]
    assert "@${DIGEST}" in steps[scans[1]]["run"]


def test_release_images_tag_must_equal_version_file() -> None:
    """TS-DEP-176."""
    run = next(s["run"] for s in _steps(IMAGES) if s.get("id") == "meta")
    assert "tr -d '[:space:]' < VERSION" in run
    assert '"v${version}"' in run
    assert "exit 1" in run


def test_release_chart_version_scheme_staging_sha_and_tag_version() -> None:
    """TS-DEP-177: chart version and appVersion for staging and for v* tags (ADR-113)."""
    run = next(s["run"] for s in _steps(CHART) if s.get("id") == "meta")
    assert 'chart_version="$version"' in run
    assert 'app_version="$version"' in run
    assert 'chart_version="${version}-sha-${short}"' in run
    assert 'app_version="sha-${short}"' in run
    assert 'short="${GITHUB_SHA::7}"' in run
    assert '"v${version}"' in run
    assert "make helm-package" in _runs(CHART)
    assert "make helm-push" in _runs(CHART)


def test_release_chart_pushes_to_oci_and_signs_by_digest() -> None:
    """TS-DEP-178."""
    data = _load(CHART)
    assert data["env"]["CHART_REPO"] == "oci://ghcr.io/mohnishbasha/charts"
    sign = next(s for s in _steps(CHART) if "cosign sign" in s.get("run", ""))
    assert "--yes" in sign["run"]
    assert "@${DIGEST}" in sign["run"]
    assert "steps.push.outputs.digest" in sign["env"]["DIGEST"]
    assert "outputs" in next(iter(data["jobs"].values()))


def _logs_docker_config_into_ghcr(step: dict[str, Any]) -> bool:
    """A step that writes ghcr.io credentials where cosign reads them (the Docker config)."""
    uses = step.get("uses", "")
    if uses.startswith("docker/login-action@"):
        return step.get("with", {}).get("registry") == "ghcr.io"
    run = step.get("run", "")
    return bool(re.search(r"\b(cosign|docker) login ghcr\.io\b", run))


@pytest.mark.parametrize("path", [IMAGES, CHART], ids=lambda p: p.name)
def test_release_workflows_log_cosign_into_ghcr_before_signing(path: Path) -> None:
    """TS-DEP-900. `helm registry login` writes Helm's config, which cosign does not read.

    The first staging run of release-chart pushed the chart, then `cosign sign` failed with
    `UNAUTHORIZED: unauthenticated` (2026-12-01).
    """
    for job in _load(path)["jobs"].values():
        steps = job["steps"]
        signs = [i for i, s in enumerate(steps) if "cosign sign" in s.get("run", "")]
        assert signs, path.name
        logins = [i for i, s in enumerate(steps) if _logs_docker_config_into_ghcr(s)]
        assert logins, f"{path.name}: no ghcr.io login that cosign can use"
        assert logins[0] < signs[0], f"{path.name}: log in before cosign sign"


def test_cosign_login_detection_rejects_helm_registry_login() -> None:
    """TS-DEP-900 (negative): a Helm login alone does not authenticate cosign."""
    helm = {"run": 'echo "$T" | helm registry login ghcr.io --username a --password-stdin'}
    assert not _logs_docker_config_into_ghcr(helm)
    assert not _logs_docker_config_into_ghcr(
        {"uses": "docker/login-action@" + "0" * 40, "with": {"registry": "docker.io"}}
    )
    assert _logs_docker_config_into_ghcr({"run": "cosign login ghcr.io -u a --password-stdin"})


def test_make_image_scan_fails_on_high_and_critical_and_requires_image_ref() -> None:
    """TS-DEP-179."""
    out = _make_dry("image-scan", "IMAGE_REF=example:1")
    assert "trivy image" in out
    assert "--severity HIGH,CRITICAL" in out
    assert "--exit-code 1" in out
    assert "--ignore-unfixed" in out
    assert "example:1" in out
    missing = subprocess.run(
        ["make", "image-scan"], cwd=REPO, capture_output=True, text=True, check=False
    )
    assert missing.returncode != 0


def test_make_image_verify_pins_workflow_identity_and_oidc_issuer() -> None:
    """TS-DEP-027 (command shape): the documented cosign verify for image and chart."""
    out = _make_dry("image-verify", "IMAGE_REF=ghcr.io/x/y@sha256:" + "a" * 64)
    assert "cosign verify" in out
    assert (
        "--certificate-identity-regexp "
        "'^https://github.com/mohnishbasha/stokeai-trading-supertrends/"
        ".github/workflows/release-images.yml@.*$'"
    ) in out
    assert "--certificate-oidc-issuer https://token.actions.githubusercontent.com" in out
    chart = _make_dry("image-verify", "SIGNER_WORKFLOW=release-chart.yml", "IMAGE_REF=z")
    assert "release-chart.yml@" in chart


def test_make_image_push_builds_multiarch_with_sbom_provenance_and_signs_by_digest() -> None:
    out = _make_dry("image-push")
    assert "--platform linux/amd64,linux/arm64" in out
    assert "--sbom=true" in out
    assert "--provenance=mode=max" in out
    assert "--push" in out
    assert "cosign sign --yes" in out
    assert ":latest" not in out


def test_make_helm_package_and_push_honour_version_overrides() -> None:
    out = _make_dry("helm-package", "CHART_VERSION=1.2.3-sha-abc1234", "APP_VERSION=sha-abc1234")
    assert "--version 1.2.3-sha-abc1234" in out
    assert "--app-version sha-abc1234" in out
    assert "--destination dist" in out


def test_seeded_cve_fixture_pins_an_old_base_by_digest() -> None:
    """TS-DEP-026 (fixture)."""
    text = (REPO / "tests" / "fixtures" / "seeded-cve" / "Dockerfile").read_text()
    assert re.search(r"^FROM \S+@sha256:[0-9a-f]{64}$", text, re.MULTILINE)


def test_seeded_cve_check_runs_image_scan_and_asserts_failure() -> None:
    """TS-DEP-026."""
    on = _on(SEEDED)
    assert "workflow_dispatch" in on
    paths = on["pull_request"]["paths"]
    assert ".github/workflows/release-images.yml" in paths
    assert "tests/fixtures/seeded-cve/**" in paths
    runs = _runs(SEEDED)
    assert "tests/fixtures/seeded-cve/Dockerfile" in runs
    assert "make image-scan IMAGE_REF=seeded-cve:ci" in runs
    assert '"$rc" -eq 0' in runs


@pytest.mark.skipif(shutil.which("actionlint") is None, reason="actionlint not installed")
def test_release_workflows_pass_actionlint() -> None:
    out = subprocess.run(
        ["actionlint", *map(str, ALL)], cwd=REPO, capture_output=True, text=True, check=False
    )
    assert out.returncode == 0, out.stdout


@pytest.mark.parametrize("path", sorted(WF.glob("*.yml")), ids=lambda p: p.name)
def test_every_workflow_running_helm_lint_installs_kubeconform_first(path: Path) -> None:
    """TS-DEP-224. `make helm-lint` calls kubeconform, which runners do not ship.

    The first staging push failed `release-chart / publish` at Lint with
    `kubeconform: command not found` (2026-12-01).
    """
    for job in _load(path)["jobs"].values():
        steps = job.get("steps", [])
        lint = [i for i, s in enumerate(steps) if "make helm-lint" in s.get("run", "")]
        if not lint:
            continue
        install = [
            i
            for i, s in enumerate(steps)
            if "kubeconform/releases/download" in s.get("run", "") and "sha256sum -c" in s["run"]
        ]
        assert install, f"{path.name}: install kubeconform before helm-lint"
        assert install[0] < lint[0], f"{path.name}: install kubeconform before helm-lint"


def test_runtime_image_applies_debian_security_updates_before_dropping_root() -> None:
    """TS-DEP-225. The pinned slim base lags Debian security fixes.

    The first staging push failed the pre-push Trivy gate on fixed HIGH CVEs in libpam,
    libzstd and zlib (2026-12-01), so the runtime stage upgrades its packages.
    """
    dockerfile = (REPO / "Dockerfile").read_text()
    runtime = dockerfile.split(" AS runtime", 1)[1]
    upgrade = runtime.find("apt-get upgrade -y")
    assert upgrade >= 0
    assert "apt-get update" in runtime[:upgrade]
    assert "rm -rf /var/lib/apt/lists/*" in runtime[upgrade:]
    assert upgrade < runtime.index("USER 10001:10001")
