# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Pick, run and scoring reviews and their guards (ADR-138, TS-REV-010 to TS-REV-022)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from supertrends.review.reviews import (
    MIN_MEASURED_PICKS,
    TUNABLE_BOUNDS,
    RunPick,
    pick_review,
    run_digest,
    run_review,
    scoring_digest,
    scoring_review,
    tunables,
)
from supertrends.scoring.config import load_scoring_config
from supertrends.trackrecord.stats import StatRow
from tests.unit.review.support import PICK_OK, RUN_OK, evidence, gateway

CFG = load_scoring_config(Path("config/scoring.yaml"))


def _pick(**kw: Any) -> RunPick:
    base: dict[str, Any] = {
        "ticker": "AAPL",
        "side": "buy",
        "rank": 1,
        "display_score": 74.0,
        "confidence": 88.7,
        "band": "Buy",
        "regime": "ranging",
        "flags": ("estimated_order_flow",),
    }
    return RunPick(**{**base, **kw})


def _stats(n: int, hit: float = 0.48) -> list[StatRow]:
    return [
        StatRow("buy", 5, None, n, n < 20, hit, 0.3, 0.1, None),
        StatRow("buy", 5, "Strong Buy", n // 2, True, 0.55, 0.9, 0.4, None),
        StatRow("buy", 10, None, n, n < 20, 0.5, 0.5, 0.2, None),
    ]


# ---- pick ----------------------------------------------------------------------------------


def test_unit_review_pick_accepts_grounded_answer() -> None:
    """TS-REV-010: a grounded answer is accepted on the first attempt at temperature 0.2."""
    gw = gateway(PICK_OK)
    result = pick_review(gw.client(), evidence())
    assert result.status == "accepted"
    assert result.body["stance"] == "mixed"
    assert result.body["concerns"] == ["Order flow is estimated, not measured."]
    assert [r["temperature"] for r in gw.requests] == [0.2]
    assert "Evidence:" in gw.requests[0]["messages"][1]["content"]


@pytest.mark.parametrize(
    ("bad", "reason"),
    [
        ({**PICK_OK, "summary": "The price target is 2000 by spring."}, "summary:"),
        ({**PICK_OK, "summary": "This setup is guaranteed to work."}, "summary:"),
        ({**PICK_OK, "stance": "buy it"}, "stance:invalid"),
        ({**PICK_OK, "concerns": ["a.", "b.", "c.", "d."]}, "concerns:shape"),
        ({**PICK_OK, "summary": "Consider leverage here."}, "summary:"),
        ({**PICK_OK, "summary": "See [docs](http://x.test)."}, "summary:"),
    ],
)
def test_unit_review_pick_rejects_ungrounded_or_advice(bad: dict[str, Any], reason: str) -> None:
    """TS-REV-011: invented numbers, banned phrases, advice and markup are rejected twice."""
    gw = gateway(bad)
    result = pick_review(gw.client(), evidence())
    assert result.status == "rejected"
    assert result.body == {}
    assert any(r.startswith(reason) for r in result.reasons), result.reasons
    assert [r["temperature"] for r in gw.requests] == [0.2, 0.0]


def test_unit_review_pick_retries_then_accepts() -> None:
    """TS-REV-012: a rejected first answer is retried at temperature 0.0."""
    gw = gateway("not json", PICK_OK)
    result = pick_review(gw.client(), evidence())
    assert result.status == "accepted"
    assert result.reasons[0].startswith("shape:")


def test_unit_review_pick_gateway_down_is_error_and_bad_evidence_skipped() -> None:
    """TS-REV-013: a dead gateway gives `error`; evidence that cannot render gives `skipped`."""
    assert pick_review(gateway(503).client(), evidence()).status == "error"
    gw = gateway(PICK_OK)
    skipped = pick_review(gw.client(), {"ticker": "not a ticker"})
    assert skipped.status == "skipped"
    assert gw.requests == []


# ---- run -----------------------------------------------------------------------------------


def test_unit_review_run_digest_keeps_engine_values_and_drops_unsafe_labels() -> None:
    """TS-REV-014: the digest carries picks and counts only; odd labels become `unknown`."""
    digest = run_digest(
        "2026-12-10",
        [_pick(), _pick(ticker="bad ticker!"), _pick(ticker="MSFT", side="sell", band="<b>")],
        {"tickers_total": 40, "tickers_scored": 38, "tickers_excluded": 2, "secret": "x"},
    )
    assert [p["ticker"] for p in digest["picks"]] == ["AAPL", "MSFT"]
    assert digest["picks"][1]["band"] == "unknown"
    assert digest["counts"] == {"tickers_total": 40, "tickers_scored": 38, "tickers_excluded": 2}
    assert (digest["buys"], digest["sells"]) == (1, 1)


def test_unit_review_run_accepts_and_skips_empty_run() -> None:
    """TS-REV-015: a grounded run review is accepted; a run without picks is skipped."""
    digest = run_digest("2026-12-10", [_pick()], {"tickers_total": 40})
    gw = gateway(RUN_OK)
    assert run_review(gw.client(), digest).status == "accepted"
    assert "AAPL buy rank 1" in gw.requests[0]["messages"][1]["content"]
    empty = gateway(RUN_OK)
    assert run_review(empty.client(), run_digest("2026-12-10", [], {})).status == "skipped"
    assert empty.requests == []


def test_unit_review_run_rejects_invented_numbers() -> None:
    """TS-REV-016: a number absent from the digest is rejected."""
    digest = run_digest("2026-12-10", [_pick()], {"tickers_total": 40})
    bad = {"summary": "Three of the 7 picks look crowded.", "concerns": []}
    assert run_review(gateway(bad).client(), digest).status == "rejected"


# ---- scoring -------------------------------------------------------------------------------


def test_unit_review_tunables_cover_allow_list_from_config() -> None:
    """TS-REV-017: every allow-listed path reads a number from scoring.yaml."""
    values = tunables(CFG)
    assert set(values) == set(TUNABLE_BOUNDS)
    assert values["thresholds.buy_display_min"] == float(CFG.thresholds.buy_display_min)


def test_unit_review_scoring_skipped_below_minimum_sample() -> None:
    """TS-REV-018: fewer than MIN_MEASURED_PICKS measured picks never reach the model."""
    gw = gateway({"summary": "x", "suggestions": []})
    result = scoring_review(gw.client(), scoring_digest(CFG, _stats(MIN_MEASURED_PICKS - 1)))
    assert result.status == "skipped"
    assert result.reasons == (f"measured:{MIN_MEASURED_PICKS - 1}",)
    assert gw.requests == []


def _scoring(suggestions: list[dict[str, Any]]) -> dict[str, Any]:
    return {"summary": "The overall hit rate is 48.0 at 5 days.", "suggestions": suggestions}


def test_unit_review_scoring_accepts_bounded_suggestion_with_current_value() -> None:
    """TS-REV-019: an allow-listed, in-bounds change is accepted with the current value."""
    current = tunables(CFG)["thresholds.buy_display_min"]
    proposed = current + 3
    item = {
        "path": "thresholds.buy_display_min",
        "suggested": proposed,
        "reason": "The hit rate is 48.0 at 5 days.",
    }
    digest = scoring_digest(CFG, _stats(40))
    result = scoring_review(gateway(_scoring([item])).client(), digest)
    assert result.status == "accepted", result.reasons
    (out,) = result.body["suggestions"]
    assert out == {**item, "current": current}
    assert result.body["measured"] == 40
    assert result.body["scoring_version"] == CFG.scoring.version


@pytest.mark.parametrize(
    ("item", "reason"),
    [
        ({"path": "weights.secret", "suggested": 5}, "path"),
        ({"path": "narrative.model", "suggested": 5}, "path"),
        ({"path": "weights.flow", "suggested": 400}, "bounds"),
        ({"path": "weights.flow", "suggested": float("nan")}, "value"),
        ({"path": "weights.flow", "suggested": True}, "value"),
        ({"path": "selection.max_buys", "suggested": 2.5}, "integer"),
    ],
)
def test_unit_review_scoring_rejects_unlisted_or_out_of_bounds(
    item: dict[str, Any], reason: str
) -> None:
    """TS-REV-020: unknown paths, out-of-range, non-finite and non-integer values are rejected."""
    full = {"reason": "The hit rate is 48.0 at 5 days.", **item}
    result = scoring_review(gateway(_scoring([full])).client(), scoring_digest(CFG, _stats(40)))
    assert result.status == "rejected"
    assert any(r == f"suggestions[0]:{reason}" for r in result.reasons), result.reasons


def test_unit_review_scoring_rejects_unchanged_and_duplicate_paths() -> None:
    """TS-REV-021: a suggestion equal to the current value or a repeated path is rejected."""
    current = tunables(CFG)["weights.flow"]
    same = {"path": "weights.flow", "suggested": current, "reason": "Hit rate 48.0."}
    digest = scoring_digest(CFG, _stats(40))
    assert scoring_review(gateway(_scoring([same])).client(), digest).status == "rejected"
    a = {"path": "weights.flow", "suggested": current + 1, "reason": "Hit rate 48.0."}
    dup = scoring_review(gateway(_scoring([a, a])).client(), digest)
    assert dup.status == "rejected"


def test_unit_review_scoring_digest_uses_five_day_rows_only() -> None:
    """TS-REV-022: the digest reports 5-day rows with hit rates in percent."""
    digest = scoring_digest(CFG, _stats(40))
    assert {r["horizon_days"] for r in digest["track_record"]} == {5}
    assert digest["track_record"][0]["hit_rate_pct"] == 48.0
