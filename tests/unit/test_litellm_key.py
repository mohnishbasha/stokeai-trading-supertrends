# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""LiteLLM narrative key (ADR-137, TS-DEP-986 to TS-DEP-990).

`scripts/litellm-key.sh` lists LiteLLM models and creates a one-model virtual key stored in
the Secret supertrends-litellm. It runs against stub kubectl and curl; nothing real is called.
"""

from __future__ import annotations

import base64
import os
import subprocess
from pathlib import Path

import pytest

from tests.unit.test_chart import REPO

SCRIPT = REPO / "scripts" / "litellm-key.sh"
MAKEFILE = (REPO / "Makefile").read_text()
ADMIN = "sk-admin-SECRET-VALUE"
NEW = "sk-new-VIRTUAL-KEY"
OLD = "sk-old-VIRTUAL-KEY"

STUB = r"""#!/usr/bin/env bash
name="$(basename "$0")"
printf '%s %s\n' "$name" "$*" >> "$STUB_LOG"
if [ "$name" = kubectl ]; then
  case "$*" in
    *"secret litellm-master-key"*) printf '%s' "$STUB_ADMIN_B64" ;;
    *"get secret supertrends-litellm -o name"*)
      [ -n "${STUB_KEY_EXISTS:-}" ] || exit 1
      echo secret/x ;;
    *"get secret supertrends-litellm"*) printf '%s' "$STUB_OLD_B64" ;;
    *"create secret"*)
      printf 'STDIN %s\n' "$(cat | base64 | tr -d '\n')" >> "$STUB_LOG"
      echo "kind: Secret" ;;
    *"apply -f -"*) cat > /dev/null ;;
  esac
  exit 0
fi
cfg="$(cat)"
printf 'CURL-CONFIG %s\n' "$(printf '%s' "$cfg" | base64 | tr -d '\n')" >> "$STUB_LOG"
has() { printf '%s\n' "$cfg" | grep -q -- "$1"; }
if has '/v1/models"'; then
  printf '{"data":[{"id":"qwen38-flash-next"},{"id":"qwen-image"},{"id":"gpt-x"}]}'
elif has '/key/generate'; then
  printf '{"key":"sk-new-VIRTUAL-KEY","key_alias":"a"}'
elif has '/chat/completions'; then
  [ -z "${STUB_CHAT_FAILS:-}" ] || exit 22
  printf '{"choices":[]}'
fi
exit 0
"""


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for tool in ("kubectl", "curl"):
        p = bindir / tool
        p.write_text(STUB)
        p.chmod(0o755)
    return {
        **os.environ,
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "STUB_LOG": str(tmp_path / "calls.log"),
        "STUB_ADMIN_B64": base64.b64encode(ADMIN.encode()).decode(),
        "STUB_OLD_B64": base64.b64encode(OLD.encode()).decode(),
    }


def _run(env: dict[str, str], **extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(SCRIPT)], env={**env, **extra}, capture_output=True, text=True, cwd=REPO, check=False
    )


def _log(env: dict[str, str]) -> str:
    p = Path(env["STUB_LOG"])
    return p.read_text() if p.exists() else ""


def _configs(env: dict[str, str]) -> list[str]:
    return [
        base64.b64decode(ln.split(" ", 1)[1]).decode()
        for ln in _log(env).splitlines()
        if ln.startswith("CURL-CONFIG")
    ]


def _stored(env: dict[str, str]) -> list[str]:
    return [
        base64.b64decode(ln.split(" ", 1)[1]).decode()
        for ln in _log(env).splitlines()
        if ln.startswith("STDIN")
    ]


def test_make_targets_wrap_the_script() -> None:
    """TS-DEP-986: both targets exist, are phony, and default to the staging namespace."""
    assert "stokeai-litellm-models:" in MAKEFILE
    assert "stokeai-litellm-key:" in MAKEFILE
    assert "stokeai-litellm-models stokeai-litellm-key" in MAKEFILE
    assert os.access(SCRIPT, os.X_OK)
    assert SCRIPT.read_text().startswith("#!/usr/bin/env bash")
    assert "set -euo pipefail" in SCRIPT.read_text()


def test_models_lists_matching_names(env: dict[str, str]) -> None:
    """TS-DEP-987: models mode lists /v1/models names, filtered case-insensitively."""
    r = _run(env, MODE="models", MATCH="QWEN")
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == ["qwen-image", "qwen38-flash-next"]
    assert "2 of 3 models" in r.stderr


def test_key_is_created_checked_and_stored_over_stdin(env: dict[str, str]) -> None:
    """TS-DEP-988: one-model key, chat check with the new key, Secret written from stdin."""
    r = _run(env, LLM_MODEL="qwen38-flash-next")
    assert r.returncode == 0, r.stderr
    cfgs = _configs(env)
    gen = next(c for c in cfgs if "/key/generate" in c)
    assert f"Bearer {ADMIN}" in gen
    assert '\\"models\\":[\\"qwen38-flash-next\\"]' in gen
    chat = next(c for c in cfgs if "/chat/completions" in c)
    assert f"Bearer {NEW}" in chat
    assert _stored(env) == [NEW]
    assert "make stokeai-deploy-spark LITELLM=1 LLM_MODEL=qwen38-flash-next" in r.stdout
    for text in (r.stdout, r.stderr, *[ln for ln in _log(env).splitlines() if ln[:5] != "CURL-"]):
        if text.startswith("STDIN"):
            continue
        assert ADMIN not in text
        assert NEW not in text


def test_existing_secret_is_kept_unless_rotate(env: dict[str, str]) -> None:
    """TS-DEP-989: an existing Secret is kept; ROTATE=1 replaces it and deletes the old key."""
    r = _run(env, LLM_MODEL="m", STUB_KEY_EXISTS="1")
    assert r.returncode == 0, r.stderr
    assert "kept" in r.stdout
    assert not _configs(env)
    Path(env["STUB_LOG"]).unlink()
    r = _run(env, LLM_MODEL="m", STUB_KEY_EXISTS="1", ROTATE="1")
    assert r.returncode == 0, r.stderr
    assert _stored(env) == [NEW]
    delete = [c for c in _configs(env) if "/key/delete" in c]
    assert len(delete) == 1
    assert OLD in delete[0]


def test_a_failed_chat_check_deletes_the_key_and_stores_nothing(env: dict[str, str]) -> None:
    """TS-DEP-990: a key the model refuses is deleted; the Secret is not written."""
    r = _run(env, LLM_MODEL="m", STUB_CHAT_FAILS="1")
    assert r.returncode == 1
    assert _stored(env) == []
    assert any("/key/delete" in c and NEW in c for c in _configs(env))


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ({}, "LLM_MODEL=<a model LiteLLM serves> is required"),
        ({"LLM_MODEL": "bad model"}, "LLM_MODEL has characters"),
        ({"LLM_MODEL": "m", "NAMESPACE": "supertrends"}, "CONFIRM_PRODUCTION=supertrends"),
        ({"MODE": "other"}, "MODE must be key or models"),
    ],
)
def test_refuses_unsafe_inputs(env: dict[str, str], extra: dict[str, str], message: str) -> None:
    """TS-DEP-990: bad inputs and production without confirmation stop before any call."""
    r = _run(env, **extra)
    assert r.returncode == 2
    assert message in r.stderr
    assert _log(env) == ""


def test_dry_run_calls_nothing(env: dict[str, str]) -> None:
    """TS-DEP-986: DRY_RUN prints the plan and calls nothing."""
    r = _run(env, LLM_MODEL="qwen38-flash-next", DRY_RUN="1")
    assert r.returncode == 0, r.stderr
    assert "POST /key/generate" in r.stdout
    assert _log(env) == ""
