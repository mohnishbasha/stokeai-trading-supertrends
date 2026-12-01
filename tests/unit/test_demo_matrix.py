# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""`supertrends.demo.matrix`: screens per function and the read-only check mode (S4-T09).

The checks themselves are covered through `scripts/demo_verify.py` in test_demo_verify.py.
"""

from __future__ import annotations

import httpx

from supertrends.demo import matrix as dm
from supertrends.settings import DEV_API_TOKEN
from tests.unit.test_demo_verify import FakeDemo

SCREEN_PATHS = {"/", "/watchlist", "/track-record", "/runs", "/settings", "/demo"}


class Recording(FakeDemo):
    """FakeDemo that records every request method and path."""

    def __init__(self, **kw: object) -> None:
        super().__init__(**kw)  # type: ignore[arg-type]
        self.seen: list[tuple[str, str]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append((request.method, request.url.path))
        return super().__call__(request)


def _client(fake: FakeDemo) -> httpx.Client:
    return httpx.Client(base_url="http://demo", transport=httpx.MockTransport(fake))


def test_every_matrix_function_has_a_screen() -> None:
    """TS-UI-041: the tour links each function to the screen that shows it."""
    names = [name for name, _ in dm.MATRIX]
    assert set(dm.SCREENS) == set(names)
    for name in names:
        screen = dm.SCREENS[name]
        assert screen in SCREEN_PATHS or screen == dm.TICKER_SCREEN, (name, screen)


def test_verify_results_carry_the_screen_with_the_first_ticker_resolved() -> None:
    results = dm.verify(_client(FakeDemo()), token=DEV_API_TOKEN)
    by_name = {r.function: r for r in results}
    assert by_name[dm.FACTORS].screen == "/ticker/FXA"
    assert by_name[dm.PICKS].screen == "/"
    assert by_name[dm.WATCHLIST].screen == "/watchlist"
    assert all(r.screen.startswith("/") for r in results)


def test_verify_read_only_mode_never_writes_and_checks_the_watchlist_listing() -> None:
    """GET /api/v1/demo runs the matrix with mutate=False: no add or remove round trip."""
    fake = Recording()
    results = {r.function: r for r in dm.verify(_client(fake), token=DEV_API_TOKEN, mutate=False)}
    assert {(m, p) for m, p in fake.seen if m != "GET"} == {("POST", "/mcp")}  # read-only tools
    assert results[dm.WATCHLIST].status == "PASS", results[dm.WATCHLIST].detail
    assert "read-only" in results[dm.WATCHLIST].detail
    for name in dm.SPRINT_3:
        assert results[name].status == "PASS", (name, results[name].detail)


def test_screens_row_is_skip_in_the_api_and_names_playwright() -> None:
    """The screens row is checked by `make demo-verify` with Playwright, not by the API."""
    results = {r.function: r for r in dm.verify(_client(FakeDemo()), token=DEV_API_TOKEN)}
    row = results[dm.SCREENS_ROW]
    assert row.status == "SKIP"
    assert "Playwright" in row.detail


def test_ticker_screen_falls_back_to_today_without_a_scored_ticker() -> None:
    def empty(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/recommendations/latest":
            return httpx.Response(200, json={"run_id": "R", "buys": [], "sells": []})
        if request.url.path == "/api/v1/rankings":
            return httpx.Response(200, json={"items": []})
        return httpx.Response(404, json={})

    client = httpx.Client(base_url="http://demo", transport=httpx.MockTransport(empty))
    results = {r.function: r for r in dm.verify(client, token=DEV_API_TOKEN, mutate=False)}
    assert results[dm.FACTORS].screen == "/"
    assert results[dm.FACTORS].status == "FAIL"
