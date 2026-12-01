# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""MCP server and tools (S7-T02, TS-MCP-001 to 013).

In-process `mcp.Client` against `build_server`, raw Streamable HTTP POSTs to `/mcp`, and a stdio
subprocess. Tool results are compared with the REST bodies of the same app.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import anyio
import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from mcp import Client, StdioServerParameters
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from supertrends.api.routes import watchlist as wl_routes
from supertrends.data import watchlist as wl
from supertrends.mcp import tools
from supertrends.mcp.server import build_server, tool_list_json
from supertrends.runs.narrator import DISCLAIMER
from tests.unit.api.api_support import TOKEN, FakeStore, make_client, make_store

REPO_ROOT = Path(__file__).resolve().parents[2]
AUTH = {"Authorization": f"Bearer {TOKEN}"}
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
SEVEN = {
    "supertrends_recommend",
    "supertrends_analyze",
    "supertrends_rank",
    "supertrends_watchlist",
    "supertrends_status",
    "supertrends_track_record",
    "supertrends_run",
}
FORBIDDEN_KEYS = {
    "order",
    "orders",
    "quantity",
    "shares",
    "position_size",
    "size",
    "broker",
    "account",
}


@pytest.fixture
def api(watchlist_engine: Engine) -> Iterator[tuple[TestClient, FakeStore]]:
    """The read store fake plus a seeded SQLite watchlist, behind one in-process app."""
    factory = sessionmaker(bind=watchlist_engine, expire_on_commit=False)

    def _session() -> Iterator[Session]:
        with factory() as session:
            yield session

    with factory() as session:
        assert wl.seed_default_watchlist(session, wl.PermissiveResolver()) is not None
        session.commit()
    client, store = make_client(make_store())
    app: Any = client.app
    app.dependency_overrides[wl_routes.get_session] = _session
    app.dependency_overrides[wl_routes.get_symbol_resolver] = wl.PermissiveResolver
    client.headers.update(AUTH)
    yield client, store
    client.close()


def call_tools(client: TestClient, *calls: tuple[str, dict[str, Any]]) -> list[Any]:
    server = build_server(lambda: client)

    async def run() -> list[Any]:
        async with Client(server) as mcp:
            return [await mcp.call_tool(name, args) for name, args in calls]

    return anyio.run(run)


def call_one(client: TestClient, name: str, args: dict[str, Any] | None = None) -> Any:
    return call_tools(client, (name, args or {}))[0]


def list_tools(client: TestClient) -> Any:
    server = build_server(lambda: client)

    async def run() -> Any:
        async with Client(server) as mcp:
            return await mcp.list_tools()

    return anyio.run(run)


def rest(client: TestClient, path: str) -> Any:
    return client.get(f"/api/v1{path}").json()


def walk_keys(node: Any) -> Iterator[str]:
    if isinstance(node, dict):
        for key, value in node.items():
            yield key
            yield from walk_keys(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk_keys(value)


def post_mcp(
    client: TestClient, body: dict[str, Any], headers: dict[str, str] | None = None
) -> Any:
    return client.post("/mcp", json=body, headers={**MCP_HEADERS, **(headers or {})})


def init_request() -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "0"},
        },
    }


# --- tool list and contracts -------------------------------------------------------------


def test_unit_mcp_in_process_client_lists_seven_tools(api: tuple[TestClient, FakeStore]) -> None:
    """TS-MCP-001 (in process)."""
    listed = list_tools(api[0])
    assert {t.name for t in listed.tools} == SEVEN
    for tool in listed.tools:
        assert tool.input_schema["type"] == "object"
        assert tool.output_schema is not None


def test_it_mcp_stdio_client_lists_seven_tools() -> None:
    """TS-MCP-001: `supertrends mcp` over stdio (no database needed to list tools)."""
    params = StdioServerParameters(
        command=str(Path(sys.executable).parent / "supertrends"),
        args=["mcp"],
        env={"SUPERTRENDS_LOG_LEVEL": "warning", "PATH": "/usr/bin:/bin"},
        cwd=str(REPO_ROOT),
    )

    async def run() -> Any:
        async with Client(params) as mcp:
            return await mcp.list_tools()

    listed = anyio.run(run)
    assert {t.name for t in listed.tools} == SEVEN


def test_contract_mcp_tool_schemas_strict_no_additional_properties() -> None:
    """TS-MCP-009: every object schema with properties forbids extras; schemas are valid."""

    def objects(node: Any) -> Iterator[dict[str, Any]]:
        if isinstance(node, dict):
            if "properties" in node:
                yield node
            for key, value in node.items():
                if key != "if":  # a condition, not a shape: it must not forbid extras
                    yield from objects(value)
        elif isinstance(node, list):
            for value in node:
                yield from objects(value)

    for spec in tools.TOOLS:
        for schema in (spec.input_schema, spec.output_schema):
            Draft202012Validator.check_schema(schema)
            found = list(objects(schema))
            assert found, spec.name
            assert all(o.get("additionalProperties") is False for o in found), spec.name


def test_contract_mcp_every_tool_description_ends_with_informational_notice(
    api: tuple[TestClient, FakeStore],
) -> None:
    """TS-MCP-010."""
    notice = (
        "Informational market analysis only. "
        "Super Trends places no trades and gives no personalized advice."
    )
    for tool in list_tools(api[0]).tools:
        assert (tool.description or "").endswith(notice), tool.name


def test_contract_mcp_committed_tool_schemas_match_export() -> None:
    """docs/schemas/mcp-tools.json is what `config export-schema --mcp` writes."""
    committed = (REPO_ROOT / "docs" / "schemas" / "mcp-tools.json").read_text(encoding="utf-8")
    assert committed == tool_list_json()


# --- read tools ---------------------------------------------------------------------------


def test_it_mcp_recommend_returns_picks_with_evidence_and_disclaimer(
    api: tuple[TestClient, FakeStore],
) -> None:
    """TS-MCP-003: the tool result is the REST body; one text block carries the same JSON."""
    client, _ = api
    result = call_one(client, "supertrends_recommend")
    assert not result.is_error
    assert result.structured_content == rest(client, "/recommendations/latest")
    assert json.loads(result.content[0].text) == result.structured_content
    assert result.structured_content["disclaimer"] == DISCLAIMER
    assert result.structured_content["buys"]


def test_it_mcp_analyze_returns_full_factor_breakdown_and_levels(
    api: tuple[TestClient, FakeStore],
) -> None:
    """TS-MCP-004 (lowercase ticker is normalized)."""
    client, _ = api
    result = call_one(client, "supertrends_analyze", {"ticker": "orcl"})
    assert not result.is_error
    assert result.structured_content == rest(client, "/tickers/ORCL/analysis")
    assert result.structured_content["factors"]


def test_it_mcp_rank_top_n_returns_ranked_list(api: tuple[TestClient, FakeStore]) -> None:
    """TS-MCP-005."""
    client, _ = api
    result = call_one(client, "supertrends_rank", {"top": 2})
    assert not result.is_error
    items = result.structured_content["items"]
    assert [i["rank"] for i in items] == [1, 2]
    assert result.structured_content["disclaimer"] == DISCLAIMER


def test_it_mcp_status_and_track_record_return_expected_shape(
    api: tuple[TestClient, FakeStore],
) -> None:
    """TS-MCP-006."""
    client, _ = api
    status, track = call_tools(
        client, ("supertrends_status", {}), ("supertrends_track_record", {"side": "buy"})
    )
    assert not status.is_error
    assert not track.is_error
    assert status.structured_content == rest(client, "/status")
    assert track.structured_content["disclaimer"] == DISCLAIMER


def test_contract_mcp_every_pick_result_includes_disclaimer(
    api: tuple[TestClient, FakeStore],
) -> None:
    """TS-MCP-011: every tool that returns picks or scores carries the disclaimer."""
    client, _ = api
    results = call_tools(
        client,
        ("supertrends_recommend", {}),
        ("supertrends_analyze", {"ticker": "ORCL"}),
        ("supertrends_rank", {}),
        ("supertrends_track_record", {}),
    )
    for result in results:
        assert not result.is_error
        assert result.structured_content["disclaimer"] == DISCLAIMER


def test_contract_mcp_output_matches_declared_output_schema(
    api: tuple[TestClient, FakeStore],
) -> None:
    """Every read result validates against the tool's strict output schema."""
    client, _ = api
    calls = [
        ("supertrends_recommend", {}),
        ("supertrends_analyze", {"ticker": "ORCL"}),
        ("supertrends_rank", {"top": 3}),
        ("supertrends_status", {}),
        ("supertrends_track_record", {}),
        ("supertrends_watchlist", {"action": "list"}),
    ]
    for (name, _args), result in zip(calls, call_tools(client, *calls), strict=True):
        assert not result.is_error, (name, result.content)
        Draft202012Validator(tools.BY_NAME[name].output_schema).validate(result.structured_content)


def test_contract_mcp_invalid_ticker_input_rejected_by_schema(
    api: tuple[TestClient, FakeStore],
) -> None:
    """TS-MCP-012: bad ticker, unknown argument, and top out of range are rejected."""
    client, store = api
    for name, args in [
        ("supertrends_analyze", {"ticker": "../etc"}),
        ("supertrends_analyze", {}),
        ("supertrends_rank", {"top": 301}),
        ("supertrends_recommend", {"date": "today", "extra": 1}),
        ("supertrends_watchlist", {"action": "add"}),
    ]:
        result = call_one(client, name, args)
        assert result.is_error, (name, args)
        body = json.loads(result.content[0].text)
        assert body["type"].endswith("validation-error")
        assert body["status"] == 422
    assert store.calls == []


def test_unit_mcp_unknown_ticker_returns_problem(api: tuple[TestClient, FakeStore]) -> None:
    client, _ = api
    result = call_one(client, "supertrends_analyze", {"ticker": "ZZZZ"})
    assert result.is_error
    assert json.loads(result.content[0].text)["status"] == 404


def test_it_mcp_no_trade_or_sizing_fields_in_any_tool_output(
    api: tuple[TestClient, FakeStore],
) -> None:
    """TS-MCP-013: no order, quantity, or sizing keys in any schema or result."""
    client, _ = api
    for spec in tools.TOOLS:
        keys = set(walk_keys(spec.output_schema.get("properties", {})))
        assert not keys & FORBIDDEN_KEYS, spec.name
    results = call_tools(
        client,
        ("supertrends_recommend", {}),
        ("supertrends_analyze", {"ticker": "ORCL"}),
        ("supertrends_rank", {}),
        ("supertrends_status", {}),
        ("supertrends_track_record", {}),
    )
    for result in results:
        assert not set(walk_keys(result.structured_content)) & FORBIDDEN_KEYS


# --- write tools --------------------------------------------------------------------------


def test_unit_mcp_watchlist_add_and_remove(api: tuple[TestClient, FakeStore]) -> None:
    client, _ = api
    added, removed = call_tools(
        client,
        ("supertrends_watchlist", {"action": "add", "ticker": "abcd"}),
        ("supertrends_watchlist", {"action": "remove", "ticker": "ABCD"}),
    )
    assert not added.is_error, added.content
    assert added.structured_content["ok"] is True
    assert "ABCD" in {i["symbol"] for i in added.structured_content["watchlist"]["items"]}
    assert not removed.is_error
    assert "ABCD" not in {i["symbol"] for i in removed.structured_content["watchlist"]["items"]}


def test_unit_mcp_watchlist_without_token_returns_error(
    api: tuple[TestClient, FakeStore],
) -> None:
    """A client without the token (remote mode with no SUPERTRENDS_API_TOKEN) gets a 401."""
    client, _ = api
    del client.headers["Authorization"]
    result = call_one(client, "supertrends_watchlist", {"action": "add", "ticker": "ABCD"})
    assert result.is_error
    assert json.loads(result.content[0].text)["status"] == 401


def test_unit_mcp_run_queues_and_reports_state(api: tuple[TestClient, FakeStore]) -> None:
    client, store = api
    result = call_one(client, "supertrends_run", {"date": "2026-11-13"})
    assert not result.is_error, result.content
    assert result.structured_content["state"] == "queued"
    assert result.structured_content["run_id"]
    assert store.calls[-1][0] == "trigger"


# --- Streamable HTTP ----------------------------------------------------------------------


def test_it_mcp_http_client_lists_seven_tools_with_bearer_token(
    api: tuple[TestClient, FakeStore],
) -> None:
    """TS-MCP-002: stateless JSON responses at /mcp."""
    client, _ = api
    init = post_mcp(client, init_request())
    assert init.status_code == 200, init.text
    assert init.json()["result"]["serverInfo"]["name"] == "supertrends"
    listed = post_mcp(client, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert listed.status_code == 200, listed.text
    assert {t["name"] for t in listed.json()["result"]["tools"]} == SEVEN


def test_it_mcp_http_tool_call_returns_rest_body(api: tuple[TestClient, FakeStore]) -> None:
    client, _ = api
    body = {
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {"name": "supertrends_status", "arguments": {}},
    }
    response = post_mcp(client, body)
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    assert result["structuredContent"] == rest(client, "/status")


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("supertrends_watchlist", {"action": "add", "ticker": "ABCD"}),
        ("supertrends_run", {}),
    ],
)
def test_it_mcp_writes_over_http_without_token_return_401(
    api: tuple[TestClient, FakeStore], tool: str, args: dict[str, Any]
) -> None:
    """TS-MCP-007 and TS-MCP-008: no token, no MCP (and so no write)."""
    client, store = api
    body = {
        "jsonrpc": "2.0",
        "id": 4,
        "method": "tools/call",
        "params": {"name": tool, "arguments": args},
    }
    for headers in ({"Authorization": ""}, {"Authorization": "Bearer wrong"}):
        response = post_mcp(client, body, headers)
        assert response.status_code == 401
        assert response.headers["content-type"].startswith("application/problem+json")
        assert response.headers["www-authenticate"] == "Bearer"
    assert store.calls == []


def test_unit_mcp_http_get_returns_405(api: tuple[TestClient, FakeStore]) -> None:
    client, _ = api
    response = client.get("/mcp")
    assert response.status_code == 405
    assert response.headers["allow"] == "POST"


def test_unit_local_client_without_configured_token_uses_one_off_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Local mode (6.3): write tools work on stdio without a configured token."""
    from supertrends.cli import client as cli_client  # noqa: PLC0415

    monkeypatch.setenv("SUPERTRENDS_API_TOKEN", "")
    client: Any = cli_client.open_client(cli_client.Mode())
    try:
        scheme, _, token = client.headers["Authorization"].partition(" ")
        assert scheme == "Bearer"
        assert len(token) > 20
    finally:
        client.close()
