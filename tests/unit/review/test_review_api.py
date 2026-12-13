# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Advisory review read API (ADR-138, FR-1529 to FR-1532, TS-REV-040 to TS-REV-044)."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from supertrends.api import deps
from supertrends.api.app import create_app
from supertrends.api.schemas.reviews import ADOPT_BY_HAND, ADVISORY_NOTICE
from supertrends.data.models import ModelReview
from supertrends.review.reviews import tunables
from supertrends.runs.narrator import DISCLAIMER
from supertrends.scoring.config import load_scoring_config
from supertrends.settings import Settings
from tests.unit.review.conftest import RUN_ID, TRADE_DATE, seed_run

AT = dt.datetime(2026, 12, 10, 22, tzinfo=dt.UTC)
CFG = load_scoring_config(Path("config/scoring.yaml"))


def _client(engine: Engine, **settings: Any) -> TestClient:
    app = create_app(settings=Settings(api_token="t", **settings))  # type: ignore[arg-type]  # noqa: S106
    app.dependency_overrides[deps.get_engine] = lambda: engine
    return TestClient(app, base_url="http://localhost")


def _add(engine: Engine, **kw: Any) -> None:
    base: dict[str, Any] = {
        "kind": "pick",
        "status": "accepted",
        "model": "qwen-test",
        "prompt_version": "review-v1",
        "run_id": RUN_ID,
        "trade_date": TRADE_DATE,
        "body": {},
        "rejection_reasons": [],
        "created_at": AT,
    }
    with Session(engine) as s:
        s.add(ModelReview(**{**base, **kw}))
        s.commit()


def _envelope(body: dict[str, Any], enabled: bool = False) -> None:
    assert body["disclaimer"] == DISCLAIMER
    assert body["advisory"] == ADVISORY_NOTICE
    assert body["enabled"] is enabled


def test_unit_review_api_run_shows_accepted_reviews_only(review_engine: Engine) -> None:
    """TS-REV-040: the run endpoint lists the latest accepted pick reviews and the run review."""
    ids = seed_run(review_engine)
    pick = {"stance": "supports", "summary": "Trend and cloud agree.", "concerns": []}
    _add(review_engine, recommendation_id=ids[0], symbol="AAA", body=pick)
    _add(
        review_engine,
        recommendation_id=ids[0],
        symbol="AAA",
        body={**pick, "stance": "mixed"},
        created_at=AT + dt.timedelta(minutes=5),
    )
    _add(review_engine, recommendation_id=ids[1], symbol="BBB", status="rejected")
    _add(review_engine, kind="run", body={"summary": "One side only.", "concerns": ["Crowded."]})
    res = _client(review_engine, model_review=True).get(f"/api/v1/reviews/runs/{RUN_ID}")
    assert res.status_code == 200
    body = res.json()
    _envelope(body, enabled=True)
    assert [(p["symbol"], p["stance"]) for p in body["pick_reviews"]] == [("AAA", "mixed")]
    assert body["run_review"]["concerns"] == ["Crowded."]


def test_unit_review_api_run_unknown_and_invalid(review_engine: Engine) -> None:
    """TS-REV-041: an unknown run is 404, a malformed id and unknown query are 422."""
    client = _client(review_engine)
    assert client.get("/api/v1/reviews/runs/01KC0000000000000000000009").status_code == 404
    assert client.get("/api/v1/reviews/runs/not-a-ulid").status_code == 422
    seed_run(review_engine)
    assert client.get(f"/api/v1/reviews/runs/{RUN_ID}?x=1").status_code == 422
    empty = client.get(f"/api/v1/reviews/runs/{RUN_ID}").json()
    assert (empty["run_review"], empty["pick_reviews"]) == (None, [])
    _envelope(empty)


def test_unit_review_api_ticker_latest_accepted(review_engine: Engine) -> None:
    """TS-REV-042: the ticker endpoint returns the newest accepted review or null."""
    seed_run(review_engine)
    client = _client(review_engine)
    none = client.get("/api/v1/reviews/tickers/aaa").json()
    assert (none["symbol"], none["review"]) == ("AAA", None)
    _add(review_engine, symbol="AAA", body={"stance": "questions", "summary": "Thin volume."})
    got = client.get("/api/v1/reviews/tickers/AAA").json()
    assert got["review"]["stance"] == "questions"
    assert got["review"]["concerns"] == []
    _envelope(got)
    assert client.get("/api/v1/reviews/tickers/bad$sym").status_code == 422


def test_unit_review_api_scoring_suggestions_for_owner(review_engine: Engine) -> None:
    """TS-REV-043: suggestions show current and suggested values and how to adopt by hand."""
    client = _client(review_engine)
    empty = client.get("/api/v1/reviews/scoring").json()
    assert empty["suggestions"] == []
    assert empty["adopt"] == ADOPT_BY_HAND
    assert empty["current_scoring_version"] == str(CFG.scoring.version)
    current = tunables(CFG)["weights.flow"]
    item = {"path": "weights.flow", "current": current, "suggested": current + 1, "reason": "r."}
    _add(
        review_engine,
        kind="scoring",
        run_id=None,
        body={
            "summary": "Small change.",
            "suggestions": [item, {"path": 1}],
            "scoring_version": CFG.scoring.version,
            "measured": 40,
        },
    )
    got = client.get("/api/v1/reviews/scoring").json()
    assert got["suggestions"] == [item]
    assert (got["measured"], got["model"], got["summary"]) == (40, "qwen-test", "Small change.")
    _envelope(got)


def test_unit_review_api_is_read_only(review_engine: Engine) -> None:
    """TS-REV-044: no review route accepts a write method."""
    client = _client(review_engine)
    headers = {"Authorization": "Bearer t"}
    for path in ("/api/v1/reviews/scoring", f"/api/v1/reviews/runs/{RUN_ID}"):
        assert client.post(path, headers=headers).status_code in {404, 405}
        assert client.put(path, headers=headers).status_code in {404, 405}
