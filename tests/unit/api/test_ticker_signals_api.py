# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""`GET /api/v1/tickers/{symbol}/signals` contract tests (TS-API-930 to 934, FR-1560 to FR-1562)."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from supertrends.runs.narrator import DISCLAIMER
from supertrends.runs.reads import BarRow, HistoryScore
from tests.unit.api.api_support import RUN_ID, make_client, make_store, problem

URL = "/api/v1/tickers/ORCL/signals"
WIDGETS = [
    "unusual_volume",
    "volatility_squeeze",
    "stretched",
    "relative_strength",
    "earnings",
    "score_history",
    "price_path",
    "not_available",
]


def _rows(n: int = 300) -> list[BarRow]:
    rng = np.random.default_rng(4)
    close = 100 * np.exp(np.cumsum(rng.normal(0.0004, 0.01, n)))
    start = date(2026, 11, 13) - timedelta(days=n - 1)
    return [
        BarRow(start + timedelta(days=i), c, c * 1.004, c * 0.996, c, 1_000_000 + 1000 * (i % 7))
        for i, c in enumerate(close.tolist())
    ]


def _client(rows: list[BarRow] | None = None):  # type: ignore[no-untyped-def]
    store = make_store()
    store.bar_rows = _rows() if rows is None else rows
    store.history_scores = [
        HistoryScore(
            date(2026, 11, 13) - timedelta(days=i),
            RUN_ID,
            "scored",
            70.0 - i,
            "Buy",
            70.0,
            "trending",
        )
        for i in range(5)
    ]
    return make_client(store)


def test_contract_api_ticker_signals_returns_every_widget_in_order_with_disclaimer() -> None:
    client, _ = _client()
    body = client.get(URL).json()
    assert [x["id"] for x in body["widgets"]] == WIDGETS
    assert body["ticker"] == "ORCL"
    assert body["as_of"] == "2026-11-13"
    assert body["disclaimer"] == DISCLAIMER
    for widget in body["widgets"]:
        assert widget["headline"]
        assert widget["guide_anchor"]
        assert widget["status"] in {"ok", "watch", "alert", "info", "unavailable"}
    sim = next(x for x in body["widgets"] if x["id"] == "price_path")
    assert sim["hypothetical"] is True
    assert next(x for x in body["widgets"] if x["id"] == "not_available")["status"] == "unavailable"


def test_contract_api_ticker_signals_without_bars_degrades_to_unavailable() -> None:
    client, _ = _client([])
    body = client.get(URL).json()
    assert body["as_of"] is None
    by_id = {x["id"]: x for x in body["widgets"]}
    assert by_id["unusual_volume"]["status"] == "unavailable"
    assert by_id["earnings"]["status"] == "unavailable"


def test_contract_api_ticker_signals_is_deterministic_and_read_only() -> None:
    client, store = _client()
    first = client.get(URL).json()
    assert client.get(URL).json() == first
    assert not any(call[0] == "trigger" for call in store.calls)


def test_contract_api_ticker_signals_unknown_ticker_and_bad_input() -> None:
    client, _ = _client()
    problem(client.get("/api/v1/tickers/ZZZZ/signals"), 404, "ticker-not-found")
    assert client.get("/api/v1/tickers/bad$/signals").status_code == 422
    assert client.get(URL + "?x=1").status_code == 422


def test_contract_api_ticker_signals_openapi_snapshot_lists_the_route() -> None:
    doc = json.loads((Path(__file__).resolve().parents[3] / "docs" / "openapi.json").read_text())
    assert "/api/v1/tickers/{symbol}/signals" in doc["paths"]
