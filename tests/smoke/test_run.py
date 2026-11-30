# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Triggered run (TEST_PLAN 9.1 check 5, TS-DEP-141)."""

from __future__ import annotations

from typing import Any

import httpx


def test_smoke_triggered_run_reaches_published(triggered_run: dict[str, Any]) -> None:
    """TS-DEP-141: POST /api/v1/runs queues a run that the worker publishes."""
    assert triggered_run["state"] == "published", triggered_run["detail"].get("error_code")
    detail = triggered_run["detail"]
    assert detail["published_at"]
    assert detail["summary"]["tickers_scored"] > 0


def test_smoke_run_trigger_without_the_token_is_rejected(client: httpx.Client) -> None:
    """TS-DEP-142: the write endpoint is closed without the bearer token."""
    assert client.post("/api/v1/runs").status_code == httpx.codes.UNAUTHORIZED
