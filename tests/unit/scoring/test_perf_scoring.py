# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""NFR-001 compute budget: indicators plus scoring for 200 tickers x 3 years (TS-OPS-021).

TS-IND-094 times the indicator engine alone; this adds the snapshot document, the 12 factors, the
composite and the candidate rules. One process on one core is stricter than the 2-core budget.
"""

from __future__ import annotations

import time
from datetime import date
from pathlib import Path

import numpy as np

from supertrends.runs import pipeline
from supertrends.scoring.config import load_scoring_config
from supertrends.scoring.factor import FactorContext
from supertrends.scoring.factors import default_registry
from supertrends.scoring.snapshot import compute_snapshot
from supertrends.scoring.weights import NoScorableFactorsError
from tests.unit.indicators.lookahead_support import make_bundle

ROOT = Path(__file__).resolve().parents[3]
TICKERS = 200
SESSIONS = 756  # 3 years of daily bars
BUDGET_SECONDS = 60.0


def test_unit_perf_full_scoring_200_tickers_under_60s_2_cores() -> None:
    """TS-OPS-021: snapshot, factors, composite and candidate rules for 200 tickers x 756 bars."""
    cfg = load_scoring_config(ROOT / "config" / "scoring.yaml")
    factors = default_registry().ordered(cfg)
    bundles = [make_bundle(2000 + i, SESSIONS, intraday_from=SESSIONS - 30) for i in range(TICKERS)]
    as_of = date.fromisoformat(str(np.datetime_as_string(bundles[0].dates[-1], unit="D")))
    base = FactorContext(config=cfg, as_of=as_of, market_regime="neutral")
    scored = 0
    start = time.perf_counter()
    for bundle in bundles:
        day = date.fromisoformat(str(np.datetime_as_string(bundle.dates[-1], unit="D")))
        snapshot = compute_snapshot(bundle, cfg, day)
        context = pipeline.context_for(
            base, snapshot, cfg, fundamentals=None, days_to_earnings=None
        )
        try:
            pipeline.score_one(f"T{scored}", snapshot, factors, context, "ok")
            scored += 1
        except NoScorableFactorsError:
            continue
    elapsed = time.perf_counter() - start
    print(  # noqa: T201
        f"TS-OPS-021 benchmark: {TICKERS} tickers x {SESSIONS} bars, {scored} scored, "
        f"{elapsed:.2f} s ({1000 * elapsed / TICKERS:.1f} ms per ticker)"
    )
    assert scored > TICKERS // 2
    assert elapsed < BUDGET_SECONDS
