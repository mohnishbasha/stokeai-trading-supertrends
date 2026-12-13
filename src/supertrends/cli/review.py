# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""`supertrends review`: advisory model reviews on demand (local mode, ADR-138, FR-1529).

`run` reviews the latest published run's picks and the run. `scoring` asks for suggested
scoring.yaml changes from the measured track record. Both only write `model_reviews` rows. No
command edits config/scoring.yaml: the owner adopts a suggestion by hand in a pull request.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Annotated

import typer

if TYPE_CHECKING:
    from supertrends.review.service import Reviewer

ADVISORY_NOTICE = (
    "Advisory model review. It never changes scores, picks or orders; "
    "scoring changes are made by hand in config/scoring.yaml."
)
NOT_CONFIGURED = 3

review_app = typer.Typer(help="Advisory model reviews (local mode only, ADR-138).")


def _reviewer() -> Reviewer:
    from pathlib import Path  # noqa: PLC0415

    from supertrends.review.service import build_reviewer  # noqa: PLC0415
    from supertrends.scoring.config import load_scoring_config  # noqa: PLC0415
    from supertrends.settings import load_settings  # noqa: PLC0415

    settings = load_settings()
    reviewer = build_reviewer(settings, load_scoring_config(Path(settings.scoring_config)))
    if reviewer is None:
        typer.echo(
            "model reviews are off: set SUPERTRENDS_MODEL_REVIEW=true and "
            "SUPERTRENDS_NARRATIVE_PROVIDER=openai_compatible",
            err=True,
        )
        raise typer.Exit(NOT_CONFIGURED)
    return reviewer


def _disclaimer() -> str:
    from supertrends.runs.narrator import DISCLAIMER  # noqa: PLC0415

    return DISCLAIMER


def _footer() -> None:
    typer.echo(ADVISORY_NOTICE)
    typer.echo(_disclaimer())


def _json(payload: dict[str, object]) -> None:
    payload = {**payload, "advisory": ADVISORY_NOTICE, "disclaimer": _disclaimer()}
    typer.echo(json.dumps(payload, sort_keys=True, default=str))


@review_app.command("run")
def review_run(as_json: Annotated[bool, typer.Option("--json")] = False) -> None:
    """Review the latest published run's picks and the run itself."""
    import sqlalchemy as sa  # noqa: PLC0415

    from supertrends.data import db  # noqa: PLC0415
    from supertrends.data.models import Run  # noqa: PLC0415

    reviewer = _reviewer()
    engine = db.create_db_engine()
    with engine.connect() as conn:
        row = conn.execute(
            sa.select(Run.id, Run.trade_date)
            .where(Run.state == "published")
            .order_by(Run.trade_date.desc(), Run.published_at.desc())
            .limit(1)
        ).first()
    if row is None:
        typer.echo("no published run to review", err=True)
        raise typer.Exit(NOT_CONFIGURED)
    counts = reviewer.on_published(engine, row.id, row.trade_date)
    if as_json:
        _json({"run_id": row.id, "pick_reviews": counts})
        return
    typer.echo(f"{row.id} {row.trade_date.isoformat()} pick reviews: {counts or 'none'}")
    _footer()


@review_app.command("scoring")
def review_scoring(as_json: Annotated[bool, typer.Option("--json")] = False) -> None:
    """Ask for suggested scoring.yaml changes. Prints them; never edits the file."""
    from supertrends.data import db  # noqa: PLC0415

    result = _reviewer().review_scoring(db.create_db_engine())
    if as_json:
        _json({"status": result.status, "reasons": list(result.reasons), **result.body})
        return
    typer.echo(f"status: {result.status}")
    for reason in result.reasons:
        typer.echo(f"  reason: {reason}")
    if result.status == "accepted":
        typer.echo(str(result.body.get("summary", "")))
        for item in result.body.get("suggestions", []):
            change = f"{item['path']}: {item['current']} -> {item['suggested']}"
            typer.echo(f"  {change}  {item['reason']}")
    _footer()


def register(app: typer.Typer) -> None:
    """Add `supertrends review` to the root app."""
    app.add_typer(review_app, name="review")
