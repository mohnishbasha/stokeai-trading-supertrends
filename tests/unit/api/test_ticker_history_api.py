# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""`GET /api/v1/tickers/{symbol}/history` contract tests (FR-804, ARCHITECTURE 6.1).

Scenario names follow docs/TEST_PLAN.md TS-API-910 to 914; the app runs on an in-memory store.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from supertrends.runs.narrator import DISCLAIMER
from supertrends.runs.reads import HistoryScore
from supertrends.trackrecord.stats import OutcomeRow, PickRecord
from tests.unit.api.api_support import HASH, RUN_ID, make_client, make_store, problem

HISTORY = "/api/v1/tickers/ORCL/history"
LAST = date(2026, 11, 13)


def _score(day: date, status: str = "scored") -> HistoryScore:
    scored = status == "scored"
    return HistoryScore(
        day,
        RUN_ID,
        status,
        78.4 if scored else None,
        "Buy" if scored else None,
        71.4 if scored else None,
        "trending" if scored else None,
    )


def _pick(day: date, outcomes: dict[int, OutcomeRow] | None = None) -> PickRecord:
    return PickRecord(
        "01JCXREC0000000000000000" + "01",
        day,
        "ORCL",
        "buy",
        1,
        "Buy",
        78.4,
        71.0,
        HASH,
        214.5,
        day + timedelta(days=1),
        outcomes or {},
    )


def _client(days: int = 3):  # type: ignore[no-untyped-def]
    store = make_store()
    store.history_scores = [_score(LAST - timedelta(days=i)) for i in range(days)]
    store.track_picks = [_pick(LAST, {1: OutcomeRow(0.012, 0.004, 0.008)})]
    client, _ = make_client(store)
    return client, store


def test_contract_api_ticker_history_returns_scores_picks_and_disclaimer() -> None:
    client, _ = _client()
    r = client.get("/api/v1/tickers/orcl/history")
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"ticker", "scores", "picks", "disclaimer"}
    assert body["ticker"] == "ORCL"
    assert body["disclaimer"] == DISCLAIMER
    assert body["scores"][0] == {
        "date": "2026-11-13",
        "run_id": RUN_ID,
        "display_score": 78.4,
        "band": "Buy",
        "confidence": 71,
        "regime": "trending",
        "status": "scored",
    }
    pick = body["picks"][0]
    assert set(pick) == {"date", "side", "rank", "recommendation_id", "entry_price", "outcomes"}
    assert pick["entry_price"] == 214.5
    assert list(pick["outcomes"]) == ["1", "5", "10", "20"]
    assert pick["outcomes"]["1"] == {"pick_pct": 1.2, "benchmark_pct": 0.4, "excess_pct": 0.8}
    assert pick["outcomes"]["5"] is None


def test_contract_api_ticker_history_excluded_day_has_null_score() -> None:
    client, store = _client(0)
    store.history_scores = [_score(LAST, "excluded")]
    body = client.get(HISTORY).json()
    assert body["scores"][0]["display_score"] is None
    assert body["scores"][0]["status"] == "excluded"


def test_contract_api_ticker_history_orders_newest_first_and_honours_limit_from_to() -> None:
    client, store = _client(10)
    assert len(client.get(HISTORY).json()["scores"]) == 10
    assert store.calls[-1] == ("ticker_history", "ORCL", None, None, 120)
    limited = client.get(HISTORY, params={"limit": 2}).json()["scores"]
    assert [s["date"] for s in limited] == ["2026-11-13", "2026-11-12"]
    window = client.get(HISTORY, params={"from": "2026-11-08", "to": "2026-11-10"}).json()
    assert [s["date"] for s in window["scores"]] == ["2026-11-10", "2026-11-09", "2026-11-08"]
    assert window["picks"] == []
    assert client.get(HISTORY, params={"limit": 500}).status_code == 200
    assert client.get(HISTORY, params={"limit": 1}).status_code == 200


def test_contract_api_ticker_history_unknown_ticker_returns_404_ticker_not_found() -> None:
    client, _ = _client()
    problem(client.get("/api/v1/tickers/ZZZZ/history"), 404, "ticker-not-found")


def test_contract_api_ticker_history_bad_limit_from_after_to_or_unknown_query_returns_422() -> None:
    client, _ = _client()
    for params in (
        {"limit": 0},
        {"limit": 501},
        {"limit": "x"},
        {"from": "2026-11-13", "to": "2026-11-01"},
        {"from": "nope"},
        {"extra": "1"},
    ):
        assert client.get(HISTORY, params=params).status_code == 422, params
    assert client.get("/api/v1/tickers/not%20a%20symbol/history").status_code == 422


def test_contract_api_ticker_history_openapi_snapshot_lists_the_route() -> None:
    doc = json.loads((Path(__file__).resolve().parents[3] / "docs" / "openapi.json").read_text())
    op = doc["paths"]["/api/v1/tickers/{symbol}/history"]["get"]
    names = {p["name"] for p in op["parameters"]}
    assert {"symbol", "from", "to", "limit"} <= names
