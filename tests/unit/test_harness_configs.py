# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Harness configs (S7-T04): Goose, OpenCode, and Claude Code configs start MCP (TS-MCP-017)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "validate_harness_configs", ROOT / "scripts" / "validate_harness_configs.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


vh = _load()


def test_it_harness_goose_opencode_claude_code_configs_start_stdio_server_and_list_tools() -> None:
    """TS-MCP-017: every config's stdio command line lists the seven tools; HTTP entries hold."""
    assert vh.validate() == []


@pytest.mark.parametrize(("parse", "example", "readme"), vh.CONFIGS)
def test_each_config_has_stdio_and_http_entries_and_readme_embeds_it(
    parse: object, example: Path, readme: Path
) -> None:
    stdio, http = parse(example)  # type: ignore[operator]
    assert [s.command[-1] for s in stdio] == ["mcp"]
    assert all(h.url.endswith("/mcp") for h in http)
    assert vh.readme_embeds(readme, example)


def test_http_check_rejects_a_literal_token_and_a_wrong_path() -> None:
    bad = vh.HttpEntry("x", "y", "http://127.0.0.1:8080/api", "Bearer abc123")
    errors = vh.check_http(bad)
    assert len(errors) == 2


def test_stdio_check_reports_a_command_that_does_not_start() -> None:
    entry = vh.StdioEntry("x", "y", ["supertrends-does-not-exist", "mcp"])
    [error] = vh.check_stdio(entry)
    assert "failed" in error


def test_readme_check_rejects_a_drifted_snippet(tmp_path: Path) -> None:
    example = tmp_path / "c.json"
    example.write_text('{"a": 1}', encoding="utf-8")
    readme = tmp_path / "README.md"
    readme.write_text('```json\n{"a": 2}\n```\n', encoding="utf-8")
    assert not vh.readme_embeds(readme, example)


def test_main_exit_status(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(vh, "validate", list)
    assert vh.main() == 0
    assert "ok harness configs valid" in capsys.readouterr().out
    monkeypatch.setattr(vh, "validate", lambda: ["goose/x: broken"])
    assert vh.main() == 1
    assert "x goose/x: broken" in capsys.readouterr().err
