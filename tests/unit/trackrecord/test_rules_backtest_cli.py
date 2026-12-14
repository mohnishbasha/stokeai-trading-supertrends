# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""`supertrends backtest-rules` (S10-T17, ADR-143, TEST_PLAN TS-BKT-994 to TS-BKT-997)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from supertrends.cli.main import app
from supertrends.runs.narrator import DISCLAIMER
from supertrends.trackrecord import backtest_store as store
from supertrends.trackrecord import rules_backtest as rb

ROOT = Path(__file__).resolve().parents[3]
RULES = ROOT / "config" / "backtest_rules.yaml"
SCORING = ROOT / "config" / "scoring.yaml"


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUPERTRENDS_DATABASE_URL", "postgresql://u:p@127.0.0.1:1/none")


def _invoke(*args: str) -> Any:
    return CliRunner().invoke(
        app,
        ["backtest-rules", "--config", str(SCORING), "--rules-config", str(RULES), *args],
    )


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--from", "2026-11-13", "--to", "2026-11-02"], "after --to"),
        (["--from", "nope", "--to", "2026-11-02"], "invalid date"),
        (["--from", "2026-11-02", "--to", "2026-11-03", "--symbols", "A B"], "invalid symbol"),
        (["--from", "2026-11-02", "--to", "2026-11-03", "--variants", "E9X0"], "unknown variant"),
    ],
)
def test_backtest_rules_cli_usage_errors_exit_2(args: list[str], message: str) -> None:
    result = _invoke(*args)
    assert result.exit_code == 2
    assert message in result.output


def test_backtest_rules_cli_missing_rules_config_exits_2(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        app,
        ["backtest-rules", "--from", "2026-11-02", "--to", "2026-11-03",
         "--config", str(SCORING), "--rules-config", str(tmp_path / "x.yaml")],
    )  # fmt: skip
    assert result.exit_code == 2
    assert "not found" in result.output


def test_backtest_rules_cli_fixture_writes_json_markdown_and_csv(tmp_path: Path) -> None:
    out = tmp_path / "cmp.json"
    result = _invoke(
        "--from", "2026-09-01", "--to", "2026-09-30", "--fixture", "--symbols", "FXA,FXI",
        "--variants", "E0X0,E2X2", "--out", str(out), "--trades",
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    assert rb.LABEL in result.output
    assert DISCLAIMER in result.output
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["hypothetical"] is True
    assert doc["disclaimer"] == DISCLAIMER
    assert [v["variant"] for v in doc["variants"]] == ["E0X0", "E2X2"]
    assert doc["signals"] > 0
    assert "trade_list" in doc["variants"][0]
    assert doc["source"].startswith("fixture seed 20261114")
    assert out.with_suffix(".md").read_text(encoding="utf-8").startswith(f"# {rb.LABEL}")
    assert out.with_suffix(".csv").read_text(encoding="utf-8").startswith(f"# {rb.LABEL}")


def test_backtest_rules_cli_database_mode_stores_the_comparison(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: dict[str, Any] = {}
    rules = rb.load_rules_config(RULES)
    results = [rb.VariantResult("E0X0", "E0", "X0", [], {}, rb._metrics([], 0.1))]

    def run(_engine: Any, **kwargs: Any) -> store.BacktestResult:
        seen.update(kwargs)
        return store.BacktestResult(
            "B1",
            "completed",
            date(2026, 11, 2),
            date(2026, 11, 13),
            "sha256:x",
            ["AAA"],
            {"hypothetical": True, "rule_variants": {"signals": 3}},
            rule_results=results,
        )

    monkeypatch.setattr(store, "run_backtest", run)
    result = _invoke(
        "--from", "2026-11-02", "--to", "2026-11-13", "--variants", "e0x0", "--out", str(tmp_path)
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    assert seen["rules"] == rules
    assert seen["variants"] == ["E0X0"]
    doc = json.loads((tmp_path / "backtest-rules.json").read_text(encoding="utf-8"))
    assert (doc["signals"], doc["source"]) == (3, "backtest B1")


def test_backtest_rules_cli_failed_backtest_exits_1(monkeypatch: pytest.MonkeyPatch) -> None:
    def run(_engine: Any, **_kwargs: Any) -> store.BacktestResult:
        return store.BacktestResult(
            "B1", "failed", date(2026, 11, 2), date(2026, 11, 13), "sha256:x", [], {},
            error_detail="LookaheadError: look-ahead",
        )  # fmt: skip

    monkeypatch.setattr(store, "run_backtest", run)
    result = _invoke("--from", "2026-11-02", "--to", "2026-11-13")
    assert result.exit_code == 1
    assert "look-ahead" in result.output
