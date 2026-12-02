# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Performance NFRs against real Postgres, one process per measurement (S9-T03).

NFR-004: p95 of every read endpoint under 200 ms with 200 tickers and 1 year (252 sessions) of
stored runs (TS-API-029). NFR-010: peak RSS of the API under 512 MiB while serving them, and of a
run job under 1.5 GiB (TS-OPS-027). NFR-001: a full daily run for 200 symbols under 10 minutes on
the fixture provider, which has no vendor rate-limit waits (TS-OPS-028 local half). The Stoke
cluster half is owner-only (ADR-119, `docs/PERFORMANCE.md`).

Runs only when SUPERTRENDS_IT_DATABASE_URL is set. Measured untraced: skipped under coverage.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from alembic import command
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from supertrends.data import db
from supertrends.runs.repo import ensure_config_version
from supertrends.scoring.config import FACTOR_IDS, load_scoring_config
from tests.integration.perf_probe import END, ENDPOINTS, peak_rss_mib

URL = os.environ.get("SUPERTRENDS_IT_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="set SUPERTRENDS_IT_DATABASE_URL to run")

ROOT = Path(__file__).resolve().parents[2]
TICKERS = 200
RUNS = 252  # one year of sessions
BARS = 252
P95_BUDGET_MS = 200.0
API_RSS_MIB = 512.0
RUN_RSS_MIB = 1536.0
RUN_BUDGET_SECONDS = 600.0


def _traced() -> bool:
    import coverage  # noqa: PLC0415

    return coverage.Coverage.current() is not None or sys.gettrace() is not None


def _downgrade(engine: Engine) -> None:
    config = db.alembic_config()
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "base")


@pytest.fixture
def engine() -> Iterator[Engine]:
    if _traced():
        pytest.skip("performance budgets are measured untraced (integration-tests job)")
    eng = db.create_db_engine(url=URL)
    _downgrade(eng)
    db.migrate(eng)
    yield eng
    _downgrade(eng)
    eng.dispose()


def _probe(*args: str) -> dict[str, Any]:
    done = subprocess.run(
        [sys.executable, "-m", "tests.integration.perf_probe", *args],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT)},
        capture_output=True,
        text=True,
        timeout=3000,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    result: dict[str, Any] = json.loads(done.stdout.strip().splitlines()[-1])
    return result


SEED_SQL = """
INSERT INTO tickers (symbol, name)
SELECT 'T' || lpad(i::text, 3, '0'), 'Ticker ' || i FROM generate_series(0, :tickers - 1) i;
INSERT INTO watchlists (name, is_default) VALUES ('default', true);
INSERT INTO watchlist_items (watchlist_id, symbol, source)
SELECT (SELECT id FROM watchlists LIMIT 1), 'T' || lpad(i::text, 3, '0'), 'seed'
FROM generate_series(0, :tickers - 1) i;
INSERT INTO runs (id, trade_date, state, trigger, config_hash, code_version, market_regime,
                  published_at, summary)
SELECT lpad(i::text, 26, '0'),
       (CAST(:end AS date) - (i / 5) * 7 - (i % 5)),
       'published', 'schedule', :hash, 'perf', 'risk_on',
       (CAST(:end AS date) - (i / 5) * 7 - (i % 5))::timestamp + interval '22 hours',
       jsonb_build_object('tickers_total', :tickers, 'tickers_scored', :tickers - 10,
                          'tickers_excluded', 10, 'excluded', '[]'::jsonb, 'duration_seconds', 90.0,
                          'also_qualified', '[]'::jsonb, 'buys', '[]'::jsonb, 'sells', '[]'::jsonb,
                          'narrative_llm', 0, 'narrative_template', 10)
FROM generate_series(0, :runs - 1) i;
INSERT INTO ticker_scores (run_id, symbol, status, data_quality, composite, display_score, band,
                           confidence, regime, st_dir_d, st_dir_w, bars_since_flip, st_line,
                           buy_threshold, sell_threshold, candidate, rank_overall, weights)
SELECT lpad(r::text, 26, '0'), 'T' || lpad(t::text, 3, '0'), 'scored', 'ok', 50.0,
       (100.0 - t * 0.4)::numeric(4, 1), CASE WHEN t < 5 THEN 'Buy' ELSE 'Hold' END, 70.0,
       'trending', 1, 1, 3, 100.0, 65, 30,
       CASE WHEN t < 5 THEN 'buy' WHEN t >= :tickers - 5 THEN 'sell' END, t + 1,
       CAST(:weights AS jsonb)
FROM generate_series(0, :runs - 1) r, generate_series(0, :tickers - 1) t;
INSERT INTO factor_scores (run_id, symbol, factor_id, score, weight, contribution, quality,
                           evidence)
SELECT lpad(r::text, 26, '0'), 'T' || lpad(t::text, 3, '0'), f, 50.0, 8.5, 4.0, 'ok',
       jsonb_build_object('items', jsonb_build_array(jsonb_build_object(
           'name', 'x', 'value', 1.5, 'unit', 'pts', 'reason', f || ' reason')))
FROM generate_series(0, :runs - 1) r, generate_series(0, :tickers - 1) t,
     unnest(CAST(:factors AS text[])) f;
INSERT INTO indicator_snapshots (run_id, symbol, values)
SELECT lpad(r::text, 26, '0'), 'T' || lpad(t::text, 3, '0'), CAST(:snapshot AS jsonb)
FROM generate_series(0, :runs - 1) r, generate_series(0, :tickers - 1) t;
INSERT INTO recommendations (id, run_id, symbol, trade_date, side, rank, display_score, confidence,
                             band, evidence, entry_price, entry_date)
SELECT lpad((r * 1000 + t + 1)::text, 26, '0'), lpad(r::text, 26, '0'),
       'T' || lpad(t::text, 3, '0'),
       (CAST(:end AS date) - (r / 5) * 7 - (r % 5)),
       CASE WHEN t < 5 THEN 'buy' ELSE 'sell' END, (t % 5) + 1, 80.0, 70.0,
       CASE WHEN t < 5 THEN 'Buy' ELSE 'Sell' END, CAST(:evidence AS jsonb), 100.0,
       (CAST(:end AS date) - (r / 5) * 7 - (r % 5)) + 1
FROM generate_series(0, :runs - 1) r, generate_series(0, 9) t;
INSERT INTO narratives (recommendation_id, text, source, prompt_version)
SELECT id, 'Template narrative for ' || symbol || '.', 'template', 't1' FROM recommendations;
INSERT INTO outcomes (recommendation_id, horizon_days, exit_date, pick_return, benchmark_return,
                      excess_return)
SELECT id, h, trade_date + h, 0.01, 0.005, 0.005 FROM recommendations, unnest(ARRAY[1, 5]) h;
INSERT INTO bars_daily (symbol, date, open, high, low, close, volume, provider)
SELECT 'T' || lpad(t::text, 3, '0'), CAST(:end AS date) - d, 100 + d * 0.1,
       102 + d * 0.1, 98 + d * 0.1, 101 + d * 0.1, 1000000 + d, 'perf'
FROM generate_series(0, :tickers - 1) t, generate_series(0, :bars - 1) d;
"""


def _seed(engine: Engine) -> None:
    from datetime import date  # noqa: PLC0415

    from supertrends.scoring.snapshot import compute_snapshot  # noqa: PLC0415
    from tests.unit.indicators.lookahead_support import make_bundle  # noqa: PLC0415

    cfg = load_scoring_config(ROOT / "config" / "scoring.yaml")
    with Session(engine) as session, session.begin():
        digest = ensure_config_version(session, cfg)
    snapshot = compute_snapshot(make_bundle(1, 800, intraday_from=770), cfg, date(2026, 11, 13))
    evidence = {
        "supertrend": {"dir_d": 1, "dir_w": 1, "bars_since_flip": 3, "line": 212.4},
        "regime": "trending",
        "flags": [],
        "invalidation": {"level": 212.4, "rule": "close below the line"},
        "factors": [{"id": f, "contribution": 4.0} for f in FACTOR_IDS],
    }
    params = {
        "tickers": TICKERS,
        "runs": RUNS,
        "bars": BARS,
        "end": END,
        "hash": digest,
        "weights": json.dumps({f: {"base": 8.0, "final": 8.5} for f in FACTOR_IDS}),
        "factors": list(FACTOR_IDS),
        "snapshot": json.dumps(snapshot),
        "evidence": json.dumps(evidence),
    }
    with engine.begin() as conn:
        for statement in filter(None, (s.strip() for s in SEED_SQL.split(";\n"))):
            conn.execute(sa.text(statement), params)


_API_RESULT: dict[str, Any] = {}


@pytest.fixture
def api_probe(request: pytest.FixtureRequest) -> dict[str, Any]:
    """Seed and probe once; both API tests read the same measurement (saves a minute of CI)."""
    if not _API_RESULT:
        engine = request.getfixturevalue("engine")
        _seed(engine)
        _API_RESULT.update(_probe("api"))
        print(f"NFR-004/NFR-010 API probe: {json.dumps(_API_RESULT)}")  # noqa: T201
    return dict(_API_RESULT)


def test_it_perf_api_read_endpoints_p95_under_200ms_200_tickers_1_year_runs(
    api_probe: dict[str, Any],
) -> None:
    """TS-API-029: NFR-004 over 252 published runs of 200 tickers (ASGI in process, no network)."""
    assert set(api_probe["p95_ms"]) == set(ENDPOINTS)
    slow = {path: ms for path, ms in api_probe["p95_ms"].items() if ms >= P95_BUDGET_MS}
    assert slow == {}


def test_it_perf_api_peak_rss_under_512_mib_while_serving_every_read_endpoint(
    api_probe: dict[str, Any],
) -> None:
    """TS-OPS-027 (API half): NFR-010 ceiling for the API pod."""
    assert 0 < api_probe["peak_rss_mib"] < API_RSS_MIB


def test_it_perf_full_daily_run_200_symbols_under_10_minutes_and_1_5_gib(engine: Engine) -> None:
    """TS-OPS-021/028 (local half) and TS-OPS-027 (run job half): NFR-001 and NFR-010."""
    result = _probe("run", str(TICKERS))
    print(f"NFR-001/NFR-010 run probe: {json.dumps(result)}")  # noqa: T201
    assert result["status"] == "published", result["error"]
    assert result["seconds"] < RUN_BUDGET_SECONDS
    assert 0 < result["peak_rss_mib"] < RUN_RSS_MIB


def test_it_perf_probe_reports_its_own_peak_rss() -> None:
    """The RSS helper reads this process: positive and below a loose bound."""
    assert 10 < peak_rss_mib() < 8192
