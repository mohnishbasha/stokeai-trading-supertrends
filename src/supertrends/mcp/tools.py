# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""The seven MCP tools (ARCHITECTURE 6.3, S7-T02): strict schemas and one executor.

Each tool calls an API route through the HTTP-shaped client of `supertrends.cli.client`
(in process, or a remote API), so tool results are the API bodies. Input schemas are hand
written; output schemas are generated from the API response models. Every object schema that
lists `properties` sets `"additionalProperties": false`; free-form maps the API documents as
open (for example `levels` or the scoring `document`) keep their value schema.

Nothing here feeds scoring, ranking, or selection: tools only read published results or ask
the API to enqueue a run.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from http import HTTPStatus
from typing import Any

from jsonschema import Draft202012Validator
from pydantic import BaseModel

from supertrends.api.schemas.read import (
    AnalysisResponse,
    RankingsResponse,
    RecommendationsResponse,
    StatusResponse,
    TrackRecordResponse,
)
from supertrends.api.schemas.watchlist import WatchlistResponse
from supertrends.cli.client import PROBLEM_PREFIX, ApiError, HttpClient, call, rankings_top
from supertrends.runs.narrator import DISCLAIMER

__all__ = [
    "NOTICE",
    "TOOLS",
    "ToolResult",
    "ToolSpec",
    "execute",
    "strict",
    "tool_schemas",
]

NOTICE = (
    "Informational market analysis only. "
    "Super Trends places no trades and gives no personalized advice."
)
DATE = {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"}
TICKER = {"type": "string", "pattern": r"^[A-Za-z][A-Za-z0-9.\-]{0,9}$"}
SLUG = {"type": "string", "pattern": r"^[a-z0-9][a-z0-9-]{0,39}$"}
RANK_TOP_DEFAULT = 20
RANK_TOP_MAX = 300
TRACK_RECORD_PAGE = 100


def _obj(
    properties: dict[str, Any], required: list[str] | None = None, **extra: Any
) -> dict[str, Any]:
    schema: dict[str, Any] = {
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
    if required:
        schema["required"] = required
    schema.update(extra)
    return schema


def strict(schema: Mapping[str, Any]) -> dict[str, Any]:
    """A copy of `schema` with `additionalProperties: false` on every object with properties."""
    out = copy.deepcopy(dict(schema))

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if "properties" in node and "additionalProperties" not in node:
                node["additionalProperties"] = False
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(out)
    return out


def _model_schema(model: type[BaseModel]) -> dict[str, Any]:
    schema = strict(model.model_json_schema(mode="serialization", by_alias=True))
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    if "disclaimer" in schema.get("properties", {}):
        schema["properties"]["disclaimer"] = {"type": "string", "const": DISCLAIMER}
    return schema


def _watchlist_output() -> dict[str, Any]:
    inner = _model_schema(WatchlistResponse)
    defs = inner.pop("$defs", {})
    inner.pop("$schema", None)
    schema = _obj(
        {
            "action": {"type": "string", "enum": ["list", "add", "remove"]},
            "ok": {"type": "boolean"},
            "watchlist": inner,
        },
        ["action", "ok", "watchlist"],
    )
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    if defs:
        schema["$defs"] = defs
    return schema


RUN_OUTPUT = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    **_obj(
        {
            "run_id": {"type": ["string", "null"]},
            "state": {"type": "string", "enum": ["queued", "market_closed", "already_running"]},
            "trade_date": {"anyOf": [DATE, {"type": "null"}]},
            "active_run_id": {"type": "string"},
        },
        ["run_id", "state", "trade_date"],
    ),
}


@dataclass(frozen=True)
class ToolSpec:
    """One tool: name, description (ending with the notice), schemas, and write flag."""

    name: str
    summary: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    write: bool = False

    @property
    def description(self) -> str:
        return f"{self.summary} {NOTICE}"


def _input(
    properties: dict[str, Any], required: list[str] | None = None, **extra: Any
) -> dict[str, Any]:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        **_obj(properties, required, **extra),
    }


TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        "supertrends_recommend",
        "Today's published picks (or a past date's): up to 5 buys and 5 sells with score, band, "
        "confidence, Supertrend state, invalidation level, top factors, narrative, also "
        "qualified, nearest misses, and the disclaimer.",
        _input({"date": DATE}),
        _model_schema(RecommendationsResponse),
    ),
    ToolSpec(
        "supertrends_analyze",
        "Full factor breakdown of one ticker for the latest (or a given) published run: "
        "factor scores, weights, contributions, data quality, levels, regime, adjustments, "
        "narrative, and the disclaimer.",
        _input({"ticker": TICKER, "date": DATE}, ["ticker"]),
        _model_schema(AnalysisResponse),
    ),
    ToolSpec(
        "supertrends_rank",
        "Every scored ticker of a published run in rank order (top N, default 20, max 300), "
        "with score, band, confidence, Supertrend direction, and the disclaimer.",
        _input({"date": DATE, "top": {"type": "integer", "minimum": 1, "maximum": RANK_TOP_MAX}}),
        _model_schema(RankingsResponse),
    ),
    ToolSpec(
        "supertrends_watchlist",
        "List the watchlist, or add or remove a ticker (add and remove are writes that need "
        "the API token over HTTP or in remote mode).",
        _input(
            {
                "action": {"type": "string", "enum": ["list", "add", "remove"]},
                "ticker": TICKER,
                "groups": {"type": "array", "items": SLUG},
            },
            ["action"],
            **{
                "if": {
                    "properties": {"action": {"enum": ["add", "remove"]}},
                    "required": ["action"],
                },
                "then": {"required": ["ticker"]},
            },
        ),
        _watchlist_output(),
        write=True,
    ),
    ToolSpec(
        "supertrends_status",
        "Version, license, latest and active run, data freshness, provider and LLM health, "
        "active scoring config, and the next scheduled run.",
        _input({}),
        _model_schema(StatusResponse),
    ),
    ToolSpec(
        "supertrends_track_record",
        "Measured track record of published picks: hit rate and excess return against SPY by "
        "side, horizon, and band, with sample sizes and small-sample labels, and the "
        "disclaimer.",
        _input({"from": DATE, "to": DATE, "side": {"type": "string", "enum": ["buy", "sell"]}}),
        _model_schema(TrackRecordResponse),
    ),
    ToolSpec(
        "supertrends_run",
        "Ask the service to run the daily pipeline for today (or a date). Returns queued, "
        "market_closed, or already_running with the active run ID. A write that needs the API "
        "token over HTTP or in remote mode.",
        _input({"date": DATE}),
        RUN_OUTPUT,
        write=True,
    ),
)
BY_NAME = {t.name: t for t in TOOLS}
_VALIDATORS = {t.name: Draft202012Validator(t.input_schema) for t in TOOLS}


def tool_schemas() -> list[dict[str, Any]]:
    """The tool list as JSON (for `config export-schema` and docs)."""
    return [
        {
            "name": t.name,
            "description": t.description,
            "inputSchema": t.input_schema,
            "outputSchema": t.output_schema,
        }
        for t in TOOLS
    ]


@dataclass(frozen=True)
class ToolResult:
    """A tool outcome: the structured body, or a problem document when `is_error`."""

    body: dict[str, Any]
    is_error: bool = False

    @property
    def text(self) -> str:
        return json.dumps(self.body, separators=(",", ":"), ensure_ascii=False)


def _problem(status: int, slug: str, detail: str, **extra: Any) -> ToolResult:
    title = HTTPStatus(status).phrase if status in HTTPStatus._value2member_map_ else slug
    body = {"type": f"{PROBLEM_PREFIX}{slug}", "title": title, "status": status, "detail": detail}
    return ToolResult({**body, **extra}, is_error=True)


def _watchlist(client: HttpClient, args: Mapping[str, Any]) -> dict[str, Any]:
    action = str(args["action"])
    if action == "add":
        payload = {"symbol": str(args["ticker"]).upper(), "groups": list(args.get("groups") or [])}
        call(client, "POST", "/watchlist/items", json=payload)
    elif action == "remove":
        call(client, "DELETE", f"/watchlist/items/{str(args['ticker']).upper()}")
    return {"action": action, "ok": True, "watchlist": call(client, "GET", "/watchlist")}


def _run(client: HttpClient, args: Mapping[str, Any]) -> dict[str, Any]:
    day = args.get("date")
    try:
        body: dict[str, Any] = call(client, "POST", "/runs", json={"date": day})
    except ApiError as exc:
        if exc.slug != "run-in-progress":
            raise
        active_id = str(exc.body.get("active_run_id") or "")
        active = call(client, "GET", f"/runs/{active_id}") if active_id else {}
        return {
            "run_id": None,
            "state": "already_running",
            "trade_date": active.get("trade_date", day),
            "active_run_id": active_id,
        }
    if body.get("state") == "market_closed":
        return {"run_id": None, "state": "market_closed", "trade_date": day}
    return {"run_id": body["run_id"], "state": "queued", "trade_date": body["trade_date"]}


def _recommend(client: HttpClient, args: Mapping[str, Any]) -> Any:
    day = args.get("date")
    path = "/recommendations" if day else "/recommendations/latest"
    return call(client, "GET", path, params={"date": day})


def _analyze(client: HttpClient, args: Mapping[str, Any]) -> Any:
    symbol = str(args["ticker"]).upper()
    return call(client, "GET", f"/tickers/{symbol}/analysis", params={"date": args.get("date")})


def _rank(client: HttpClient, args: Mapping[str, Any]) -> Any:
    return rankings_top(client, args.get("date"), int(args.get("top", RANK_TOP_DEFAULT)))


def _status(client: HttpClient, _args: Mapping[str, Any]) -> Any:
    return call(client, "GET", "/status")


def _track_record(client: HttpClient, args: Mapping[str, Any]) -> Any:
    params = {
        "from": args.get("from"),
        "to": args.get("to"),
        "side": args.get("side"),
        "limit": TRACK_RECORD_PAGE,
    }
    return call(client, "GET", "/track-record", params=params)


_HANDLERS: dict[str, Callable[[HttpClient, Mapping[str, Any]], Any]] = {
    "supertrends_recommend": _recommend,
    "supertrends_analyze": _analyze,
    "supertrends_rank": _rank,
    "supertrends_watchlist": _watchlist,
    "supertrends_status": _status,
    "supertrends_track_record": _track_record,
    "supertrends_run": _run,
}


def execute(name: str, arguments: Mapping[str, Any] | None, client: HttpClient) -> ToolResult:
    """Validate the arguments, call the API, and return the body or a problem document.

    The caller owns `client` (one per stdio session, or one per app over HTTP).
    """
    spec = BY_NAME.get(name)
    if spec is None:
        return _problem(404, "unknown-tool", f"no tool named {name!r}")
    args = dict(arguments or {})
    errors = sorted(_VALIDATORS[name].iter_errors(args), key=lambda e: list(e.path))
    if errors:
        first = errors[0]
        where = "/".join(str(p) for p in first.path) or "(arguments)"
        return _problem(422, "validation-error", f"{where}: {first.message}")
    try:
        body: dict[str, Any] = _HANDLERS[name](client, args)
        return ToolResult(body)
    except ApiError as exc:
        if exc.body:
            return ToolResult(dict(exc.body), is_error=True)
        return _problem(exc.status or 502, exc.slug, exc.detail)
