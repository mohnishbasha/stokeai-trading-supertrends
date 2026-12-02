# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""The recorded-response validator behind scripts/validate-fixtures.sh (TS-ING-040)."""

import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tests.contract.massive_support import FIXTURES
from tests.contract.validate_recorded import main, validate_massive

ROOT = Path(__file__).resolve().parents[2]


def _copy(tmp_path: Path) -> Path:
    target = tmp_path / "massive"
    shutil.copytree(FIXTURES, target)
    return target


def _edit(path: Path, change: Callable[[dict[str, Any]], None]) -> None:
    body = json.loads(path.read_text())
    change(body)
    path.write_text(json.dumps(body))


def test_unit_fixtures_validate_script_recorded_responses_match_provider_models(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert validate_massive() == []
    assert main([]) == 0
    assert "validate_recorded" in (ROOT / "scripts" / "validate-fixtures.sh").read_text()

    stale = _copy(tmp_path)

    def rename_close(body: dict[str, Any]) -> None:
        for bar in body["results"]:
            bar["close"] = bar.pop("c")

    _edit(stale / "daily_AAA.json", rename_close)
    problems = validate_massive(stale)
    assert [p.split(":")[0] for p in problems] == ["daily_bars"]
    assert main([str(stale)]) == 1
    assert "daily_bars" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("name", "method"),
    [
        ("intraday_AAA.json", "intraday_bars"),
        ("splits_AAA.json", "corporate_actions.split"),
        ("dividends_AAA.json", "corporate_actions.dividend"),
        ("financials_AAA.json", "quarterly_financials"),
        ("ticker_AAA.json", "resolve_symbol"),
    ],
)
def test_unit_fixtures_validate_emptied_or_reshaped_response_reported(
    tmp_path: Path, name: str, method: str
) -> None:
    stale = _copy(tmp_path)
    (stale / name).write_text(json.dumps({"status": "OK", "request_id": "x", "results": []}))
    problems = validate_massive(stale)
    assert method in {p.split(":")[0] for p in problems}
