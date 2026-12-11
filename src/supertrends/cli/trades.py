# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""`supertrends trades`: opt-in Alpaca paper trades (local mode, ADR-136, FR-1519).

`list` and `status` read the database only. `sync` refreshes order state from the paper account
(read only when trading is disabled). `close --all` and `reset-breaker` are owner actions that
need `--yes`. Keys come from the environment only and are never printed.
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import asdict
from typing import TYPE_CHECKING, Annotated

import typer

if TYPE_CHECKING:
    from sqlalchemy import Engine

    from supertrends.trading.service import PaperTrader

PAPER_NOTICE = "Simulated paper trades on an Alpaca paper account. No real money is involved."
NOT_NOW = 3
USAGE = 2

trades_app = typer.Typer(help="Opt-in Alpaca paper trades (local mode only).")


def _engine() -> Engine:
    from supertrends.data import db  # noqa: PLC0415 (keeps CLI start-up fast)

    return db.create_db_engine()


def _trader() -> PaperTrader:
    from pathlib import Path  # noqa: PLC0415

    from supertrends.scoring.config import load_scoring_config  # noqa: PLC0415
    from supertrends.settings import load_settings  # noqa: PLC0415
    from supertrends.trading.service import build_paper_trader  # noqa: PLC0415

    settings = load_settings()
    cfg = load_scoring_config(Path(settings.scoring_config))
    return build_paper_trader(
        settings, st_atr_length=cfg.supertrend.atr_length, st_factor=cfg.supertrend.factor
    )


def _footer() -> None:
    from supertrends.runs.narrator import DISCLAIMER  # noqa: PLC0415

    typer.echo(PAPER_NOTICE)
    typer.echo(DISCLAIMER)


def _confirm(yes: bool, what: str) -> None:
    if not yes:
        typer.echo(f"refusing to {what} without --yes", err=True)
        raise typer.Exit(USAGE)


@trades_app.command("list")
def trades_list(
    run_date: Annotated[
        str | None, typer.Option("--run-date", help="Trade date of the run (YYYY-MM-DD).")
    ] = None,
    status: Annotated[str | None, typer.Option(help="Order status.")] = None,
    limit: Annotated[int, typer.Option(min=1, max=200)] = 50,
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """List paper trades, newest trade date first."""
    from supertrends.trading import repo  # noqa: PLC0415

    try:
        day = dt.date.fromisoformat(run_date) if run_date else None
    except ValueError as exc:
        typer.echo(f"invalid --run-date: {run_date}", err=True)
        raise typer.Exit(USAGE) from exc
    engine = _engine()
    try:
        rows, total = repo.list_trades(
            engine, repo.TradeFilters(run_date=day, status=status), limit=limit
        )
    finally:
        engine.dispose()
    if as_json:
        items = [
            {
                "trade_date": o.trade_date.isoformat(),
                "symbol": o.symbol,
                "side": o.side,
                "status": o.status,
                "shares": o.shares,
                "exit_reason": o.exit_reason,
                "realized_pl": o.realized_pl,
                "unrealized_pl": o.unrealized_pl,
            }
            for o in rows
        ]
        typer.echo(json.dumps({"total": total, "items": items}))
        return
    for o in rows:
        pl = o.realized_pl if o.realized_pl is not None else o.unrealized_pl
        reason = o.exit_reason or o.skip_reason or ""
        typer.echo(
            f"{o.trade_date} {o.symbol:<6} {o.side:<4} {o.status:<9} {o.shares:>5} "
            f"{'' if pl is None else f'{pl:+.2f}'} {reason}".rstrip()
        )
    typer.echo(f"{len(rows)} of {total}")
    _footer()


@trades_app.command("status")
def trades_status(as_json: Annotated[bool, typer.Option("--json")] = False) -> None:
    """Gate (off, key_missing, on), rules, breaker, and the last sync. Never calls Alpaca."""
    from supertrends.settings import load_settings  # noqa: PLC0415
    from supertrends.trading import repo  # noqa: PLC0415

    engine = _engine()
    try:
        st = repo.status(engine, load_settings())
    finally:
        engine.dispose()
    if as_json:
        typer.echo(
            json.dumps(
                {
                    "gate": st.gate,
                    "key_configured": st.key_configured,
                    "base_url": st.base_url,
                    "rules": asdict(st.rules),
                    "breaker": asdict(st.breaker),
                    "last_sync_at": st.last_sync_at.isoformat() if st.last_sync_at else None,
                    "last_error": st.last_error,
                },
                default=str,
            )
        )
        return
    typer.echo(f"paper trading: {st.gate} ({st.base_url})")
    typer.echo(f"key configured: {'yes' if st.key_configured else 'no'}")
    breaker = "tripped" if st.breaker.tripped else "ok"
    typer.echo(f"drawdown breaker: {breaker} (limit {st.rules.max_drawdown_pct}%)")
    typer.echo(f"last sync: {st.last_sync_at or 'never'}")
    if st.last_error:
        typer.echo(f"last error: {st.last_error}")
    _footer()


@trades_app.command("sync")
def trades_sync() -> None:
    """Refresh order and position state from the paper account. Read only when disabled."""
    trader = _trader()
    if trader.client is None:
        typer.echo("no paper trading key pair configured; nothing to sync", err=True)
        raise typer.Exit(NOT_NOW)
    engine = _engine()
    try:
        result = trader.sync(engine, dt.datetime.now(dt.UTC).date())
    finally:
        engine.dispose()
    typer.echo(f"synced {result.updated} orders ({trader.gate})")
    for err in result.errors:
        typer.echo(f"error: {err}", err=True)


@trades_app.command("close")
def trades_close(
    all_: Annotated[
        bool, typer.Option("--all", help="Close every Super Trends paper trade.")
    ] = False,
    yes: Annotated[bool, typer.Option("--yes", help="Confirm.")] = False,
) -> None:
    """Owner action: cancel open entries and market-close every Super Trends paper position."""
    if not all_:
        typer.echo("pass --all (closing one trade is not supported)", err=True)
        raise typer.Exit(USAGE)
    _confirm(yes, "close every paper position")
    trader = _trader()
    if trader.client is None:
        typer.echo("no paper trading key pair configured", err=True)
        raise typer.Exit(NOT_NOW)
    engine = _engine()
    try:
        result = trader.close_all(engine)
    finally:
        engine.dispose()
    typer.echo(f"closing {result.exits} paper trades")
    for err in result.errors:
        typer.echo(f"error: {err}", err=True)


@trades_app.command("reset-breaker")
def trades_reset_breaker(
    yes: Annotated[bool, typer.Option("--yes", help="Confirm.")] = False,
) -> None:
    """Owner action: clear the drawdown breaker; the current equity becomes the new peak."""
    _confirm(yes, "reset the drawdown breaker")
    trader = _trader()
    engine = _engine()
    try:
        state = trader.reset_breaker(engine)
    finally:
        engine.dispose()
    typer.echo(f"drawdown breaker reset (peak equity {state.peak_equity})")


def register(app: typer.Typer) -> None:
    """Add `supertrends trades` to the root app."""
    app.add_typer(trades_app, name="trades")
