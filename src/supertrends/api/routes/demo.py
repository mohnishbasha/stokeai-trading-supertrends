# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""`GET /api/v1/demo`: demo mode and the live demo matrix (ARCHITECTURE section 10; S4-T09).

404 when `SUPERTRENDS_DEMO` is off, so the UI shows neither the DemoBanner nor the `/demo` tour.
In demo mode the read-only matrix checks (`verify(..., mutate=False)`, which never writes) run
against this server over loopback, and the result is cached for CACHE_SECONDS.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Request

from supertrends.api.deps import SettingsDep
from supertrends.api.problems import ProblemError
from supertrends.api.schemas.demo import DemoFunction, DemoResponse
from supertrends.demo.matrix import BANNER, MATRIX, verify
from supertrends.settings import Settings

CACHE_SECONDS = 30.0
SELF_TIMEOUT_SECONDS = 20.0
_lock = threading.Lock()

router = APIRouter(tags=["demo"])


def self_client(settings: Settings) -> httpx.Client:
    """An HTTP client for this server: loopback on the bind port, Host set to an allowed host."""
    port = settings.bind.rsplit(":", 1)[1]
    host = settings.allowed_hosts[0] if settings.allowed_hosts else "localhost"
    return httpx.Client(
        base_url=f"http://127.0.0.1:{port}", headers={"Host": host}, timeout=SELF_TIMEOUT_SECONDS
    )


def get_self_client(settings: SettingsDep) -> Iterator[httpx.Client]:
    """The client the checks use (tests override it with a TestClient or a mock transport)."""
    with self_client(settings) as client:
        yield client


@router.get(
    "/demo",
    response_model=DemoResponse,
    responses={404: {"description": "Demo mode is off."}},
    summary="Demo mode and the live demo matrix",
)
def demo_matrix(
    request: Request,
    settings: SettingsDep,
    client: Annotated[httpx.Client, Depends(get_self_client)],
) -> DemoResponse:
    """The banner and every demo-matrix function with its screen and PASS, FAIL, or SKIP."""
    if not settings.demo:
        raise ProblemError(404, "not-found", "Demo mode is off (SUPERTRENDS_DEMO is not set).")
    state = request.app.state
    with _lock:  # one check at a time; concurrent callers get the fresh cached result
        cached: tuple[float, DemoResponse] | None = getattr(state, "demo_matrix", None)
        if cached is not None and time.monotonic() - cached[0] < CACHE_SECONDS:
            return cached[1]
        results = verify(client, token="", mutate=False)
        body = DemoResponse(
            banner=BANNER,
            checked_at=datetime.now(UTC),
            functions=[
                DemoFunction(
                    function=r.function,
                    sprint=sprint,
                    screen=r.screen,
                    status=r.status,
                    detail=r.detail,
                )
                for r, (_, sprint) in zip(results, MATRIX, strict=True)
            ],
        )
        state.demo_matrix = (time.monotonic(), body)
        return body
