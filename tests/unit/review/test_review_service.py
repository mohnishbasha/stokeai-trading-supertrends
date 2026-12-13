# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Reviewer after publish and the orchestrator hook (ADR-138, TS-REV-030 to TS-REV-035)."""

from __future__ import annotations

import ast
import datetime as dt
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from supertrends.data.models import ModelReview
from supertrends.review.service import SCORING_EVERY, Reviewer, build_reviewer
from supertrends.runs import orchestrator
from supertrends.scoring.config import load_scoring_config
from supertrends.settings import Settings
from tests.unit.review.conftest import RUN_ID, TRADE_DATE, seed_run
from tests.unit.review.support import PICK_OK, gateway

CFG = load_scoring_config(Path("config/scoring.yaml"))
NOW = dt.datetime(2026, 12, 10, 22, tzinfo=dt.UTC)


def _rows(engine: Engine) -> list[ModelReview]:
    with Session(engine) as s:
        return list(s.scalars(select(ModelReview).order_by(ModelReview.id)).all())


def _reviewer(*answers: Any, now: dt.datetime = NOW) -> Reviewer:
    return Reviewer(client=gateway(*answers).client(), config=CFG, now=lambda: now)


def test_unit_review_service_stores_pick_run_and_weekly_scoring_rows(
    review_engine: Engine,
) -> None:
    """TS-REV-030: one row per pick, one per run, and a first scoring review (skipped: no data)."""
    ids = seed_run(review_engine)
    counts = _reviewer(PICK_OK).on_published(review_engine, RUN_ID, TRADE_DATE)
    rows = _rows(review_engine)
    assert [r.kind for r in rows] == ["pick", "pick", "run", "scoring"]
    assert counts == {"accepted": 2}
    picks = rows[:2]
    assert [p.recommendation_id for p in picks] == ids
    assert all(p.status == "accepted" and p.body["stance"] == "mixed" for p in picks)
    assert rows[3].status == "skipped"
    assert rows[3].config_hash
    assert all(r.prompt_version == "review-v1" and r.model == "qwen-test" for r in rows[:2])


def test_unit_review_service_rejected_rows_keep_reasons_not_text(review_engine: Engine) -> None:
    """TS-REV-031: rejected reviews keep their reasons and store no model text."""
    seed_run(review_engine, picks=1)
    bad = {**PICK_OK, "summary": "A price target of 5000 is guaranteed."}
    _reviewer(bad).on_published(review_engine, RUN_ID, TRADE_DATE)
    pick = _rows(review_engine)[0]
    assert pick.status == "rejected"
    assert pick.body == {}
    assert pick.rejection_reasons


def test_unit_review_service_scoring_runs_weekly(review_engine: Engine) -> None:
    """TS-REV-032: a scoring review younger than SCORING_EVERY is not repeated."""
    seed_run(review_engine, picks=1)
    _reviewer(PICK_OK).on_published(review_engine, RUN_ID, TRADE_DATE)
    _reviewer(PICK_OK, now=NOW + dt.timedelta(days=1)).on_published(
        review_engine, RUN_ID, TRADE_DATE
    )
    assert sum(r.kind == "scoring" for r in _rows(review_engine)) == 1
    later = NOW + SCORING_EVERY + dt.timedelta(minutes=1)
    _reviewer(PICK_OK, now=later).on_published(review_engine, RUN_ID, TRADE_DATE)
    assert sum(r.kind == "scoring" for r in _rows(review_engine)) == 2


def test_unit_review_service_never_raises(review_engine: Engine) -> None:
    """TS-REV-033: a gateway outage stores error rows; a database failure is swallowed."""
    seed_run(review_engine, picks=1)
    _reviewer(503).on_published(review_engine, RUN_ID, TRADE_DATE)
    assert {r.status for r in _rows(review_engine) if r.kind != "scoring"} == {"error"}
    review_engine.dispose()
    broken = Reviewer(client=gateway(PICK_OK).client(), config=CFG)
    from sqlalchemy import create_engine  # noqa: PLC0415

    assert broken.on_published(create_engine("sqlite://"), RUN_ID, TRADE_DATE) == {}


def test_unit_review_orchestrator_hook_never_fails_run(review_engine: Engine) -> None:
    """TS-REV-034: the post-publish hook is optional and swallows reviewer exceptions."""

    class Boom:
        def on_published(self, engine: Engine, run_id: str, trade_date: dt.date) -> object:
            raise RuntimeError("model down")

    deps = orchestrator.RunDeps(market=None, fundamentals=None, config=CFG)  # type: ignore[arg-type]
    orchestrator._review(review_engine, deps, RUN_ID, TRADE_DATE)
    boom = orchestrator.RunDeps(market=None, fundamentals=None, config=CFG, reviewer=Boom())  # type: ignore[arg-type]
    orchestrator._review(review_engine, boom, RUN_ID, TRADE_DATE)


def test_unit_review_build_reviewer_off_by_default() -> None:
    """TS-REV-035: no reviewer unless SUPERTRENDS_MODEL_REVIEW and the gateway provider."""
    assert build_reviewer(Settings(), CFG) is None
    on = Settings(
        model_review=True, narrative_provider="openai_compatible", llm_api_key=SecretStr("x")
    )
    assert isinstance(build_reviewer(on, CFG), Reviewer)


ENGINE_PACKAGES = ("scoring", "selection", "runs", "trading", "indicators", "data", "narrative")


@pytest.mark.parametrize("package", ENGINE_PACKAGES)
def test_unit_review_engine_never_imports_review(package: str) -> None:
    """TS-REV-036: no engine module imports supertrends.review, so reviews cannot feed picks."""
    root = Path("src/supertrends") / package
    for path in root.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = (
                [a.name for a in node.names]
                if isinstance(node, ast.Import)
                else [node.module or ""]
                if isinstance(node, ast.ImportFrom)
                else []
            )
            assert not any(n.startswith("supertrends.review") for n in names), path


def test_unit_review_no_code_writes_scoring_yaml() -> None:
    """TS-REV-037: the review package and its CLI never open a file for writing."""
    for path in [
        *Path("src/supertrends/review").rglob("*.py"),
        Path("src/supertrends/cli/review.py"),
    ]:
        text = path.read_text(encoding="utf-8")
        for needle in ("write_text", "open(", "yaml.dump", "safe_dump"):
            assert needle not in text, (path, needle)
