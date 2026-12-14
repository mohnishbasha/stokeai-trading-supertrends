# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""`GET /api/v1/status` (ARCHITECTURE 6.1, S7-T01).

Version, license, the latest and the active run, data freshness, provider and LLM health, the
active scoring config, and the next scheduled run. Health comes from stored facts only (the
`provider_calls` table and the latest run summary): no request reaches a vendor or the LLM, so
the endpoint is cheap, needs no secret, and never returns one. No disclaimer (no pick).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter

from supertrends.api.deps import ClockDep, ScoringConfigDep, SettingsDep, StoreDep
from supertrends.api.schemas import read as m
from supertrends.data.calendar import last_completed_session, session_bounds
from supertrends.runs.dates import CLOSE_GRACE
from supertrends.runs.reads import ProviderCallFacts, StatusFacts
from supertrends.scoring.config import ScoringConfig, config_hash
from supertrends.settings import Settings
from supertrends.version import LICENSE_NOTICE, get_commit, get_deployed_at, get_version, source_url

__all__ = ["build_status", "next_scheduled_run", "router"]

router = APIRouter(tags=["status"])
NEW_YORK = ZoneInfo("America/New_York")
SPDX = "PolyForm-Noncommercial-1.0.0"
DEGRADED_FALLBACK_SHARE = 0.5
_CRON_DOW = {"0": 6, "7": 6, "1": 0, "2": 1, "3": 2, "4": 3, "5": 4, "6": 5}


def _cron_days(field: str) -> set[int]:
    """Python weekdays (Monday 0) named by a cron day-of-week field (`*`, `1-5`, `1,3`)."""
    if field == "*":
        return set(range(7))
    days: set[int] = set()
    for part in field.split(","):
        lo, _, hi = part.partition("-")
        for n in range(int(lo), int(hi or lo) + 1):
            days.add(_CRON_DOW[str(n)])
    return days


def next_scheduled_run(cron: str, now: dt.datetime) -> dt.datetime:
    """The next firing of the daily CronJob (`minute hour * * dow`, America/New_York)."""
    minute, hour, _, _, dow = cron.split()
    days = _cron_days(dow)
    local = now.astimezone(NEW_YORK)
    for offset in range(8):
        day = local.date() + dt.timedelta(days=offset)
        at = dt.datetime.combine(day, dt.time(int(hour), int(minute)), tzinfo=NEW_YORK)
        if day.weekday() in days and at > local:
            return at
    msg = f"cron {cron!r} never fires"  # pragma: no cover - a day-of-week field names a day
    raise ValueError(msg)  # pragma: no cover


def _secret_set(value: Any) -> bool:
    return bool(value.get_secret_value()) if value is not None else False


def _provider(name: str, key_set: bool, calls: Mapping[str, ProviderCallFacts]) -> m.ProviderHealth:
    if name == "fixture":
        return m.ProviderHealth(name=name, status="ok")
    if not key_set:
        return m.ProviderHealth(name=name, status="unconfigured")
    facts = calls.get(name)
    if facts is None:
        return m.ProviderHealth(name=name, status="ok")
    failed = facts.last_status is not None and not facts.last_status.startswith("2")
    return m.ProviderHealth(
        name=name,
        status="degraded" if failed else "ok",
        last_success_at=facts.last_success_at,
    )


def _market_key(settings: Settings) -> bool:
    if settings.market_provider == "massive":
        return _secret_set(settings.massive_api_key)
    return _secret_set(settings.alternate_api_key)


def _fundamentals_key(settings: Settings) -> bool:
    return _secret_set(settings.fundamentals_api_key) or _secret_set(settings.massive_api_key)


def _fallback_share(summary: Mapping[str, Any]) -> float | None:
    llm = summary.get("narrative_llm")
    template = summary.get("narrative_template")
    if not isinstance(llm, int) or not isinstance(template, int) or llm + template == 0:
        return None
    return round(template / (llm + template), 3)


def _llm(settings: Settings, facts: StatusFacts) -> m.LlmHealth:
    run = facts.latest_run
    published = run if run is not None and run.published_at is not None else None
    share = None if published is None else _fallback_share(published.summary)
    used = [
        m.ModelUse(model=u.model, narratives=u.narratives, last_trade_date=u.last_trade_date)
        for u in facts.narrative_models
    ]
    if settings.narrative_provider == "template":
        return m.LlmHealth(
            provider="template",
            model=None,
            status="unconfigured",
            template_fallback_last_run=share,
            models_used=used,
        )
    used_llm = published is not None and (published.summary.get("narrative_llm") or 0) > 0
    return m.LlmHealth(
        provider=settings.narrative_provider,
        model=settings.llm_model,
        status="degraded" if share is not None and share >= DEGRADED_FALLBACK_SHARE else "ok",
        last_success_at=published.published_at if used_llm and published else None,
        template_fallback_last_run=share,
        models_used=used,
    )


def _stale_count(facts: StatusFacts) -> int:
    run = facts.latest_run
    excluded = [] if run is None else run.summary.get("excluded") or []
    return sum(1 for e in excluded if isinstance(e, Mapping) and e.get("reason") == "stale")


def build_status(
    facts: StatusFacts, settings: Settings, cfg: ScoringConfig, now: dt.datetime
) -> m.StatusResponse:
    """Assemble the status payload from stored facts, settings, and the clock."""
    session = last_completed_session(now - CLOSE_GRACE)
    _, close = session_bounds(session)
    latest = facts.latest_run
    active = facts.active_run
    return m.StatusResponse(
        version=get_version(),
        commit=get_commit(),
        deployed_at=get_deployed_at(),
        env=settings.env,
        license=m.LicenseOut(notice=LICENSE_NOTICE, spdx=SPDX, source_url=source_url()),
        demo=settings.demo,
        latest_run=None
        if latest is None
        else m.StatusRun(
            id=latest.id,
            trade_date=latest.trade_date,
            state=latest.state,
            published_at=latest.published_at,
        ),
        active_run=None
        if active is None
        else m.ActiveRun(id=active.id, trade_date=active.trade_date, state=active.state),
        last_completed_session=session,
        data_freshness=m.DataFreshness(
            latest_bar_date=facts.latest_bar_date,
            stale_tickers=_stale_count(facts),
            seconds_since_session_close=max(0, int((now - close).total_seconds())),
        ),
        providers=m.ProvidersOut(
            market=_provider(settings.market_provider, _market_key(settings), facts.provider_calls),
            fundamentals=_provider(
                settings.fundamentals_provider, _fundamentals_key(settings), facts.provider_calls
            ),
        ),
        llm=_llm(settings, facts),
        scoring=m.ScoringRef(version=cfg.scoring.version, hash=config_hash(cfg)),
        next_scheduled_run=next_scheduled_run(settings.run_cron, now),
    )


@router.get("/status", response_model=m.StatusResponse, summary="Version, runs, freshness, health")
def status(
    store: StoreDep, settings: SettingsDep, cfg: ScoringConfigDep, now: ClockDep
) -> m.StatusResponse:
    """Latest and active run, data freshness, provider and LLM health (no secrets, no picks)."""
    return build_status(store.status_facts(), settings, cfg, now)
