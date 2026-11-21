# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Watchlist round trip with and without the token (TEST_PLAN 9.1 check 4)."""

from __future__ import annotations

import httpx

SYMBOL = "SMKT"


def _symbols(client: httpx.Client) -> list[str]:
    body = client.get("/api/v1/watchlist").raise_for_status().json()
    return [item["symbol"] for item in body["items"]]


def test_smoke_watchlist_round_trip_with_the_token(
    client: httpx.Client, auth: dict[str, str]
) -> None:
    """TS-DEP-146: add then remove a symbol with the token; the list reflects each step."""
    client.delete(f"/api/v1/watchlist/items/{SYMBOL}", headers=auth)  # clean a previous failure
    assert SYMBOL not in _symbols(client)
    added = client.post("/api/v1/watchlist/items", headers=auth, json={"symbol": SYMBOL})
    assert added.status_code == httpx.codes.CREATED, added.text
    try:
        assert SYMBOL in _symbols(client)
    finally:
        removed = client.delete(f"/api/v1/watchlist/items/{SYMBOL}", headers=auth)
    assert removed.status_code == httpx.codes.NO_CONTENT
    assert SYMBOL not in _symbols(client)


def test_smoke_watchlist_writes_without_the_token_are_rejected(client: httpx.Client) -> None:
    """TS-DEP-147: the same calls without the token are 401 and change nothing."""
    before = _symbols(client)
    post = client.post("/api/v1/watchlist/items", json={"symbol": SYMBOL})
    delete = client.delete(f"/api/v1/watchlist/items/{before[0]}")
    assert post.status_code == httpx.codes.UNAUTHORIZED
    assert delete.status_code == httpx.codes.UNAUTHORIZED
    assert _symbols(client) == before
