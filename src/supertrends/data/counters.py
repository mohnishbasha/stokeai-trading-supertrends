# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Persisted monotonic counters (ADR-023, ADR-104).

Run-side counters live in `metric_counters` so they survive short-lived pods; the API's
collector (`supertrends.api.collector`) exposes them. Label values are produced by this code
only, never copied from a request or a ticker.
"""

from __future__ import annotations

from collections.abc import Mapping

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from supertrends.data.models import MetricCounter

__all__ = [
    "PROVIDER_RATE_LIMITED_TOTAL",
    "PROVIDER_REQUESTS_TOTAL",
    "increment_counter",
    "provider_status_label",
]

PROVIDER_REQUESTS_TOTAL = "supertrends_provider_requests_total"
PROVIDER_RATE_LIMITED_TOTAL = "supertrends_provider_rate_limited_total"

_HTTP_CLIENT_ERROR = 400
_HTTP_SERVER_ERROR = 500
_HTTP_TOO_MANY = 429


def provider_status_label(status: int | None, *, cache_hit: bool) -> str:
    """The bounded `status` label for a provider call (ARCHITECTURE 11.1)."""
    if cache_hit:
        return "cache"
    if status is None:
        return "error"
    if status == _HTTP_TOO_MANY:
        return "429"
    if status >= _HTTP_SERVER_ERROR:
        return "5xx"
    if status >= _HTTP_CLIENT_ERROR:
        return "4xx"
    return "2xx"


def increment_counter(
    session: Session, name: str, labels: Mapping[str, str], by: float = 1.0
) -> None:
    """Add `by` to the persisted counter `name{labels}` (ADR-023)."""
    stmt = insert(MetricCounter).values(name=name, labels=dict(labels), value=by)
    session.execute(
        stmt.on_conflict_do_update(
            index_elements=["name", "labels"],
            set_={"value": MetricCounter.value + stmt.excluded.value, "updated_at": sa.func.now()},
        )
    )
