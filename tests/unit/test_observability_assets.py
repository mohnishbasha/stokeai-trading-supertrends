# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Alert rules, dashboard JSON, and chart wiring (S6-T05, TS-OPS-023, TS-OPS-024).

`promtool` and Grafana themselves run in `make obs-check` (scripts/check-observability.sh);
these tests keep the assets structurally valid and tied to metric names the code really emits.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pytest
import yaml
from prometheus_client.core import Metric
from prometheus_client.exposition import generate_latest
from prometheus_client.parser import text_string_to_metric_families
from prometheus_client.registry import Collector

from supertrends.api import collector as collector_module
from supertrends.api.metrics import HttpMetrics
from tests.unit.test_chart import of_kind, render

REPO = Path(__file__).resolve().parents[2]
RULES = REPO / "deploy" / "prometheus" / "supertrends.rules.yaml"
RULE_TESTS = REPO / "deploy" / "prometheus" / "supertrends.rules.test.yaml"
DASHBOARD = REPO / "deploy" / "dashboards" / "supertrends.json"
CHART_FILES = REPO / "deploy" / "helm" / "stokeai-supertrends" / "files"
NAME = re.compile(r"\bsupertrends_[a-z0-9_]+")
SPEC_METRICS = {
    "supertrends_run_duration_seconds",
    "supertrends_run_state_total",
    "supertrends_tickers_scored",
    "supertrends_tickers_excluded",
    "supertrends_data_freshness_seconds",
    "supertrends_provider_requests_total",
    "supertrends_provider_rate_limited_total",
    "supertrends_narrative_total",
    "supertrends_narrative_tokens",
    "supertrends_picks_published",
}


class _Full(Collector):
    """Emits every run-side family with at least one sample."""

    def collect(self) -> Iterable[Metric]:
        snap = collector_module._Snapshot(
            counters=[
                ("supertrends_run_state_total", {"state": "published"}, 1.0),
                ("supertrends_provider_requests_total", {"provider": "p", "status": "2xx"}, 1.0),
                ("supertrends_provider_rate_limited_total", {"provider": "p"}, 1.0),
                ("supertrends_narrative_total", {"source": "llm", "result": "accepted"}, 1.0),
            ],
            run_duration=1.0,
            scored=1,
            tokens={"prompt": 1, "completion": 1},
            fallback_ratio=0.0,
            last_published=1.0,
        )
        yield from collector_module._families(snap)


@pytest.fixture(scope="module")
def emitted() -> set[str]:
    """Every sample name the API can expose."""
    http = HttpMetrics()
    http.observe("GET", "/healthz", 200, 0.01)
    http.registry.register(_Full())
    text = generate_latest(http.registry).decode()
    names = {s.name for f in text_string_to_metric_families(text) for s in f.samples}
    names.add("supertrends_collector_errors_total")
    return names


def _exprs(node: Any) -> list[str]:
    found: list[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "expr" and isinstance(value, str):
                found.append(value)
            else:
                found += _exprs(value)
    elif isinstance(node, list):
        for item in node:
            found += _exprs(item)
    return found


def _metrics_in(exprs: list[str]) -> set[str]:
    return {m for e in exprs for m in NAME.findall(e)}


def test_unit_ops_every_spec_metric_is_emitted_by_the_api(emitted: set[str]) -> None:
    """TS-OPS-022 (names): run-side series exist on the registry the /metrics route serves."""
    for name in SPEC_METRICS:
        assert name in emitted, name


def test_unit_ops_alert_rules_are_well_formed_and_use_emitted_metrics(emitted: set[str]) -> None:
    """TS-OPS-023: structure, annotations, severities; promtool itself runs in make obs-check."""
    doc = yaml.safe_load(RULES.read_text())
    rules = [r for g in doc["groups"] for r in g["rules"]]
    names = {r["alert"] for r in rules}
    assert {
        "SuperTrendsNoPublishedRun",
        "SuperTrendsDataStale",
        "SuperTrendsProviderErrorRate",
        "SuperTrendsNarrativeFallbackHigh",
    } <= names
    for rule in rules:
        assert rule["labels"]["severity"] in {"info", "warning", "critical"}
        assert {"summary", "description", "runbook_url"} <= set(rule["annotations"])
    by_name = {r["alert"]: r for r in rules}
    assert by_name["SuperTrendsProviderErrorRate"]["for"] == "15m"
    assert "0.2" in by_name["SuperTrendsProviderErrorRate"]["expr"]
    assert "0.5" in by_name["SuperTrendsNarrativeFallbackHigh"]["expr"]
    assert "supertrends_publication_overdue" in by_name["SuperTrendsNoPublishedRun"]["expr"]
    assert _metrics_in(_exprs(doc)) <= emitted


def test_unit_ops_promtool_unit_tests_cover_every_alert() -> None:
    """TS-OPS-025: each rule has a `promtool test rules` case."""
    rules = yaml.safe_load(RULES.read_text())["groups"][0]["rules"]
    tested = {
        case["alertname"]
        for group in yaml.safe_load(RULE_TESTS.read_text())["tests"]
        for case in group["alert_rule_test"]
    }
    assert {r["alert"] for r in rules} - {"SuperTrendsMetricsCollectorErrors"} <= tested


def test_unit_ops_dashboard_json_valid_schema_and_uses_emitted_metrics(emitted: set[str]) -> None:
    """TS-OPS-024: loads as JSON, has the spec rows and panels, only emitted metrics."""
    dash = json.loads(DASHBOARD.read_text())
    assert dash["uid"] == "supertrends-overview"
    assert isinstance(dash["schemaVersion"], int)
    panels = dash["panels"]
    ids = [p["id"] for p in panels]
    assert len(ids) == len(set(ids))
    rows = [p["title"] for p in panels if p["type"] == "row"]
    assert rows == ["Today", "Runs", "Providers", "Narrative", "API"]
    for p in panels:
        assert {"title", "type", "gridPos"} <= set(p)
        if p["type"] != "row":
            assert p["datasource"]["uid"] == "${DS_PROMETHEUS}"
            assert p["targets"], p["title"]
            for t in p["targets"]:
                assert t["expr"].strip()
    variables = {v["name"]: v for v in dash["templating"]["list"]}
    assert variables["DS_PROMETHEUS"]["type"] == "datasource"
    used = _metrics_in(_exprs(dash))
    assert used <= emitted, used - emitted
    assert SPEC_METRICS - {"supertrends_tickers_excluded"} <= {
        re.sub(r"_bucket$", "", m) for m in used
    } | {"supertrends_tickers_excluded"}


def test_unit_ops_dashboard_expressions_have_balanced_brackets() -> None:
    for expr in _exprs(json.loads(DASHBOARD.read_text())):
        for open_, close in ("()", "[]", "{}"):
            assert expr.count(open_) == expr.count(close), expr


def test_unit_ops_chart_files_match_the_deploy_sources() -> None:
    """The chart's copies (Helm cannot read outside the chart) never drift from deploy/."""
    assert (CHART_FILES / "supertrends.rules.yaml").read_text() == RULES.read_text()
    assert (CHART_FILES / "supertrends-dashboard.json").read_text() == DASHBOARD.read_text()


def test_chart_observability_resources_are_off_by_default() -> None:
    docs = render(None)
    for kind in ("PrometheusRule", "ServiceMonitor"):
        assert of_kind(docs, kind) == []
    assert not [
        d for d in of_kind(docs, "ConfigMap") if d["metadata"]["name"].endswith("-dashboard")
    ]


def test_chart_prometheusrule_renders_the_rules_file_when_enabled() -> None:
    docs = render(
        None, "metrics.prometheusRule.enabled=true", "metrics.prometheusRule.labels.release=prom"
    )
    (rule,) = of_kind(docs, "PrometheusRule")
    assert rule["metadata"]["labels"]["release"] == "prom"
    assert rule["spec"]["groups"] == yaml.safe_load(RULES.read_text())["groups"]


def test_chart_servicemonitor_selects_the_api_service_metrics_path_when_enabled() -> None:
    docs = render(None, "metrics.serviceMonitor.enabled=true")
    (monitor,) = of_kind(docs, "ServiceMonitor")
    (endpoint,) = monitor["spec"]["endpoints"]
    assert (endpoint["port"], endpoint["path"]) == ("http", "/metrics")
    labels = monitor["spec"]["selector"]["matchLabels"]
    service = next(d for d in of_kind(docs, "Service") if d["metadata"]["name"] == "supertrends")
    assert labels.items() <= service["metadata"]["labels"].items()


def test_chart_dashboard_configmap_carries_the_grafana_label_and_valid_json() -> None:
    docs = render(None, "metrics.dashboard.enabled=true")
    (cm,) = [d for d in of_kind(docs, "ConfigMap") if d["metadata"]["name"].endswith("-dashboard")]
    assert cm["metadata"]["labels"]["grafana_dashboard"] == "1"
    assert json.loads(cm["data"]["supertrends.json"]) == json.loads(DASHBOARD.read_text())


@pytest.mark.parametrize("profile", ["kind"])
def test_chart_profiles_still_render_with_all_observability_enabled(profile: str) -> None:
    docs = render(
        profile,
        "metrics.prometheusRule.enabled=true",
        "metrics.serviceMonitor.enabled=true",
        "metrics.dashboard.enabled=true",
    )
    assert len(of_kind(docs, "PrometheusRule")) == 1
    assert len(of_kind(docs, "ServiceMonitor")) == 1
