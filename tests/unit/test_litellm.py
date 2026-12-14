# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""LiteLLM integration (ADR-137, S10-T04, TS-DEP-980 to TS-DEP-984, TS-DEP-991).

`scripts/register-litellm.sh` registers the Super Trends MCP server with a LiteLLM proxy and
`deploy/spark/values-litellm.yaml` points narratives at the same proxy. The script runs against
stub kubectl and curl binaries; no cluster or LiteLLM is touched.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from tests.unit.test_chart import CHART, REPO, Doc, of_kind, pod_specs
from tests.unit.test_chart_full import render
from tests.unit.test_deploy_spark import _calls as spark_calls
from tests.unit.test_deploy_spark import _run as spark_run
from tests.unit.test_deploy_spark import env as _spark_env_fixture

SCRIPT = REPO / "scripts" / "register-litellm.sh"
MAKEFILE = (REPO / "Makefile").read_text()
LAYER = REPO / "deploy" / "spark" / "values-litellm.yaml"
MCP_LAYER = REPO / "deploy" / "spark" / "values-litellm-mcp.yaml"
ADMIN = "sk-admin-SECRET-VALUE"
TOKEN = "st-token-SECRET-VALUE"  # noqa: S105
SERVER_ID = "srv-123"

needs_helm = pytest.mark.skipif(
    shutil.which("helm") is None and not os.environ.get("CI"), reason="helm is not installed"
)

STUB = r"""#!/usr/bin/env bash
name="$(basename "$0")"
printf '%s %s\n' "$name" "$*" >> "$STUB_LOG"
if [ "$name" = kubectl ]; then
  case "$*" in
    *"secret litellm-master-key"*) printf '%s' "$STUB_ADMIN_B64" ;;
    *"secret supertrends-api-token"*) printf '%s' "${STUB_BAO_TOKEN_B64:-}" ;;
    *"secret supertrends-credentials"*) printf '%s' "$STUB_TOKEN_B64" ;;
  esac
  exit 0
fi
if [ "$name" = curl ]; then
  # The script feeds the curl config (URL, headers, body) on stdin, so nothing secret is in argv.
  cfg="$(cat)"
  printf 'CURL-CONFIG %s\n' "$(printf '%s' "$cfg" | base64 | tr -d '\n')" >> "$STUB_LOG"
  has() { printf '%s\n' "$cfg" | grep -q -- "$1"; }
  if has 'tools/list'; then
    :
  fi
  if has '/supertrends_stage/mcp\|/supertrends_prod/mcp'; then
    if [ -n "${STUB_FEW_TOOLS:-}" ]; then
      printf '{"result":{"tools":[{"name":"supertrends_stage-get_status"}]}}'
    else
      printf 'event: message\ndata: {"result":{"tools":['
      for t in a b c d e f g; do printf '{"name":"supertrends_stage-tool_%s"},' "$t"; done
      printf '{"name":"other_server-x"}]}}\n\n'
    fi
  elif has 'request = "POST"'; then printf '{"server_id":"srv-123"}'
  elif has 'request = "PUT"'; then printf '{"server_id":"srv-123"}'
  elif [ -n "${STUB_EXISTS:-}" ]; then
    printf '[{"server_id":"srv-123","server_name":"supertrends_stage","alias":"supertrends_stage"}]'
  else printf '[]'; fi
fi
exit 0
"""


@pytest.fixture
def spark_env(tmp_path: Path) -> dict[str, str]:
    return _spark_env_fixture.__wrapped__(tmp_path)  # type: ignore[no-any-return,attr-defined]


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
        "STUB_TOKEN_B64": base64.b64encode(TOKEN.encode()).decode(),
    }


def _run(env: dict[str, str], **extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(SCRIPT)], env={**env, **extra}, capture_output=True, text=True, cwd=REPO, check=False
    )


def _calls(env: dict[str, str]) -> str:
    p = Path(env["STUB_LOG"])
    return p.read_text() if p.exists() else ""


def _configs(env: dict[str, str]) -> list[str]:
    return [
        base64.b64decode(ln.split(" ", 1)[1]).decode()
        for ln in _calls(env).splitlines()
        if ln.startswith("CURL-CONFIG")
    ]


def _body(cfg: str) -> dict[str, object]:
    line = next(ln for ln in cfg.splitlines() if ln.startswith('data = "'))
    raw = line[len('data = "') : -1]
    return json.loads(raw.replace('\\"', '"').replace("\\\\", "\\"))  # type: ignore[no-any-return]


def test_script_is_strict_executable_and_shellcheck_clean() -> None:
    assert os.access(SCRIPT, os.X_OK)
    assert "set -euo pipefail" in SCRIPT.read_text()
    if shutil.which("shellcheck"):
        r = subprocess.run(["shellcheck", str(SCRIPT)], capture_output=True, text=True, check=False)
        assert r.returncode == 0, r.stdout


def test_make_target_wraps_the_script() -> None:
    phony = re.search(r"^\.PHONY:((?:.*\\\n)*.*)$", MAKEFILE, re.MULTILINE)
    assert phony
    assert "stokeai-register-litellm" in phony.group(1).split()
    target = re.search(r"^stokeai-register-litellm:.*##.*\n((?:\t.*\n)+)", MAKEFILE, re.MULTILINE)
    assert target
    assert "scripts/register-litellm.sh" in target.group(1)
    assert "$(KUBE_CONTEXT)" not in target.group(1)
    assert "$(NAMESPACE)" not in target.group(1)


def test_deploy_spark_make_target_passes_the_litellm_switches() -> None:
    target = re.search(r"^stokeai-deploy-spark:.*##.*\n((?:\t.*\n)+)", MAKEFILE, re.MULTILINE)
    assert target
    assert "LITELLM=" in target.group(1)
    assert "LLM_MODEL=" in target.group(1)


def test_creates_the_server_when_absent_and_verifies_the_tools(env: dict[str, str]) -> None:
    r = _run(env)
    assert r.returncode == 0, r.stderr
    cfgs = _configs(env)
    post = [c for c in cfgs if 'request = "POST"' in c and 'mcp/server"' in c]
    assert len(post) == 1
    assert not [c for c in cfgs if 'request = "PUT"' in c]
    assert 'url = "https://llm.openstoke.com/v1/mcp/server"' in post[0]
    body = _body(post[0])
    assert body["server_name"] == "supertrends_stage"
    assert body["alias"] == "supertrends_stage"
    assert body["transport"] == "http"
    assert body["url"] == "http://supertrends.supertrends-stage.svc.cluster.local:8080/mcp"
    assert body["static_headers"] == {"Authorization": f"Bearer {TOKEN}"}
    assert "supertrends_stage" in r.stdout
    assert "7 tools" in r.stdout
    verify = [c for c in cfgs if "tools/list" in c]
    assert verify
    assert "x-litellm-api-key" in verify[0]
    assert 'url = "https://llm.openstoke.com/supertrends_stage/mcp"' in verify[0]


def test_prefers_the_openbao_api_token_secret(env: dict[str, str]) -> None:
    bao = "st-bao-token-SECRET-VALUE"
    r = _run(env, STUB_BAO_TOKEN_B64=base64.b64encode(bao.encode()).decode())
    assert r.returncode == 0, r.stderr
    post = [c for c in _configs(env) if 'request = "POST"' in c and 'mcp/server"' in c]
    assert _body(post[0])["static_headers"] == {"Authorization": f"Bearer {bao}"}
    assert bao not in r.stdout + r.stderr


def test_updates_the_server_when_present(env: dict[str, str]) -> None:
    r = _run(env, STUB_EXISTS="1")
    assert r.returncode == 0, r.stderr
    cfgs = _configs(env)
    put = [c for c in cfgs if 'request = "PUT"' in c]
    assert len(put) == 1
    assert not [c for c in cfgs if 'request = "POST"' in c and 'mcp/server"' in c]
    assert _body(put[0])["server_id"] == SERVER_ID


def test_secrets_never_reach_argv_or_output(env: dict[str, str]) -> None:
    r = _run(env)
    assert r.returncode == 0
    for text in (r.stdout, r.stderr):
        assert ADMIN not in text
        assert TOKEN not in text
    argv_lines = [ln for ln in _calls(env).splitlines() if not ln.startswith("CURL-CONFIG")]
    assert argv_lines
    for ln in argv_lines:
        assert ADMIN not in ln
        assert TOKEN not in ln
    assert any(ADMIN in c for c in _configs(env))  # it is sent, over stdin only


def test_dry_run_prints_the_plan_and_calls_nothing(env: dict[str, str]) -> None:
    r = _run(env, DRY_RUN="1")
    assert r.returncode == 0, r.stderr
    assert _calls(env) == ""
    assert "supertrends_stage" in r.stdout
    assert "http://supertrends.supertrends-stage.svc.cluster.local:8080/mcp" in r.stdout
    assert "https://llm.openstoke.com" in r.stdout
    assert ADMIN not in r.stdout
    assert TOKEN not in r.stdout


def test_a_server_that_lists_too_few_tools_fails(env: dict[str, str]) -> None:
    r = _run(env, STUB_FEW_TOOLS="1", VERIFY_TRIES="1")
    assert r.returncode != 0
    assert "expected 7 tools" in r.stderr


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ({"NAMESPACE": "supertrends"}, "CONFIRM_PRODUCTION"),
        ({"LITELLM_URL": "ftp://x"}, "LITELLM_URL"),
        ({"SERVER_NAME": "bad name"}, "SERVER_NAME"),
        ({"MCP_URL": "not-a-url"}, "MCP_URL"),
    ],
)
def test_refuses_unsafe_inputs(env: dict[str, str], extra: dict[str, str], message: str) -> None:
    r = _run(env, **extra)
    assert r.returncode == 2
    assert message in r.stderr
    assert _calls(env) == ""


def test_production_needs_the_confirmation_and_names_the_server(env: dict[str, str]) -> None:
    r = _run(env, NAMESPACE="supertrends", CONFIRM_PRODUCTION="supertrends", DRY_RUN="1")
    assert r.returncode == 0, r.stderr
    assert "supertrends_prod" in r.stdout


# ---- values layer and chart -------------------------------------------------------------------


def test_litellm_layer_points_narratives_at_the_in_cluster_proxy() -> None:
    v = yaml.safe_load(LAYER.read_text())
    assert v["llm"]["narrativeProvider"] == "openai_compatible"
    assert v["llm"]["baseUrl"] == "http://litellm.default.svc.cluster.local:4000/v1"
    assert "model" not in v["llm"]  # the owner picks a model registered in LiteLLM
    assert v["llm"]["apiKeySecret"]["name"] == "supertrends-litellm"
    peer = v["networkPolicy"]["llmEgress"][0]
    assert peer["namespaceSelector"]["matchLabels"] == {"kubernetes.io/metadata.name": "default"}
    assert peer["podSelector"]["matchLabels"] == {"app": "litellm"}
    assert v["networkPolicy"]["llmEgressPorts"] == [4000]
    assert v["networkPolicy"]["ingressFrom"][0] == peer


def test_default_spark_values_keep_template_narratives() -> None:
    v = yaml.safe_load((REPO / "deploy" / "spark" / "values.yaml").read_text())
    assert v["llm"]["narrativeProvider"] == "template"
    assert "apiKeySecret" not in v["llm"]


def _env_of(docs: list[Doc]) -> list[dict[str, dict[str, Any]]]:
    out = []
    for _, spec in pod_specs(docs):
        for c in spec["containers"]:
            if any(e["name"] == "SUPERTRENDS_NARRATIVE_PROVIDER" for e in c.get("env", [])):
                out.append({e["name"]: e for e in c["env"]})
    return out


@needs_helm
def test_chart_has_no_llm_key_env_by_default() -> None:
    envs = _env_of(render("stoke"))
    assert envs
    assert all("SUPERTRENDS_LLM_API_KEY" not in e for e in envs)


@needs_helm
def test_chart_takes_the_llm_key_from_a_named_secret() -> None:
    docs = render(
        "stoke",
        "llm.apiKeySecret.name=supertrends-litellm",
        "llm.model=gpt-x",
    )
    envs = _env_of(docs)
    assert envs
    for e in envs:
        ref = e["SUPERTRENDS_LLM_API_KEY"]["valueFrom"]["secretKeyRef"]
        assert ref == {"name": "supertrends-litellm", "key": "SUPERTRENDS_LLM_API_KEY"}
        assert e["SUPERTRENDS_LLM_MODEL"]["value"] == "gpt-x"


@needs_helm
def test_spark_litellm_layer_renders_egress_and_ingress_for_litellm() -> None:
    docs = _render_files(CHART / "values-stoke.yaml", REPO / "deploy/spark/values.yaml", LAYER)
    nps = {d["metadata"]["name"]: d for d in of_kind(docs, "NetworkPolicy")}
    egress = nps["supertrends-app-egress"]["spec"]["egress"]
    assert any(
        r.get("ports") == [{"protocol": "TCP", "port": 4000}]
        and r["to"][0]["podSelector"]["matchLabels"] == {"app": "litellm"}
        for r in egress
    )
    ingress = nps["supertrends-api-ingress"]["spec"]["ingress"][0]["from"]
    assert any(p.get("podSelector", {}).get("matchLabels") == {"app": "litellm"} for p in ingress)
    envs = _env_of(docs)
    assert all(e["SUPERTRENDS_NARRATIVE_PROVIDER"]["value"] == "openai_compatible" for e in envs)
    assert all("SUPERTRENDS_LLM_API_KEY" in e for e in envs)


@needs_helm
def test_the_in_cluster_service_host_is_in_the_api_allowlist() -> None:
    docs = render("stoke")
    hosts = [
        e["value"]
        for _, spec in pod_specs(docs)
        for c in spec["containers"]
        for e in c.get("env", [])
        if e["name"] == "SUPERTRENDS_ALLOWED_HOSTS"
    ]
    assert hosts
    assert all("supertrends.supertrends.svc.cluster.local" in h.split(",") for h in hosts)


def _render_files(*files: Path) -> list[Doc]:
    cmd = ["helm", "template", "supertrends", str(CHART), "-n", "supertrends"]
    for f in files:
        cmd += ["-f", str(f)]
    cmd += ["--set", "llm.model=m"]
    out = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert out.returncode == 0, out.stderr
    return [d for d in yaml.safe_load_all(out.stdout) if d]


# ---- make stokeai-deploy-spark with LITELLM=1 -------------------------------------------------


def test_deploy_spark_default_does_not_layer_litellm(spark_env: dict[str, str]) -> None:
    r = spark_run(spark_env)
    assert r.returncode == 0, r.stderr
    assert "values-litellm.yaml" not in spark_calls(spark_env)


def test_deploy_spark_layers_litellm_with_the_model_last(spark_env: dict[str, str]) -> None:
    r = spark_run(spark_env, LITELLM="1", LLM_MODEL="my-model")
    assert r.returncode == 0, r.stderr
    calls = spark_calls(spark_env)
    assert "get secret supertrends-litellm -o name" in calls
    install = next(ln for ln in calls.splitlines() if "upgrade --install" in ln)
    assert install.index("values-alpaca.yaml") < install.index("values-litellm.yaml")
    assert "--set llm.model=my-model" in install


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ({"LITELLM": "1"}, "LLM_MODEL"),
        ({"LITELLM": "yes", "LLM_MODEL": "m"}, "LITELLM must be 0, 1 or mcp"),
        ({"LITELLM": "1", "LLM_MODEL": "a b"}, "LLM_MODEL"),
    ],
)
def test_deploy_spark_litellm_refuses_unsafe_inputs(
    spark_env: dict[str, str], extra: dict[str, str], message: str
) -> None:
    r = spark_run(spark_env, **extra)
    assert r.returncode == 2
    assert message in r.stderr


# ---- LITELLM=mcp: admit LiteLLM to /mcp only --------------------------------------------------


def test_mcp_layer_only_admits_the_litellm_pods() -> None:
    v = yaml.safe_load(MCP_LAYER.read_text())
    assert set(v) == {"networkPolicy"}
    assert set(v["networkPolicy"]) == {"ingressFrom"}
    full = yaml.safe_load(LAYER.read_text())
    assert v["networkPolicy"]["ingressFrom"] == full["networkPolicy"]["ingressFrom"]


@needs_helm
def test_spark_mcp_layer_renders_ingress_and_keeps_template_narratives() -> None:
    docs = _render_files(CHART / "values-stoke.yaml", REPO / "deploy/spark/values.yaml", MCP_LAYER)
    nps = {d["metadata"]["name"]: d for d in of_kind(docs, "NetworkPolicy")}
    ingress = nps["supertrends-api-ingress"]["spec"]["ingress"][0]["from"]
    assert any(p.get("podSelector", {}).get("matchLabels") == {"app": "litellm"} for p in ingress)
    envs = _env_of(docs)
    assert all(e["SUPERTRENDS_NARRATIVE_PROVIDER"]["value"] != "openai_compatible" for e in envs)
    assert all("SUPERTRENDS_LLM_API_KEY" not in e for e in envs)


def test_deploy_spark_mcp_mode_needs_no_model_or_key_secret(spark_env: dict[str, str]) -> None:
    r = spark_run(spark_env, LITELLM="mcp")
    assert r.returncode == 0, r.stderr
    calls = spark_calls(spark_env)
    assert "get secret supertrends-litellm" not in calls
    install = next(ln for ln in calls.splitlines() if "upgrade --install" in ln)
    assert "values-litellm-mcp.yaml" in install
    assert "values-litellm.yaml" not in install
    assert "llm.model" not in install


def test_register_defaults_to_the_master_key_field() -> None:
    assert 'LITELLM_KEY_FIELD="${LITELLM_KEY_FIELD:-master-key}"' in SCRIPT.read_text()


@needs_helm
def test_chart_disable_thinking_off_by_default_on_in_the_litellm_layer() -> None:
    """TS-DEP-991: SUPERTRENDS_LLM_DISABLE_THINKING is "false" by default, "true" with LiteLLM."""
    assert yaml.safe_load(LAYER.read_text())["llm"]["disableThinking"] is True
    default = _env_of(render("stoke"))
    layered = _env_of(_render_files(LAYER))
    assert default
    assert layered
    assert all(e["SUPERTRENDS_LLM_DISABLE_THINKING"]["value"] == "false" for e in default)
    assert all(e["SUPERTRENDS_LLM_DISABLE_THINKING"]["value"] == "true" for e in layered)
