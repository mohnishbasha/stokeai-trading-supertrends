# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""`supertrends review` (ADR-138, FR-1531, TS-REV-045)."""

import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from supertrends.cli import review as review_cli
from supertrends.cli.main import app
from supertrends.review.reviews import ReviewResult
from supertrends.runs.narrator import DISCLAIMER

runner = CliRunner()
SCORING = Path(__file__).resolve().parents[3] / "config" / "scoring.yaml"


def test_unit_review_cli_off_exits_3_and_scoring_prints_without_writing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TS-REV-045: reviews off exit 3; scoring prints suggestions, the notice and disclaimer."""
    monkeypatch.delenv("SUPERTRENDS_MODEL_REVIEW", raising=False)
    off = runner.invoke(app, ["review", "scoring"])
    assert off.exit_code == review_cli.NOT_CONFIGURED
    assert "model reviews are off" in off.output

    before = SCORING.read_bytes()
    body: dict[str, Any] = {
        "summary": "Flow carried the measured picks.",
        "suggestions": [
            {"path": "weights.flow", "current": 8.0, "suggested": 10.0, "reason": "Flow led."}
        ],
    }

    class _Stub:
        def review_scoring(self, _engine: object) -> ReviewResult:
            return ReviewResult(status="accepted", body=body, model="m")

    monkeypatch.setattr(review_cli, "_reviewer", _Stub)
    monkeypatch.setattr("supertrends.data.db.create_db_engine", object)

    text = runner.invoke(app, ["review", "scoring"])
    assert text.exit_code == 0, text.output
    assert "weights.flow: 8.0 -> 10.0" in text.output
    assert review_cli.ADVISORY_NOTICE in text.output
    assert DISCLAIMER in text.output

    as_json = runner.invoke(app, ["review", "scoring", "--json"])
    assert as_json.exit_code == 0, as_json.output
    payload = json.loads(as_json.output)
    assert payload["status"] == "accepted"
    assert payload["disclaimer"] == DISCLAIMER
    assert payload["advisory"] == review_cli.ADVISORY_NOTICE
    assert SCORING.read_bytes() == before
