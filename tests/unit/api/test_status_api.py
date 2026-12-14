# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""`GET /api/v1/status` (ARCHITECTURE 6.1; TS-CLI-008 relies on it)."""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
from pydantic import SecretStr

from supertrends.api.routes.status import build_status, next_scheduled_run
from supertrends.runs.reads import ProviderCallFacts, StatusFacts
from supertrends.scoring.config import load_scoring_config
from supertrends.settings import Settings
from tests.unit.api.api_support import CONFIG_PATH, NOW, RUN_ID, TRADE_DATE, make_client, run_view

CFG = load_scoring_config(CONFIG_PATH)


def _settings(**kw: Any) -> Settings:
    return Settings(api_token=SecretStr("t"), **kw)


def test_status_endpoint_reports_runs_freshness_and_scoring() -> None:
    client, _ = make_client()
    r = client.get("/api/v1/status")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["latest_run"]["id"] == RUN_ID
    assert body["latest_run"]["state"] == "published"
    assert body["active_run"] is None
    assert body["last_completed_session"] == "2026-11-16"
    assert body["data_freshness"]["latest_bar_date"] == TRADE_DATE.isoformat()
    assert body["data_freshness"]["stale_tickers"] == 1
    assert body["providers"]["market"] == {
        "name": "fixture",
        "status": "ok",
        "last_success_at": None,
        "capabilities": None,
    }
    assert body["llm"]["provider"] == "template"
    assert body["llm"]["status"] == "unconfigured"
    assert body["scoring"]["version"] == CFG.scoring.version
    assert body["license"]["spdx"] == "PolyForm-Noncommercial-1.0.0"
    assert "contract-token" not in r.text


def test_status_needs_no_token_and_leaks_no_secret() -> None:
    settings = _settings(market_provider="massive", massive_api_key=SecretStr("sk-secret-123"))
    facts = StatusFacts(latest_run=None, active_run=None, latest_bar_date=None)
    out = build_status(facts, settings, CFG, NOW).model_dump_json()
    assert "sk-secret-123" not in out


def test_vendor_without_key_is_unconfigured_and_failed_call_is_degraded() -> None:
    facts = StatusFacts(latest_run=None, active_run=None, latest_bar_date=None)
    s = _settings(market_provider="massive")
    assert build_status(facts, s, CFG, NOW).providers.market.status == "unconfigured"
    ok_at = NOW - dt.timedelta(hours=3)
    facts = StatusFacts(
        latest_run=None,
        active_run=None,
        latest_bar_date=None,
        provider_calls={"massive": ProviderCallFacts("503", ok_at)},
    )
    s = _settings(market_provider="massive", massive_api_key=SecretStr("k"))
    market = build_status(facts, s, CFG, NOW).providers.market
    assert market.status == "degraded"
    assert market.last_success_at == ok_at


def test_llm_degraded_when_most_narratives_fell_back() -> None:
    run = run_view(summary={"narrative_llm": 1, "narrative_template": 3})
    facts = StatusFacts(latest_run=run, active_run=None, latest_bar_date=None)
    s = _settings(narrative_provider="openai_compatible", llm_model="m1")
    llm = build_status(facts, s, CFG, NOW).llm
    assert llm.status == "degraded"
    assert llm.template_fallback_last_run == 0.75
    assert llm.model == "m1"
    assert llm.last_success_at == NOW


def test_active_run_is_reported() -> None:
    active = run_view("run-active", state="scoring", published_at=None)
    facts = StatusFacts(latest_run=active, active_run=active, latest_bar_date=None)
    out = build_status(facts, _settings(), CFG, NOW)
    assert out.active_run is not None
    assert out.active_run.state == "scoring"


def test_next_scheduled_run_skips_weekend() -> None:
    friday_evening = dt.datetime(2026, 11, 20, 23, 0, tzinfo=dt.UTC)  # 18:00 New York
    nxt = next_scheduled_run("30 17 * * 1-5", friday_evening)
    assert nxt.date() == dt.date(2026, 11, 23)
    assert (nxt.hour, nxt.minute) == (17, 30)
    monday_noon = dt.datetime(2026, 11, 23, 17, 0, tzinfo=dt.UTC)
    assert next_scheduled_run("30 17 * * 1-5", monday_noon).date() == dt.date(2026, 11, 23)


def test_contract_api_status_returns_version_commit_and_license_notice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TS-API-022: /healthz carries version and commit; /status carries the license notice."""
    monkeypatch.setenv("SUPERTRENDS_VERSION", "9.8.7")
    monkeypatch.setenv("SUPERTRENDS_COMMIT", "abc1234")
    client, _ = make_client()
    health = client.get("/healthz").json()
    assert (health["version"], health["commit"]) == ("9.8.7", "abc1234")
    license_ = client.get("/api/v1/status").json()["license"]
    assert license_["spdx"] == "PolyForm-Noncommercial-1.0.0"
    assert license_["notice"]
    assert license_["source_url"].startswith("https://")


def test_status_reports_the_deploy_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """TS-API-917: /status carries deployed_at from the deploy, or null when none was recorded."""
    monkeypatch.setenv("SUPERTRENDS_DEPLOYED_AT", "2026-12-13T15:04:09Z")
    client, _ = make_client()
    assert client.get("/api/v1/status").json()["deployed_at"] == "2026-12-13T15:04:09Z"
    monkeypatch.delenv("SUPERTRENDS_DEPLOYED_AT")
    assert client.get("/api/v1/status").json()["deployed_at"] is None
