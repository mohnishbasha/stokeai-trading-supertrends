# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Chart: the paper trading key pair from a secret manager (TS-TRD-075, ADR-136).

`trading.externalSecret` renders an ExternalSecret that maps two remote properties onto
SUPERTRENDS_ALPACA_TRADING_KEY_ID and SUPERTRENDS_ALPACA_TRADING_SECRET_KEY, and every app pod
loads it, but only while trading is enabled. The Spark layer reads the paper pair that already
feeds market data.
"""

from __future__ import annotations

import pytest
import yaml

from tests.unit.test_chart import REPO, Doc, of_kind, one, pod_specs
from tests.unit.test_chart_full import helm, render

ES_ON = (
    "trading.externalSecret.enabled=true",
    "trading.externalSecret.remoteKey=apps/st",
)


def _env_from(docs: list[Doc]) -> list[list[str]]:
    return [
        [ref["secretRef"]["name"] for ref in c.get("envFrom", [])]
        for _, spec in pod_specs(docs)
        for c in spec["containers"]
        if c.get("envFrom")
    ]


def _trading_es(docs: list[Doc]) -> list[Doc]:
    return [d for d in of_kind(docs, "ExternalSecret") if "paper-trading" in d["metadata"]["name"]]


def test_no_external_secret_by_default_or_while_trading_is_off() -> None:
    assert _trading_es(render("stoke")) == []
    off = render("stoke", *ES_ON)
    assert _trading_es(off) == []
    assert all("supertrends-paper-trading" not in refs for refs in _env_from(off))


def test_renders_the_trading_keys_and_every_app_pod_loads_them() -> None:
    docs = render("stoke", "trading.enabled=true", *ES_ON)
    es = one(docs, "ExternalSecret", "paper-trading")
    spec = es["spec"]
    assert spec["secretStoreRef"] == {"name": "openbao", "kind": "ClusterSecretStore"}
    assert spec["target"]["name"] == "supertrends-paper-trading"
    assert spec["target"]["creationPolicy"] == "Orphan"
    assert spec["target"]["template"]["data"] == {
        "SUPERTRENDS_ALPACA_TRADING_KEY_ID": "{{ .ALPACA_PAPER_API_KEY }}",
        "SUPERTRENDS_ALPACA_TRADING_SECRET_KEY": "{{ .ALPACA_PAPER_API_SECRET }}",
    }
    assert [(d["secretKey"], d["remoteRef"]) for d in spec["data"]] == [
        ("ALPACA_PAPER_API_KEY", {"key": "apps/st", "property": "ALPACA_PAPER_API_KEY"}),
        ("ALPACA_PAPER_API_SECRET", {"key": "apps/st", "property": "ALPACA_PAPER_API_SECRET"}),
    ]
    assert es["metadata"]["annotations"]["helm.sh/hook"] == "pre-install,pre-upgrade"
    env_from = _env_from(docs)
    assert env_from
    assert all("supertrends-paper-trading" in refs for refs in env_from)


def test_external_secret_needs_a_remote_key() -> None:
    r = helm("stoke", "trading.enabled=true", "trading.externalSecret.enabled=true")
    assert r.returncode != 0
    assert "trading.externalSecret.remoteKey" in r.stderr


@pytest.mark.parametrize(
    "setting",
    [
        "trading.externalSecret.keyIdProperty=bad prop",
        "trading.externalSecret.refreshInterval=soon",
        "trading.externalSecret.url=https://api.alpaca.markets",
    ],
)
def test_external_secret_values_are_validated(setting: str) -> None:
    assert helm("stoke", "trading.enabled=true", *ES_ON, setting).returncode != 0


def test_spark_trading_layer_reads_the_paper_pair_from_openbao() -> None:
    v = yaml.safe_load((REPO / "deploy/spark/values-trading.yaml").read_text())
    assert v["trading"]["enabled"] is True
    es = v["trading"]["externalSecret"]
    assert es["enabled"] is True
    assert es["remoteKey"] == "stoke/applications/supertrends"
    assert es["keyIdProperty"] == "ALPACA_PAPER_API_KEY"
    assert es["secretProperty"] == "ALPACA_PAPER_API_SECRET"
