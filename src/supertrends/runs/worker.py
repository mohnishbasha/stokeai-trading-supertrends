# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""The worker loop that executes queued runs (ADR-020, ADR-075).

The loop only decides when to ask for work. Claiming, locking, and executing a run are the shared
`runs.service.run_next_queued` call, so a manual run and the CronJob use one orchestrator.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from sqlalchemy.exc import SQLAlchemyError

from supertrends.runs.orchestrator import RunOutcome

__all__ = ["run_worker"]

log = logging.getLogger(__name__)


def run_worker(
    next_queued: Callable[[], RunOutcome | None],
    *,
    poll_seconds: float,
    stop: threading.Event,
    beat: Callable[[], None] | None = None,
) -> int:
    """Execute queued runs until `stop` is set; return the number of runs executed.

    A run is followed at once by another poll. An empty queue, a held run lock, or a database
    error waits `poll_seconds` (the wait ends early when `stop` is set). A database error is
    logged by type only and never ends the loop, so the worker outlives a database restart.
    `beat` runs before every poll; the CLI uses it to touch the heartbeat file that
    `supertrends healthcheck --heartbeat` reads.
    """
    executed = 0
    while not stop.is_set():
        if beat is not None:
            beat()
        try:
            outcome = next_queued()
        except SQLAlchemyError as exc:
            log.warning("worker: database error %s, retrying", type(exc).__name__)
            outcome = None
        if outcome is not None:
            executed += 1
            log.info("worker: %s %s", outcome.status, outcome.run_id)
            continue
        stop.wait(poll_seconds)
    return executed
