# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Properties that hold for every factor on random bundles (TS-SCR-005, TS-SCR-006, TS-SCR-007).

Each example builds a synthetic bundle, takes the snapshot at a session, and runs all factors.
"""

from __future__ import annotations

import math
from datetime import date
from typing import Any

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from supertrends.indicators.registry import Bundle
from supertrends.scoring.factor import FactorResult
from supertrends.scoring.factors import default_registry
from supertrends.scoring.snapshot import compute_snapshot
from tests.unit.indicators.lookahead_support import bundles
from tests.unit.scoring.factor_support import context, load_cfg

CFG = load_cfg()
CTX = context(CFG)
PROPS = settings(
    max_examples=25,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
)


def _snapshot(bundle: Bundle, t: int) -> dict[str, Any]:
    return compute_snapshot(bundle.head(t + 1), CFG, date.fromisoformat(str(bundle.dates[t])))


def _all(snapshot: dict[str, Any]) -> dict[str, FactorResult]:
    return {f.id: f.compute(snapshot, CTX) for f in default_registry()}


@PROPS
@given(bundle=bundles(), where=st.floats(0.0, 1.0))
def test_prop_factors_all_scores_within_minus_100_and_100_for_random_snapshots(
    bundle: Bundle, where: float
) -> None:
    """TS-SCR-005: every factor score is finite and in [-100, 100]."""
    t = 250 + int(where * (len(bundle.dates) - 251))
    results = _all(_snapshot(bundle, t))
    assert len(results) == 12
    for factor_id, res in results.items():
        assert math.isfinite(res.score), factor_id
        assert -100.0 <= res.score <= 100.0, factor_id
        if res.is_missing:
            assert res.score == 0.0, factor_id


@PROPS
@given(bundle=bundles(), where=st.floats(0.0, 1.0))
def test_unit_factor_reasons_one_deterministic_template_per_rule_that_fired(
    bundle: Bundle, where: float
) -> None:
    """TS-SCR-006: reasons are rendered text, deterministic, one per evidence item."""
    t = 250 + int(where * (len(bundle.dates) - 251))
    snapshot = _snapshot(bundle, t)
    first, second = _all(snapshot), _all(snapshot)
    for factor_id, res in first.items():
        assert res.reasons == second[factor_id].reasons, factor_id  # deterministic
        assert len(res.reasons) == len(res.evidence)
        assert res.evidence, factor_id  # every factor explains itself, missing included
        names = [e.name for e in res.evidence]
        assert len(names) == len(set(names)), factor_id
        for reason in res.reasons:
            assert reason.strip(), factor_id
            assert "{" not in reason
            assert "nan" not in reason.lower()
            assert "None" not in reason


@PROPS
@given(bundle=bundles(), where=st.floats(0.0, 1.0))
def test_prop_factors_all_truncation_does_not_change_score_at_t(
    bundle: Bundle, where: float
) -> None:
    """TS-SCR-007: bars after t never change a factor's score or reasons at t."""
    t = 250 + int(where * (len(bundle.dates) - 251))
    as_of = date.fromisoformat(str(bundle.dates[t]))
    truncated = _all(compute_snapshot(bundle.head(t + 1), CFG, as_of))
    full = _all(compute_snapshot(bundle, CFG, as_of))
    for factor_id, res in truncated.items():
        assert res.score == full[factor_id].score, factor_id
        assert res.reasons == full[factor_id].reasons, factor_id
