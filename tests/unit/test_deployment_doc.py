# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""docs/DEPLOYMENT.md checks (S8-T07, TS-DEP-215 to 222).

Every command in a `bash` block of the deployment guide must be exercised by CI or marked
`owner, cluster only`. A command counts as exercised by CI when:

- it is `make <target> ...` and each target appears as `make <target>` in a workflow, or
- its text appears verbatim in a workflow, or
- it carries a `# ci: <path>` comment naming the workflow, test, or script that runs it in CI.
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
DOC = REPO / "docs" / "DEPLOYMENT.md"
WORKFLOWS = REPO / ".github" / "workflows"
OWNER = "owner, cluster only"

REQUIRED_SECTIONS = [
    "Local build",
    "Local deploy",
    "Images",
    "Chart",
    "kind loop",
    "Stoke through Flux",
    "Secrets",
    "Upgrades",
    "Rollback",
    "Backup and restore",
    "Troubleshooting",
]
TROUBLESHOOTING = ["Provider rate limits", "Stale data", "LLM gateway down", "CronJob time zone"]

FENCE_RE = re.compile(r"^```(bash|sh)\n(.*?)^```", re.M | re.S)
ASSIGN_RE = re.compile(r"^[A-Z_][A-Z0-9_]*=")
CI_REF_RE = re.compile(r"#\s*ci:\s*(\S+)")


@dataclass(frozen=True)
class Command:
    text: str
    comment: str


def commands(markdown: str) -> list[Command]:
    """Commands from the bash blocks: continuation lines joined, comment split off."""
    found: list[Command] = []
    for _lang, body in FENCE_RE.findall(markdown):
        logical = re.sub(r"\\\n\s*", " ", body)
        for raw in logical.splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            text, _, comment = line.partition(" #")
            found.append(Command(text.strip(), comment.strip()))
    return found


def _workflow_text() -> str:
    return "\n".join(p.read_text() for p in sorted(WORKFLOWS.glob("*.yml")))


def _strip_env(text: str) -> list[str]:
    words = shlex.split(text, comments=False, posix=True)
    while words and ASSIGN_RE.match(words[0]):
        words.pop(0)
    return words


def unexercised(cmds: list[Command], workflows: str, repo: Path = REPO) -> list[str]:
    """Commands that are neither owner-only nor exercised by CI, with the reason."""
    ci_make = set(re.findall(r"\bmake ([a-z][a-z0-9-]*)", workflows))
    flat = " ".join(workflows.split())
    bad: list[str] = []
    for cmd in cmds:
        if OWNER in cmd.comment:
            continue
        ref = CI_REF_RE.search("#" + cmd.comment) if cmd.comment else None
        if ref:
            if not (repo / ref.group(1)).exists():
                bad.append(f"{cmd.text}: ci reference {ref.group(1)} does not exist")
            continue
        words = _strip_env(cmd.text)
        if words[:1] == ["make"]:
            targets = [w for w in words[1:] if not ASSIGN_RE.match(w)]
            missing = [t for t in targets if t not in ci_make]
            if targets and not missing:
                continue
            bad.append(f"{cmd.text}: make targets not run by any workflow: {missing}")
            continue
        if " ".join(cmd.text.split()) in flat:
            continue
        bad.append(f"{cmd.text}: not in any workflow and not marked '{OWNER}' or '# ci: <path>'")
    return bad


@pytest.fixture(scope="module")
def doc() -> str:
    return DOC.read_text()


def test_deployment_doc_has_every_required_section(doc: str) -> None:
    headings = re.findall(r"^#{2,3} (?:\d+\.\s*)?(.+)$", doc, re.M)
    for section in REQUIRED_SECTIONS + TROUBLESHOOTING:
        assert any(h.startswith(section) for h in headings), section


def test_every_command_is_exercised_by_ci_or_marked_owner_cluster_only(doc: str) -> None:
    cmds = commands(doc)
    assert len(cmds) > 30
    assert unexercised(cmds, _workflow_text()) == []


def test_the_checker_rejects_an_unmarked_command_and_a_missing_reference(tmp_path: Path) -> None:
    md = (
        "```bash\n"
        "make kind-up\n"
        "kubectl delete ns x\n"
        "make no-such-target\n"
        "helm list   # owner, cluster only\n"
        "echo hi   # ci: tests/nowhere.py\n"
        "SUPERTRENDS_HOST_PORT=18090 make smoke\n"
        "```\n"
    )
    bad = unexercised(commands(md), "run: make kind-up\nrun: make smoke\n", tmp_path)
    assert len(bad) == 3
    assert bad[0].startswith("kubectl delete ns x")
    assert "no-such-target" in bad[1]
    assert "tests/nowhere.py" in bad[2]


def test_every_make_target_in_the_doc_exists_with_help(doc: str) -> None:
    makefile = (REPO / "Makefile").read_text()
    helped = set(re.findall(r"^([a-z][a-z0-9-]*):.*## ", makefile, re.M))
    for cmd in commands(doc):
        words = _strip_env(cmd.text)
        if words[:1] == ["make"]:
            for target in (w for w in words[1:] if not ASSIGN_RE.match(w)):
                assert target in helped, target


def test_kind_from_a_clean_clone_is_one_ordered_ci_backed_sequence(doc: str) -> None:
    section = doc.split("## 5. kind loop", 1)[1].split("\n## ", 1)[0]
    order = ["make setup", "make image", "make kind-up", "make kind-load", "make helm-install",
             "make helm-test", "make smoke", "make kind-down"]  # fmt: skip
    positions = [section.find(step) for step in order]
    assert all(p >= 0 for p in positions), dict(zip(order, positions, strict=True))
    assert positions == sorted(positions)
    kind_cmds = commands(section)
    assert all(OWNER not in c.comment for c in kind_cmds)
    assert unexercised(kind_cmds, _workflow_text()) == []


def test_cluster_commands_against_stoke_are_marked_owner_only(doc: str) -> None:
    section = doc.split("## 6. Stoke through Flux", 1)[1].split("\n## ", 1)[0]
    for cmd in commands(section):
        words = _strip_env(cmd.text)
        if words[:1] in (["kubectl"], ["flux"], ["helm"]) or "stokeai-stage-verify" in cmd.text:
            assert OWNER in cmd.comment, cmd.text


def test_doc_names_no_cluster_details_or_secret_values(doc: str) -> None:
    assert "REPLACE_" not in doc or "placeholder" in doc
    assert not re.search(r"sha256:[0-9a-f]{64}", doc)
    assert not re.search(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", doc.replace("127.0.0.1", ""))
    assert "openssl rand" in doc  # secrets are generated, never written down


def test_architecture_points_at_the_deployment_doc_as_built() -> None:
    arch = (REPO / "docs" / "ARCHITECTURE.md").read_text()
    chapter = arch.split("## 10. Build and Deployment", 1)[1].split("\n## 11.", 1)[0]
    assert "As built in Sprint 8 (S8-T07)" in chapter
    assert "tests/unit/test_deployment_doc.py" in chapter
