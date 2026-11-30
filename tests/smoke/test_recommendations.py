# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Latest recommendations and one ticker analysis (TEST_PLAN 9.1 checks 2 and 3)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

CONTRIBUTION_TOLERANCE = 1e-6


@pytest.fixture(scope="module")
def latest(client: httpx.Client, triggered_run: dict[str, Any]) -> dict[str, Any]:
    assert triggered_run["state"] == "published"
    body: dict[str, Any] = client.get("/api/v1/recommendations/latest").raise_for_status().json()
    return body


def test_smoke_latest_recommendations_have_bounded_picks_with_evidence(
    latest: dict[str, Any],
) -> None:
    """TS-DEP-130, TS-DEP-143: at most 3 buys and 2 sells, each complete; a published run."""
    assert latest["run_id"]
    assert latest["disclaimer"]
    assert len(latest["buys"]) <= 3
    assert len(latest["sells"]) <= 2
    picks = [*latest["buys"], *latest["sells"]]
    assert picks, "the fixture run published no picks"
    for pick in picks:
        assert pick["top_factors"], pick["ticker"]
        assert pick["narrative"]["text"], pick["ticker"]
        assert pick["invalidation"]["rule"], pick["ticker"]
        assert pick["invalidation"]["level"] is not None, pick["ticker"]
        assert pick["levels"] is not None, pick["ticker"]
        assert pick["disclaimer"] if "disclaimer" in pick else latest["disclaimer"]


def test_smoke_latest_recommendations_match_the_triggered_run(
    latest: dict[str, Any], triggered_run: dict[str, Any]
) -> None:
    """TS-DEP-144: the latest published run is the one the smoke run just published."""
    assert latest["run_id"] == triggered_run["run_id"]


def test_smoke_ticker_analysis_contributions_sum_to_the_composite(
    client: httpx.Client, latest: dict[str, Any]
) -> None:
    """TS-DEP-145: factor contributions add up to the composite within 1e-6."""
    picks = [*latest["buys"], *latest["sells"]]
    symbol = picks[0]["ticker"]
    body = client.get(f"/api/v1/tickers/{symbol}/analysis").raise_for_status().json()
    assert body["status"] == "scored"
    assert body["disclaimer"]
    factors = body["factors"]
    assert len(factors) == 12 or body["flags"], "fewer than 12 factors without a stated reason"
    total = sum(f["contribution"] for f in factors)
    assert abs(total - body["composite"]) <= CONTRIBUTION_TOLERANCE
