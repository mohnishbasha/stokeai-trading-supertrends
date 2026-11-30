# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Backtest artifacts and the CLI (S6-T03, TS-BKT-008, 009, 011, 013, 014, TS-CLI-012).

The database run is covered in tests/integration/test_backtest.py.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from supertrends.cli.main import app
from supertrends.runs.narrator import DISCLAIMER
from supertrends.trackrecord import backtest as bt
from supertrends.trackrecord import backtest_store as store
from supertrends.trackrecord.returns import ForwardReturn
from supertrends.trackrecord.stats import compute_stats

TRADE = date(2026, 11, 2)
ENTRY = date(2026, 11, 3)


def _row(side: str = "buy", rank: int = 1, excess: float = 0.02) -> bt.BacktestPickRow:
    outcome = ForwardReturn(1, ENTRY, 0.03, 0.03 - excess, excess, 1.0)
    return bt.BacktestPickRow(
        TRADE, side, rank, "AAA", Decimal("81.5"), 0.7, "strong", {"k": 1}, ENTRY, 100.0,
        {1: outcome},
    )  # fmt: skip


def _result(state: str = "completed", error: str | None = None) -> store.BacktestResult:
    picks = [_row(), _row("buy", 2, -0.01), _row("sell", 1, -0.02)]
    stats = compute_stats(store.pick_records("B1", "sha256:x", picks), small_sample_n=2)
    return store.BacktestResult(
        "B1",
        state,
        TRADE,
        date(2026, 11, 13),
        "sha256:x",
        ["AAA", "BBB"],
        {"hypothetical": True},
        picks,
        [bt.EquityRow(ENTRY, 101.0, 100.5), bt.EquityRow(date(2026, 11, 4), 102.0, 100.0)],
        stats,
        error,
    )


def test_unit_backtest_json_report_is_labelled_hypothetical_with_disclaimer() -> None:
    doc = store.report_document(_result())
    assert doc["hypothetical"] is True
    assert doc["label"] == "Backtest (hypothetical)"
    assert doc["disclaimer"] == DISCLAIMER
    assert doc["config_hash"] == "sha256:x"
    assert len(doc["picks"]) == 3
    assert doc["picks"][0]["outcomes"]["1"]["excess_return"] == pytest.approx(0.02)
    assert doc["equity_curve"][1] == {"date": "2026-11-04", "strategy": 102.0, "benchmark": 100.0}
    assert any(s["side"] == "buy" and s["n"] == 2 for s in doc["stats"])


def test_unit_backtest_markdown_report_has_label_disclaimer_and_stats_table() -> None:
    text = store.render_markdown(_result())
    assert text.startswith("# Backtest (hypothetical)")
    assert DISCLAIMER in text
    assert "| buy | 1d | 2 |" in text
    assert "strategy 102.00, SPY 100.00" in text
    assert "Failed" not in text
    assert "Failed: boom" in store.render_markdown(_result("failed", "boom"))


def test_unit_backtest_markdown_without_curve_omits_the_section() -> None:
    result = _result()
    bare = store.BacktestResult(**{**result.__dict__, "equity_curve": []})
    assert "Equity curve" not in store.render_markdown(bare)


def test_unit_backtest_write_report_writes_json_and_markdown_to_file_dir_or_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _result()
    json_path, md_path = store.write_report(result, tmp_path / "sub" / "bt.json")
    assert json.loads(json_path.read_text())["hypothetical"] is True
    assert md_path == tmp_path / "sub" / "bt.md"
    assert md_path.read_text().startswith("# Backtest (hypothetical)")
    in_dir, _ = store.write_report(result, tmp_path)
    assert in_dir == tmp_path / "backtest-B1.json"
    monkeypatch.chdir(tmp_path)
    default, _ = store.write_report(result, None)
    assert default == Path("backtest-B1.json")
    assert default.exists()


def test_unit_backtest_statistics_come_from_the_live_stats_functions() -> None:
    """TS-BKT-014: pick_records feeds trackrecord.stats.compute_stats; nothing is recomputed."""
    records = store.pick_records("B1", "sha256:x", [_row(), _row("buy", 2, -0.01)])
    assert records[0].recommendation_id == "B1:2026-11-02:buy:1"
    assert records[0].outcomes[1].excess_return == 0.02
    (overall,) = [r for r in compute_stats(records, small_sample_n=2) if r.side == "buy"
                  and r.horizon_days == 1 and r.band is None]  # fmt: skip
    assert overall.n == 2
    assert overall.mean_excess_pct == pytest.approx(0.5)
    assert overall.hit_rate == pytest.approx(0.5)


def test_unit_backtest_non_trading_dates_are_skipped_and_empty_ranges_rejected() -> None:
    """TS-BKT-013: weekends and the Thanksgiving closure are not replayed."""
    got = store._validate(date(2026, 11, 20), date(2026, 11, 30))
    assert date(2026, 11, 26) not in got
    assert all(d.weekday() < 5 for d in got)
    assert got[0] == date(2026, 11, 20)
    with pytest.raises(store.BacktestUsageError, match="no trading session"):
        store._validate(date(2026, 11, 21), date(2026, 11, 22))
    with pytest.raises(store.BacktestUsageError, match="after --to"):
        store._validate(date(2026, 11, 13), date(2026, 11, 2))


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUPERTRENDS_DATABASE_URL", "postgresql://u:p@127.0.0.1:1/none")


def test_unit_backtest_cli_from_after_to_is_a_usage_error() -> None:
    """TS-BKT-011."""
    result = CliRunner().invoke(app, ["backtest", "--from", "2026-11-13", "--to", "2026-11-02"])
    assert result.exit_code == 2
    assert "after --to" in result.output


@pytest.mark.parametrize(
    "args",
    [
        ["--from", "nope", "--to", "2026-11-02"],
        ["--from", "2026-11-02", "--to", "2026-11-03", "--symbols", "A B"],
    ],
)
def test_unit_backtest_cli_invalid_date_or_symbol_exits_2(args: list[str]) -> None:
    assert CliRunner().invoke(app, ["backtest", *args]).exit_code == 2


def test_unit_backtest_cli_missing_config_exits_2(tmp_path: Path) -> None:
    args = [
        "backtest",
        "--from",
        "2026-11-02",
        "--to",
        "2026-11-03",
        "--config",
        str(tmp_path / "x"),
    ]
    assert CliRunner().invoke(app, args).exit_code == 2


def _fake_run(monkeypatch: pytest.MonkeyPatch, state: str) -> dict[str, Any]:
    seen: dict[str, Any] = {}
    result = _result(state, None if state == "completed" else "LookaheadError: look-ahead")

    def run(_engine: Any, **kwargs: Any) -> store.BacktestResult:
        seen.update(kwargs)
        return result

    monkeypatch.setattr(store, "run_backtest", run)
    return seen


def test_unit_backtest_cli_prints_the_hypothetical_label_and_writes_both_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """TS-CLI-012."""
    seen = _fake_run(monkeypatch, "completed")
    out = tmp_path / "bt.json"
    result = CliRunner().invoke(
        app,
        ["backtest", "--from", "2026-11-02", "--to", "2026-11-13", "--out", str(out),
         "--symbols", "aaa, bbb"],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    assert "Backtest (hypothetical)" in result.output
    assert DISCLAIMER in result.output
    assert seen["symbols"] == ["AAA", "BBB"]
    assert out.exists()
    assert out.with_suffix(".md").exists()


def test_unit_backtest_cli_failed_run_exits_1(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _fake_run(monkeypatch, "failed")
    result = CliRunner().invoke(
        app, ["backtest", "--from", "2026-11-02", "--to", "2026-11-13", "--out", str(tmp_path)]
    )
    assert result.exit_code == 1
    assert "look-ahead" in result.output


def test_unit_backtest_cli_database_down_exits_3(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        app, ["backtest", "--from", "2026-11-02", "--to", "2026-11-13", "--out", str(tmp_path)]
    )
    assert result.exit_code == 3
