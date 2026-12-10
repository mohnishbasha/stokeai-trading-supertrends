# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Stoke staging deploy tooling (S8-T05, ADR-118).

The agent has no route to Stoke, so TS-DEP-030 stays a manual step. These tests pin the two
pieces the owner runs: the GitOps bundle for the `supertrends-stage` overlay and the staging
verification script (health, helm test, smoke, a run, the rollback drill). The verification
script runs here against stub `kubectl`, `helm`, `flux`, and `uv` binaries.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
BUNDLE = REPO / "scripts" / "stoke_gitops_bundle.py"
VERIFY = REPO / "scripts" / "stoke-stage-verify.sh"
MAKEFILE = (REPO / "Makefile").read_text()

DIGEST = "sha256:" + "a" * 64
VERSION = "0.1.0-sha-abc1234"

RESOLVED: dict[str, Any] = {
    "common": {
        "llm": {"baseUrl": "http://gw.llm.svc:80/v1", "model": "small-instruct"},
        "metrics": {"serviceMonitor": {"labels": {"release": "kps"}}},
        "networkPolicy": {
            "metricsFrom": [
                {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "mon"}}}
            ]
        },
        "secrets": {"existingSecret": "supertrends-secrets"},
    },
    "stage": {
        "ingress": {"enabled": True, "className": "", "host": "stage.example.test", "tls": []},
        "api": {"allowedHosts": ["stage.example.test", "localhost"]},
        "llm": {"model": "stage-model"},
    },
    "prod": {"ingress": {"enabled": True, "host": "prod.example.test"}},
}


def _bundle(
    *args: str, values: dict[str, Any] | None, tmp_path: Path
) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, str(BUNDLE)]
    if values is not None:
        vf = tmp_path / "stoke-values.yaml"
        vf.write_text(yaml.safe_dump(values))
        cmd += ["--values", str(vf)]
    return subprocess.run([*cmd, *args], capture_output=True, text=True, check=False, cwd=REPO)


def _load(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text())
    assert isinstance(data, dict)
    return data


# ---------------------------------------------------------------- GitOps bundle


def test_stoke_bundle_writes_stage_overlay_with_version_digest_and_merged_values(
    tmp_path: Path,
) -> None:
    out = tmp_path / "out"
    r = _bundle(
        "--chart-version",
        VERSION,
        "--digest",
        DIGEST,
        "--out",
        str(out),
        values=RESOLVED,
        tmp_path=tmp_path,
    )
    assert r.returncode == 0, r.stderr
    kust = _load(out / "kustomization.yaml")
    assert kust["namespace"] == "supertrends-stage"
    assert "base" in kust["resources"]
    assert (out / "base" / "helmrelease.yaml").is_file()
    assert (out / "README.md").is_file()

    oci = _load(out / "patch-ocirepository.yaml")
    assert oci["spec"]["ref"]["tag"] == VERSION

    values = _load(out / "patch-helmrelease.yaml")["spec"]["values"]
    assert values["image"]["digest"] == DIGEST
    # stage overrides common, common fills the rest
    assert values["llm"] == {"baseUrl": "http://gw.llm.svc:80/v1", "model": "stage-model"}
    assert values["ingress"]["host"] == "stage.example.test"
    assert values["metrics"]["serviceMonitor"]["labels"] == {"release": "kps"}
    # the first deploy runs on the fixture provider (S8-T05 order)
    assert values["providers"] == {"market": "fixture", "fundamentals": "fixture"}
    assert "prod.example.test" not in (out / "patch-helmrelease.yaml").read_text()
    assert "REPLACE_" not in r.stdout
    assert "no placeholders left" in r.stdout


def test_stoke_bundle_provider_massive_switches_to_the_real_provider(tmp_path: Path) -> None:
    out = tmp_path / "out"
    r = _bundle(
        "--chart-version",
        VERSION,
        "--digest",
        DIGEST,
        "--out",
        str(out),
        "--provider",
        "massive",
        values=RESOLVED,
        tmp_path=tmp_path,
    )
    assert r.returncode == 0, r.stderr
    values = _load(out / "patch-helmrelease.yaml")["spec"]["values"]
    assert values["providers"] == {"market": "massive", "fundamentals": "massive"}


def test_stoke_bundle_lists_unresolved_placeholders_and_strict_fails(tmp_path: Path) -> None:
    template = {
        "common": {"llm": {"baseUrl": "http://REPLACE_GATEWAY/v1", "model": "REPLACE_MODEL"}},
        "stage": {"ingress": {"enabled": True, "host": "REPLACE_STAGE_HOST"}},
    }
    out = tmp_path / "out"
    r = _bundle(
        "--chart-version",
        VERSION,
        "--digest",
        DIGEST,
        "--out",
        str(out),
        values=template,
        tmp_path=tmp_path,
    )
    assert r.returncode == 0, r.stderr
    for name in ("REPLACE_GATEWAY", "REPLACE_MODEL", "REPLACE_STAGE_HOST"):
        assert name in r.stdout
    strict = _bundle(
        "--chart-version",
        VERSION,
        "--digest",
        DIGEST,
        "--out",
        str(out),
        "--strict",
        values=template,
        tmp_path=tmp_path,
    )
    assert strict.returncode == 1


@pytest.mark.parametrize("version", ["1.0.1-dev-sha-abc1234", "2.0.0-rc.1-sha-abc1234"])
def test_stoke_bundle_accepts_a_prerelease_staging_chart(tmp_path: Path, version: str) -> None:
    """TS-DEP-975: after a release develop is `X.Y.Z-dev`, so staging charts are
    `X.Y.Z-dev-sha-<sha>` (release-chart.yml) and the bundle must take them."""
    out = tmp_path / "out"
    r = _bundle(
        "--chart-version",
        version,
        "--digest",
        DIGEST,
        "--out",
        str(out),
        values=RESOLVED,
        tmp_path=tmp_path,
    )
    assert r.returncode == 0, r.stderr
    assert _load(out / "patch-ocirepository.yaml")["spec"]["ref"]["tag"] == version


@pytest.mark.parametrize(
    ("version", "digest"),
    [
        ("0.1.0", DIGEST),  # stage pins a sha- chart, not a release
        ("latest", DIGEST),
        ("1.0.1-dev", DIGEST),
        ("1.0.1--sha-abc1234", DIGEST),
        (VERSION, "sha256:abc"),
        (VERSION, "REPLACE_WITH_RELEASE_DIGEST"),
    ],
)
def test_stoke_bundle_rejects_bad_version_or_digest(
    tmp_path: Path, version: str, digest: str
) -> None:
    r = _bundle(
        "--chart-version",
        version,
        "--digest",
        digest,
        "--out",
        str(tmp_path / "o"),
        values=RESOLVED,
        tmp_path=tmp_path,
    )
    assert r.returncode == 2
    assert not (tmp_path / "o").exists()


def test_stoke_bundle_refuses_to_write_into_tracked_repository_paths(tmp_path: Path) -> None:
    r = _bundle(
        "--chart-version",
        VERSION,
        "--digest",
        DIGEST,
        "--out",
        str(REPO / "deploy" / "flux" / "stage-bundle"),
        values=RESOLVED,
        tmp_path=tmp_path,
    )
    assert r.returncode == 2
    assert "private/" in r.stderr
    assert not (REPO / "deploy" / "flux" / "stage-bundle").exists()


def test_stoke_bundle_default_output_is_under_git_ignored_private() -> None:
    text = BUNDLE.read_text()
    assert '"private" / "gitops" / "supertrends-stage"' in text
    assert '"private" / "stoke-values.yaml"' in text
    ignored = subprocess.run(
        ["git", "check-ignore", "-q", "private/gitops/supertrends-stage/kustomization.yaml"],
        cwd=REPO,
        check=False,
    )
    assert ignored.returncode == 0


@pytest.mark.skipif(shutil.which("kustomize") is None, reason="needs kustomize")
def test_stoke_bundle_output_builds_with_kustomize(tmp_path: Path) -> None:
    out = tmp_path / "out"
    r = _bundle(
        "--chart-version",
        VERSION,
        "--digest",
        DIGEST,
        "--out",
        str(out),
        values=RESOLVED,
        tmp_path=tmp_path,
    )
    assert r.returncode == 0, r.stderr
    built = subprocess.run(
        ["kustomize", "build", str(out)], capture_output=True, text=True, check=True
    ).stdout
    docs = {d["kind"]: d for d in yaml.safe_load_all(built) if d}
    hr = docs["HelmRelease"]
    assert hr["metadata"]["namespace"] == "supertrends-stage"
    assert hr["spec"]["values"]["image"]["digest"] == DIGEST
    assert hr["spec"]["values"]["llm"]["model"] == "stage-model"
    assert hr["spec"]["values"]["nodeSelector"] == {"kubernetes.io/arch": "arm64"}
    assert hr["spec"]["test"]["enable"] is True
    assert docs["OCIRepository"]["spec"]["ref"] == {"tag": VERSION}
    assert docs["Namespace"]["metadata"]["name"] == "supertrends-stage"
    assert "REPLACE_" not in built


@pytest.mark.skipif(shutil.which("helm") is None, reason="needs helm")
def test_stoke_bundle_values_render_with_the_chart_schema(tmp_path: Path) -> None:
    out = tmp_path / "out"
    r = _bundle(
        "--chart-version",
        VERSION,
        "--digest",
        DIGEST,
        "--out",
        str(out),
        values=RESOLVED,
        tmp_path=tmp_path,
    )
    assert r.returncode == 0, r.stderr
    sys.path.insert(0, str(REPO / "scripts"))
    from stoke_gitops_bundle import deep_merge  # noqa: PLC0415 (script module, not a package)

    base = _load(out / "base" / "helmrelease.yaml")["spec"]["values"]
    effective = deep_merge(base, _load(out / "patch-helmrelease.yaml")["spec"]["values"])
    (tmp_path / "effective.yaml").write_text(yaml.safe_dump(effective))
    chart = REPO / "deploy" / "helm" / "stokeai-supertrends"
    rendered = subprocess.run(
        [
            "helm",
            "template",
            "supertrends",
            str(chart),
            "-n",
            "supertrends-stage",
            "-f",
            str(chart / "values-stoke.yaml"),
            "-f",
            str(tmp_path / "effective.yaml"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert rendered.returncode == 0, rendered.stderr
    assert DIGEST in rendered.stdout
    assert "stage.example.test" in rendered.stdout


# ---------------------------------------------------------------- staging verification

STUB = """#!/usr/bin/env bash
printf '%s %s\\n' "$(basename "$0")" "$*" >> "$STUB_LOG"
case "$(basename "$0") $*" in
  *"get secret"*) printf 'c3RhZ2UtdG9rZW4=' ;;
  *"history"*) printf '1\\tsuperseded\\n2\\tdeployed\\n' ;;
esac
if [ "$(basename "$0")" = "uv" ]; then
  printf 'token=%s\\n' "${SUPERTRENDS_API_TOKEN:-}" >> "$STUB_LOG"
fi
case " $* " in *" ${STUB_FAIL:-__none__} "*) exit 1 ;; esac
exit 0
"""


def _stub_env(tmp_path: Path, **extra: str) -> dict[str, str]:
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    for tool in ("kubectl", "helm", "flux", "uv"):
        p = bindir / tool
        p.write_text(STUB)
        p.chmod(0o755)
    env = {
        "PATH": f"{bindir}:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "STUB_LOG": str(tmp_path / "calls.log"),
        "RECORD_FILE": str(tmp_path / "record.md"),
        "KUBE_CONTEXT": "stoke-admin",
        "SMOKE_BASE_URL": "https://stage.example.test",
    }
    env.update(extra)
    return env


def _verify(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(VERIFY)], capture_output=True, text=True, check=False, cwd=REPO, env=env
    )


def _calls(tmp_path: Path) -> list[str]:
    return (tmp_path / "calls.log").read_text().splitlines()


def _index(calls: list[str], pattern: str) -> int:
    for i, line in enumerate(calls):
        if re.search(pattern, line):
            return i
    raise AssertionError(f"{pattern!r} not called; calls: {calls}")


@pytest.mark.parametrize(
    "env",
    [
        {"KUBE_CONTEXT": ""},
        {"NAMESPACE": "supertrends"},
        {"SMOKE_BASE_URL": ""},
    ],
    ids=["no-context", "prod-namespace", "no-url"],
)
def test_stoke_stage_verify_refuses_without_context_url_or_outside_stage_namespace(
    tmp_path: Path, env: dict[str, str]
) -> None:
    r = _verify(_stub_env(tmp_path, **env))
    assert r.returncode == 2, r.stdout + r.stderr
    assert not (tmp_path / "calls.log").exists(), "nothing touches the cluster before the checks"


def test_stoke_stage_verify_runs_health_helm_test_smoke_run_then_rollback_in_order(
    tmp_path: Path,
) -> None:
    r = _verify(_stub_env(tmp_path, ROLLBACK="1"))
    assert r.returncode == 0, r.stdout + r.stderr
    calls = _calls(tmp_path)
    order = [
        _index(calls, r"^flux reconcile helmrelease supertrends .*-n supertrends-stage"),
        _index(calls, r"^kubectl .*--context stoke-admin .*wait"),
        _index(calls, r"^helm .*test supertrends"),
        _index(calls, r"^uv run pytest tests/smoke"),
        _index(calls, r"^uv run supertrends --api-url https://stage.example.test run daily"),
        _index(calls, r"^flux suspend helmrelease supertrends"),
        _index(calls, r"^helm .*rollback supertrends 1 .*--wait"),
        _index(calls, r"^flux resume helmrelease supertrends"),
    ]
    assert order == sorted(order), calls
    # smoke runs again after the rollback, before the resume
    smokes = [i for i, c in enumerate(calls) if c.startswith("uv run pytest tests/smoke")]
    assert len(smokes) == 2
    assert order[6] < smokes[1] < order[7]
    # the token comes from the generated Secret, through the environment, never argv
    assert "token=stage-token" in calls
    assert not any("stage-token" in c and not c.startswith("token=") for c in calls)
    assert all(
        "--context stoke-admin" in c or "--kube-context stoke-admin" in c
        for c in calls
        if c.startswith(("kubectl", "helm"))
    )
    record = (tmp_path / "record.md").read_text()
    for word in ("helm test", "smoke", "run", "rollback", "PASS"):
        assert word in record


def test_stoke_stage_verify_rollback_is_opt_in(tmp_path: Path) -> None:
    r = _verify(_stub_env(tmp_path))
    assert r.returncode == 0, r.stdout + r.stderr
    calls = _calls(tmp_path)
    assert not any(c.startswith(("flux suspend", "flux resume")) for c in calls)
    assert not any(" rollback " in c for c in calls if c.startswith("helm"))


def test_stoke_stage_verify_resumes_flux_when_the_rollback_fails(tmp_path: Path) -> None:
    r = _verify(_stub_env(tmp_path, ROLLBACK="1", STUB_FAIL="rollback"))
    assert r.returncode != 0
    calls = _calls(tmp_path)
    assert _index(calls, r"^flux resume helmrelease supertrends") > _index(
        calls, r"^helm .*rollback"
    )
    assert "FAIL" in (tmp_path / "record.md").read_text()


def test_stoke_stage_verify_skip_run_leaves_out_the_pipeline_run(tmp_path: Path) -> None:
    r = _verify(_stub_env(tmp_path, RUN="0"))
    assert r.returncode == 0, r.stdout + r.stderr
    assert not any("run daily" in c for c in _calls(tmp_path))


def test_stoke_stage_verify_is_strict_executable_and_shellcheck_clean() -> None:
    assert "set -euo pipefail" in VERIFY.read_text()
    assert os.access(VERIFY, os.X_OK)
    assert os.access(BUNDLE, os.X_OK)
    if shutil.which("shellcheck"):
        result = subprocess.run(
            ["shellcheck", str(VERIFY)], capture_output=True, text=True, check=False
        )
        assert result.returncode == 0, result.stdout


@pytest.mark.parametrize("target", ["stokeai-gitops-bundle", "stokeai-stage-verify"])
def test_stoke_make_targets_exist_with_help_comment(target: str) -> None:
    assert re.search(rf"^{target}:.* ## \S", MAKEFILE, re.MULTILINE), target
