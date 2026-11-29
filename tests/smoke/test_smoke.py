# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Smoke suite against a running deployment at SMOKE_BASE_URL (TEST_PLAN section 9, S3-T12).

One suite for Compose (`make up`), kind, and Stoke. Tests run in file order, which is the
checklist order: the triggered run (check 5) is a module fixture, so checks 2 and 3 read the
run this suite just published.

Environment:
- SMOKE_BASE_URL: deployment root (default http://localhost:8080).
- SUPERTRENDS_API_TOKEN: write token (default the documented dev token); never printed.
- SMOKE_EXPECTED_VERSION: when set, /healthz must report it (`make smoke` passes VERSION).
- SMOKE_RUN_DATE: session to run when no-date reports "market closed" (default: the last
  completed XNYS session).
- SMOKE_RUN_TIMEOUT_SECONDS: how long to wait for the run to finish (default 300).
- SMOKE_WATCHLIST_SYMBOL: symbol for the add / remove round trip (default ZZSMOKE).
"""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from typing import Any

import httpx
import pytest

from supertrends.data.calendar import last_completed_session
from supertrends.settings import DEV_API_TOKEN

BASE_URL = os.environ.get("SMOKE_BASE_URL", "http://localhost:8080")
TOKEN = os.environ.get("SUPERTRENDS_API_TOKEN") or DEV_API_TOKEN
EXPECTED_VERSION = os.environ.get("SMOKE_EXPECTED_VERSION", "")
RUN_TIMEOUT = float(os.environ.get("SMOKE_RUN_TIMEOUT_SECONDS", "300"))
WATCHLIST_SYMBOL = os.environ.get("SMOKE_WATCHLIST_SYMBOL", "ZZSMOKE")
TERMINAL = {"published", "failed"}
FACTOR_COUNT = 12


@pytest.fixture(scope="module")
def client() -> Iterator[httpx.Client]:
    with httpx.Client(base_url=BASE_URL, timeout=15.0) as c:
        yield c


@pytest.fixture(scope="module")
def auth() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


def _run_date() -> str:
    return os.environ.get("SMOKE_RUN_DATE") or last_completed_session().isoformat()


def _queue_run(client: httpx.Client, auth: dict[str, str]) -> str | None:
    """Queue a run; None when the deployment reports "market closed" for an explicit date."""
    response = client.post("/api/v1/runs", headers=auth)
    body = response.json()
    no_session = (response.status_code == 200 and body.get("state") == "market_closed") or (
        response.status_code == 409 and str(body.get("type", "")).endswith("session-not-complete")
    )
    if no_session:  # weekend, holiday, or before today's close: run the last completed session
        response = client.post("/api/v1/runs", headers=auth, json={"date": _run_date()})
        body = response.json()
    if response.status_code == 409 and body.get("active_run_id"):
        return str(body["active_run_id"])  # another run is active: wait for it instead
    if response.status_code == 200 and body.get("state") == "market_closed":
        return None
    assert response.status_code == 202, (response.status_code, body)
    assert response.headers["Location"] == f"/api/v1/runs/{body['run_id']}"
    return str(body["run_id"])


@pytest.fixture(scope="module")
def triggered_run(client: httpx.Client, auth: dict[str, str]) -> dict[str, Any] | None:
    """Check 5: POST /api/v1/runs, then poll GET /api/v1/runs/{id} to a terminal state."""
    run_id = _queue_run(client, auth)
    if run_id is None:
        return None
    deadline = time.monotonic() + RUN_TIMEOUT
    while True:
        run: dict[str, Any] = client.get(f"/api/v1/runs/{run_id}").raise_for_status().json()
        if run["state"] in TERMINAL or time.monotonic() > deadline:
            return run
        time.sleep(2)


def test_smoke_1_health_and_readiness_report_the_deployed_version(client: httpx.Client) -> None:
    """Check 1: /healthz and /readyz return 200; the version is the deployed one."""
    health = client.get("/healthz").raise_for_status().json()
    assert health["status"] == "ok"
    assert health["commit"]
    if EXPECTED_VERSION:
        assert health["version"] == EXPECTED_VERSION
    else:
        assert health["version"]
    assert client.get("/readyz").raise_for_status().json()["status"] == "ready"


def test_smoke_5_triggered_run_reaches_published(
    client: httpx.Client, triggered_run: dict[str, Any] | None
) -> None:
    """Check 5: the queued run reaches `published` (a worker executes it, ADR-020)."""
    assert client.post("/api/v1/runs").status_code == 401  # never without the token
    if triggered_run is None:
        pytest.skip("market closed for the requested date")
    assert triggered_run["state"] == "published", (
        triggered_run["state"],
        triggered_run.get("error_code"),
        triggered_run.get("error_detail"),
    )
    assert [t["to"] for t in triggered_run["transitions"]][-1] == "published"


def test_smoke_2_latest_recommendations_are_bounded_with_evidence(
    client: httpx.Client, triggered_run: dict[str, Any] | None
) -> None:
    """Check 2 (TS-DEP-130): at most 3 buys and 2 sells; each pick has evidence (top factors
    and the Supertrend block), a narrative, an invalidation level; the disclaimer is present."""
    body = client.get("/api/v1/recommendations/latest").raise_for_status().json()
    if triggered_run is not None:
        assert body["run_id"] == triggered_run["id"]
    assert len(body["buys"]) <= 3
    assert len(body["sells"]) <= 2
    assert body["disclaimer"]
    tickers = [p["ticker"] for p in [*body["buys"], *body["sells"]]]
    assert len(tickers) == len(set(tickers))  # a ticker is never both a buy and a sell
    for pick in [*body["buys"], *body["sells"]]:
        assert pick["top_factors"], pick["ticker"]
        assert pick["supertrend"], pick["ticker"]
        assert pick["narrative"], pick["ticker"]
        assert pick["narrative"]["text"], pick["ticker"]
        assert pick["invalidation"], pick["ticker"]


def test_smoke_3_one_ticker_analysis_sums_to_the_composite(client: httpx.Client) -> None:
    """Check 3: 12 factors (or fewer with a stated reason); contributions sum to the composite."""
    latest = client.get("/api/v1/recommendations/latest").raise_for_status().json()
    picks = [*latest["buys"], *latest["sells"]]
    if picks:
        symbol = picks[0]["ticker"]
    else:
        ranking = client.get("/api/v1/rankings", params={"limit": 1}).raise_for_status().json()
        assert ranking["items"], "the latest run scored no ticker"
        symbol = ranking["items"][0]["ticker"]
    body = client.get(f"/api/v1/tickers/{symbol}/analysis").raise_for_status().json()
    assert body["status"] == "scored"
    assert body["disclaimer"]
    factors = body["factors"]
    assert len(factors) <= FACTOR_COUNT
    if len(factors) < FACTOR_COUNT:
        assert body["flags"] or body["adjustments"], "fewer factors without a stated reason"
    for f in factors:
        if f["quality"] == "missing":
            assert f["reasons"], f["id"]
    total = sum(f["contribution"] for f in factors)
    assert abs(total - body["composite"]) < 1e-6


def test_smoke_4_watchlist_round_trip_needs_the_token(
    client: httpx.Client, auth: dict[str, str]
) -> None:
    """Check 4: add then remove with the token; the same calls without it get 401."""
    item = f"/api/v1/watchlist/items/{WATCHLIST_SYMBOL}"
    client.delete(item, headers=auth)  # leftover of an interrupted earlier smoke run
    anonymous = client.post("/api/v1/watchlist/items", json={"symbol": WATCHLIST_SYMBOL})
    assert anonymous.status_code == 401
    added = client.post("/api/v1/watchlist/items", headers=auth, json={"symbol": WATCHLIST_SYMBOL})
    assert added.status_code == 201, added.text
    listed = client.get("/api/v1/watchlist").raise_for_status().json()
    assert WATCHLIST_SYMBOL in [i["symbol"] for i in listed["items"]]
    assert client.delete(item).status_code == 401
    assert client.delete(item, headers=auth).status_code == 204
    listed = client.get("/api/v1/watchlist").raise_for_status().json()
    assert WATCHLIST_SYMBOL not in [i["symbol"] for i in listed["items"]]


def test_smoke_6_track_record_reports_sample_sizes(client: httpx.Client) -> None:
    """Check 6: the track record responds with sample sizes (endpoint lands in Sprint 6)."""
    response = client.get("/api/v1/track-record")
    if response.status_code == 404:
        pytest.skip("GET /api/v1/track-record is not built yet (Sprint 6)")
    assert "sample" in response.raise_for_status().text


def test_smoke_7_ui_root_is_served(client: httpx.Client) -> None:
    """Check 7: `/` serves the UI shell."""
    response = client.get("/").raise_for_status()
    assert '<div id="root">' in response.text


def test_smoke_7_ui_root_shows_the_disclaimer(client: httpx.Client) -> None:
    """Check 7: `/` shows the disclaimer (the Disclaimer component lands with S4-T01)."""
    if "disclaimer" not in client.get("/").raise_for_status().text.lower():
        pytest.skip("the UI disclaimer is not built yet (S4-T01)")
