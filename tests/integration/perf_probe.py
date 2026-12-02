# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Subprocess probes for NFR-001, NFR-004 and NFR-010 (S9-T03).

Each probe runs in its own process so `ru_maxrss` is the peak resident set of that workload alone
(the API pod ceiling is 512 MiB, a run job 1.5 GiB). It prints one JSON line.

    python -m tests.integration.perf_probe api   # read endpoints over the seeded database
    python -m tests.integration.perf_probe run   # one full daily run of the 200-symbol universe

`SUPERTRENDS_IT_DATABASE_URL` selects the database. Not collected by pytest (no `test_` prefix).
"""

from __future__ import annotations

import json
import math
import os
import resource
import sys
import time
from datetime import UTC, date, datetime
from pathlib import Path

CONFIG = Path(__file__).resolve().parents[2] / "config" / "scoring.yaml"
NOW = datetime(2026, 11, 16, 22, 0, tzinfo=UTC)
END = date(2026, 11, 13)
SEED = 20261114
WARMUP = 5
REQUESTS = 60
TOKEN = "perf-token"  # noqa: S105

ENDPOINTS = (
    "/api/v1/recommendations/latest",
    "/api/v1/recommendations?date=2026-11-06",
    "/api/v1/rankings",
    "/api/v1/rankings?limit=50&offset=50",
    "/api/v1/tickers/T007/analysis",
    "/api/v1/tickers/T007/bars",
    "/api/v1/tickers/T007/bars?tf=1w",
    "/api/v1/runs",
    "/api/v1/status",
    "/api/v1/track-record",
    "/api/v1/config/scoring",
)


def peak_rss_mib() -> float:
    """Peak resident set size of this process in MiB (Linux reports KiB, macOS bytes)."""
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / (1024 * 1024) if sys.platform == "darwin" else peak / 1024


def p95(samples: list[float]) -> float:
    ordered = sorted(samples)
    return ordered[min(len(ordered) - 1, math.ceil(0.95 * len(ordered)) - 1)]


def probe_api(url: str) -> dict[str, object]:
    from fastapi.testclient import TestClient  # noqa: PLC0415

    from supertrends.api import deps  # noqa: PLC0415
    from supertrends.api.app import create_app  # noqa: PLC0415
    from supertrends.data import db  # noqa: PLC0415
    from supertrends.settings import Settings  # noqa: PLC0415

    app = create_app(settings=Settings(api_token=TOKEN, scoring_config=str(CONFIG)))  # type: ignore[arg-type]
    app.state.engine = db.create_db_engine(url=url)
    app.dependency_overrides[deps.get_clock] = lambda: NOW
    client = TestClient(app, base_url="http://localhost")
    latencies: dict[str, float] = {}
    for path in ENDPOINTS:
        for _ in range(WARMUP):
            assert client.get(path).status_code == 200, path
        samples = []
        for _ in range(REQUESTS):
            start = time.perf_counter()
            response = client.get(path)
            samples.append(1000 * (time.perf_counter() - start))
            assert response.status_code == 200, path
        latencies[path] = round(p95(samples), 1)
    return {"p95_ms": latencies, "peak_rss_mib": round(peak_rss_mib(), 1)}


def probe_run(url: str, symbols: int) -> dict[str, object]:
    from supertrends.data import db  # noqa: PLC0415
    from supertrends.data.providers.fixture import (  # noqa: PLC0415
        FixtureFundamentals,
        FixtureProvider,
        FixtureUniverse,
    )
    from supertrends.runs.orchestrator import RunDeps, execute_run  # noqa: PLC0415
    from supertrends.scoring.config import load_scoring_config  # noqa: PLC0415

    universe = FixtureUniverse(seed=SEED, end_date=END, permissive=True)
    names = [f"PF{i:03d}" for i in range(symbols)]
    engine = db.create_db_engine(url=url)
    deps = RunDeps(
        market=FixtureProvider(universe),
        fundamentals=FixtureFundamentals(universe),
        config=load_scoring_config(CONFIG),
        symbols=names,
    )
    start = time.perf_counter()
    outcome = execute_run(engine, deps, trade_date=END)
    elapsed = time.perf_counter() - start
    return {
        "status": outcome.status,
        "error": outcome.error_detail,
        "seconds": round(elapsed, 1),
        "scored": outcome.summary.get("tickers_scored"),
        "symbols": symbols,
        "peak_rss_mib": round(peak_rss_mib(), 1),
    }


def main(argv: list[str]) -> int:
    url = os.environ["SUPERTRENDS_IT_DATABASE_URL"]
    if argv[0] == "api":
        result = probe_api(url)
    elif argv[0] == "run":
        result = probe_run(url, int(argv[1]) if len(argv) > 1 else 200)
    else:
        return 2
    print(json.dumps(result))  # noqa: T201
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
