# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Every vendor adapter shares one rate limit, cache and call recorder (GD-008, ADR-132).

TS-ING-600 to TS-ING-604. The alternate provider runs behind `httpx.MockTransport` with a fake
clock; Massive is checked for the same shared behaviour.
"""

from datetime import date
from typing import Any

import httpx
import pytest

from supertrends.data.providers.adapter_base import AdapterRuntime, cache_key
from supertrends.data.providers.alternate import AlternateProvider
from supertrends.data.providers.recording import InMemoryCallRecorder
from tests.contract.massive_support import FakeClock

SECRET = "s3cr3t-runtime-0123"  # noqa: S105
KEY = f"PKRUNTIME:{SECRET}"
START, END = date(2026, 3, 2), date(2026, 3, 6)


class _Upstream:
    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        symbol = request.url.params["symbols"]
        body: dict[str, Any] = {
            "bars": {
                symbol: [
                    {
                        "t": "2026-03-03T05:00:00Z",
                        "o": 1.0,
                        "h": 2.0,
                        "l": 0.5,
                        "c": 1.5,
                        "v": 100,
                    }
                ]
            },
            "next_page_token": None,
        }
        return httpx.Response(200, json=body)


def _provider(
    upstream: _Upstream, clock: FakeClock, rate: int, recorder: InMemoryCallRecorder
) -> AlternateProvider:
    return AlternateProvider(
        KEY,
        transport=httpx.MockTransport(upstream),
        sleep=clock.sleep,
        monotonic=clock.monotonic,
        jitter=lambda: 1.0,
        today=lambda: date(2026, 4, 10),
        rate_per_min=rate,
        recorder=recorder,
    )


def test_unit_adapter_runtime_alternate_rate_limit_blocks_call_over_the_rate() -> None:
    """TS-ING-600: the alternate provider waits when the per-minute budget is spent."""
    clock = FakeClock()
    upstream = _Upstream()
    provider = _provider(upstream, clock, 3, InMemoryCallRecorder())
    for symbol in ("AAA", "BBB", "CCC"):
        provider.daily_bars(symbol, START, END)
    assert clock.sleeps == []
    provider.daily_bars("DDD", START, END)
    assert clock.sleeps == [pytest.approx(20.0)]  # one token every 60/3 seconds
    assert upstream.calls == 4


def test_unit_adapter_runtime_alternate_cache_hit_makes_no_second_http_call() -> None:
    """TS-ING-601: the same endpoint and params are served from the cache."""
    clock = FakeClock()
    upstream = _Upstream()
    recorder = InMemoryCallRecorder()
    provider = _provider(upstream, clock, 200, recorder)
    first = provider.daily_bars("AAA", START, END)
    second = provider.daily_bars("AAA", START, END)
    assert first == second
    assert upstream.calls == 1
    assert [r.cache_hit for r in recorder.calls] == [False, True]
    provider.clear_cache()
    provider.daily_bars("AAA", START, END)
    assert upstream.calls == 2


def test_unit_adapter_runtime_alternate_records_calls_without_secrets() -> None:
    """TS-ING-602: every attempt is recorded; neither key id nor secret reaches a record."""
    clock = FakeClock()
    recorder = InMemoryCallRecorder()
    provider = _provider(_Upstream(), clock, 200, recorder)
    provider.daily_bars("AAA", START, END)
    assert recorder.calls
    dump = repr(recorder.calls) + repr(sorted(provider._cache))
    assert SECRET not in dump
    assert "PKRUNTIME" not in dump
    assert all(r.provider == "alternate" and r.status == 200 for r in recorder.calls)


def test_unit_adapter_runtime_alternate_retry_attempts_each_take_a_token() -> None:
    """TS-ING-603: a retried call spends a token per attempt (backoff plus rate limit)."""
    clock = FakeClock()
    attempts = {"n": 0}

    def flaky(request: httpx.Request) -> httpx.Response:
        attempts["n"] += 1
        if attempts["n"] == 1:
            return httpx.Response(503)
        return _Upstream()(request)

    recorder = InMemoryCallRecorder()
    provider = AlternateProvider(
        KEY,
        transport=httpx.MockTransport(flaky),
        sleep=clock.sleep,
        monotonic=clock.monotonic,
        jitter=lambda: 1.0,
        today=lambda: date(2026, 4, 10),
        rate_per_min=1,
        recorder=recorder,
    )
    provider.daily_bars("AAA", START, END)
    assert attempts["n"] == 2
    assert [r.status for r in recorder.calls] == [503, 200]
    assert sum(clock.sleeps) >= 60.0  # the second attempt waited for the single-token refill


def test_unit_adapter_runtime_base_is_shared_by_both_vendor_adapters() -> None:
    """TS-ING-604: Massive and the alternate provider use the one shared runtime."""
    from supertrends.data.providers.massive import MassiveClient  # noqa: PLC0415

    assert issubclass(MassiveClient, AdapterRuntime)
    assert issubclass(AlternateProvider, AdapterRuntime)
    assert cache_key("/x", {"b": "2", "a": "1"}) == cache_key("/x", {"a": "1", "b": "2"})
