# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Non-blocking token bucket for write endpoints (ARCHITECTURE section 9, FR-805, TS-SEC-033)."""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable


class WriteRateLimiter:
    """Allows `rate_per_min` write attempts per minute: a full bucket, refilled evenly.

    `try_acquire` never blocks. It returns 0 when a token was taken, else the whole seconds
    the caller should wait (the `Retry-After` value). One process-wide bucket: Super Trends has
    a single owner, and failed authentication attempts count too, which bounds token guessing.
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
        self._tokens = self._capacity
        self._last = monotonic()
        self._lock = threading.Lock()

    def try_acquire(self) -> int:
        with self._lock:
            now = self._monotonic()
            self._tokens = min(self._capacity, self._tokens + (now - self._last) * self._per_second)
            self._last = now
            if self._tokens >= 1.0:
                self._tokens -= 1.0
                return 0
            return max(1, math.ceil((1.0 - self._tokens) / self._per_second))
