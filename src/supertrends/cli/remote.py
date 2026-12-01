# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Remote-mode branches of the write commands: watchlist add/remove/list and run daily (S7-T01).

`run daily` in remote mode enqueues through `POST /runs`, then polls `GET /runs/{id}` every
`POLL_SECONDS` and prints each state transition until the run is published or failed, unless
`--no-wait`. Exit codes follow ARCHITECTURE 6.2.
"""

from __future__ import annotations

import time
from typing import Any

import typer

from supertrends.cli.client import ApiError, Exit, Mode, api_client, call
from supertrends.cli.reads import emit_json, fail

__all__ = [
    "POLL_SECONDS",
    "run_daily_remote",
    "watchlist_add",
    "watchlist_list",
    "watchlist_remove",
]

POLL_SECONDS = 2.0
TERMINAL = frozenset({"published", "failed"})


def _send(mode: Mode, method: str, path: str, **kw: Any) -> Any:
    try:
        with api_client(mode) as client:
            return call(client, method, path, **kw)
    except ApiError as exc:
        raise fail(str(exc), exc.exit_code) from exc


def watchlist_list(mode: Mode, *, as_json: bool) -> None:
    body = _send(mode, "GET", "/watchlist")
    if as_json:
        emit_json(body)
        return
    typer.echo(f"watchlist {body['name']}: {body['count']} of {body['max']} tickers")
    for group in body["groups"]:
        typer.echo(f"{group['slug']} ({group['name']}): {' '.join(group['symbols'])}")
    for item in body["items"]:
        if item["resolution"] != "resolved":
            typer.echo(f"{item['symbol']}: {item['resolution']} - {item['resolution_reason']}")


def watchlist_add(mode: Mode, symbol: str, groups: list[str]) -> None:
    body = _send(mode, "POST", "/watchlist/items", json={"symbol": symbol, "groups": groups})
    typer.echo(f"added {body.get('symbol', symbol.upper())}")


def watchlist_remove(mode: Mode, symbol: str) -> None:
    _send(mode, "DELETE", f"/watchlist/items/{symbol.upper()}")
    typer.echo(f"removed {symbol.upper()}")


def _enqueue(mode: Mode, day: str | None) -> dict[str, Any]:
    try:
        with api_client(mode) as client:
            body: dict[str, Any] = call(client, "POST", "/runs", json={"date": day})
            return body
    except ApiError as exc:
        if exc.slug != "run-in-progress":
            raise fail(str(exc), exc.exit_code) from exc
        active_id = str(exc.body.get("active_run_id") or "")
        active = _send(mode, "GET", f"/runs/{active_id}") if active_id else {}
        active_date = active.get("trade_date")
        if day is None or active_date == day:
            typer.echo(f"already running for {active_date or day} ({active_id})")
            raise typer.Exit(int(Exit.OK)) from exc
        raise fail(f"another run is active for {active_date}", Exit.NOT_READY) from exc


def run_daily_remote(  # noqa: PLR0912 (one branch per outcome)
    mode: Mode, day: str | None, *, as_json: bool, no_wait: bool
) -> None:
    """Enqueue a run on the remote API and follow it to the end."""
    from supertrends.runs.narrator import DISCLAIMER  # noqa: PLC0415

    queued = _enqueue(mode, day)
    if queued.get("state") == "market_closed":
        if as_json:
            emit_json(queued)
        else:
            typer.echo("market closed: nothing to run")
        return
    run_id = str(queued["run_id"])
    if no_wait:
        if as_json:
            emit_json(queued)
        else:
            typer.echo(f"{run_id} queued for {queued['trade_date']}")
        return
    seen = 0
    while True:
        detail = _send(mode, "GET", f"/runs/{run_id}")
        transitions = detail.get("transitions") or []
        for t in transitions[seen:]:
            if not as_json:
                typer.echo(f"{run_id} {t['to']}")
        seen = len(transitions)
        if detail["state"] in TERMINAL:
            break
        time.sleep(POLL_SECONDS)
    if as_json:
        emit_json(detail)
    if detail["state"] == "failed":
        if not as_json:
            typer.echo(
                f"failed {run_id} ({detail.get('error_code')}): {detail.get('error_detail')}",
                err=True,
            )
        raise typer.Exit(int(Exit.ERROR))
    if as_json:
        return
    summary = detail.get("summary") or {}
    typer.echo(
        f"published {run_id} for {detail['trade_date']}: scored {summary.get('tickers_scored')}, "
        f"excluded {summary.get('tickers_excluded')}"
    )
    buys, sells = summary.get("buys") or [], summary.get("sells") or []
    typer.echo(f"buys: {' '.join(buys) or '-'}; sells: {' '.join(sells) or '-'}")
    typer.echo(DISCLAIMER)
