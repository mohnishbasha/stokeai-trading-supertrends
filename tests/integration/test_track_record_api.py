# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Track-record statistics and backtest reads against real Postgres (S6-T02).

Runs only when SUPERTRENDS_IT_DATABASE_URL is set. Outcome rows are inserted directly; the
outcome tracker (S6-T01) is not involved. Statistics are compared with a pandas reference.
"""

from __future__ import annotations

import os
import random
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from supertrends.api.app import create_app
from supertrends.data import db
from supertrends.data.models import (
    BacktestEquity,
    BacktestOutcome,
    BacktestPick,
    BacktestRun,
    ConfigVersion,
    Outcome,
    Recommendation,
    Run,
    Ticker,
)
from supertrends.runs.narrator import DISCLAIMER
from supertrends.runs.repo import ensure_config_version
from supertrends.scoring.config import load_scoring_config
from supertrends.settings import Settings

URL = os.environ.get("SUPERTRENDS_IT_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="set SUPERTRENDS_IT_DATABASE_URL to run")

CONFIG = Path(__file__).resolve().parents[2] / "config" / "scoring.yaml"
OTHER_HASH = "sha256:" + "c" * 64
START = date(2026, 1, 5)
TRACK = "/api/v1/track-record"
BACKTEST_ID = "01JCV4K5M6N7P8Q9R0S1T2V3W4"
DAYS = 26


def _ulid(prefix: str, n: int) -> str:
    return f"{prefix}{n:021d}"


def _downgrade(engine: Engine) -> None:
    config = db.alembic_config()
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "base")


def _superseded_run(s: Session, digest: str, day: date, new_id: str) -> None:
    """An earlier published run of `day`, replaced by `new_id`; its pick must never count."""
    old_id = _ulid("01JCQ", 0)
    when = datetime(2026, 1, 5, 21, tzinfo=UTC)
    s.add(
        Run(
            id=old_id,
            trade_date=day,
            state="published",
            trigger="schedule",
            config_hash=digest,
            code_version="t",
            published_at=when,
            summary={},
        )
    )
    s.flush()
    s.add(
        Run(
            id=new_id,
            trade_date=day,
            state="narrating",
            trigger="schedule",
            config_hash=digest,
            code_version="t",
        )
    )
    s.flush()
    s.execute(Run.__table__.update().where(Run.id == old_id).values(superseded_by=new_id))
    s.execute(
        Run.__table__.update()
        .where(Run.id == new_id)
        .values(state="published", published_at=when + timedelta(hours=1))
    )
    s.add(
        Recommendation(
            id=_ulid("01JCO", 0),
            run_id=old_id,
            symbol="AAA",
            trade_date=day,
            side="buy",
            rank=1,
            display_score=70.0,
            confidence=60.0,
            band="Buy",
            evidence={},
        )
    )
    s.flush()


def _seed(engine: Engine) -> pd.DataFrame:
    """26 trade days, one buy and one sell each; returns the reference frame."""
    rng = random.Random(11)  # noqa: S311 (test data)
    rows: list[dict[str, Any]] = []
    with sessionmaker(bind=engine, expire_on_commit=False)() as s, s.begin():
        digest = ensure_config_version(s, load_scoring_config(CONFIG))
        s.add(ConfigVersion(hash=OTHER_HASH, version=2, document={}))
        for sym in ("AAA", "BBB", "SPY"):
            s.add(Ticker(symbol=sym, name=sym))
        s.flush()
        for i in range(DAYS):
            day = START + timedelta(days=i)
            cfg = OTHER_HASH if i >= DAYS - 4 else digest
            run_id = _ulid("01JCR", i)
            published = datetime(2026, 1, 5, 22, tzinfo=UTC) + timedelta(days=i)
            if i == 0:
                _superseded_run(s, digest, day, run_id)
            else:
                s.add(
                    Run(
                        id=run_id,
                        trade_date=day,
                        state="published",
                        trigger="schedule",
                        config_hash=cfg,
                        code_version="t",
                        published_at=published,
                        summary={},
                    )
                )
                s.flush()
            for side, sym, band in (("buy", "AAA", "Buy"), ("sell", "BBB", "Strong Sell")):
                rec_id = _ulid("01JCP", i * 2 + (side == "sell"))
                s.add(
                    Recommendation(
                        id=rec_id,
                        run_id=run_id,
                        symbol=sym,
                        trade_date=day,
                        side=side,
                        rank=1,
                        display_score=70.0 if side == "buy" else 20.0,
                        confidence=60.0,
                        band=band,
                        evidence={},
                    )
                )
                s.flush()
                for h in (1, 5, 10, 20):
                    # the 20-day outcome is not measured for the last 10 days: still pending
                    if h == 20 and i >= DAYS - 10:
                        continue
                    excess = rng.gauss(0.0, 0.03)
                    s.add(
                        Outcome(
                            recommendation_id=rec_id,
                            horizon_days=h,
                            exit_date=day + timedelta(days=h),
                            pick_return=excess + 0.01,
                            benchmark_return=0.01,
                            excess_return=excess,
                        )
                    )
                    rows.append(
                        {
                            "id": rec_id,
                            "side": side,
                            "band": band,
                            "h": h,
                            "date": day,
                            "cfg": cfg,
                            "excess": excess,
                        }
                    )
    return pd.DataFrame(rows)


def _seed_backtest(engine: Engine) -> None:
    with sessionmaker(bind=engine, expire_on_commit=False)() as s, s.begin():
        digest = ensure_config_version(s, load_scoring_config(CONFIG))
        s.add(
            BacktestRun(
                id=BACKTEST_ID,
                from_date=date(2025, 1, 2),
                to_date=date(2025, 12, 31),
                config_hash=digest,
                code_version="t",
                state="completed",
                tickers=20,
                summary={},
            )
        )
        s.flush()
        for rank, excess in ((1, 0.02), (2, -0.01)):
            s.add(
                BacktestPick(
                    backtest_id=BACKTEST_ID,
                    trade_date=date(2025, 3, 3),
                    symbol="AAA",
                    side="buy",
                    rank=rank,
                    display_score=70.0,
                    confidence=60.0,
                    band="Buy",
                    evidence={},
                )
            )
            s.flush()
            s.add(
                BacktestOutcome(
                    backtest_id=BACKTEST_ID,
                    trade_date=date(2025, 3, 3),
                    side="buy",
                    rank=rank,
                    horizon_days=5,
                    pick_return=excess,
                    benchmark_return=0.0,
                    excess_return=excess,
                )
            )
        s.add(
            BacktestEquity(
                backtest_id=BACKTEST_ID,
                date=date(2025, 3, 3),
                strategy_equity=1.01,
                benchmark_equity=1.0,
            )
        )


@pytest.fixture
def frame_and_engine() -> Iterator[tuple[pd.DataFrame, Engine]]:
    engine = db.create_db_engine(url=URL)
    _downgrade(engine)
    db.migrate(engine)
    frame = _seed(engine)
    _seed_backtest(engine)
    yield frame, engine
    _downgrade(engine)
    engine.dispose()


@pytest.fixture
def client(frame_and_engine: tuple[pd.DataFrame, Engine]) -> TestClient:
    app = create_app(settings=Settings(scoring_config=str(CONFIG)))  # type: ignore[arg-type]
    app.state.engine = frame_and_engine[1]
    return TestClient(app, base_url="http://localhost")


def _stat(body: dict[str, Any], side: str, h: int, band: str | None = None) -> dict[str, Any]:
    (row,) = [
        s for s in body["stats"] if (s["side"], s["horizon_days"], s["band"]) == (side, h, band)
    ]
    out: dict[str, Any] = row
    return out


def _assert_matches(body: dict[str, Any], frame: pd.DataFrame) -> None:
    for (side, h), grp in frame.groupby(["side", "h"]):
        for band, sub in [(None, grp), *list(grp.groupby("band"))]:
            row = _stat(body, str(side), int(h), band)  # type: ignore[arg-type]
            hit = (sub["excess"] > 0) if side == "buy" else (sub["excess"] < 0)
            assert row["n"] == len(sub)
            assert row["small_sample"] is (len(sub) < 20)
            assert row["hit_rate"] == pytest.approx(hit.mean())
            assert row["mean_excess_pct"] == pytest.approx(sub["excess"].mean() * 100)
            assert row["median_excess_pct"] == pytest.approx(sub["excess"].median() * 100)
            worst = sub["excess"].min() if side == "buy" else sub["excess"].max()
            assert row["worst"]["excess_pct"] == pytest.approx(worst * 100)


def test_it_track_record_stats_match_pandas_reference_overall_and_by_band(
    client: TestClient, frame_and_engine: tuple[pd.DataFrame, Engine]
) -> None:
    frame, _ = frame_and_engine
    body = client.get(TRACK, params={"limit": 500}).json()
    assert body["disclaimer"] == DISCLAIMER
    assert body["picks_total"] == DAYS * 2
    _assert_matches(body, frame)
    assert _stat(body, "buy", 20)["n"] == DAYS - 10
    assert _stat(body, "buy", 5)["n"] == DAYS
    assert _stat(body, "buy", 20)["small_sample"] is True
    assert _stat(body, "buy", 5)["small_sample"] is False
    assert (
        sum(
            b["count"]
            for d in body["distributions"]
            if (d["side"], d["horizon_days"]) == ("buy", 5)
            for b in d["bins"]
        )
        == DAYS
    )


def test_it_track_record_filters_by_date_side_band_and_config(
    client: TestClient, frame_and_engine: tuple[pd.DataFrame, Engine]
) -> None:
    frame, _ = frame_and_engine
    lo, hi = START + timedelta(days=3), START + timedelta(days=12)
    body = client.get(TRACK, params={"from": lo.isoformat(), "to": hi.isoformat()}).json()
    sub = frame[(frame["date"] >= lo) & (frame["date"] <= hi)]
    assert body["picks_total"] == 20
    _assert_matches(body, sub)

    only_sell = client.get(TRACK, params={"side": "sell"}).json()
    assert {p["side"] for p in only_sell["picks"]} == {"sell"}
    assert {s["side"] for s in only_sell["stats"]} == {"sell"}

    by_band = client.get(TRACK, params={"band": "Buy"}).json()
    assert by_band["picks_total"] == DAYS

    cfg = client.get(TRACK, params={"config": OTHER_HASH}).json()
    assert cfg["picks_total"] == 8
    _assert_matches(cfg, frame[frame["cfg"] == OTHER_HASH])


def test_it_track_record_lists_every_pick_newest_first_with_pending_outcomes(
    client: TestClient,
) -> None:
    body = client.get(TRACK, params={"limit": 3}).json()
    assert [p["date"] for p in body["picks"]] == [
        (START + timedelta(days=DAYS - 1)).isoformat()
    ] * 2 + [(START + timedelta(days=DAYS - 2)).isoformat()]
    assert body["picks"][0]["side"] == "buy"
    assert body["picks"][0]["outcomes"]["20"] is None
    assert body["picks"][0]["outcomes"]["1"] is not None
    page2 = client.get(TRACK, params={"limit": 3, "offset": 3}).json()
    assert page2["picks"][0]["date"] == (START + timedelta(days=DAYS - 2)).isoformat()


def test_it_track_record_empty_range_returns_zeros(client: TestClient) -> None:
    resp = client.get(TRACK, params={"from": "2030-01-01"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["picks_total"] == 0
    assert all(s["n"] == 0 and s["hit_rate"] == 0 and s["worst"] is None for s in body["stats"])


def test_it_backtests_read_hypothetical_results(client: TestClient) -> None:
    listed = client.get("/api/v1/backtests").json()
    assert listed["hypothetical"] is True
    assert [i["id"] for i in listed["items"]] == [BACKTEST_ID]
    detail = client.get(f"/api/v1/backtests/{BACKTEST_ID}").json()
    assert detail["hypothetical"] is True
    assert detail["label"] == "Backtest (hypothetical)"
    assert detail["picks_count"] == 2
    assert detail["config"]["version"] is not None
    assert detail["equity_curve"] == [{"date": "2025-03-03", "strategy": 1.01, "benchmark": 1.0}]
    assert _stat(detail, "buy", 5)["n"] == 2
    assert _stat(detail, "buy", 5)["hit_rate"] == 0.5
    # backtests never leak into the live record
    assert client.get(TRACK).json()["picks_total"] == DAYS * 2
    assert client.get("/api/v1/backtests/01JCV4K5M6N7P8Q9R0S1T2V3W5").status_code == 404
