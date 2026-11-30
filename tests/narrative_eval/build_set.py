# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Regenerate the 30 evidence documents of the narrative evaluation set (S5-T03).

Run `uv run python -m tests.narrative_eval.build_set` after an evidence schema change. Every
document is built by the real pipeline (synthetic bars, snapshot, twelve factors, score card,
`build_evidence`) and is deterministic. The set covers every band, both sides, every flag, and
the three market regimes; `CASES` lists what each document is meant to exercise.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import jsonschema

from supertrends.narrative.evidence import build_evidence
from supertrends.scoring.composite import Band, ScoreCard, score_ticker
from supertrends.scoring.factor import FactorContext, FactorResult, Quality
from supertrends.scoring.factors import default_registry
from supertrends.scoring.regime import classify_regime
from supertrends.scoring.snapshot import compute_snapshot
from supertrends.selection.candidates import SelectionInput
from supertrends.selection.ranking import Pick
from tests.unit.indicators.lookahead_support import make_bundle
from tests.unit.narrative.nar_support import cfg, schema

HERE = Path(__file__).resolve().parent
EVIDENCE_DIR = HERE / "evidence"
N = 420
BUY_BANDS = (Band.STRONG_BUY, Band.BUY, Band.NEUTRAL_UP)
SELL_BANDS = (Band.STRONG_SELL, Band.SELL, Band.NEUTRAL_DOWN)
MARKET = ("risk_on", "neutral", "risk_off")
# (flag variant, documents per band): 6 bands x 5 = 30 documents.
VARIANTS = ("plain", "event_risk", "estimated_order_flow", "data_degraded", "plain_alt")


@dataclasses.dataclass(frozen=True)
class Candidate:
    seed: int
    t: int
    intraday: bool
    sigma: float
    band: Band
    as_of: date
    snapshot: dict[str, Any]
    results: dict[str, FactorResult]
    card: ScoreCard


def _score(
    seed: int, t: int, *, intraday: bool, earnings: int | None, sigma: float = 0.015
) -> Candidate:
    c = cfg()
    b = make_bundle(seed=seed, n=N, sigma=sigma, intraday_from=N - 20 if intraday else None)
    as_of = date.fromisoformat(str(b.dates[t]))
    snapshot = compute_snapshot(b, c, as_of)
    regime = classify_regime(snapshot["daily"]["adx"]["adx"], c)
    ctx = FactorContext(config=c, as_of=as_of, regime=regime, days_to_earnings=earnings)
    results = {f.id: f.compute(snapshot, ctx) for f in default_registry().ordered(c)}
    card = score_ticker(snapshot, results, ctx)
    return Candidate(seed, t, intraday, sigma, card.band, as_of, snapshot, results, card)


def _scan() -> Iterator[Candidate]:
    for sigma in (0.015, 0.025, 0.035):
        for seed in range(1, 120):
            for t in range(260, N, 9):
                yield _score(seed, t, intraday=True, earnings=None, sigma=sigma)


def _evidence(
    cand: Candidate, side: str, idx: int, market: str, data_quality: str
) -> dict[str, Any]:
    st = cand.snapshot["daily"]["supertrend"]["direction"]
    bias = cand.snapshot["ripster"]["bias"]
    entry = SelectionInput(
        ticker=f"EV{idx:02d}",
        card=cand.card,
        st_dir_d=None if st is None else int(st),
        rc_bias=None if bias is None else int(bias),
        bars_since_flip=cand.snapshot["daily"]["bars_since_flip"],
        relative_volume=None,
        avg_dollar_volume_20d=cand.snapshot["daily"]["avg_dollar_volume_20d"],
        data_quality=data_quality,
    )
    pick = Pick(
        rank=1 + idx % 3,
        side="buy" if side == "buy" else "sell",
        ticker=entry.ticker,
        display_score=cand.card.display_score,
        confidence=cand.card.confidence,
        band=cand.card.band,
        days_on_list=1 + idx % 4,
        entry=entry,
    )
    return build_evidence(
        pick,
        snapshot=cand.snapshot,
        results=cand.results,
        config=cfg(),
        trade_date=cand.as_of,
        market_regime=market,
    )


def _variant(cand: Candidate, variant: str) -> Candidate:
    if variant == "event_risk":
        return _score(cand.seed, cand.t, intraday=True, earnings=3, sigma=cand.sigma)
    if variant == "estimated_order_flow":
        out = _score(cand.seed, cand.t, intraday=False, earnings=None, sigma=cand.sigma)
        assert out.card.qualities["flow"] is Quality.DAILY_ESTIMATE
        return out
    return cand


def build() -> list[tuple[str, dict[str, Any]]]:
    by_band: dict[Band, list[Candidate]] = {b: [] for b in Band}
    for cand in _scan():
        if len(by_band[cand.band]) < 2:
            by_band[cand.band].append(cand)
        if all(len(v) >= 2 for v in by_band.values()):
            break
    short = [b.value for b, v in by_band.items() if len(v) < 2]
    if short:
        msg = f"no synthetic series reaches bands {short}"
        raise RuntimeError(msg)
    docs: list[tuple[str, dict[str, Any]]] = []
    idx = 0
    for band in (*BUY_BANDS, *SELL_BANDS):
        side = "buy" if band in BUY_BANDS else "sell"
        for variant in VARIANTS:
            base = by_band[band][1 if variant == "plain_alt" else 0]
            cand = _variant(base, variant)
            quality = "degraded" if variant == "data_degraded" else "ok"
            doc = _evidence(cand, side, idx, MARKET[idx % 3], quality)
            name = f"{idx + 1:02d}_{side}_{Band(doc['band']).name.lower()}_{variant}"
            docs.append((name, doc))
            idx += 1
    return docs


def main() -> None:
    validator = jsonschema.Draft202012Validator(schema())
    EVIDENCE_DIR.mkdir(exist_ok=True)
    for old in EVIDENCE_DIR.glob("*.json"):
        old.unlink()
    for name, doc in build():
        validator.validate(doc)
        (EVIDENCE_DIR / f"{name}.json").write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
        print(name, doc["band"], doc["flags"], doc["market_regime"])  # noqa: T201


if __name__ == "__main__":
    main()
