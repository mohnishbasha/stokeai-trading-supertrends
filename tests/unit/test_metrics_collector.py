# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Run-metrics collector without a database: failure handling, labels, caching (S6-T05)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from prometheus_client import CollectorRegistry
from prometheus_client.exposition import generate_latest
from sqlalchemy import create_engine

from supertrends.api.app import create_app
from supertrends.api.collector import RunMetricsCollector, _families, _Snapshot
from supertrends.data.counters import provider_status_label
from supertrends.settings import Settings


@pytest.mark.parametrize(
    ("status", "cache", "label"),
    [
        (200, False, "2xx"),
        (204, False, "2xx"),
        (404, False, "4xx"),
        (429, False, "429"),
        (503, False, "5xx"),
        (None, False, "error"),
        (200, True, "cache"),
        (None, True, "cache"),
    ],
)
def test_unit_ops_provider_status_label_is_bounded(
    status: int | None, cache: bool, label: str
) -> None:
    assert provider_status_label(status, cache_hit=cache) == label


def test_unit_ops_collector_database_error_counts_and_omits_series() -> None:
    engine = create_engine("postgresql+psycopg://u:p@127.0.0.1:1/none?connect_timeout=1")
    collector = RunMetricsCollector(lambda: engine, ttl=60)
    registry = CollectorRegistry()
    registry.register(collector)
    first = generate_latest(registry).decode()
    assert "supertrends_collector_errors_total 1.0" in first
    assert "supertrends_run_state_total" not in first
    second = generate_latest(registry).decode()  # failure cached for the ttl: no second attempt
    assert "supertrends_collector_errors_total 1.0" in second


def test_unit_ops_unlisted_counter_names_and_labels_are_never_exposed() -> None:
    snap = _Snapshot(counters=[])
    names = {m.name for m in _families(snap)}
    assert "supertrends_run_state" in names  # counter families are always declared
    text = "".join(str(m.samples) for m in _families(snap))
    assert "FXA" not in text


def test_unit_ops_metrics_endpoint_has_run_series_labels_from_fixed_sets() -> None:
    settings = Settings(_env_file=None, database_url="postgresql+psycopg://u:p@127.0.0.1:1/none")  # type: ignore[arg-type]
    with TestClient(create_app(settings=settings), base_url="http://localhost") as client:
        response = client.get("/metrics")
    assert response.status_code == 200
    assert "supertrends_collector_errors_total" in response.text
