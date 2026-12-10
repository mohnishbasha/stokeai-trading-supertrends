# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Harness smoke: an MCP client runs every read tool against a running instance (S7-T05).

Used by the CI job `harness-smoke-tests` (`.github/workflows/harness-smoke.yml`) on `staging`
and release tags, against `make demo` (fixture provider, seeded runs). Two transports:

* `http`: Streamable HTTP to `<base-url>/mcp` with the bearer token;
* `stdio`: `supertrends --api-url <base-url> mcp`, the command line an agent harness starts.

For each transport the client lists the tools (exactly seven) and calls the five read tools
(`supertrends_recommend`, `supertrends_rank`, `supertrends_analyze` on the top-ranked ticker,
`supertrends_watchlist` with `action: list`, `supertrends_status`, `supertrends_track_record`).
Each result must not be an error, its structured content must validate against the tool's
output schema, its text item must hold the same JSON, and every body that carries a
`disclaimer` must carry the product one. Write tools are not called.

Environment: SUPERTRENDS_API_TOKEN (default the documented dev token; never printed).
Exit status 0 when every check passes, 1 otherwise. TS-MCP-018.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import anyio
import httpx2
from jsonschema import Draft202012Validator
from mcp import Client, StdioServerParameters
from mcp.client.streamable_http import streamable_http_client

from supertrends.runs.narrator import DISCLAIMER
from supertrends.settings import DEV_API_TOKEN

EXPECTED_TOOLS = frozenset(
    {
        "supertrends_recommend",
        "supertrends_analyze",
        "supertrends_rank",
        "supertrends_watchlist",
        "supertrends_status",
        "supertrends_track_record",
        "supertrends_run",
    }
)
TIMEOUT_S = 120


@dataclass(frozen=True)
class Check:
    transport: str
    name: str
    ok: bool
    detail: str = ""


def result_errors(result: Any, output_schema: dict[str, Any] | None) -> list[str]:
    """Shape problems of one `CallToolResult` (empty when it is a good read result)."""
    if result.is_error:
        text = result.content[0].text if result.content else ""
        return [f"is_error: {text[:300]}"]
    body = result.structured_content
    if not isinstance(body, dict):
        return ["no structured content"]
    errors = []
    texts = [c.text for c in result.content if getattr(c, "type", None) == "text"]
    if len(texts) != 1 or json.loads(texts[0]) != body:
        errors.append("text content differs from structured content")
    if output_schema is None:
        errors.append("tool has no output schema")
    else:
        for err in Draft202012Validator(output_schema).iter_errors(body):
            where = "/".join(str(p) for p in err.absolute_path) or "(root)"
            errors.append(f"schema: {where}: {err.message[:200]}")
            break
    errors.extend(_disclaimer_errors(body))
    return errors


def _disclaimer_errors(node: Any, path: str = "") -> list[str]:
    if isinstance(node, dict):
        out = []
        for key, value in node.items():
            if key == "disclaimer" and value != DISCLAIMER:
                out.append(f"disclaimer at {path or '(root)'} is not the product disclaimer")
            out.extend(_disclaimer_errors(value, f"{path}/{key}"))
        return out
    if isinstance(node, list):
        return [e for i, v in enumerate(node) for e in _disclaimer_errors(v, f"{path}/{i}")]
    return []


def _top_ticker(rank_body: dict[str, Any]) -> str | None:
    for row in rank_body.get("items") or rank_body.get("rankings") or []:
        symbol = row.get("symbol") or row.get("ticker")
        if symbol:
            return str(symbol)
    return None


async def run_reads(client: Client, transport: str) -> list[Check]:
    """List the tools and call every read tool on a connected client."""
    listed = await client.list_tools()
    schemas = {t.name: t.output_schema for t in listed.tools}
    names = set(schemas)
    checks = [
        Check(
            transport,
            "tools/list",
            names == EXPECTED_TOOLS,
            "" if names == EXPECTED_TOOLS else f"tools {sorted(names)}",
        )
    ]

    async def call(label: str, tool: str, args: dict[str, Any]) -> dict[str, Any] | None:
        result = await client.call_tool(tool, args)
        errors = result_errors(result, schemas.get(tool))
        checks.append(Check(transport, label, not errors, "; ".join(errors)))
        return result.structured_content if not errors else None

    await call("supertrends_recommend", "supertrends_recommend", {})
    rank = await call("supertrends_rank", "supertrends_rank", {"top": 5})
    ticker = _top_ticker(rank or {})
    if ticker is None:
        checks.append(Check(transport, "supertrends_analyze", False, "no ranked ticker"))
    else:
        await call(f"supertrends_analyze {ticker}", "supertrends_analyze", {"ticker": ticker})
    await call("supertrends_watchlist list", "supertrends_watchlist", {"action": "list"})
    await call("supertrends_status", "supertrends_status", {})
    await call("supertrends_track_record", "supertrends_track_record", {})
    return checks


def http_transport(base_url: str, token: str) -> Callable[[], AbstractAsyncContextManager[Any]]:
    def open_() -> AbstractAsyncContextManager[Any]:
        http = httpx2.AsyncClient(
            headers={"Authorization": f"Bearer {token}"}, timeout=httpx2.Timeout(60.0)
        )
        return streamable_http_client(f"{base_url.rstrip('/')}/mcp", http_client=http)

    return open_


def stdio_params(base_url: str, token: str) -> StdioServerParameters:
    search = os.pathsep.join([os.environ.get("PATH", ""), str(Path(sys.executable).parent)])
    command = shutil.which("supertrends", path=search) or "supertrends"
    return StdioServerParameters(
        command=command,
        args=["--api-url", base_url, "mcp"],
        env={
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "SUPERTRENDS_API_TOKEN": token,
            "SUPERTRENDS_LOG_LEVEL": "warning",
        },
    )


async def _with_client(
    server: Any, transport: str, body: Callable[[Client, str], Awaitable[list[Check]]]
) -> list[Check]:
    try:
        with anyio.fail_after(TIMEOUT_S):
            async with Client(server) as client:
                return await body(client, transport)
    except Exception as exc:  # report a transport failure as one failed check
        return [Check(transport, "connect", False, repr(exc)[:300])]


async def smoke(base_url: str, token: str, transports: list[str]) -> list[Check]:
    checks: list[Check] = []
    for transport in transports:
        if transport == "http":
            server: Any = http_transport(base_url, token)()
        else:
            server = stdio_params(base_url, token)
        checks.extend(await _with_client(server, transport, run_reads))
    return checks


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://localhost:8090")
    parser.add_argument(
        "--transport", action="append", choices=["http", "stdio"], help="default: both"
    )
    args = parser.parse_args(argv)
    token = os.environ.get("SUPERTRENDS_API_TOKEN") or DEV_API_TOKEN
    checks = anyio.run(smoke, args.base_url, token, args.transport or ["http", "stdio"])
    for c in checks:
        mark = "ok" if c.ok else "x"
        detail = f": {c.detail}" if c.detail else ""
        sys.stdout.write(f"{mark} {c.transport} {c.name}{detail}\n")
    failed = [c for c in checks if not c.ok]
    sys.stdout.write(f"{len(checks) - len(failed)}/{len(checks)} harness smoke checks passed\n")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
