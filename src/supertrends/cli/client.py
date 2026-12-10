# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""The HTTP-shaped client behind the read and write CLI commands and the MCP tools (ADR-107).

Local mode (no `--api-url`) runs the FastAPI app in process through Starlette's `TestClient`, so
the CLI and MCP call exactly the routes, validation, and response models the HTTP API serves:
`--json` output is the API body, byte for byte. Remote mode uses `httpx.Client` against
`--api-url` and sends `Authorization: Bearer $SUPERTRENDS_API_TOKEN` when the token is set.

`ApiError` carries the problem-details body and the CLI exit code it maps to (ARCHITECTURE 6.2).
"""

from __future__ import annotations

import os
import secrets
import sys
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any, Protocol

import httpx
from pydantic import SecretStr

from supertrends.settings import Settings, load_settings

__all__ = [
    "LOCAL_BASE_URL",
    "PROBLEM_PREFIX",
    "ApiError",
    "Exit",
    "HttpClient",
    "Mode",
    "api_client",
    "call",
    "exit_code_for",
    "open_client",
    "rankings_top",
    "set_local_factory",
]

LOCAL_BASE_URL = "http://localhost"
REMOTE_TIMEOUT_SECONDS = 30.0
PROBLEM_PREFIX = "urn:supertrends:problem:"
# Problems that mean "not ready yet" rather than "wrong" (exit 3).
NOT_READY_SLUGS = frozenset(
    {"no-published-run", "session-not-complete", "not-ready", "run-in-progress"}
)


class Response(Protocol):
    """The response surface used here (httpx and Starlette's httpx2-based TestClient)."""

    @property
    def status_code(self) -> int: ...
    @property
    def content(self) -> bytes: ...
    @property
    def reason_phrase(self) -> str: ...

    def json(self) -> Any: ...


class HttpClient(Protocol):
    """`httpx.Client` in remote mode; Starlette's `TestClient` in local mode."""

    def request(self, method: str, url: str, *, params: Any = ..., json: Any = ...) -> Response: ...

    def close(self) -> None: ...


def _transport_errors() -> tuple[type[Exception], ...]:
    errors: list[type[Exception]] = [httpx.HTTPError]
    try:
        import httpx2  # noqa: PLC0415 (Starlette's TestClient transport)

        errors.append(httpx2.HTTPError)
    except ImportError:  # pragma: no cover - installed with Starlette
        pass
    return tuple(errors)


class Exit(IntEnum):
    """CLI exit codes (ARCHITECTURE 6.2)."""

    OK = 0
    ERROR = 1
    USAGE = 2
    NOT_READY = 3


@dataclass(frozen=True)
class Mode:
    """Where the CLI sends requests: in process (`api_url` empty) or a remote API."""

    api_url: str = ""
    scoring_config: str | None = None

    @property
    def remote(self) -> bool:
        return bool(self.api_url)


@dataclass
class ApiError(Exception):
    """A non-2xx response or a transport failure, with the exit code it maps to."""

    status: int
    slug: str
    detail: str
    exit_code: Exit
    body: Mapping[str, Any] = field(default_factory=dict)

    def __str__(self) -> str:
        return f"{self.slug}: {self.detail}" if self.detail else self.slug


def exit_code_for(status: int, slug: str) -> Exit:
    """Map an HTTP status and problem slug to a CLI exit code."""
    if slug in NOT_READY_SLUGS or status == 503:
        return Exit.NOT_READY
    if status in (400, 422):
        return Exit.USAGE
    return Exit.ERROR


def _local_settings(mode: Mode) -> Settings:
    settings = load_settings()
    if mode.scoring_config:
        settings = settings.model_copy(update={"scoring_config": mode.scoring_config})
    return settings


def _default_local_client(mode: Mode) -> HttpClient:
    from fastapi.testclient import TestClient  # noqa: PLC0415 (keeps CLI start-up fast)

    from supertrends.api.app import create_app  # noqa: PLC0415

    settings = _local_settings(mode)
    token = settings.api_token.get_secret_value()
    if not token:
        # Local mode already has database access (6.3): the in-process app accepts a
        # one-off token so write commands and MCP write tools work without a configured one.
        token = secrets.token_urlsafe(32)
        settings = settings.model_copy(update={"api_token": SecretStr(token)})
    app = create_app(settings=settings, log_stream=sys.stderr)
    return TestClient(
        app,
        base_url=LOCAL_BASE_URL,
        raise_server_exceptions=False,
        headers={"Authorization": f"Bearer {token}"},
    )


_local_factory: Callable[[Mode], HttpClient] = _default_local_client


def set_local_factory(factory: Callable[[Mode], HttpClient] | None) -> None:
    """Replace the in-process client factory (tests inject a store-backed app); None resets."""
    global _local_factory  # noqa: PLW0603
    _local_factory = factory or _default_local_client


def _remote_client(mode: Mode) -> HttpClient:
    token = os.environ.get("SUPERTRENDS_API_TOKEN", "")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return httpx.Client(
        base_url=mode.api_url.rstrip("/"), headers=headers, timeout=REMOTE_TIMEOUT_SECONDS
    )


def open_client(mode: Mode) -> HttpClient:
    """A new client for the mode; the caller closes it."""
    return _remote_client(mode) if mode.remote else _local_factory(mode)


@contextmanager
def api_client(mode: Mode) -> Iterator[HttpClient]:
    """An open client for the mode; closed on exit."""
    client = open_client(mode)
    try:
        yield client
    finally:
        client.close()


def _raise_for(response: Response) -> None:
    try:
        body = response.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    raw = str(body.get("type", ""))
    slug = raw.removeprefix(PROBLEM_PREFIX) if raw else f"http-{response.status_code}"
    detail = str(body.get("detail") or body.get("title") or response.reason_phrase)
    raise ApiError(
        response.status_code, slug, detail, exit_code_for(response.status_code, slug), body
    )


def call(
    client: HttpClient,
    method: str,
    path: str,
    *,
    params: Mapping[str, Any] | None = None,
    json: Any = None,
) -> Any:
    """Send one request under `/api/v1` and return the decoded JSON body (None for 204)."""
    clean = {k: v for k, v in (params or {}).items() if v is not None}
    try:
        response = client.request(method, f"/api/v1{path}", params=clean, json=json)
    except _transport_errors() as exc:
        raise ApiError(0, "unreachable", type(exc).__name__, Exit.ERROR) from exc
    if response.status_code >= 400:
        _raise_for(response)
    if response.status_code == 204 or not response.content:
        return None
    return response.json()


RANK_PAGE = 200  # `GET /rankings` caps `limit` at 200


def rankings_top(
    client: HttpClient, day: str | None, top: int, group: str | None = None
) -> dict[str, Any]:
    """The first `top` ranking rows as one `RankingsResponse` body (`limit` = `top`).

    Pages `GET /rankings` by 200 and pins later pages to the first page's date.
    """
    params: dict[str, Any] = {"date": day, "group": group}
    body: dict[str, Any] = call(
        client, "GET", "/rankings", params={**params, "limit": min(top, RANK_PAGE), "offset": 0}
    )
    items = list(body["items"])
    while len(items) < min(top, body["total"]):
        page = call(
            client,
            "GET",
            "/rankings",
            params={
                **params,
                "date": body["date"],
                "limit": min(top - len(items), RANK_PAGE),
                "offset": len(items),
            },
        )
        if not page["items"]:
            break
        items.extend(page["items"])
    return {**body, "items": items[:top], "limit": top, "offset": 0}
