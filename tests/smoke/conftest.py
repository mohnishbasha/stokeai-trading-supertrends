# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Shared fixtures of the smoke suite (TEST_PLAN section 9; ADR-075).

The suite is driven by SMOKE_BASE_URL and reads the write token from SUPERTRENDS_API_TOKEN. The
token is never printed, logged, or put in an assertion message.
"""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from supertrends.data.calendar import last_completed_session

BASE_URL = os.environ.get("SMOKE_BASE_URL", "http://localhost:8080")
RUN_TIMEOUT_SECONDS = float(os.environ.get("SMOKE_RUN_TIMEOUT_SECONDS", "240"))
POLL_SECONDS = 2.0
VERSION_FILE = Path(__file__).resolve().parents[2] / "VERSION"


@pytest.fixture(scope="session")
def expected_version() -> str:
    """The deployed version: SMOKE_EXPECTED_VERSION, else the repository VERSION file."""
    return os.environ.get("SMOKE_EXPECTED_VERSION") or VERSION_FILE.read_text().strip()


@pytest.fixture(scope="session")
def client() -> Iterator[httpx.Client]:
    with httpx.Client(base_url=BASE_URL, timeout=15.0) as c:
        yield c


@pytest.fixture(scope="session")
def auth() -> dict[str, str]:
    token = os.environ.get("SUPERTRENDS_API_TOKEN", "")
    if not token:
        pytest.fail(
            "SUPERTRENDS_API_TOKEN is not set; write checks need the token (make smoke sets it)"
        )
    return {"Authorization": f"Bearer {token}"}


def _wait_published(client: httpx.Client, run_id: str) -> dict[str, Any]:
    deadline = time.monotonic() + RUN_TIMEOUT_SECONDS
    body: dict[str, Any] = {}
    while time.monotonic() < deadline:
        body = client.get(f"/api/v1/runs/{run_id}").raise_for_status().json()
        if body["state"] in ("published", "failed", "superseded"):
            return body
        time.sleep(POLL_SECONDS)
    pytest.fail(
        f"run {run_id} did not finish in {RUN_TIMEOUT_SECONDS:.0f}s (state {body.get('state')})"
    )


@pytest.fixture(scope="session")
def triggered_run(client: httpx.Client, auth: dict[str, str]) -> dict[str, Any]:
    """Trigger a run and wait for it (TEST_PLAN 9.1 check 5).

    First without a date: a session day queues a run, a non-session day answers 200
    `market_closed`, and a session day before the close answers 409 `session-not-complete`.
    In those cases, and when the default run is already in progress, the run is
    triggered for the last completed session, which is the end date of the fixture provider.
    A 409 (a run is in progress) is followed to its end instead of failing.
    """
    first = client.post("/api/v1/runs", headers=auth)
    outcome: dict[str, Any] = {"first_status": first.status_code}
    before_close = first.status_code == httpx.codes.CONFLICT and str(
        first.json().get("type", "")
    ).endswith("session-not-complete")
    if first.status_code == httpx.codes.OK or before_close:
        if not before_close:
            assert first.json()["state"] == "market_closed"
        outcome["market_closed"] = True
        first = client.post(
            "/api/v1/runs",
            headers=auth,
            json={"date": last_completed_session().isoformat()},
        )
    if first.status_code == httpx.codes.CONFLICT:
        run_id = first.json()["active_run_id"]
    else:
        assert first.status_code == httpx.codes.ACCEPTED, first.text
        run_id = first.json()["run_id"]
    final = _wait_published(client, run_id)
    outcome.update(run_id=run_id, state=final["state"], detail=final)
    return outcome
