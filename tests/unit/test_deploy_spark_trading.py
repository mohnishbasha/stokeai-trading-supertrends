# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""TS-TRD-074: `make stokeai-deploy-spark TRADING=1` turns on paper trading (ADR-136).

By default it layers deploy/spark/values-trading.yaml, which syncs the paper pair from OpenBao.
With TRADING_SECRET=<name> it uses that existing Secret instead, checked before install.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.unit.test_deploy_spark import _calls as spark_calls
from tests.unit.test_deploy_spark import _run as spark_run
from tests.unit.test_deploy_spark import env as _spark_env_fixture

REPO = Path(__file__).resolve().parents[2]
MAKEFILE = (REPO / "Makefile").read_text()


@pytest.fixture
def spark_env(tmp_path: Path) -> dict[str, str]:
    return _spark_env_fixture.__wrapped__(tmp_path)  # type: ignore[no-any-return,attr-defined]


def _install(env: dict[str, str]) -> str:
    return next(ln for ln in spark_calls(env).splitlines() if "upgrade --install" in ln)


def test_deploy_spark_default_leaves_trading_alone(spark_env: dict[str, str]) -> None:
    r = spark_run(spark_env)
    assert r.returncode == 0, r.stderr
    assert "trading." not in _install(spark_env)
    assert "values-trading.yaml" not in _install(spark_env)


def test_deploy_spark_trading_layers_the_openbao_pair(spark_env: dict[str, str]) -> None:
    r = spark_run(spark_env, TRADING="1")
    assert r.returncode == 0, r.stderr
    # The ExternalSecret creates the Secret during the install, so there is nothing to check first.
    assert "get secret supertrends-paper-trading" not in spark_calls(spark_env)
    install = _install(spark_env)
    assert install.index("values-alpaca.yaml") < install.index("values-trading.yaml")
    assert "trading.existingSecret" not in install


def test_deploy_spark_trading_zero_changes_nothing(spark_env: dict[str, str]) -> None:
    r = spark_run(spark_env, TRADING="0")
    assert r.returncode == 0, r.stderr
    assert "trading." not in _install(spark_env)
    assert "values-trading.yaml" not in _install(spark_env)


def test_deploy_spark_trading_takes_another_secret_name(spark_env: dict[str, str]) -> None:
    r = spark_run(spark_env, TRADING="1", TRADING_SECRET="my-paper-keys")  # noqa: S106 (a Secret name)
    assert r.returncode == 0, r.stderr
    assert "get secret my-paper-keys -o name" in spark_calls(spark_env)
    install = _install(spark_env)
    assert "values-trading.yaml" not in install
    assert "--set trading.enabled=true" in install
    assert "--set trading.existingSecret=my-paper-keys" in install


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ({"TRADING": "yes"}, "TRADING must be 0 or 1"),
        ({"TRADING": "1", "TRADING_SECRET": "Bad_Name"}, "TRADING_SECRET"),
    ],
)
def test_deploy_spark_trading_refuses_unsafe_inputs(
    spark_env: dict[str, str], extra: dict[str, str], message: str
) -> None:
    r = spark_run(spark_env, **extra)
    assert r.returncode == 2
    assert message in r.stderr


def test_deploy_spark_make_target_passes_the_trading_switch() -> None:
    target = re.search(r"^stokeai-deploy-spark:.*##.*\n((?:\t.*\n)+)", MAKEFILE, re.MULTILINE)
    assert target
    assert "TRADING=$(or $(TRADING),0)" in target.group(1)
    assert 'TRADING_SECRET="$(TRADING_SECRET)"' in target.group(1)
