# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""`GET /api/v1/demo`: the live demo matrix for the `/demo` tour and the banner (S4-T09)."""

from __future__ import annotations

from collections.abc import Iterator

import httpx
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

from supertrends.api.app import create_app
from supertrends.api.routes import demo as demo_routes
from supertrends.demo import matrix as dm
from supertrends.settings import Settings
from tests.unit.test_demo_matrix import Recording

BANNER = "DEMO DATA: synthetic prices, not real markets"


def _app(*, demo: bool, fake: Recording | None = None) -> TestClient:
    app = create_app(settings=Settings(demo=demo, bind="0.0.0.0:8080"))
    if fake is not None:

        def factory() -> Iterator[httpx.Client]:
            with httpx.Client(base_url="http://demo", transport=httpx.MockTransport(fake)) as c:
                yield c

        app.dependency_overrides[demo_routes.get_self_client] = factory
    return TestClient(app, base_url="http://localhost")


def test_demo_endpoint_is_204_outside_demo_mode() -> None:
    """TS-UI-040: the UI hides the banner and the tour on 204; a 404 would log a console error."""
    response = _app(demo=False).get("/api/v1/demo")
    assert response.status_code == 204, response.text
    assert response.content == b""


def test_demo_endpoint_lists_every_matrix_function_with_live_status() -> None:
    """TS-UI-041: banner copy plus one row per function, with sprint, screen and status."""
    fake = Recording()
    client = _app(demo=True, fake=fake)
    response = client.get("/api/v1/demo")
    assert response.status_code == 200, response.text
    body = response.json()
    doc = client.get("/openapi.json").json()
    schema = {"$ref": "#/components/schemas/DemoResponse", "components": doc["components"]}
    assert list(Draft202012Validator(schema).iter_errors(body)) == []
    assert body["banner"] == BANNER
    rows = body["functions"]
    assert [r["function"] for r in rows] == [name for name, _ in dm.MATRIX]
    assert [r["sprint"] for r in rows] == [sprint for _, sprint in dm.MATRIX]
    by_name = {r["function"]: r for r in rows}
    for name in dm.SPRINT_3:
        assert by_name[name]["status"] == "PASS", by_name[name]
    assert by_name[dm.FACTORS]["screen"] == "/ticker/FXA"
    # The tour runs without a token, so the parity row checks the CLI path only (no POST /mcp).
    assert by_name[dm.PARITY]["status"] == "PASS", by_name[dm.PARITY]
    assert "read-only" in by_name[dm.PARITY]["detail"]
    assert {m for m, _ in fake.seen} == {"GET"}  # read-only: no watchlist round trip, no MCP


def test_demo_endpoint_caches_the_result() -> None:
    fake = Recording()
    client = _app(demo=True, fake=fake)
    first = client.get("/api/v1/demo").json()
    calls = len(fake.seen)
    assert calls > 0
    assert client.get("/api/v1/demo").json() == first
    assert len(fake.seen) == calls


def test_demo_endpoint_reports_fail_with_the_reason() -> None:
    fake = Recording(broken="sum")
    body = _app(demo=True, fake=fake).get("/api/v1/demo").json()
    failed = [r for r in body["functions"] if r["status"] == "FAIL"]
    assert [r["function"] for r in failed] == [dm.FACTORS]
    assert "composite" in failed[0]["detail"]


def test_self_client_targets_the_bind_port_on_loopback_with_an_allowed_host() -> None:
    settings = Settings(bind="0.0.0.0:9123", allowed_hosts="demo.local,localhost")  # type: ignore[arg-type]
    client = demo_routes.self_client(settings)
    try:
        assert str(client.base_url) == "http://127.0.0.1:9123"
        assert client.headers["host"] == "demo.local"
    finally:
        client.close()


def test_demo_endpoint_is_in_the_committed_openapi_document() -> None:
    doc = _app(demo=False).get("/openapi.json").json()
    assert "/api/v1/demo" in doc["paths"]
    assert "DemoResponse" in doc["components"]["schemas"]
