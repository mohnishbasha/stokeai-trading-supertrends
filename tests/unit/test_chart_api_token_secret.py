# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Chart: the Super Trends API token from a secret manager (TS-DEP-995, ADR-141).

`secrets.apiTokenSecret` renders an ExternalSecret into <release>-api-token, and every app pod
loads it after the credentials Secret, so it replaces the generated token.
"""

from __future__ import annotations

from tests.unit.test_chart import CHART, REPO, Doc, of_kind, one, pod_specs
from tests.unit.test_chart_alternate_secret import helm_with_files
from tests.unit.test_chart_full import helm, render

ON = ("secrets.apiTokenSecret.enabled=true", "secrets.apiTokenSecret.remoteKey=apps/st")
SPARK = (
    CHART / "values-stoke.yaml",
    REPO / "deploy" / "spark" / "values.yaml",
    REPO / "deploy" / "spark" / "values-alpaca.yaml",
    REPO / "deploy" / "spark" / "values-api-token.yaml",
)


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
        d for d in of_kind(docs, "ExternalSecret") if "api-token" in d["metadata"]["name"]
    ] == []
    assert all("supertrends-api-token" not in refs for refs in _app_env_from(docs))


def test_renders_the_token_and_every_app_pod_loads_it_after_the_credentials() -> None:
    docs = render("stoke", *ON)
    es = one(docs, "ExternalSecret", "api-token")
    spec = es["spec"]
    assert spec["secretStoreRef"] == {"name": "openbao", "kind": "ClusterSecretStore"}
    assert spec["target"]["name"] == "supertrends-api-token"
    assert spec["target"]["creationPolicy"] == "Orphan"
    assert [(d["secretKey"], d["remoteRef"]) for d in spec["data"]] == [
        ("SUPERTRENDS_API_TOKEN", {"key": "apps/st", "property": "SUPERTRENDS_API_TOKEN"}),
    ]
    assert es["metadata"]["annotations"]["helm.sh/hook"] == "pre-install,pre-upgrade"
    env_from = _app_env_from(docs)
    assert env_from
    for refs in env_from:
        # right after the credentials Secret: the later envFrom source wins for a key in both
        assert refs[:2] == ["supertrends-secrets", "supertrends-api-token"]


def test_remote_key_and_property_are_validated() -> None:
    assert helm("stoke", "secrets.apiTokenSecret.enabled=true").returncode != 0
    assert helm("stoke", *ON, "secrets.apiTokenSecret.property=a b").returncode != 0


def test_spark_staging_reads_supertrends_api_token_from_openbao() -> None:
    es = one(helm_with_files(*SPARK), "ExternalSecret", "api-token")
    assert es["spec"]["data"][0]["remoteRef"] == {
        "key": "stoke/applications/supertrends",
        "property": "SUPERTRENDS_API_TOKEN",
    }


def test_spark_production_reads_its_own_property() -> None:
    docs = helm_with_files(*SPARK, REPO / "deploy" / "spark" / "values-prod.yaml")
    es = one(docs, "ExternalSecret", "api-token")
    assert es["spec"]["data"][0]["remoteRef"]["property"] == "SUPERTRENDS_PROD_API_TOKEN"
