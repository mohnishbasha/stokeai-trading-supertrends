# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Harness smoke client (S7-T05): read-tool shape checks run by `harness-smoke-tests`."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from mcp import Client

from supertrends.cli.client import Mode, open_client
from supertrends.mcp.server import build_server
from supertrends.mcp.tools import BY_NAME
from supertrends.runs.narrator import DISCLAIMER

ROOT = Path(__file__).resolve().parents[2]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "harness_smoke", ROOT / "scripts" / "harness_smoke.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


hs = _load()
SCHEMA = BY_NAME["supertrends_run"].output_schema


def _result(body: dict[str, Any], *, is_error: bool = False, text: str | None = None) -> Any:
    item = SimpleNamespace(type="text", text=json.dumps(body) if text is None else text)
    return SimpleNamespace(is_error=is_error, structured_content=body, content=[item])


def test_good_result_has_no_errors() -> None:
    body = {"run_id": "r1", "state": "queued", "trade_date": "2026-11-30"}
    assert hs.result_errors(_result(body), SCHEMA) == []


def test_error_result_schema_drift_and_text_mismatch_are_reported() -> None:
    assert hs.result_errors(_result({"type": "x"}, is_error=True), SCHEMA)[0].startswith("is_error")
    [schema_err] = hs.result_errors(
        _result({"run_id": "r1", "state": "nope", "trade_date": None}), SCHEMA
    )
    assert schema_err.startswith("schema: state")
    body = {"run_id": "r1", "state": "queued", "trade_date": None}
    assert hs.result_errors(_result(body, text="{}"), SCHEMA) == [
        "text content differs from structured content"
    ]
    assert hs.result_errors(_result(body), None) == ["tool has no output schema"]


def test_missing_structured_content_is_reported() -> None:
    result = SimpleNamespace(is_error=False, structured_content=None, content=[])
    assert hs.result_errors(result, SCHEMA) == ["no structured content"]


def test_every_nested_disclaimer_must_be_the_product_one() -> None:
    body = {"disclaimer": DISCLAIMER, "items": [{"disclaimer": "buy now"}]}
    assert hs._disclaimer_errors(body) == ["disclaimer at /items/0 is not the product disclaimer"]


def test_top_ticker_reads_the_first_ranked_row() -> None:
    assert hs._top_ticker({"items": [{"rank": 1, "ticker": "SPY"}]}) == "SPY"
    assert hs._top_ticker({"items": []}) is None


def test_stdio_params_use_remote_mode_with_the_token() -> None:
    params = hs.stdio_params("http://127.0.0.1:18091", "t0k")
    assert params.args == ["--api-url", "http://127.0.0.1:18091", "mcp"]
    assert params.env["SUPERTRENDS_API_TOKEN"] == "t0k"  # noqa: S105 (test value)


def test_run_reads_lists_seven_tools_and_reports_failed_reads_as_checks() -> None:
    """In process with no database: tools/list passes, read calls fail as checks, not crashes."""
    client = open_client(Mode())

    async def run() -> list[Any]:
        async with Client(build_server(lambda: client)) as mcp_client:
            result: list[Any] = await hs.run_reads(mcp_client, "inproc")
            return result

    try:
        checks = hs.anyio.run(run)
    finally:
        client.close()
    assert checks[0] == hs.Check("inproc", "tools/list", True, "")
    assert {c.name for c in checks} >= {"supertrends_status", "supertrends_track_record"}


def test_connect_failure_is_one_failed_check() -> None:
    checks = hs.anyio.run(hs.smoke, "http://127.0.0.1:9", "t", ["http"])
    assert len(checks) == 1
    assert checks[0].name == "connect"
    assert not checks[0].ok


def test_main_prints_a_summary_and_fails_on_a_failed_check(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def fake(_url: str, _token: str, transports: list[str]) -> list[Any]:
        return [
            hs.Check(t, "tools/list", t == "http", "" if t == "http" else "boom")
            for t in transports
        ]

    monkeypatch.setattr(hs, "smoke", fake)
    assert hs.main(["--transport", "http"]) == 0
    assert "1/1 harness smoke checks passed" in capsys.readouterr().out
    assert hs.main([]) == 1
    assert "x stdio tools/list: boom" in capsys.readouterr().out
