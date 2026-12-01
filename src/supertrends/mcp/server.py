# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""The MCP server over stdio (`supertrends mcp`) and Streamable HTTP (`POST /mcp`).

Built on the low-level `mcp.server.lowlevel.Server` of the MCP Python SDK (2.3, checked
2026-12-01, ADR-108). Tool calls run the synchronous executor of `supertrends.mcp.tools` in a
worker thread, against a client the transport owns:

* stdio: one client for the session, from `--api-url` (remote) or the in-process app (local).
* HTTP: one in-process client per FastAPI app, bound to the same app, so `/mcp` answers
  exactly what the REST routes answer. Each POST gets a fresh stateless session manager
  (JSON responses, no session IDs); the app's own Host allowlist and bearer check guard it.
"""

from __future__ import annotations

import hmac
import json
import sys
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import anyio
import anyio.to_thread
from mcp import types as mcp_types
from mcp.server.lowlevel.server import Server
from mcp.server.stdio import stdio_server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings

from supertrends.api.problems import problem_response
from supertrends.cli.client import LOCAL_BASE_URL, HttpClient, Mode, open_client
from supertrends.mcp.tools import BY_NAME, NOTICE, TOOLS, execute
from supertrends.version import get_version

if TYPE_CHECKING:
    from fastapi import FastAPI
    from starlette.types import Receive, Scope, Send

    from supertrends.settings import Settings

__all__ = ["MCP_PATH", "McpHttpEndpoint", "build_server", "run_stdio"]

MCP_PATH = "/mcp"
SERVER_NAME = "supertrends"
INSTRUCTIONS = (
    "Super Trends scores a watchlist once per trading day and publishes up to 5 buy and 5 sell "
    f"picks with evidence. Tools read published results; writes need the API token. {NOTICE}"
)


def _tool(spec: Any) -> mcp_types.Tool:
    return mcp_types.Tool(
        name=spec.name,
        description=spec.description,
        input_schema=spec.input_schema,
        output_schema=spec.output_schema,
        annotations=mcp_types.ToolAnnotations(
            read_only_hint=not spec.write,
            destructive_hint=False,
            idempotent_hint=not spec.write,
            open_world_hint=False,
        ),
    )


def build_server(client_of: Callable[[], HttpClient]) -> Server[Any]:
    """A low-level MCP server whose tools call the API through `client_of()`."""

    async def list_tools(_ctx: Any, _params: Any) -> mcp_types.ListToolsResult:
        return mcp_types.ListToolsResult(tools=[_tool(t) for t in TOOLS])

    async def call_tool(
        _ctx: Any, params: mcp_types.CallToolRequestParams
    ) -> mcp_types.CallToolResult:
        client = client_of()
        result = await anyio.to_thread.run_sync(execute, params.name, params.arguments, client)
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text=result.text)],
            structured_content=None if result.is_error else result.body,
            is_error=result.is_error,
        )

    def input_schema(name: str) -> dict[str, Any] | None:
        spec = BY_NAME.get(name)
        return spec.input_schema if spec else None

    return Server(
        SERVER_NAME,
        version=get_version(),
        instructions=INSTRUCTIONS,
        get_tool_input_schema=input_schema,
        on_list_tools=list_tools,
        on_call_tool=call_tool,
    )


def run_stdio(mode: Mode) -> None:
    """Serve MCP on stdin and stdout until the client disconnects (logs go to stderr)."""
    client = open_client(mode)
    server = build_server(lambda: client)

    async def main() -> None:
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())

    try:
        anyio.run(main)
    finally:
        client.close()
        sys.stderr.flush()


def _authorized(scope: Scope, settings: Settings) -> bool:
    headers = dict(scope.get("headers") or [])
    scheme, _, supplied = headers.get(b"authorization", b"").decode("latin-1").partition(" ")
    expected = settings.api_token.get_secret_value().encode()
    return (
        bool(expected)
        and scheme.lower() == "bearer"
        and hmac.compare_digest(supplied.strip().encode(), expected)
    )


class McpHttpEndpoint:
    """ASGI endpoint for `/mcp`: bearer-checked POST to a stateless Streamable HTTP session."""

    def __init__(self, app: FastAPI, settings: Settings) -> None:
        self._app = app
        self._settings = settings
        self._client: HttpClient | None = None
        self._server = build_server(self._internal_client)
        self._security = TransportSecuritySettings(enable_dns_rebinding_protection=False)

    def _internal_client(self) -> HttpClient:
        if self._client is None:
            from fastapi.testclient import TestClient  # noqa: PLC0415 (in-process transport)

            token = self._settings.api_token.get_secret_value()
            self._client = TestClient(
                self._app,
                base_url=LOCAL_BASE_URL,
                raise_server_exceptions=False,
                headers={"Authorization": f"Bearer {token}"},
            )
        return self._client

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":  # pragma: no cover - mounted on an HTTP route only
            return
        if scope["method"] != "POST":
            response = problem_response(
                scope,
                405,
                "method-not-allowed",
                "Use POST for MCP requests.",
                headers={"Allow": "POST"},
            )
            await response(scope, receive, send)
            return
        if not _authorized(scope, self._settings):
            limiter = getattr(self._app.state, "write_limiter", None)
            client = scope.get("client")
            retry_after = int(limiter.check(client[0] if client else "unknown")) if limiter else 0
            if retry_after:
                limited = problem_response(
                    scope,
                    429,
                    "rate-limited",
                    "Too many write requests. Retry later.",
                    headers={"Retry-After": str(retry_after)},
                )
                await limited(scope, receive, send)
                return
            response = problem_response(
                scope,
                401,
                "unauthorized",
                "A valid bearer token is required.",
                headers={"WWW-Authenticate": "Bearer"},
            )
            await response(scope, receive, send)
            return
        manager = StreamableHTTPSessionManager(
            app=self._server,
            json_response=True,
            stateless=True,
            security_settings=self._security,
        )
        async with manager.run():
            await manager.handle_request(scope, receive, send)


def tool_list_json() -> str:
    """The tools as `tools/list` would return them, for docs and schema export."""
    tools = [_tool(t).model_dump(by_alias=True, exclude_none=True, mode="json") for t in TOOLS]
    return json.dumps({"tools": tools}, indent=2, sort_keys=True) + "\n"
