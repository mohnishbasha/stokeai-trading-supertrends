# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Validate the Goose, OpenCode, and Claude Code configs (`make harness-validate`, S7-T04).

For each harness config under `integrations/`:

* every stdio entry is started with that entry's own command line and environment, and must
  list exactly the seven Super Trends MCP tools;
* every HTTP entry must point at `/mcp` and send the bearer token from an environment
  placeholder (never a literal token);
* each README must embed its example config verbatim.

Exit status 0 when every config passes, 1 otherwise. TS-MCP-017.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

import anyio
import yaml
from mcp import Client, StdioServerParameters

ROOT = Path(__file__).resolve().parent.parent
INTEGRATIONS = ROOT / "integrations"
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
TOKEN_PLACEHOLDER = re.compile(
    r"^Bearer (\$\{SUPERTRENDS_API_TOKEN\}|\{env:SUPERTRENDS_API_TOKEN\})$"
)
LIST_TIMEOUT_S = 60


@dataclass(frozen=True)
class StdioEntry:
    harness: str
    name: str
    command: list[str]
    env: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class HttpEntry:
    harness: str
    name: str
    url: str
    authorization: str


def goose(path: Path) -> tuple[list[StdioEntry], list[HttpEntry]]:
    """Goose `extensions:` entries (type stdio: cmd/args/envs; streamable_http: uri/headers)."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    stdio, http = [], []
    for key, ext in data["extensions"].items():
        if ext["type"] == "stdio":
            env = {k: str(v) for k, v in (ext.get("envs") or {}).items()}
            stdio.append(StdioEntry("goose", key, [ext["cmd"], *ext.get("args", [])], env))
        elif ext["type"] == "streamable_http":
            auth = (ext.get("headers") or {}).get("Authorization", "")
            http.append(HttpEntry("goose", key, ext["uri"], auth))
        else:
            raise ValueError(f"goose {key}: unexpected type {ext['type']!r}")
    return stdio, http


def opencode(path: Path) -> tuple[list[StdioEntry], list[HttpEntry]]:
    """OpenCode `mcp.servers` entries (local: command list/environment; remote: url/headers)."""
    data = json.loads(path.read_text(encoding="utf-8"))
    stdio, http = [], []
    for key, srv in data["mcp"]["servers"].items():
        if srv["type"] == "local":
            env = {k: str(v) for k, v in (srv.get("environment") or {}).items()}
            stdio.append(StdioEntry("opencode", key, list(srv["command"]), env))
        elif srv["type"] == "remote":
            auth = (srv.get("headers") or {}).get("Authorization", "")
            http.append(HttpEntry("opencode", key, srv["url"], auth))
        else:
            raise ValueError(f"opencode {key}: unexpected type {srv['type']!r}")
    return stdio, http


def claude_code(path: Path) -> tuple[list[StdioEntry], list[HttpEntry]]:
    """Claude Code `.mcp.json` entries (command/args/env, or type http with url/headers)."""
    data = json.loads(path.read_text(encoding="utf-8"))
    stdio, http = [], []
    for key, srv in data["mcpServers"].items():
        kind = srv.get("type", "stdio")
        if kind == "stdio":
            env = {k: str(v) for k, v in (srv.get("env") or {}).items()}
            stdio.append(
                StdioEntry("claude-code", key, [srv["command"], *srv.get("args", [])], env)
            )
        elif kind == "http":
            auth = (srv.get("headers") or {}).get("Authorization", "")
            http.append(HttpEntry("claude-code", key, srv["url"], auth))
        else:
            raise ValueError(f"claude-code {key}: unexpected type {kind!r}")
    return stdio, http


CONFIGS = (
    (goose, INTEGRATIONS / "goose" / "toolkit.yaml", INTEGRATIONS / "goose" / "README.md"),
    (
        opencode,
        INTEGRATIONS / "opencode" / "opencode.json",
        INTEGRATIONS / "opencode" / "README.md",
    ),
    (
        claude_code,
        INTEGRATIONS / "claude-code" / "mcp.json",
        INTEGRATIONS / "claude-code" / "README.md",
    ),
)


def readme_embeds(readme: Path, example: Path) -> bool:
    """True when a fenced block in `readme` parses to the same document as `example`."""
    load = yaml.safe_load if example.suffix in {".yaml", ".yml"} else json.loads
    want = load(example.read_text(encoding="utf-8"))
    for block in re.findall(
        r"```(?:json|yaml)\n(.*?)```", readme.read_text(encoding="utf-8"), re.S
    ):
        try:
            if load(block) == want:
                return True
        except (ValueError, yaml.YAMLError):
            continue
    return False


def check_http(entry: HttpEntry) -> list[str]:
    errors = []
    if not entry.url.rstrip("/").endswith("/mcp"):
        errors.append(f"{entry.harness}/{entry.name}: url {entry.url!r} does not end with /mcp")
    if not TOKEN_PLACEHOLDER.match(entry.authorization):
        errors.append(
            f"{entry.harness}/{entry.name}: Authorization must be a SUPERTRENDS_API_TOKEN "
            "placeholder, not a literal token"
        )
    return errors


def _resolve(command: str) -> str:
    """The executable: PATH first, then next to this interpreter (the project venv)."""
    search = os.pathsep.join([os.environ.get("PATH", ""), str(Path(sys.executable).parent)])
    found = shutil.which(command, path=search)
    if found is None:
        raise FileNotFoundError(
            f"{command!r} not found on PATH or in {Path(sys.executable).parent}"
        )
    return found


async def list_tools(entry: StdioEntry) -> set[str]:
    """Start the entry's stdio command line and return the tool names it lists."""
    params = StdioServerParameters(
        command=_resolve(entry.command[0]),
        args=entry.command[1:],
        env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), **entry.env},
    )
    with anyio.fail_after(LIST_TIMEOUT_S):
        async with Client(params) as client:
            result = await client.list_tools()
    return {tool.name for tool in result.tools}


def check_stdio(entry: StdioEntry) -> list[str]:
    try:
        names = anyio.run(list_tools, entry)
    except Exception as exc:  # report any start failure per entry
        return [f"{entry.harness}/{entry.name}: {' '.join(entry.command)} failed: {exc!r}"]
    if names != EXPECTED_TOOLS:
        return [f"{entry.harness}/{entry.name}: tools {sorted(names)} != {sorted(EXPECTED_TOOLS)}"]
    return []


def validate() -> list[str]:
    errors: list[str] = []
    for parse, example, readme in CONFIGS:
        stdio, http = parse(example)
        if not stdio:
            errors.append(f"{example.relative_to(ROOT)}: no stdio entry")
        if not http:
            errors.append(f"{example.relative_to(ROOT)}: no HTTP entry")
        if not readme_embeds(readme, example):
            errors.append(f"{readme.relative_to(ROOT)}: does not embed {example.name} verbatim")
        for h in http:
            errors.extend(check_http(h))
        for s in stdio:
            found = check_stdio(s)
            errors.extend(found)
            if not found:
                sys.stdout.write(f"ok {s.harness}/{s.name}: {' '.join(s.command)} lists 7 tools\n")
    return errors


def main() -> int:
    errors = validate()
    for error in errors:
        sys.stderr.write(f"x {error}\n")
    if not errors:
        sys.stdout.write("ok harness configs valid\n")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
