# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Per-client-IP token bucket for write endpoints (ARCHITECTURE 6.1, section 9)."""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable

_MAX_CLIENTS = 4096


class WriteRateLimiter:
    """Allows `rate_per_min` writes per minute per client key (full bucket, even refill).

    `check` never blocks: it returns 0.0 when the call is allowed, else the whole seconds to
    wait before a token is available (the `Retry-After` value).
    """

    def __init__(
        self, rate_per_min: int, *, monotonic: Callable[[], float] = time.monotonic
    ) -> None:
        if rate_per_min <= 0:
            msg = "rate_per_min must be positive"
            raise ValueError(msg)
        self._capacity = float(rate_per_min)
        self._per_second = rate_per_min / 60.0
        self._monotonic = monotonic
        self._buckets: dict[str, tuple[float, float]] = {}  # key -> (tokens, last)
        self._lock = threading.Lock()

    def check(self, key: str) -> float:
        now = self._monotonic()
        with self._lock:
            tokens, last = self._buckets.get(key, (self._capacity, now))
            tokens = min(self._capacity, tokens + (now - last) * self._per_second)
            if tokens >= 1.0:
                self._buckets[key] = (tokens - 1.0, now)
                self._evict()
                return 0.0
            self._buckets[key] = (tokens, now)
            return float(math.ceil((1.0 - tokens) / self._per_second))

    def _evict(self) -> None:
        if len(self._buckets) > _MAX_CLIENTS:  # bound memory: drop the oldest entries
            oldest = sorted(self._buckets, key=lambda k: self._buckets[k][1])
            for key in oldest[: len(self._buckets) - _MAX_CLIENTS]:
                del self._buckets[key]
