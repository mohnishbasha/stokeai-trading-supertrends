# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Shared vendor adapter runtime (ARCHITECTURE section 7.3, GD-008).

Every vendor adapter (Massive, the alternate provider) gets the same three controls from one
place: a process-wide `TokenBucket` rate limit, an in-memory response cache keyed by
(endpoint, params), and call recording through a `CallRecorder`. Adapters subclass
`AdapterRuntime`, call `_init_runtime`, and use `acquire_token`, `cache_get`, `cache_put` and
`record_call` around their HTTP loop.
"""

import threading
import time
from collections.abc import Callable, Mapping
from typing import Any

from supertrends.data.providers.ratelimit import TokenBucket
from supertrends.data.providers.recording import CallRecord, CallRecorder, InMemoryCallRecorder

CacheKey = tuple[str, tuple[tuple[str, str], ...]]


def cache_key(endpoint: str, params: Mapping[str, str]) -> CacheKey:
    """Stable key for an endpoint template and its non-secret parameters."""
    return (endpoint, tuple(sorted(params.items())))


class AdapterRuntime:
    """Rate limit, response cache and call recording shared by every vendor adapter."""

    provider_name: str
    bucket: TokenBucket
    recorder: CallRecorder

    def _init_runtime(
        self,
        provider_name: str,
        *,
        rate_per_min: int,
        recorder: CallRecorder | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.provider_name = provider_name
        self.recorder = recorder if recorder is not None else InMemoryCallRecorder()
        self.bucket = TokenBucket(rate_per_min, monotonic=monotonic, sleep=sleep)
        self._runtime_monotonic = monotonic
        self._cache: dict[CacheKey, dict[str, Any]] = {}
        self._cache_lock = threading.Lock()

    def acquire_token(self) -> float:
        """Block until the rate limit allows one more vendor call."""
        return self.bucket.acquire()

    def cache_get(self, key: CacheKey) -> dict[str, Any] | None:
        with self._cache_lock:
            return self._cache.get(key)

    def cache_put(self, key: CacheKey, body: dict[str, Any]) -> None:
        with self._cache_lock:
            self._cache[key] = body

    def clear_cache(self) -> None:
        with self._cache_lock:
            self._cache.clear()

    def record_call(
        self,
        endpoint: str,
        params: Mapping[str, str],
        status: int | None,
        duration_ms: float,
        *,
        cache_hit: bool,
    ) -> None:
        """Report one call (a cache hit included) to the recorder."""
        self.recorder.record(
            CallRecord(self.provider_name, endpoint, dict(params), status, duration_ms, cache_hit)
        )
