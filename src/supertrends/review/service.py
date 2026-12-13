# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Run the reviews after publication and store them (ADR-138, FR-1529 to FR-1532).

`Reviewer.on_published` runs after the run is `published` and after paper trading, so nothing it
writes can reach scoring, ranking, selection or an order. It reviews each published pick, then the
run as a whole, then the scoring config when the last scoring review is older than
`SCORING_EVERY`. Every result is appended to `model_reviews`, including rejected ones, so the
owner can see how often the guard refused the model. A failure is logged and never raised.
"""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from supertrends.data.models import ModelReview, Recommendation, Run
from supertrends.review.core import ReviewClient, review_client
from supertrends.review.reviews import (
    ReviewResult,
    RunPick,
    pick_review,
    run_digest,
    run_review,
    scoring_digest,
    scoring_review,
)
from supertrends.scoring.config import ScoringConfig, config_hash
from supertrends.settings import Settings
from supertrends.trackrecord.queries import track_record_picks
from supertrends.trackrecord.stats import compute_stats

__all__ = ["SCORING_EVERY", "Reviewer", "build_reviewer"]

log = logging.getLogger(__name__)
SCORING_EVERY = dt.timedelta(days=7)
TRACK_RECORD_DAYS = 365


def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


@dataclass
class Reviewer:
    """Writes advisory reviews with one client. Never raises into the run."""

    client: ReviewClient
    config: ScoringConfig
    now: Callable[[], dt.datetime] = field(default=_utcnow)

    def on_published(self, engine: Engine, run_id: str, trade_date: dt.date) -> dict[str, int]:
        """Review a published run's picks, the run, and (weekly) the scoring config."""
        counts: dict[str, int] = {}
        try:
            with Session(engine) as s:
                recs = s.scalars(
                    select(Recommendation)
                    .where(Recommendation.run_id == run_id)
                    .order_by(Recommendation.side, Recommendation.rank)
                ).all()
                run = s.get(Run, run_id)
                summary = run.summary if run is not None else {}
                picks = []
                for rec in recs:
                    result = pick_review(self.client, rec.evidence or {})
                    self._add(s, "pick", result, run_id=run_id, rec=rec, trade_date=trade_date)
                    counts[result.status] = counts.get(result.status, 0) + 1
                    picks.append(_run_pick(rec))
                digest = run_digest(trade_date.isoformat(), picks, summary or {})
                result = run_review(self.client, digest)
                self._add(s, "run", result, run_id=run_id, trade_date=trade_date)
                s.commit()
            if self._scoring_due(engine):
                self.review_scoring(engine)
        except Exception:
            log.exception("model review failed; the run stays published")
        return counts

    def review_scoring(self, engine: Engine) -> ReviewResult:
        """Suggested scoring changes from the measured track record (on demand or weekly)."""
        since = (self.now() - dt.timedelta(days=TRACK_RECORD_DAYS)).date()
        picks = track_record_picks(engine, start=since, end=None, side=None, band=None, config=None)
        digest = scoring_digest(self.config, compute_stats(picks))
        result = scoring_review(self.client, digest)
        with Session(engine) as s:
            self._add(s, "scoring", result, config_hash=config_hash(self.config))
            s.commit()
        return result

    def _scoring_due(self, engine: Engine) -> bool:
        with Session(engine) as s:
            last = s.scalar(
                select(ModelReview.created_at)
                .where(ModelReview.kind == "scoring", ModelReview.status != "error")
                .order_by(ModelReview.created_at.desc())
                .limit(1)
            )
        if last is None:
            return True
        if last.tzinfo is None:
            last = last.replace(tzinfo=dt.UTC)
        return self.now() - last >= SCORING_EVERY

    def _add(  # noqa: PLR0913 (keyword-only row fields)
        self,
        s: Session,
        kind: str,
        result: ReviewResult,
        *,
        run_id: str | None = None,
        rec: Recommendation | None = None,
        trade_date: dt.date | None = None,
        config_hash: str | None = None,
    ) -> None:
        s.add(
            ModelReview(
                kind=kind,
                run_id=run_id,
                recommendation_id=rec.id if rec else None,
                symbol=rec.symbol if rec else None,
                trade_date=trade_date,
                config_hash=config_hash,
                status=result.status,
                model=result.model,
                prompt_version=result.prompt_version,
                body=dict(result.body) if result.status == "accepted" else {},
                rejection_reasons=list(result.reasons),
                tokens_in=result.tokens_in,
                tokens_out=result.tokens_out,
                latency_ms=result.latency_ms,
                created_at=self.now(),
            )
        )


def _run_pick(rec: Recommendation) -> RunPick:
    evidence = rec.evidence or {}
    raw_flags = evidence.get("flags")
    flags: list[object] = raw_flags if isinstance(raw_flags, list) else []
    regime = evidence.get("regime")
    return RunPick(
        ticker=rec.symbol,
        side=rec.side,
        rank=rec.rank,
        display_score=float(rec.display_score),
        confidence=float(rec.confidence),
        band=rec.band,
        regime=regime if isinstance(regime, str) else None,
        flags=tuple(f for f in flags if isinstance(f, str)),
    )


def build_reviewer(settings: Settings, config: ScoringConfig) -> Reviewer | None:
    """The reviewer, or None unless SUPERTRENDS_MODEL_REVIEW and an OpenAI-compatible gateway."""
    client = review_client(settings)
    return Reviewer(client=client, config=config) if client is not None else None
