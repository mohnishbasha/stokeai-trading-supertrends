# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Advisory model-review read endpoints under /api/v1 (ADR-138, FR-1529 to FR-1532).

Read only, open like the other reads, and never call the model. Only accepted reviews are shown;
rejected and failed ones stay in the table for the owner. Nothing here writes scoring.yaml.
"""

from __future__ import annotations

from typing import Annotated, Any

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Path
from sqlalchemy.orm import Session

from supertrends.api.deps import EngineDep, ScoringConfigDep, SettingsDep
from supertrends.api.problems import ProblemError
from supertrends.api.routes.read import ULID_PATTERN, _symbol, reject_unknown_query
from supertrends.api.schemas import reviews as m
from supertrends.data.models import ModelReview, Run
from supertrends.runs.narrator import DISCLAIMER

router = APIRouter(dependencies=[Depends(reject_unknown_query)], tags=["reviews"])


def _accepted(kind: str) -> sa.Select[ModelReview]:
    return (
        sa.select(ModelReview)
        .where(ModelReview.kind == kind, ModelReview.status == "accepted")
        .order_by(ModelReview.created_at.desc(), ModelReview.id.desc())
    )


def _strs(value: Any) -> list[str]:
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _pick(r: ModelReview) -> m.PickReview | None:
    body = r.body or {}
    stance = body.get("stance")
    if r.symbol is None or stance not in {"supports", "mixed", "questions"}:
        return None
    return m.PickReview(
        recommendation_id=r.recommendation_id,
        symbol=r.symbol,
        trade_date=r.trade_date,
        stance=stance,
        summary=str(body.get("summary", "")),
        concerns=_strs(body.get("concerns")),
        model=r.model,
        prompt_version=r.prompt_version,
        created_at=r.created_at,
    )


@router.get(
    "/reviews/runs/{run_id}",
    response_model=m.RunReviewsResponse,
    summary="Advisory model review of a run and its picks",
)
def run_reviews(
    run_id: Annotated[str, Path(pattern=ULID_PATTERN)], engine: EngineDep, settings: SettingsDep
) -> m.RunReviewsResponse:
    """The latest accepted run review and one accepted review per pick (FR-1529, FR-1530)."""
    with Session(engine) as s:
        if s.get(Run, run_id) is None:
            raise ProblemError(404, "not-found", f"Unknown run: {run_id}.")
        run_row = s.scalars(_accepted("run").where(ModelReview.run_id == run_id).limit(1)).first()
        rows = s.scalars(_accepted("pick").where(ModelReview.run_id == run_id)).all()
    seen: set[str] = set()
    picks: list[m.PickReview] = []
    for row in rows:  # newest first: keep the latest review of each pick
        pick = _pick(row)
        key = row.recommendation_id or row.symbol or ""
        if pick is not None and key not in seen:
            seen.add(key)
            picks.append(pick)
    run_review = None
    if run_row is not None:
        body = run_row.body or {}
        run_review = m.RunReview(
            summary=str(body.get("summary", "")),
            concerns=_strs(body.get("concerns")),
            model=run_row.model,
            prompt_version=run_row.prompt_version,
            created_at=run_row.created_at,
        )
    return m.RunReviewsResponse(
        enabled=settings.model_review,
        disclaimer=DISCLAIMER,
        run_id=run_id,
        run_review=run_review,
        pick_reviews=sorted(picks, key=lambda p: p.symbol),
    )


@router.get(
    "/reviews/tickers/{symbol}",
    response_model=m.TickerReviewResponse,
    summary="Latest advisory model review of a ticker's pick",
)
def ticker_review(
    symbol: Annotated[str, Path()], engine: EngineDep, settings: SettingsDep
) -> m.TickerReviewResponse:
    """The newest accepted pick review for the ticker, or null (FR-1529)."""
    sym = _symbol(symbol)
    with Session(engine) as s:
        rows = s.scalars(_accepted("pick").where(ModelReview.symbol == sym).limit(5)).all()
    review = next((p for p in map(_pick, rows) if p is not None), None)
    return m.TickerReviewResponse(
        enabled=settings.model_review, disclaimer=DISCLAIMER, symbol=sym, review=review
    )


@router.get(
    "/reviews/scoring",
    response_model=m.ScoringReviewResponse,
    summary="Advisory scoring.yaml suggestions for the owner to adopt by hand",
)
def scoring_review(
    engine: EngineDep, settings: SettingsDep, cfg: ScoringConfigDep
) -> m.ScoringReviewResponse:
    """The newest accepted scoring review. Nothing applies it (FR-1531, FR-1532)."""
    with Session(engine) as s:
        row = s.scalars(_accepted("scoring").limit(1)).first()
    body: dict[str, Any] = (row.body or {}) if row is not None else {}
    suggestions = []
    for item in body.get("suggestions", []) if isinstance(body.get("suggestions"), list) else []:
        try:
            suggestions.append(m.ScoringSuggestion.model_validate(item))
        except ValueError:
            continue
    measured = body.get("measured")
    version = body.get("scoring_version")
    return m.ScoringReviewResponse(
        enabled=settings.model_review,
        disclaimer=DISCLAIMER,
        model=row.model if row is not None else None,
        created_at=row.created_at if row is not None else None,
        scoring_version=str(version) if version is not None else None,
        current_scoring_version=str(cfg.scoring.version),
        measured=measured if isinstance(measured, int) else None,
        summary=str(body["summary"]) if "summary" in body else None,
        suggestions=suggestions,
    )
