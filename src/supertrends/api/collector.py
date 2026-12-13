# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Run-side metrics for `/metrics`, read from Postgres at scrape time (ADR-023, ADR-104).

The daily run happens in a CronJob or worker pod that Prometheus cannot reliably scrape, so the
run writes `metric_counters` rows and the database already holds everything else. This custom
collector turns both into Prometheus series on the API's registry (ARCHITECTURE 11.1).

At most one set of queries runs per scrape, cached for `ttl` seconds, with a 2 s statement
timeout. A database error yields `supertrends_collector_errors_total` and omits the
database-sourced series; the scrape itself still succeeds. No label carries a ticker, a run id,
or a request value: every label value comes from a fixed set in this module.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from datetime import time as dtime
from zoneinfo import ZoneInfo

import sqlalchemy as sa
import structlog
from prometheus_client.core import CounterMetricFamily, GaugeMetricFamily, Metric
from prometheus_client.registry import Collector
from sqlalchemy import Engine

from supertrends.data.calendar import last_completed_session, session_bounds
from supertrends.data.models import (
    BarDaily,
    MetricCounter,
    Narrative,
    Recommendation,
    Run,
    TickerScore,
)
from supertrends.errors import ConfigError

__all__ = ["RunMetricsCollector"]

log = structlog.get_logger("supertrends.api.collector")

NEW_YORK = ZoneInfo("America/New_York")
BENCHMARK = "SPY"
STATEMENT_TIMEOUT_MS = 2000
SIDES = ("buy", "sell")
EXCLUSION_REASONS = ("stale", "insufficient_history", "inconsistent", "no_data", "unresolved")
OTHER = "other"
RUN_STATES = (
    "queued",
    "ingesting",
    "computing",
    "scoring",
    "selecting",
    "narrating",
    "published",
    "failed",
)
# Counter names exposed from `metric_counters`, with their label names. A row whose name or
# label set is not listed here is ignored, so nothing unbounded can reach /metrics.
_COUNTERS: Mapping[str, tuple[str, str, tuple[str, ...]]] = {
    "supertrends_run_state_total": (
        "supertrends_run_state",
        "Run state transitions entered",
        ("state",),
    ),
    "supertrends_provider_requests_total": (
        "supertrends_provider_requests",
        "Outbound provider calls",
        ("provider", "status"),
    ),
    "supertrends_provider_rate_limited_total": (
        "supertrends_provider_rate_limited",
        "Provider 429 responses",
        ("provider",),
    ),
    "supertrends_narrative_total": (
        "supertrends_narrative",
        "Narrative attempts and outcomes",
        ("source", "result"),
    ),
}


@dataclass
class _Snapshot:
    """One scrape's worth of database-sourced values."""

    counters: list[tuple[str, dict[str, str], float]] = field(default_factory=list)
    run_duration: float | None = None
    scored: int | None = None
    excluded: dict[str, int] = field(default_factory=dict)
    freshness: float = 0.0
    tokens: dict[str, int] = field(default_factory=dict)
    picks: dict[str, int] = field(default_factory=dict)
    fallback_ratio: float | None = None
    last_published: float | None = None
    overdue: int = 0


class RunMetricsCollector(Collector):
    """Prometheus collector for run-side metrics."""

    def __init__(
        self,
        engine: Callable[[], Engine],
        *,
        deadline: str = "19:00",
        ttl: float = 10.0,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._engine = engine
        self._deadline = dtime.fromisoformat(deadline)
        self._ttl = ttl
        self._now = now or (lambda: datetime.now(UTC))
        self._lock = threading.Lock()
        self._cached: _Snapshot | None = None
        self._cached_at = 0.0
        self.errors = 0

    def collect(self) -> Iterable[Metric]:
        snap = self._snapshot()
        errors = CounterMetricFamily(
            "supertrends_collector_errors", "Failed database reads for run metrics"
        )
        errors.add_metric([], float(self.errors))
        yield errors
        if snap is not None:
            yield from _families(snap)

    def _snapshot(self) -> _Snapshot | None:
        with self._lock:
            if self._cached_at and time.monotonic() - self._cached_at < self._ttl:
                return self._cached
            try:
                self._cached = self._read()
            except (sa.exc.SQLAlchemyError, ConfigError, ValueError) as exc:
                self.errors += 1
                self._cached = None
                log.warning("metrics_collector_failed", exc_type=type(exc).__name__)
            self._cached_at = time.monotonic()
            return self._cached

    def _read(self) -> _Snapshot:
        now = self._now()
        snap = _Snapshot()
        with self._engine().connect() as conn:
            conn.execute(sa.text(f"SET LOCAL statement_timeout = {STATEMENT_TIMEOUT_MS}"))
            self._read_counters(conn, snap)
            current = conn.execute(
                sa.select(Run.id, Run.published_at)
                .where(Run.published_at.is_not(None), Run.superseded_by.is_(None))
                .order_by(Run.published_at.desc())
                .limit(1)
            ).first()
            snap.run_duration = _last_duration(conn)
            if current is not None:
                run_id, published_at = current
                snap.last_published = published_at.timestamp() if published_at else None
                _read_latest_run(conn, run_id, snap)
            self._read_calendar(conn, snap, now)
            conn.rollback()
        return snap

    @staticmethod
    def _read_counters(conn: sa.Connection, snap: _Snapshot) -> None:
        rows = conn.execute(
            sa.select(MetricCounter.name, MetricCounter.labels, MetricCounter.value)
        )
        for name, labels, value in rows:
            spec = _COUNTERS.get(name)
            if spec is None or not isinstance(labels, dict):
                continue
            if set(labels) != set(spec[2]):
                continue
            snap.counters.append((name, {k: str(v) for k, v in labels.items()}, float(value)))

    def _read_calendar(self, conn: sa.Connection, snap: _Snapshot, now: datetime) -> None:
        session = last_completed_session(now)
        _, close = session_bounds(session)
        newest = conn.scalar(
            sa.select(sa.func.max(BarDaily.date)).where(BarDaily.symbol == BENCHMARK)
        )
        if newest is None or newest < session:
            snap.freshness = max(0.0, (now - close).total_seconds())
        published = conn.scalar(
            sa.select(sa.func.count())
            .select_from(Run)
            .where(
                Run.trade_date == session,
                Run.published_at.is_not(None),
                Run.superseded_by.is_(None),
            )
        )
        due = datetime.combine(session, self._deadline, tzinfo=NEW_YORK)
        snap.overdue = int(not published and now >= due)


def _last_duration(conn: sa.Connection) -> float | None:
    row = conn.execute(
        sa.select(Run.started_at, Run.finished_at)
        .where(
            Run.state.in_(("published", "failed")),
            Run.started_at.is_not(None),
            Run.finished_at.is_not(None),
        )
        .order_by(Run.finished_at.desc())
        .limit(1)
    ).first()
    if row is None or row[0] is None or row[1] is None:
        return None
    return max(0.0, (row[1] - row[0]).total_seconds())


def _read_latest_run(conn: sa.Connection, run_id: str, snap: _Snapshot) -> None:
    for status, reason, count in conn.execute(
        sa.select(TickerScore.status, TickerScore.exclusion_reason, sa.func.count())
        .where(TickerScore.run_id == run_id)
        .group_by(TickerScore.status, TickerScore.exclusion_reason)
    ):
        if status == "scored":
            snap.scored = (snap.scored or 0) + count
        else:
            key = reason if reason in EXCLUSION_REASONS else OTHER
            snap.excluded[key] = snap.excluded.get(key, 0) + count
    if snap.scored is None:
        snap.scored = 0
    for side, count in conn.execute(
        sa.select(Recommendation.side, sa.func.count())
        .where(Recommendation.run_id == run_id)
        .group_by(Recommendation.side)
    ):
        snap.picks[side] = count
    tokens = conn.execute(
        sa.select(
            sa.func.coalesce(sa.func.max(Narrative.tokens_in), 0),
            sa.func.coalesce(sa.func.max(Narrative.tokens_out), 0),
            # A real fallback is a template narrative stored after an LLM attempt failed: the
            # writer records a rejection reason for every failed attempt. The template provider
            # records none, so a template-only install reports 0 (GD-030).
            sa.func.count().filter(
                Narrative.source == "template",
                sa.func.jsonb_array_length(Narrative.rejection_reasons) > 0,
            ),
            sa.func.count(),
        )
        .join(Recommendation, Recommendation.id == Narrative.recommendation_id)
        .where(Recommendation.run_id == run_id)
    ).one()
    snap.tokens = {"prompt": int(tokens[0] or 0), "completion": int(tokens[1] or 0)}
    total = sum(snap.picks.values())
    snap.fallback_ratio = (tokens[2] / total) if total else 0.0


def _gauge(name: str, doc: str, labels: tuple[str, ...] = ()) -> GaugeMetricFamily:
    return GaugeMetricFamily(name, doc, labels=labels)


def _families(snap: _Snapshot) -> Iterable[Metric]:
    for name, (family, doc, label_names) in _COUNTERS.items():
        counter = CounterMetricFamily(family, doc, labels=label_names)
        for row_name, labels, value in snap.counters:
            if row_name == name:
                counter.add_metric([labels[k] for k in label_names], value)
        yield counter

    if snap.run_duration is not None:
        duration = _gauge("supertrends_run_duration_seconds", "Duration of the latest finished run")
        duration.add_metric([], snap.run_duration)
        yield duration

    if snap.scored is not None:
        scored = _gauge("supertrends_tickers_scored", "Tickers scored in the latest published run")
        scored.add_metric([], float(snap.scored))
        yield scored
        excluded = _gauge(
            "supertrends_tickers_excluded",
            "Tickers excluded from the latest published run",
            ("reason",),
        )
        for reason in (*EXCLUSION_REASONS, OTHER):
            excluded.add_metric([reason], float(snap.excluded.get(reason, 0)))
        yield excluded
        picks = _gauge(
            "supertrends_picks_published", "Picks in the latest published run", ("side",)
        )
        for side in SIDES:
            picks.add_metric([side], float(snap.picks.get(side, 0)))
        yield picks
        tokens = _gauge(
            "supertrends_narrative_tokens",
            "Max per-pick narrative tokens in the latest published run",
            ("kind",),
        )
        for kind in ("prompt", "completion"):
            tokens.add_metric([kind], float(snap.tokens.get(kind, 0)))
        yield tokens
        ratio = _gauge(
            "supertrends_run_narrative_fallback_ratio",
            "Template narratives divided by picks in the latest published run",
        )
        ratio.add_metric([], snap.fallback_ratio or 0.0)
        yield ratio

    if snap.last_published is not None:
        last = _gauge(
            "supertrends_last_published_run_timestamp_seconds",
            "Publication time of the latest current run, Unix seconds",
        )
        last.add_metric([], snap.last_published)
        yield last
    fresh = _gauge(
        "supertrends_data_freshness_seconds",
        "Seconds the stored benchmark bars lag the last completed session (0 when current)",
    )
    fresh.add_metric([], snap.freshness)
    yield fresh
    overdue = _gauge(
        "supertrends_publication_overdue",
        "1 when the last completed session has no published run past the deadline",
    )
    overdue.add_metric([], float(snap.overdue))
    yield overdue
