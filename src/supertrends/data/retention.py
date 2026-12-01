# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Data retention (PRD FR-910, ARCHITECTURE ADR-031 and ADR-105).

Deletes `bars_intraday` older than 90 days and `provider_calls` older than 30 days. Daily bars,
recommendations, factor scores, narratives, outcomes, and config versions are never touched.

Evidence window: a recommendation for symbol S on trade date D references the 5-minute bars of
S that the flow factor read, which are the bars of the 10 regular sessions ending at D (PRD
FR-218). Those bars are kept whatever their age. The window is symbol-scoped and covers every
recommendation ever published, not only the recent ones, so a pick stays reproducible.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

import sqlalchemy as sa
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from supertrends.data import calendar
from supertrends.data.models import BarIntraday, ProviderCall, Recommendation

__all__ = [
    "FLOW_SESSIONS",
    "INTRADAY_RETENTION_DAYS",
    "PROVIDER_CALL_RETENTION_DAYS",
    "PruneResult",
    "evidence_window",
    "prune",
    "prune_session",
]

log = logging.getLogger(__name__)

INTRADAY_RETENTION_DAYS = 90
PROVIDER_CALL_RETENTION_DAYS = 30
FLOW_SESSIONS = 10
_LOOKBACK_DAYS = 30  # calendar days that always contain 10 sessions


@dataclass(frozen=True)
class PruneResult:
    """Rows deleted (or, for a dry run, that would be deleted) per table."""

    bars_intraday: int
    provider_calls: int


def evidence_window(trade_date: date) -> tuple[datetime, datetime]:
    """Half-open UTC interval [start, end) of the 10 sessions ending at `trade_date`."""
    sessions = calendar.sessions_between(trade_date - timedelta(days=_LOOKBACK_DAYS), trade_date)
    if sessions:
        start = calendar.session_bounds(sessions[-FLOW_SESSIONS:][0])[0]
    else:  # not reachable for a real trade date; stay conservative
        start = datetime.combine(trade_date - timedelta(days=_LOOKBACK_DAYS), time.min, tzinfo=UTC)
    end = datetime.combine(trade_date + timedelta(days=1), time.min, tzinfo=UTC)
    return start, end


def _utcnow() -> datetime:
    return datetime.now(UTC)


def prune_session(
    session: Session, *, now: datetime | None = None, dry_run: bool = False
) -> PruneResult:
    """Apply retention inside `session` (the caller commits)."""
    moment = now or _utcnow()
    intraday_cutoff = moment - timedelta(days=INTRADAY_RETENTION_DAYS)
    calls_cutoff = moment - timedelta(days=PROVIDER_CALL_RETENTION_DAYS)

    session.execute(
        sa.text(
            "CREATE TEMP TABLE IF NOT EXISTS _evidence_windows "
            "(symbol text NOT NULL, lo timestamptz NOT NULL, hi timestamptz NOT NULL) "
            "ON COMMIT DROP"
        )
    )
    session.execute(sa.text("DELETE FROM _evidence_windows"))
    picks = session.execute(
        sa.select(Recommendation.symbol, Recommendation.trade_date).distinct()
    ).all()
    rows = []
    for symbol, trade_date in picks:
        lo, hi = evidence_window(trade_date)
        rows.append({"symbol": symbol, "lo": lo, "hi": hi})
    if rows:
        session.execute(
            sa.text("INSERT INTO _evidence_windows (symbol, lo, hi) VALUES (:symbol, :lo, :hi)"),
            rows,
        )

    protected = sa.text(
        "NOT EXISTS (SELECT 1 FROM _evidence_windows w WHERE w.symbol = bars_intraday.symbol "
        "AND bars_intraday.ts >= w.lo AND bars_intraday.ts < w.hi)"
    )
    old_bars = sa.and_(BarIntraday.ts < intraday_cutoff, protected)
    old_calls = ProviderCall.ts < calls_cutoff
    if dry_run:
        bars = session.scalar(sa.select(sa.func.count()).select_from(BarIntraday).where(old_bars))
        calls = session.scalar(
            sa.select(sa.func.count()).select_from(ProviderCall).where(old_calls)
        )
    else:
        bars = session.execute(sa.delete(BarIntraday).where(old_bars)).rowcount  # type: ignore[attr-defined]
        calls = session.execute(sa.delete(ProviderCall).where(old_calls)).rowcount  # type: ignore[attr-defined]
    return PruneResult(bars_intraday=int(bars or 0), provider_calls=int(calls or 0))


def prune(engine: Engine, *, now: datetime | None = None, dry_run: bool = False) -> PruneResult:
    """Apply retention in one transaction and log `retention_pruned`."""
    with Session(engine) as session, session.begin():
        result = prune_session(session, now=now, dry_run=dry_run)
    log.info(
        "retention_pruned bars_intraday=%d provider_calls=%d dry_run=%s",
        result.bars_intraday,
        result.provider_calls,
        dry_run,
    )
    return result
