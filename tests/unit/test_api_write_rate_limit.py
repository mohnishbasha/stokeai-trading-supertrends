# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""The write limiter covers MCP and wrong-token attempts (TS-SEC-033, TS-SEC-801).

The REST 429 contract is `contract_api_write_endpoints_rate_limited_returns_429_with_retry_after`
in `tests/unit/test_api_watchlist.py` (TS-API-025).
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from supertrends.api import deps
from supertrends.api.app import create_app
from supertrends.api.ratelimit import WriteRateLimiter
from supertrends.scoring.config import load_scoring_config
from supertrends.settings import Settings
from tests.unit.api.api_support import CONFIG_PATH, NOW, TOKEN, make_store


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _client(rate: int, clock: Clock) -> TestClient:
    app = create_app(settings=Settings(api_token=TOKEN, write_rate_per_min=rate))  # type: ignore[arg-type]
    app.state.write_limiter = WriteRateLimiter(rate, monotonic=clock)
    store = make_store()
    cfg = load_scoring_config(CONFIG_PATH)
    app.dependency_overrides[deps.get_store] = lambda: store
    app.dependency_overrides[deps.get_clock] = lambda: NOW
    app.dependency_overrides[deps.get_scoring_config] = lambda: cfg
    return TestClient(app, base_url="http://localhost")


def test_unit_security_write_rate_limiter_allows_burst_then_reports_retry_after() -> None:
    """TS-SEC-801: a bucket of N allows N, says how long to wait, keeps clients apart, refills."""
    clock = Clock()
    limiter = WriteRateLimiter(6, monotonic=clock)
    assert [limiter.check("a") for _ in range(6)] == [0.0] * 6
    assert limiter.check("a") == 10.0  # 6 per minute is one token every 10 seconds
    assert limiter.check("b") == 0.0
    clock.now += 10
    assert limiter.check("a") == 0.0
    assert limiter.check("a") > 0


def test_contract_api_wrong_token_attempts_count_toward_the_limit() -> None:
    """TS-SEC-801: guessing the token is bounded by the same bucket (429 before 401)."""
    client = _client(2, Clock())
    bad = {"Authorization": "Bearer wrong"}
    codes = [client.post("/api/v1/runs", headers=bad, json={}).status_code for _ in range(4)]
    assert codes == [401, 401, 429, 429]


def test_contract_api_read_endpoints_are_not_rate_limited() -> None:
    client = _client(1, Clock())
    assert all(client.get("/api/v1/status").status_code == 200 for _ in range(5))


def test_contract_mcp_unauthorized_attempts_are_rate_limited() -> None:
    client = _client(2, Clock())
    bad = {"Authorization": "Bearer wrong"}
    codes = [client.post("/mcp", content=b"{}", headers=bad).status_code for _ in range(3)]
    assert codes == [401, 401, 429]
