# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Smoke suite against a running deployment at SMOKE_BASE_URL (make smoke).

One suite for Compose, kind, and Stoke (TEST_PLAN section 9). Health, readiness, UI shell here;
the run, recommendations, analysis, and watchlist checks are in the sibling modules.
"""

from __future__ import annotations

import re
from pathlib import Path

import httpx
import pytest
import yaml

SCORING_YAML = Path(__file__).resolve().parents[2] / "config" / "scoring.yaml"


def test_smoke_healthz_reports_ok_with_the_deployed_version_and_commit(
    client: httpx.Client, expected_version: str
) -> None:
    """TS-DEP-139."""
    body = client.get("/healthz").raise_for_status().json()
    assert body["status"] == "ok"
    assert body["version"] == expected_version
    assert body["commit"]


def test_smoke_readyz_reports_ready(client: httpx.Client) -> None:
    """TS-DEP-140."""
    assert client.get("/readyz").raise_for_status().json()["status"] == "ready"


def test_smoke_ui_shell_is_served(client: httpx.Client) -> None:
    """TS-DEP-148: `/` serves the UI shell."""
    response = client.get("/").raise_for_status()
    assert '<div id="root">' in response.text


def test_smoke_ui_root_shows_as_of_date_and_disclaimer(client: httpx.Client) -> None:
    """TS-DEP-149: `/` loads a bundle that renders the as-of line and the disclaimer, and the API
    serves both. The rendered page is asserted in a browser by `ui/tests/e2e/stack/` (make e2e).
    """
    shell = client.get("/").raise_for_status().text
    scripts = re.findall(r'<script[^>]+src="(/assets/[^"]+\.js)"', shell)
    assert scripts, "the UI shell references no bundle"
    bundle = "".join(client.get(src).raise_for_status().text for src in scripts)
    assert "As of" in bundle
    assert "It is not investment advice" in bundle
    latest = client.get("/api/v1/recommendations/latest")
    if latest.status_code == httpx.codes.NOT_FOUND:
        pytest.skip("no published run yet; test_run.py publishes one")
    body = latest.raise_for_status().json()
    assert body["date"]
    assert body["disclaimer"]


def test_smoke_track_record_responds_with_sample_sizes(client: httpx.Client) -> None:
    """TS-DEP-150: GET /api/v1/track-record answers with every side and horizon, and every
    statistic carries its sample size `n` and the `small_sample` flag (FR-604, TS-TRK)."""
    small_sample_n = yaml.safe_load(SCORING_YAML.read_text())["track_record"]["small_sample"]
    body = client.get("/api/v1/track-record").raise_for_status().json()
    assert body["benchmark"] == "SPY"
    stats = body["stats"]
    pairs = {(row["side"], row["horizon_days"]) for row in stats}
    assert pairs >= {(side, h) for side in ("buy", "sell") for h in (1, 5, 10, 20)}
    for row in stats:
        assert isinstance(row["n"], int)
        assert row["n"] >= 0
        assert row["small_sample"] is (row["n"] < small_sample_n)


def test_smoke_ui_deep_link_returns_shell_with_csp(client: httpx.Client) -> None:
    """TS-DEP-159: `/` and a deep link return the shell, with the strict CSP."""
    for path in ("/", "/ticker/NVDA"):
        response = client.get(path).raise_for_status()
        assert '<div id="root">' in response.text
        csp = response.headers["content-security-policy"]
        assert "script-src 'self'" in csp
        assert "connect-src 'self'" in csp
        assert "unsafe-inline" not in csp
