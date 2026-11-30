# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Static UI bundle with cache headers and SPA fallback (ARCHITECTURE 6.1 "Static UI routes").

Hashed files under `/assets/` are immutable for a year; everything else (index.html, favicon)
is revalidated with `no-cache`. A GET that matches no file and has no file extension (or lies
under `/ticker/`, where symbols like BRK.B contain a dot) returns index.html with 200 so deep
links survive a refresh. API, MCP, probe, and docs paths never fall back: they keep their
problem+json 404.
"""

from __future__ import annotations

from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

ASSETS_CACHE_CONTROL = "public, max-age=31536000, immutable"
SHELL_CACHE_CONTROL = "no-cache"
_NO_FALLBACK_PREFIXES = (
    "api",
    "mcp",
    "assets",
    "healthz",
    "readyz",
    "metrics",
    "docs",
    "redoc",
    "openapi.json",
)


# Client routes whose last segment may hold a dot (symbols such as BRK.B), so a missing file
# there still falls back to index.html.
_DOTTED_CLIENT_PREFIXES = ("ticker/",)


def _reserved(path: str) -> bool:
    first = path.lstrip("/").split("/", 1)[0]
    return first in _NO_FALLBACK_PREFIXES


class SpaStaticFiles(StaticFiles):
    """StaticFiles with the cache rules and the SPA fallback above."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        if _reserved(path) and not path.startswith("assets/"):
            raise HTTPException(status_code=404)
        try:
            response = await super().get_response(path, scope)
        except HTTPException as exc:
            last = path.rsplit("/", 1)[-1]
            dotted_ok = path.startswith(_DOTTED_CLIENT_PREFIXES)
            if exc.status_code != 404 or ("." in last and not dotted_ok) or _reserved(path):
                raise
            response = await super().get_response("index.html", scope)
        if response.status_code in (200, 304):
            immutable = path.startswith("assets/")
            response.headers["Cache-Control"] = (
                ASSETS_CACHE_CONTROL if immutable else SHELL_CACHE_CONTROL
            )
        return response
