# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Response models of the advisory model-review API (ADR-138, FR-1529 to FR-1532).

Every payload carries the disclaimer and the advisory notice. Reviews are written after a run is
published and never change a score, pick, rank or order. Scoring suggestions are text for the
owner, who edits config/scoring.yaml by hand in a pull request and bumps scoring.version.
"""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ADVISORY_NOTICE = (
    "Advisory review by a language model. It is written after the picks are published and never "
    "changes scores, picks or orders. It can be wrong."
)
ADOPT_BY_HAND = (
    "Nothing applies these suggestions. To adopt one, edit config/scoring.yaml in a pull "
    "request, bump scoring.version, and let the backtest and track record judge the change."
)

__all__ = [
    "ADOPT_BY_HAND",
    "ADVISORY_NOTICE",
    "PickReview",
    "RunReview",
    "RunReviewsResponse",
    "ScoringReviewResponse",
    "ScoringSuggestion",
    "TickerReviewResponse",
]


class _Out(BaseModel):
    model_config = ConfigDict(populate_by_name=True)


class _Meta(_Out):
    model: str
    prompt_version: str
    created_at: dt.datetime


class PickReview(_Meta):
    """The model's read of one published pick's evidence."""

    recommendation_id: str | None
    symbol: str
    trade_date: dt.date | None
    stance: Literal["supports", "mixed", "questions"] = Field(
        description="Whether the evidence supports the pick, is mixed, or raises questions."
    )
    summary: str
    concerns: list[str]


class RunReview(_Meta):
    """The model's read of a whole run: the picks together and the run counts."""

    summary: str
    concerns: list[str]


class _Envelope(_Out):
    enabled: bool = Field(description="True when the server runs model reviews.")
    advisory: str = ADVISORY_NOTICE
    disclaimer: str


class RunReviewsResponse(_Envelope):
    """The run review and the pick reviews of one run (accepted reviews only)."""

    run_id: str
    run_review: RunReview | None
    pick_reviews: list[PickReview]


class TickerReviewResponse(_Envelope):
    """The latest accepted review of a ticker's most recent reviewed pick."""

    symbol: str
    review: PickReview | None


class ScoringSuggestion(_Out):
    """One suggested change to an allow-listed scoring.yaml value."""

    path: str = Field(description="Dotted path in config/scoring.yaml, e.g. weights.flow.")
    current: float
    suggested: float
    reason: str


class ScoringReviewResponse(_Envelope):
    """The latest accepted suggested scoring changes, for the owner to adopt by hand."""

    adopt: str = ADOPT_BY_HAND
    model: str | None
    created_at: dt.datetime | None
    scoring_version: str | None
    current_scoring_version: str
    measured: int | None = Field(description="Measured picks the suggestions are based on.")
    summary: str | None
    suggestions: list[ScoringSuggestion]
