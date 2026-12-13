# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Auto-merge of chore and Dependabot pull requests (ADR-139, TS-DEP-992 to TS-DEP-994).

`scripts/automerge.sh` runs here with a stub `gh` on PATH that records its arguments and, for
`gh pr list`, prints canned rows.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
WORKFLOW = REPO / ".github" / "workflows" / "automerge.yml"
SWEEP = REPO / ".github" / "workflows" / "automerge-sweep.yml"
SCRIPT = REPO / "scripts" / "automerge.sh"
URL = "https://github.com/o/r/pull/1"
ON = f"pr merge --auto --merge {URL}"
OFF = f"pr merge --disable-auto {URL}"


def test_workflow_triggers_permissions_and_checkout() -> None:
    """TS-DEP-992: pull_request (never _target) without secrets, a separate sweep with the
    secret, base checkout, no squash."""
    pr_doc: dict[Any, Any] = yaml.safe_load(WORKFLOW.read_text())
    sweep_doc: dict[Any, Any] = yaml.safe_load(SWEEP.read_text())
    on, sweep_on = pr_doc[True], sweep_doc[True]  # PyYAML reads the `on` key as True
    assert set(on) == {"pull_request"}
    assert on["pull_request"]["branches"] == ["develop", "staging"]
    assert set(sweep_on) == {"push", "schedule", "workflow_dispatch"}
    assert sweep_on["push"]["branches"] == ["develop", "staging"]
    pr, sweep = pr_doc["jobs"]["pr"], sweep_doc["jobs"]["sweep"]
    assert "github.event.pull_request.head.repo.full_name == github.repository" in pr["if"]
    assert pr["steps"][0]["with"]["ref"] == "${{ github.event.pull_request.base.sha }}"
    assert "github.token" in pr["steps"][-1]["env"]["GH_TOKEN"]
    assert "secrets." not in WORKFLOW.read_text()
    assert "secrets.AUTOMERGE_TOKEN" in sweep["steps"][-1]["env"]["GH_TOKEN"]
    for doc, job, mode in ((pr_doc, pr, "pr"), (sweep_doc, sweep, "sweep")):
        assert doc["permissions"] == {"contents": "read"}
        assert job["permissions"] == {"contents": "write", "pull-requests": "write"}
        assert job["steps"][0]["uses"].startswith("actions/checkout@")
        assert job["steps"][0]["with"]["persist-credentials"] is False
        assert job["steps"][-1]["run"] == f"scripts/automerge.sh {mode}"
    for path in (WORKFLOW, SWEEP):
        assert "pull_request_target" not in path.read_text().split("\nname: ", 1)[1]
    for t in (WORKFLOW.read_text(), SWEEP.read_text(), SCRIPT.read_text()):
        assert "--squash" not in t
        assert "--rebase" not in t


def test_script_is_strict_executable_and_shellcheck_clean() -> None:
    """TS-DEP-992."""
    assert SCRIPT.stat().st_mode & stat.S_IXUSR
    assert "set -euo pipefail" in SCRIPT.read_text()
    if shutil.which("shellcheck"):
        out = subprocess.run(
            ["shellcheck", str(SCRIPT)], capture_output=True, text=True, check=False
        )
        assert out.returncode == 0, out.stdout


def _run(
    tmp_path: Path, mode: str, rows: list[list[str]] | None = None, **env: str
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    log = tmp_path / "gh.log"
    listing = tmp_path / "list.tsv"
    listing.write_text("".join("\x1f".join(r) + "\n" for r in rows or []))
    gh = tmp_path / "bin" / "gh"
    gh.parent.mkdir(exist_ok=True)
    gh.write_text(
        "#!/bin/sh\n"
        f'printf "%s" "$*" | tr "\\n" " " >> "{log}"\n'
        f'echo >> "{log}"\n'
        f'if [ "$1 $2" = "pr list" ]; then cat "{listing}"; fi\n'
    )
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    base = {
        "PATH": f"{gh.parent}{os.pathsep}{os.environ['PATH']}",
        "OWNER": "owner",
        "REPO": "o/r",
        "HAS_AUTOMERGE_TOKEN": "false",
        "TITLE": "chore: promote develop to staging",
        "BASE": "develop",
        "DRAFT": "false",
        "LABELS": "",
        "AUTHOR": "owner",
        "PR_URL": URL,
    }
    result = subprocess.run(
        [str(SCRIPT), mode], env={**base, **env}, capture_output=True, text=True, check=False
    )
    calls = log.read_text().splitlines() if log.exists() else []
    return result, calls


DEP = "dependabot[bot]"
TRUE = "true"


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({}, [ON]),
        ({"TITLE": "chore(docs): closeout"}, [ON]),
        ({"BASE": "staging", "HAS_AUTOMERGE_TOKEN": "true"}, [ON]),
        ({"TITLE": "feat: new page"}, [OFF]),
        ({"TITLE": "fix: chore: not first"}, [OFF]),
        ({"TITLE": "chores: typo"}, [OFF]),
        ({"DRAFT": "true"}, [OFF]),
        ({"LABELS": "docs,no-automerge"}, [OFF]),
        ({"LABELS": "no-automerge-later"}, [ON]),
        ({"AUTHOR": "someone"}, [OFF]),
        ({"BASE": "main"}, [OFF]),
        ({"AUTHOR": DEP, "TITLE": "chore(deps): Bump vite from 8.3.8 to 8.4.2 in /ui"}, [ON]),
        ({"AUTHOR": DEP, "TITLE": "chore(deps): Bump fastapi from 0.165.0 to 0.166.0"}, [ON]),
        (
            {
                "AUTHOR": DEP,
                "TITLE": "chore(deps-dev): Bump types-pyyaml from 6.0.12.20261122 to "
                "6.0.12.20261206",
            },
            [ON],
        ),
        ({"AUTHOR": DEP, "TITLE": "chore(deps): Bump vite from 8.4.2 to 9.0.0 in /ui"}, [OFF]),
        ({"AUTHOR": DEP, "TITLE": "chore(deps): Bump the ui group with 3 updates"}, [OFF]),
        ({"AUTHOR": DEP, "TITLE": "feat: Bump x from 1.0 to 1.1"}, [OFF]),
        ({"BASE": "staging"}, []),
    ],
)
def test_pr_mode_turns_auto_merge_on_only_for_eligible_prs(
    tmp_path: Path, env: dict[str, str], expected: list[str]
) -> None:
    """TS-DEP-992: owner chores and Dependabot patch or minor bumps qualify; majors, other
    titles, other authors, drafts, the opt-out label, and staging without the token do not."""
    result, calls = _run(tmp_path, "pr", **env)
    assert result.returncode == 0, result.stderr
    assert calls == expected
    if env == {"BASE": "staging"}:
        assert "left to the sweep" in result.stdout


def test_title_with_shell_metacharacters_is_inert(tmp_path: Path) -> None:
    """TS-DEP-992: the title is data, never code."""
    marker = tmp_path / "pwned"
    result, calls = _run(tmp_path, "pr", TITLE=f"chore: x $(touch {marker}) `touch {marker}`")
    assert result.returncode == 0, result.stderr
    assert not marker.exists()
    assert calls == [ON]


def _row(  # noqa: PLR0917 (one table row)
    n: int,
    author: str,
    title: str,
    state: str = "BLOCKED",
    auto: str = "",
    base: str = "develop",
    draft: str = "false",
    labels: str = "",
) -> list[str]:
    return [str(n), f"u/{n}", base, author, draft, labels, state, auto, title]


BUMP = "chore(deps): Bump vite from 8.3.8 to 8.4.2 in /ui"


def test_sweep_enables_eligible_open_prs_and_skips_the_rest(tmp_path: Path) -> None:
    """TS-DEP-993: open pull requests that qualify get auto-merge; others are left alone."""
    rows = [
        _row(1, "app/dependabot", BUMP),
        _row(2, "app/dependabot", BUMP, auto="owner"),
        _row(10, "app/dependabot", BUMP, auto="github-actions"),
        _row(3, "app/dependabot", "chore(deps): Bump vite from 8.4.2 to 9.0.0 in /ui"),
        _row(4, "owner", "chore: closeout"),
        _row(5, "owner", "feat: page"),
        _row(6, "owner", "chore: promote", base="staging"),
    ]
    result, calls = _run(tmp_path, "sweep", rows)
    assert result.returncode == 0, result.stderr
    assert calls[0].startswith("pr list -R o/r --state open")
    assert calls[1:] == ["pr merge --auto --merge u/1", "pr merge --auto --merge u/4"]
    assert "#3 skipped: major version update." in result.stdout
    assert "#6 skipped: staging needs the AUTOMERGE_TOKEN secret." in result.stdout
    assert "::warning::#6 into staging" in result.stdout


def test_sweep_moves_builtin_token_auto_merge_to_the_secret(tmp_path: Path) -> None:
    """TS-DEP-993: auto-merge turned on with GITHUB_TOKEN by the pr job is turned on again with
    AUTOMERGE_TOKEN, so the merge starts the push workflows (ci, release-images)."""
    rows = [
        _row(1, "app/dependabot", BUMP, auto="github-actions"),
        _row(2, "app/dependabot", BUMP, auto="owner"),
        _row(3, "owner", "chore: promote", base="staging"),
    ]
    result, calls = _run(tmp_path, "sweep", rows, HAS_AUTOMERGE_TOKEN=TRUE)
    assert result.returncode == 0, result.stderr
    assert calls[1:] == [
        "pr merge --disable-auto u/1",
        "pr merge --auto --merge u/1",
        "pr merge --auto --merge u/3",
    ]


@pytest.mark.parametrize(
    ("rows", "token", "expected", "says"),
    [
        (  # one behind, nothing running: ask Dependabot to rebase the oldest
            [
                _row(7, "app/dependabot", BUMP, "BEHIND", "owner"),
                _row(8, "app/dependabot", BUMP, "BEHIND", "owner"),
            ],
            "true",
            ["pr comment u/7 --body @dependabot rebase"],
            "#7: asked Dependabot to rebase.",
        ),
        (  # another one is still running its checks: wait
            [
                _row(7, "app/dependabot", BUMP, "BEHIND", "owner"),
                _row(8, "app/dependabot", BUMP, "BLOCKED", "owner"),
            ],
            "true",
            [],
            "waiting for #8",
        ),
        (  # the owner's pull request is updated from its base
            [_row(9, "owner", "chore: closeout", "BEHIND", "owner")],
            "true",
            ["pr update-branch u/9"],
            "#9 updated from its base.",
        ),
        (  # no token: nothing is pushed
            [_row(7, "app/dependabot", BUMP, "BEHIND", "owner")],
            "false",
            [],
            "needs AUTOMERGE_TOKEN",
        ),
        (  # conflicts are left to the author
            [_row(7, "app/dependabot", BUMP, "DIRTY", "owner")],
            "true",
            [],
            "#7 has conflicts",
        ),
    ],
)
def test_sweep_brings_one_behind_pr_up_to_date_at_a_time(
    tmp_path: Path, rows: list[list[str]], token: str, expected: list[str], says: str
) -> None:
    """TS-DEP-994: branch protection wants up-to-date branches; one update at a time, token
    only, never while another eligible pull request is still running checks."""
    result, calls = _run(tmp_path, "sweep", rows, HAS_AUTOMERGE_TOKEN=token)
    assert result.returncode == 0, result.stderr
    assert calls[1:] == expected
    assert says in result.stdout
