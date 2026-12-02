# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Read-endpoint p95 against a running stack, standard library only (S9-T03, ADR-119).

Used by `scripts/stoke-perf-verify.sh` on the owner's machine. The token comes from the
SUPERTRENDS_API_TOKEN environment variable, never argv. Exit 0 when every p95 is at or under
--budget-ms, 1 otherwise. The timing includes the network path to the URL, which is what a user
sees, so a pass here is stricter than the in-cluster NFR-004.
"""

from __future__ import annotations

import argparse
import math
import os
import sys
import time
import urllib.request

ENDPOINTS = (
    "/api/v1/recommendations/latest",
    "/api/v1/rankings",
    "/api/v1/runs",
    "/api/v1/status",
    "/api/v1/track-record",
    "/api/v1/config/scoring",
)


def p95(samples: list[float]) -> float:
    ordered = sorted(samples)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]


def measure(base: str, path: str, token: str, requests: int, warmup: int) -> float:
    def get() -> float:
        req = urllib.request.Request(base + path)  # noqa: S310 - owner supplied https URL
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        start = time.perf_counter()
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
            resp.read()
        return 1000 * (time.perf_counter() - start)

    for _ in range(warmup):
        get()
    return p95([get() for _ in range(requests)])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--budget-ms", type=float, default=200.0)
    parser.add_argument("--requests", type=int, default=100)
    parser.add_argument("--warmup", type=int, default=5)
    args = parser.parse_args(argv)
    token = os.environ.get("SUPERTRENDS_API_TOKEN", "")
    base = args.url.rstrip("/")
    failed = 0
    for path in ENDPOINTS:
        value = measure(base, path, token, args.requests, args.warmup)
        verdict = "PASS" if value <= args.budget_ms else "FAIL"
        failed += verdict == "FAIL"
        print(f"{verdict} p95 {value:7.1f} ms  {path}")  # noqa: T201
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
