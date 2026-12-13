# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Chart: opt-in Alpaca paper trading (TS-TRD-070..073, ADR-136).

`trading.enabled` is false by default and in every shipped profile, including staging. When the
owner turns it on, every app pod gets SUPERTRENDS_TRADING_ENABLED plus the paper account rules,
and the paper key pair comes only from an existing Kubernetes Secret named by
`trading.existingSecret`. The values file never holds a key.
"""

from __future__ import annotations

import pytest

from tests.unit.test_chart import REPO, Doc, pod_specs
from tests.unit.test_chart_alternate_secret import helm_with_files
from tests.unit.test_chart_full import CHART, PROFILES, helm, render

ON = ("trading.enabled=true", "trading.existingSecret=supertrends-alpaca-paper")


def _app_containers(docs: list[Doc]) -> list[Doc]:
    return [
        c
        for name, spec in pod_specs(docs)
        if "postgres" not in name
        for c in spec["containers"]
        if any(e["name"] == "SUPERTRENDS_ENV" for e in c.get("env", []))
    ]


def _env(c: Doc) -> dict[str, str | None]:
    return {e["name"]: e.get("value") for e in c.get("env", [])}


def _env_from(c: Doc) -> list[str]:
    return [ref["secretRef"]["name"] for ref in c.get("envFrom", [])]


@pytest.mark.parametrize("profile", PROFILES)
def test_trading_off_by_default_in_every_profile(profile: str | None) -> None:
    """TS-TRD-070: no profile turns paper trading on, and no pod loads a trading Secret."""
    containers = _app_containers(render(profile))
    assert containers
    for c in containers:
        env = _env(c)
        assert env["SUPERTRENDS_TRADING_ENABLED"] == "false"
        assert not any(
            k.startswith("SUPERTRENDS_TRADING_") and k != "SUPERTRENDS_TRADING_ENABLED" for k in env
        )
        assert "supertrends-alpaca-paper" not in _env_from(c)


def test_staging_layers_keep_trading_off() -> None:
    """TS-TRD-071: the staging values (stoke profile plus the spark layers) stay disabled."""
    docs = helm_with_files(
        CHART / "values-stoke.yaml",
        REPO / "deploy" / "spark" / "values.yaml",
        REPO / "deploy" / "spark" / "values-alpaca.yaml",
    )
    for c in _app_containers(docs):
        assert _env(c)["SUPERTRENDS_TRADING_ENABLED"] == "false"


def test_enabled_wires_rules_and_secret_into_every_app_pod() -> None:
    """TS-TRD-072: on, every app pod gets the gate, the rules, and the paper key Secret."""
    containers = _app_containers(render(None, *ON))
    assert containers
    for c in containers:
        env = _env(c)
        assert env["SUPERTRENDS_TRADING_ENABLED"] == "true"
        assert env["SUPERTRENDS_TRADING_SIZING"] == "risk"
        assert env["SUPERTRENDS_TRADING_RISK_PER_TRADE_PCT"] == "0.5"
        assert env["SUPERTRENDS_TRADING_MAX_POSITION_PCT"] == "10"
        assert env["SUPERTRENDS_TRADING_CATASTROPHIC_STOP_ATR"] == "1"
        assert env["SUPERTRENDS_TRADING_MAX_GAP_ATR"] == "1.5"
        assert env["SUPERTRENDS_TRADING_MAX_HOLD_SESSIONS"] == "5"
        assert env["SUPERTRENDS_TRADING_MAX_OPEN_POSITIONS"] == "10"
        assert env["SUPERTRENDS_TRADING_MAX_DAILY_NEW_POSITIONS"] == "3"
        assert env["SUPERTRENDS_TRADING_MAX_DRAWDOWN_PCT"] == "15"
        assert env["SUPERTRENDS_TRADING_ALLOW_SHORT"] == "false"
        assert env["SUPERTRENDS_TRADING_TRAIL_STOP"] == "false"  # TS-TRD-098
        assert "supertrends-alpaca-paper" in _env_from(c)
        # No key and no base URL travel through plain env: the paper host is a code constant.
        assert not any("ALPACA_TRADING" in k or ("BASE_URL" in k and "TRADING" in k) for k in env)


@pytest.mark.parametrize(
    "setting",
    [
        "trading.sizing=yolo",
        "trading.maxDrawdownPct=0",
        "trading.maxHoldSessions=0",
        "trading.riskPerTradePct=9",
        "trading.baseUrl=https://api.alpaca.markets",
        "trading.apiKey=abc",
        "trading.existingSecret=Bad_Name",
        "trading.trailStop=maybe",
    ],
)
def test_trading_values_are_validated(setting: str) -> None:
    """TS-TRD-073: bad rules, a base URL, or an inline key are refused by the values schema."""
    assert helm(None, "trading.enabled=true", setting).returncode != 0
