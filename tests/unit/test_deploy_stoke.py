# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""`make stokeai-deploy`: one owner command for Stoke staging (TS-DEP-966, ADR-118).

It chains the steps from docs/DEPLOYMENT.md section 6: inventory, Secrets, the GitOps bundle,
the GitOps pull request (waiting for its merge), and `stokeai-stage-verify`. The agent has no
route to Stoke, so these tests run the script against stub `kubectl`, `helm`, `flux`, `gh`,
`docker`, and `uv` binaries and a local bare repository standing in for the GitOps repository.
`uv run python scripts/stoke_gitops_bundle.py` runs the real bundle script.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from tests.unit.test_stoke_stage import RESOLVED

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "deploy-stoke.sh"
MAKEFILE = (REPO / "Makefile").read_text()

DIGEST = "sha256:" + "b" * 64
VERSION = "0.1.0-sha-abc1234"

STUB = r"""#!/usr/bin/env bash
name="$(basename "$0")"
printf '%s %s\n' "$name" "$*" >> "$STUB_LOG"
if [ "$name" = "uv" ] && [ "$1 $2 $3" = "run python scripts/stoke_gitops_bundle.py" ]; then
  shift 2
  exec "$REAL_PYTHON" "$@"
fi
case "$name $*" in
  "kubectl "*"get secret supertrends-postgres"*)
    [ -n "${STUB_HAVE_SECRETS:-}" ] || exit 1
    case "$*" in *jsonpath*) printf 'cGctcGFzcw==' ;; esac ;;
  "kubectl "*"get secret supertrends-secrets"*)
    [ -n "${STUB_HAVE_SECRETS:-}" ] || exit 1
    case "$*" in *jsonpath*) printf 'c3RhZ2UtdG9rZW4=' ;; esac ;;
  "kubectl "*"get secret supertrends-credentials"*)
    [ -z "${STUB_NO_CREDENTIALS:-}" ] || exit 1
    printf 'c3RhZ2UtdG9rZW4=' ;;
  "kubectl "*"get namespace"*) [ -n "${STUB_HAVE_SECRETS:-}" ] || exit 1 ;;
  "kubectl "*"create secret"*)
    for a in "$@"; do
      case "$a" in
        --from-env-file=*) sed 's/=.*//' "${a#--from-env-file=}" >> "$STUB_LOG.keys" ;;
      esac
    done ;;
  "kubectl config view"*) printf 'apiVersion: v1\nkind: Config\n' ;;
  "gh pr view"*) printf '%s' "${STUB_PR_STATE:-MERGED}" ;;
  "gh pr create"*) printf 'https://github.test/stoke/gitops/pull/7\n' ;;
  "docker buildx imagetools inspect"*) printf '{"digest":"%s"}' "$STUB_DIGEST" ;;
  "helm "*"history"*) printf '1\tsuperseded\n2\tdeployed\n' ;;
esac
exit 0
"""


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True
    ).stdout.strip()


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for tool in ("kubectl", "helm", "flux", "gh", "docker", "uv"):
        p = bindir / tool
        p.write_text(STUB)
        p.chmod(0o755)
    # A bare "remote" and a clone of it stand in for the Stoke GitOps repository.
    remote = tmp_path / "gitops.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    clone = tmp_path / "gitops"
    subprocess.run(["git", "clone", "-q", str(remote), str(clone)], check=True)
    for k, v in (("user.email", "t@example.test"), ("user.name", "t")):
        _git(clone, "config", k, v)
    (clone / "README.md").write_text("gitops\n")
    _git(clone, "add", ".")
    _git(clone, "commit", "-q", "-m", "init")
    _git(clone, "push", "-q", "origin", "HEAD:main")
    _git(clone, "remote", "set-head", "origin", "main")

    values = tmp_path / "stoke-values.yaml"
    values.write_text(yaml.safe_dump(RESOLVED))
    inventory = tmp_path / "STOKE_INVENTORY.md"
    inventory.write_text("# inventory\n")
    git_bin = Path(shutil.which("git") or "/usr/bin/git").parent
    return {
        "PATH": f"{bindir}:{git_bin}:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.test",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.test",
        "STUB_LOG": str(tmp_path / "calls.log"),
        "STUB_DIGEST": DIGEST,
        "REAL_PYTHON": sys.executable,
        "KUBE_CONTEXT": "stoke-admin",
        "STAGE_URL": "https://stage.example.test",
        "GITOPS_DIR": str(clone),
        "CHART_VERSION": VERSION,
        "IMAGE_DIGEST": DIGEST,
        "VALUES_FILE": str(values),
        "INVENTORY_FILE": str(inventory),
        "BUNDLE_DIR": str(tmp_path / "bundle"),
        "LOG_FILE": str(tmp_path / "deploy.log"),
        "RECORD_FILE": str(tmp_path / "record.md"),
        "POLL_INTERVAL": "0",
        "SUPERTRENDS_MASSIVE_API_KEY": "massive-secret-value",
    }


def _run(env: dict[str, str], **extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(SCRIPT)],
        capture_output=True,
        text=True,
        check=False,
        cwd=REPO,
        env={**env, **extra},
    )


def _calls(env: dict[str, str]) -> list[str]:
    return Path(env["STUB_LOG"]).read_text().splitlines()


def _index(calls: list[str], pattern: str) -> int:
    for i, line in enumerate(calls):
        if re.search(pattern, line):
            return i
    raise AssertionError(f"{pattern!r} not called; calls: {calls}")


@pytest.mark.parametrize(
    "missing",
    [{"KUBE_CONTEXT": ""}, {"STAGE_URL": ""}, {"GITOPS_DIR": ""}, {"NAMESPACE": "supertrends"}],
    ids=["no-context", "no-url", "no-gitops", "prod-namespace"],
)
def test_deploy_stoke_refuses_missing_inputs_and_the_production_namespace(
    env: dict[str, str], missing: dict[str, str]
) -> None:
    r = _run(env, **missing)
    assert r.returncode == 2, r.stdout + r.stderr
    assert not Path(env["STUB_LOG"]).exists(), "nothing touches the cluster before the checks"


def test_deploy_stoke_stops_until_the_private_values_are_filled_in(env: dict[str, str]) -> None:
    Path(env["VALUES_FILE"]).unlink()
    r = _run(env)
    assert r.returncode == 2
    assert "private/README.md" in r.stderr


def test_deploy_stoke_runs_every_step_in_order_and_opens_the_gitops_pr(
    env: dict[str, str], tmp_path: Path
) -> None:
    Path(env["INVENTORY_FILE"]).unlink()
    r = _run(env)
    assert r.returncode == 0, r.stdout + r.stderr + Path(env["LOG_FILE"]).read_text()
    calls = _calls(env)
    order = [
        _index(calls, r"^kubectl config view --minify --flatten --context stoke-admin"),
        _index(calls, r"^kubectl .*create secret generic supertrends-postgres"),
        _index(calls, r"^kubectl .*create secret generic supertrends-secrets"),
        _index(calls, r"^uv run python scripts/stoke_gitops_bundle.py .*--strict"),
        _index(calls, r"^gh pr create"),
        _index(calls, r"^gh pr view"),
        _index(calls, r"^flux reconcile helmrelease supertrends"),
        _index(calls, r"^helm .*test supertrends"),
        _index(calls, r"^uv run pytest tests/smoke"),
    ]
    assert order == sorted(order), calls
    # The inventory ran against a kubeconfig holding only the named context.
    assert Path(env["INVENTORY_FILE"]).exists()
    # Secret values go through env files, never argv or the log.
    assert not any("massive-secret-value" in c for c in calls)
    assert "massive-secret-value" not in Path(env["LOG_FILE"]).read_text()
    assert "massive-secret-value" not in r.stdout + r.stderr
    keys = Path(env["STUB_LOG"] + ".keys").read_text().split()
    assert keys == [
        "POSTGRES_PASSWORD",
        "SUPERTRENDS_API_TOKEN",
        "SUPERTRENDS_MASSIVE_API_KEY",
        "SUPERTRENDS_LLM_API_KEY",
        "SUPERTRENDS_DATABASE_URL",
    ]
    # The bundle landed on a branch in the GitOps remote; the owner's clone is untouched.
    remote = tmp_path / "gitops.git"
    branch = f"deploy/supertrends-stage-{VERSION}"
    files = _git(remote, "ls-tree", "-r", "--name-only", branch).splitlines()
    assert "supertrends-stage/kustomization.yaml" in files
    assert _git(Path(env["GITOPS_DIR"]), "status", "--porcelain") == ""
    assert _git(Path(env["GITOPS_DIR"]), "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert "https://github.test/stoke/gitops/pull/7" in r.stdout
    assert "all steps passed" in r.stdout


def test_deploy_stoke_is_idempotent_secrets_and_unchanged_bundle_are_skipped(
    env: dict[str, str], tmp_path: Path
) -> None:
    first = _run(env)
    assert first.returncode == 0, first.stdout + first.stderr
    # Simulate the merge: the bundle is now on the GitOps default branch.
    remote = tmp_path / "gitops.git"
    branch = f"deploy/supertrends-stage-{VERSION}"
    _git(remote, "update-ref", "refs/heads/main", f"refs/heads/{branch}")
    Path(env["STUB_LOG"]).unlink()
    r = _run(env, STUB_HAVE_SECRETS="1")
    assert r.returncode == 0, r.stdout + r.stderr
    calls = _calls(env)
    assert not any("create secret" in c for c in calls)
    assert not any(c.startswith(("gh pr create", "git push")) for c in calls)
    assert "already on" in r.stdout
    assert "all steps passed" in r.stdout


def test_deploy_stoke_verify_reads_the_token_from_the_existing_secret_on_stoke(
    env: dict[str, str],
) -> None:
    # On Stoke the chart uses secrets.existingSecret, so supertrends-credentials never exists.
    r = _run(env, STUB_HAVE_SECRETS="1", STUB_NO_CREDENTIALS="1")
    assert r.returncode == 0, r.stdout + r.stderr + Path(env["LOG_FILE"]).read_text()
    _index(
        _calls(env),
        r"^kubectl .*get secret supertrends-secrets -o jsonpath=\{.data.SUPERTRENDS_API_TOKEN\}",
    )


def test_deploy_stoke_stops_when_the_gitops_pr_is_closed_unmerged(env: dict[str, str]) -> None:
    r = _run(env, STUB_PR_STATE="CLOSED")
    assert r.returncode == 1
    assert not any(c.startswith("helm") for c in _calls(env)), "no verify without the merge"
    assert "closed" in r.stderr.lower()


def test_deploy_stoke_looks_up_chart_version_and_digest_from_staging(
    env: dict[str, str],
) -> None:
    r = _run(env, CHART_VERSION="", IMAGE_DIGEST="", STAGING_SHA="def5678")
    assert r.returncode == 0, r.stdout + r.stderr
    calls = _calls(env)
    _index(calls, r"^docker buildx imagetools inspect \S+:sha-def5678")
    version = (REPO / "VERSION").read_text().strip()
    _index(calls, rf"--chart-version {re.escape(version)}-sha-def5678 --digest {DIGEST}")


def test_deploy_stoke_failure_names_the_step_and_points_at_the_log(env: dict[str, str]) -> None:
    Path(env["VALUES_FILE"]).write_text(
        yaml.safe_dump({"stage": {"ingress": {"enabled": True, "host": "REPLACE_STAGE_HOST"}}})
    )
    r = _run(env)
    assert r.returncode == 1
    assert "bundle" in r.stderr
    assert env["LOG_FILE"] in r.stderr


def test_deploy_stoke_is_strict_executable_and_shellcheck_clean() -> None:
    assert "set -euo pipefail" in SCRIPT.read_text()
    assert os.access(SCRIPT, os.X_OK)
    if shutil.which("shellcheck"):
        result = subprocess.run(
            ["shellcheck", str(SCRIPT)], capture_output=True, text=True, check=False
        )
        assert result.returncode == 0, result.stdout


def test_deploy_stoke_make_target_exists_with_help_comment() -> None:
    assert re.search(r"^stokeai-deploy:.* ## \S", MAKEFILE, re.MULTILINE)
    phony = re.search(r"^\.PHONY:(?:[^\n]*\\\n)*[^\n]*", MAKEFILE, re.MULTILINE)
    assert phony
    assert re.search(r"\bstokeai-deploy\b", phony.group(0))
