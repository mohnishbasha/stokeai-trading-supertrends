# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Chart: Alpaca key pair for the `alternate` provider from a secret manager (TS-DEP-970).

`providers.alternateSecret` renders an ExternalSecret that joins the two remote properties into
SUPERTRENDS_ALTERNATE_API_KEY (KEY_ID:SECRET, ADR-032) and adds its Secret to every app pod.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import yaml

from tests.unit.test_chart import CHART, REPO, Doc, of_kind, one, pod_specs
from tests.unit.test_chart_full import helm, render

ON = ("providers.alternateSecret.enabled=true", "providers.alternateSecret.remoteKey=apps/st")


def _app_env_from(docs: list[Doc]) -> list[list[str]]:
    return [
        [ref["secretRef"]["name"] for ref in c.get("envFrom", [])]
        for _, spec in pod_specs(docs)
        for c in spec["containers"]
        if c.get("envFrom")
    ]


def test_off_by_default() -> None:
    docs = render("stoke")
    assert [
        d for d in of_kind(docs, "ExternalSecret") if "alternate" in d["metadata"]["name"]
    ] == []
    assert all("supertrends-alternate" not in refs for refs in _app_env_from(docs))


def test_renders_joined_key_and_every_app_pod_loads_it() -> None:
    docs = render("stoke", *ON)
    es = one(docs, "ExternalSecret", "alternate")
    spec = es["spec"]
    assert spec["secretStoreRef"] == {"name": "openbao", "kind": "ClusterSecretStore"}
    assert spec["target"]["name"] == "supertrends-alternate"
    assert spec["target"]["creationPolicy"] == "Orphan"
    assert spec["target"]["template"]["data"] == {
        "SUPERTRENDS_ALTERNATE_API_KEY": "{{ .ALPACA_API_KEY }}:{{ .ALPACA_API_SECRET }}"
    }
    assert [(d["secretKey"], d["remoteRef"]) for d in spec["data"]] == [
        ("ALPACA_API_KEY", {"key": "apps/st", "property": "ALPACA_API_KEY"}),
        ("ALPACA_API_SECRET", {"key": "apps/st", "property": "ALPACA_API_SECRET"}),
    ]
    hooks = es["metadata"]["annotations"]["helm.sh/hook"].split(",")
    assert hooks == ["pre-install", "pre-upgrade"]
    env_from = _app_env_from(docs)
    assert env_from
    assert all("supertrends-alternate" in refs for refs in env_from)


def test_property_names_and_remote_key_are_validated() -> None:
    assert helm("stoke", "providers.alternateSecret.enabled=true").returncode != 0
    bad = helm("stoke", *ON, "providers.alternateSecret.keyIdProperty=a b")
    assert bad.returncode != 0


def test_spark_alpaca_layer_renders_on_the_stoke_profile() -> None:
    out: list[Any] = helm_with_files(
        CHART / "values-stoke.yaml",
        REPO / "deploy" / "spark" / "values.yaml",
        REPO / "deploy" / "spark" / "values-alpaca.yaml",
    )
    es = one(out, "ExternalSecret", "alternate")
    assert es["spec"]["data"][0]["remoteRef"] == {
        "key": "stoke/applications/supertrends",
        "property": "ALPACA_PAPER_API_KEY",
    }
    joined = "{{ .ALPACA_PAPER_API_KEY }}:{{ .ALPACA_PAPER_API_SECRET }}"
    assert es["spec"]["target"]["template"]["data"]["SUPERTRENDS_ALTERNATE_API_KEY"] == joined
    api = next(d for d in of_kind(out, "Deployment") if d["metadata"]["name"] == "supertrends")
    env = {
        e["name"]: e.get("value") for e in api["spec"]["template"]["spec"]["containers"][0]["env"]
    }
    assert env["SUPERTRENDS_MARKET_PROVIDER"] == "alternate"
    assert "SUPERTRENDS_ALTERNATE_BASE_URL" not in env  # the adapter default: data.alpaca.markets


def helm_with_files(*files: Path) -> list[Doc]:
    cmd = ["helm", "template", "supertrends", str(CHART), "-n", "supertrends-stage"]
    for f in files:
        cmd += ["-f", str(f)]
    out = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert out.returncode == 0, out.stderr
    return [d for d in yaml.safe_load_all(out.stdout) if d]
