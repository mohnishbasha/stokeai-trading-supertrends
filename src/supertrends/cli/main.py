# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""`supertrends` entry point (ARCHITECTURE section 6, CLI).

Sprint 0 commands: --version, serve, healthcheck, config show | validate | export-schema.
Sprint 1 adds db migrate, ingest, and watchlist. Sprint 3 adds run daily (ADR-068).
"""

import json
import re
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from enum import IntEnum
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import httpx
import typer
import yaml
from sqlalchemy.orm import Session

from supertrends.cli import reads, remote, review, trades
from supertrends.cli.client import Mode
from supertrends.errors import ConfigError
from supertrends.scoring.config import config_hash, json_schema, load_scoring_config
from supertrends.settings import load_settings
from supertrends.version import LICENSE_NOTICE, get_commit, get_version, source_url

if TYPE_CHECKING:
    from datetime import date

    from sqlalchemy import Engine

    from supertrends.data.identity import IdentitySource
    from supertrends.review.service import Reviewer
    from supertrends.runs.dates import TradeDateError
    from supertrends.runs.orchestrator import RunDeps, RunOutcome
    from supertrends.scoring.config import ScoringConfig
    from supertrends.settings import Settings
    from supertrends.trading.service import PaperTrader

DEFAULT_HEALTHCHECK_TIMEOUT_SECONDS = 3.0
# Touched by `supertrends worker` before each poll (ADR-075); the Compose worker healthcheck
# runs `supertrends healthcheck --heartbeat` on it.
WORKER_HEARTBEAT = Path("/tmp/supertrends-worker.heartbeat")  # noqa: S108 (tmpfs, not shared)
DEFAULT_HEARTBEAT_MAX_AGE_SECONDS = 900.0
CONFIG_INVALID_EXIT = 2
SYMBOL_RE = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")

app = typer.Typer(name="supertrends", no_args_is_help=True, add_completion=False)
config_app = typer.Typer(help="Show, validate, and export the scoring config.")
app.add_typer(config_app, name="config")
db_app = typer.Typer(help="Database operations (local mode only).")
app.add_typer(db_app, name="db")
watchlist_app = typer.Typer(help="Watchlist operations (remote mode: list, add, remove).")
app.add_typer(watchlist_app, name="watchlist")
run_app = typer.Typer(help="Daily runs (local mode executes inline; remote mode enqueues).")
app.add_typer(run_app, name="run")
demo_app = typer.Typer(help="Demo mode: synthetic data, no keys (SUPERTRENDS_DEMO=1).")
app.add_typer(demo_app, name="demo")
reads.register(app)
trades.register(app)
review.register(app)


class HealthExit(IntEnum):
    """Exit codes of `supertrends healthcheck`."""

    READY = 0
    UNREACHABLE = 1
    NOT_READY = 3


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"supertrends {get_version()} ({get_commit()})")
        typer.echo(f"{LICENSE_NOTICE} {source_url()}")
        raise typer.Exit


@app.callback()
def root(
    ctx: typer.Context,
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            callback=_version_callback,
            is_eager=True,
            help="Print version, commit, and the license notice.",
        ),
    ] = False,
    api_url: Annotated[
        str | None,
        typer.Option(
            "--api-url",
            envvar="SUPERTRENDS_API_URL",
            help="Remote mode: the API base URL (writes send $SUPERTRENDS_API_TOKEN).",
        ),
    ] = None,
    log_level: Annotated[
        str | None,
        typer.Option(
            "--log-level", envvar="SUPERTRENDS_LOG_LEVEL", help="debug|info|warning|error"
        ),
    ] = None,
    config: Annotated[
        Path | None,
        typer.Option("--config", envvar="SUPERTRENDS_SCORING_CONFIG", help="Scoring config path."),
    ] = None,
) -> None:
    """Super Trends Market Agent. General market analysis, not investment advice."""
    import os  # noqa: PLC0415

    if log_level is not None:
        if log_level not in ("debug", "info", "warning", "error"):
            typer.echo(f"invalid --log-level {log_level!r}", err=True)
            raise typer.Exit(CONFIG_INVALID_EXIT)
        os.environ["SUPERTRENDS_LOG_LEVEL"] = log_level
    if config is not None:
        os.environ["SUPERTRENDS_SCORING_CONFIG"] = str(config)
    ctx.obj = Mode(api_url=api_url or "", scoring_config=str(config) if config else None)


@app.command()
def serve(
    bind: Annotated[
        str | None, typer.Option(help="HOST:PORT to listen on (env SUPERTRENDS_BIND).")
    ] = None,
) -> None:
    """Run the HTTP API and serve the UI."""
    import uvicorn  # noqa: PLC0415 (keeps CLI start-up fast for other commands)

    settings = load_settings()
    _seed_on_first_start()
    host, _, port = (bind or settings.bind).rpartition(":")
    uvicorn.run(
        "supertrends.api.app:create_app",
        factory=True,
        host=host,
        port=int(port),
        log_level=settings.effective_log_level,
        proxy_headers=False,
    )


def _seed_on_first_start() -> None:
    """Seed the default watchlist when it does not exist; never blocks the server start."""
    from sqlalchemy.exc import SQLAlchemyError  # noqa: PLC0415 (keeps CLI start-up fast)

    from supertrends.data import watchlist as wl  # noqa: PLC0415

    try:
        result = wl.seed_if_empty(wl.PermissiveResolver())
    except (SQLAlchemyError, ConfigError) as exc:
        typer.echo(f"watchlist seed skipped: {type(exc).__name__}", err=True)
        return
    if result is not None:
        typer.echo(f"seeded watchlist: {result.groups} groups, {result.symbols} symbols", err=True)


@app.command()
def healthcheck(
    url: Annotated[str, typer.Option(help="Base URL of the API.")] = "http://127.0.0.1:8080",
    timeout: Annotated[float, typer.Option(help="Seconds.")] = DEFAULT_HEALTHCHECK_TIMEOUT_SECONDS,
    heartbeat: Annotated[
        Path | None,
        typer.Option(help="Check this worker heartbeat file instead of the API (ADR-075)."),
    ] = None,
    max_age: Annotated[
        float, typer.Option(help="Seconds a heartbeat stays fresh.")
    ] = DEFAULT_HEARTBEAT_MAX_AGE_SECONDS,
) -> None:
    """GET {url}/readyz, or with --heartbeat check the file age. Exit 0 ready, 3 not ready
    (stale heartbeat), 1 unreachable (no heartbeat)."""
    if heartbeat is not None:
        try:
            age = time.time() - heartbeat.stat().st_mtime
        except OSError as exc:
            typer.echo(f"unreachable: no heartbeat at {heartbeat}", err=True)
            raise typer.Exit(HealthExit.UNREACHABLE) from exc
        if age > max_age:
            typer.echo(f"not ready: heartbeat stale ({age:.0f} s)", err=True)
            raise typer.Exit(HealthExit.NOT_READY)
        typer.echo("ok")
        return
    try:
        with httpx.Client(timeout=timeout) as client:
            response = client.get(f"{url.rstrip('/')}/readyz")
    except httpx.HTTPError as exc:
        typer.echo(f"unreachable: {type(exc).__name__}", err=True)
        raise typer.Exit(HealthExit.UNREACHABLE) from exc
    if response.status_code != httpx.codes.OK:
        typer.echo(f"not ready: HTTP {response.status_code}", err=True)
        raise typer.Exit(HealthExit.NOT_READY)
    typer.echo("ok")


def _config_path(path: Path | None) -> Path:
    return path if path is not None else Path(load_settings().scoring_config)


@config_app.command("validate")
def config_validate(
    path: Annotated[Path | None, typer.Argument(help="Config file (default: active).")] = None,
) -> None:
    """Print `valid sha256:<hash>`, or the errors and exit 2."""
    try:
        cfg = load_scoring_config(_config_path(path))
    except ConfigError as exc:
        for line in str(exc).split("; "):
            typer.echo(line)
        raise typer.Exit(CONFIG_INVALID_EXIT) from exc
    typer.echo(f"valid {config_hash(cfg)}")


@config_app.command("show")
def config_show(
    ctx: typer.Context,
    path: Annotated[Path | None, typer.Option(help="Config file (default: active).")] = None,
    as_json: Annotated[
        bool, typer.Option("--json", help="Print `GET /config/scoring` as one JSON document.")
    ] = False,
) -> None:
    """Print the validated config with its hash (remote mode: the server's active config)."""
    if as_json or reads.mode_of(ctx).remote:
        body = reads.fetch(ctx, "/config/scoring")
        if as_json:
            reads.emit_json(body)
        else:
            typer.echo(f"# config_hash: {body['hash']}")
            typer.echo(yaml.safe_dump(body["document"], sort_keys=False), nl=False)
        return
    try:
        cfg = load_scoring_config(_config_path(path))
    except ConfigError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(CONFIG_INVALID_EXIT) from exc
    typer.echo(f"# config_hash: {config_hash(cfg)}")
    typer.echo(yaml.safe_dump(cfg.model_dump(mode="json"), sort_keys=False), nl=False)


@config_app.command("export-schema")
def config_export_schema(
    output: Annotated[
        Path | None, typer.Option(help="Write to this file instead of stdout.")
    ] = None,
    mcp: Annotated[
        bool, typer.Option("--mcp", help="Export the MCP tool list and schemas instead.")
    ] = False,
) -> None:
    """Export the scoring config JSON schema, or with --mcp the MCP tools (docs/schemas)."""
    if mcp:
        from supertrends.mcp.server import tool_list_json  # noqa: PLC0415

        text = tool_list_json()
    else:
        text = json.dumps(json_schema(), indent=2, sort_keys=True) + "\n"
    if output is None:
        typer.echo(text, nl=False)
    else:
        output.write_text(text, encoding="utf-8")


@config_app.command("export-openapi")
def config_export_openapi(
    output: Annotated[
        Path | None, typer.Option(help="Write to this file instead of stdout.")
    ] = None,
) -> None:
    """Export the API's OpenAPI document (what `make openapi` commits to docs/openapi.json)."""
    from supertrends.api.openapi import render_openapi  # noqa: PLC0415 (keeps CLI start-up fast)

    text = render_openapi()
    if output is None:
        typer.echo(text, nl=False)
    else:
        output.write_text(text, encoding="utf-8")


@db_app.command("migrate")
def db_migrate(
    revision: Annotated[str, typer.Option(help="Target Alembic revision.")] = "head",
) -> None:
    """Apply migrations under an advisory lock and print the revision. Exit 3 if unreachable."""
    from sqlalchemy.exc import SQLAlchemyError  # noqa: PLC0415 (keeps CLI start-up fast)

    from supertrends.data import db  # noqa: PLC0415

    engine = db.create_db_engine()
    try:
        applied = db.migrate(engine, revision)
    except SQLAlchemyError as exc:
        typer.echo(f"database error: {type(exc).__name__}", err=True)
        raise typer.Exit(HealthExit.NOT_READY) from exc
    finally:
        engine.dispose()
    typer.echo(f"revision {applied}")


@db_app.command("backup")
def db_backup(
    out: Annotated[Path, typer.Option("--out", help="File to write (mode 0600).")],
) -> None:
    """Dump the database with `pg_dump --format=custom` to a file. Exit 1 on failure."""
    from supertrends.data.backup import BackupError, backup  # noqa: PLC0415

    url = load_settings().database_url.get_secret_value()
    try:
        size = backup(url, out)
    except BackupError as exc:
        typer.echo(f"backup failed: {exc}", err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"{out} {size} bytes")


@db_app.command("prune")
def db_prune(
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Count, do not delete.")] = False,
) -> None:
    """Apply data retention (ADR-031) and print rows deleted per table."""
    from sqlalchemy.exc import SQLAlchemyError  # noqa: PLC0415

    from supertrends.data import db  # noqa: PLC0415
    from supertrends.data.retention import prune  # noqa: PLC0415

    engine = db.create_db_engine()
    try:
        result = prune(engine, dry_run=dry_run)
    except SQLAlchemyError as exc:
        typer.echo(f"database error: {type(exc).__name__}", err=True)
        raise typer.Exit(HealthExit.NOT_READY) from exc
    finally:
        engine.dispose()
    verb = "would delete" if dry_run else "deleted"
    typer.echo(
        f"{verb} bars_intraday={result.bars_intraday} provider_calls={result.provider_calls}"
    )


@contextmanager
def _watchlist_session() -> Iterator[Session]:
    from sqlalchemy.exc import SQLAlchemyError  # noqa: PLC0415 (keeps CLI start-up fast)

    from supertrends.data import db  # noqa: PLC0415

    engine = db.create_db_engine()
    try:
        with db.session_scope(engine) as session:
            yield session
    except SQLAlchemyError as exc:
        typer.echo(f"database error: {type(exc).__name__}", err=True)
        raise typer.Exit(HealthExit.NOT_READY) from exc
    finally:
        engine.dispose()


def _watchlist_call[T](action: Callable[[Session], T]) -> T:
    from supertrends.data.watchlist import WatchlistError  # noqa: PLC0415

    try:
        with _watchlist_session() as session:
            return action(session)
    except WatchlistError as exc:
        typer.echo(exc.detail, err=True)
        raise typer.Exit(CONFIG_INVALID_EXIT) from exc


@watchlist_app.command("seed")
def watchlist_seed() -> None:
    """Load config/watchlist.seed.yaml if the default watchlist does not exist yet."""
    from supertrends.data import watchlist as wl  # noqa: PLC0415

    result = _watchlist_call(lambda s: wl.seed_default_watchlist(s, wl.PermissiveResolver()))
    if result is None:
        typer.echo("watchlist already exists; not reseeded")
        return
    typer.echo(
        f"seeded {result.groups} groups and {result.symbols} symbols "
        f"({len(result.unresolved)} unresolved of which {len(result.rejected)} have an invalid "
        f"symbol format, {len(result.needs_review)} needs review)"
    )


@watchlist_app.command("reseed")
def watchlist_reseed(
    replace: Annotated[
        bool,
        typer.Option("--replace", help="Apply the plan; without it nothing is written."),
    ] = False,
) -> None:
    """Reconcile the default watchlist to the seed file (owner-run, local mode only).

    Without --replace this prints the plan and writes nothing. With --replace it deletes
    groups that are not in the seed, resets every membership to the seed, adds missing seed
    symbols, and removes tickers that are not in the seed. Ticker rows, bars, runs, picks,
    and outcomes are never touched. Never runs on its own (FR-726).
    """
    from supertrends.data import watchlist as wl  # noqa: PLC0415

    result = _watchlist_call(
        lambda s: wl.reconcile_to_seed(s, wl.PermissiveResolver(), apply=replace)
    )

    def names(values: list[str]) -> str:
        return " ".join(values) if values else "none"

    verb = "applied" if result.applied else "plan (dry run, nothing written)"
    typer.echo(f"watchlist reseed {verb}")
    typer.echo(f"groups removed ({len(result.groups_removed)}): {names(result.groups_removed)}")
    typer.echo(f"groups added ({len(result.groups_added)}): {names(result.groups_added)}")
    typer.echo(f"groups kept ({len(result.groups_kept)}): {names(result.groups_kept)}")
    typer.echo(f"symbols added ({len(result.symbols_added)}): {names(result.symbols_added)}")
    removed = result.symbols_removed
    if result.applied:
        typer.echo(f"tickers not in the seed removed ({len(removed)}): {names(removed)}")
    else:
        typer.echo(
            f"tickers not in the seed that --replace will remove ({len(removed)}): {names(removed)}"
        )
        if removed:
            typer.echo(
                "owner-added tickers are removed too; re-add any you want to keep after --replace"
            )
    typer.echo(f"memberships after reseed: {result.memberships}")
    if result.unresolved_cleared:
        typer.echo(f"seed unresolved rows cleared: {names(result.unresolved_cleared)}")
    if not result.applied:
        typer.echo("run `supertrends watchlist reseed --replace` to apply")


@watchlist_app.command("list")
def watchlist_list(
    ctx: typer.Context,
    as_json: Annotated[bool, typer.Option("--json", help="Print one JSON document.")] = False,
) -> None:
    """List groups and items."""
    mode = reads.mode_of(ctx)
    if mode.remote:
        remote.watchlist_list(mode, as_json=as_json)
        return
    from supertrends.api.schemas.watchlist import WatchlistResponse  # noqa: PLC0415
    from supertrends.data import watchlist as wl  # noqa: PLC0415

    view = _watchlist_call(wl.read_watchlist)
    if as_json:
        typer.echo(WatchlistResponse.model_validate(view, from_attributes=True).model_dump_json())
        return
    typer.echo(f"watchlist {view.name}: {view.count} of {view.max} tickers")
    for group in view.groups:
        typer.echo(f"{group.slug} ({group.name}): {' '.join(group.symbols)}")
    for item in view.items:
        if item.resolution != "resolved":
            typer.echo(f"{item.symbol}: {item.resolution} - {item.resolution_reason}")


@watchlist_app.command("add")
def watchlist_add(
    ctx: typer.Context,
    symbol: Annotated[str, typer.Argument(help="Ticker symbol.")],
    group: Annotated[list[str] | None, typer.Option(help="Group slug (repeatable).")] = None,
) -> None:
    """Add a symbol to the watchlist (remote mode sends $SUPERTRENDS_API_TOKEN)."""
    mode = reads.mode_of(ctx)
    if mode.remote:
        remote.watchlist_add(mode, symbol, group or [])
        return
    from supertrends.data import watchlist as wl  # noqa: PLC0415

    item = _watchlist_call(
        lambda s: wl.add_item(s, symbol, group or [], wl.PermissiveResolver(), source="cli")
    )
    typer.echo(f"added {item.symbol}")


@watchlist_app.command("remove")
def watchlist_remove(
    ctx: typer.Context, symbol: Annotated[str, typer.Argument(help="Ticker symbol.")]
) -> None:
    """Remove a symbol from the watchlist (remote mode sends $SUPERTRENDS_API_TOKEN)."""
    mode = reads.mode_of(ctx)
    if mode.remote:
        remote.watchlist_remove(mode, symbol)
        return
    from supertrends.data import watchlist as wl  # noqa: PLC0415

    _watchlist_call(lambda s: wl.remove_item(s, symbol))
    typer.echo(f"removed {symbol.upper()}")


@app.command()
def ingest(
    date_: Annotated[
        str | None,
        typer.Option("--date", help="Target session YYYY-MM-DD (default: last completed)."),
    ] = None,
    symbols: Annotated[
        str | None,
        typer.Option(help="Comma separated symbols (default: watchlist plus SPY and QQQ)."),
    ] = None,
    full: Annotated[
        bool, typer.Option("--full", help="Refetch the full adjusted history.")
    ] = False,
) -> None:
    """Ingest bars, corporate actions, fundamentals, and earnings; print quality counts.

    Local mode only. Idempotent: a second run for the same date changes nothing. Exit 2 on an
    invalid date or symbol, 3 when the database is unreachable, 1 on a provider outage.
    """
    from datetime import date  # noqa: PLC0415 (keeps CLI start-up fast)

    from sqlalchemy.exc import SQLAlchemyError  # noqa: PLC0415

    from supertrends.data import db  # noqa: PLC0415
    from supertrends.data.ingest import default_symbols  # noqa: PLC0415
    from supertrends.data.ingest import ingest as run_ingest  # noqa: PLC0415
    from supertrends.data.providers.registry import (  # noqa: PLC0415
        fundamentals_provider,
        market_provider,
    )
    from supertrends.errors import IngestError  # noqa: PLC0415

    try:
        target = date.fromisoformat(date_) if date_ else None
    except ValueError as exc:
        typer.echo(f"invalid --date: {date_}", err=True)
        raise typer.Exit(CONFIG_INVALID_EXIT) from exc
    wanted = [s.strip().upper() for s in symbols.split(",") if s.strip()] if symbols else None
    bad = [s for s in wanted or [] if not SYMBOL_RE.fullmatch(s)]
    if bad:
        typer.echo(f"invalid symbol: {', '.join(bad)}", err=True)
        raise typer.Exit(CONFIG_INVALID_EXIT)
    settings = load_settings()
    engine = db.create_db_engine(settings)
    try:
        if wanted is None:
            with db.session_scope(engine) as session:
                wanted = default_symbols(session)
        summary = run_ingest(
            engine,
            market_provider(settings),
            fundamentals_provider(settings),
            wanted,
            as_of=target,
            full=full,
        )
    except IngestError as exc:
        typer.echo(f"ingest failed ({exc.code}): {exc}", err=True)
        raise typer.Exit(1) from exc
    except SQLAlchemyError as exc:
        typer.echo(f"database error: {type(exc).__name__}", err=True)
        raise typer.Exit(HealthExit.NOT_READY) from exc
    finally:
        engine.dispose()
    typer.echo(f"ingest {summary.as_of} provider={summary.provider}")
    for r in summary.results:
        flags = " split-refetch" if r.split_refetch else ""
        detail = f" ({'; '.join(r.errors)})" if r.errors else ""
        typer.echo(
            f"{r.symbol:<6} {r.status:<10} quality={r.quality:<20} daily={r.daily_rows} "
            f"intraday={r.intraday_rows} actions={r.actions_recorded} "
            f"fundamentals={r.fundamentals_rows} earnings={r.earnings_rows}{flags}{detail}"
        )
    counts = " ".join(f"{k}={v}" for k, v in sorted(summary.quality_counts.items()))
    typer.echo(f"quality: {counts or 'none'}")


class RunExit(IntEnum):
    """Exit codes of `supertrends run daily` (ARCHITECTURE section 6, ADR-021, ADR-022)."""

    OK = 0
    FAILED = 1
    USAGE = 2
    NOT_NOW = 3


def _run_payload(outcome: "RunOutcome", picks: list[dict[str, object]]) -> dict[str, object]:
    active = outcome.active_trade_date
    return {
        "status": outcome.status,
        "trade_date": outcome.trade_date.isoformat(),
        "run_id": outcome.run_id,
        "summary": dict(outcome.summary),
        "error_code": outcome.error_code,
        "error_detail": outcome.error_detail,
        "active_run_id": outcome.active_run_id,
        "active_trade_date": None if active is None else active.isoformat(),
        "picks": picks,
    }


def _report_run(
    outcome: "RunOutcome", picks: list[dict[str, object]], trade_date: "date", *, as_json: bool
) -> None:
    """Print the outcome of `run daily` and exit with its code."""
    from supertrends.runs.narrator import DISCLAIMER  # noqa: PLC0415

    if as_json:
        typer.echo(json.dumps(_run_payload(outcome, picks), sort_keys=True, default=str))
    if outcome.status == "already_running":
        active = outcome.active_trade_date
        if active is not None and active != trade_date:
            if not as_json:
                typer.echo(f"another run is active for {active.isoformat()}", err=True)
            raise typer.Exit(RunExit.NOT_NOW)
        if not as_json:
            typer.echo(f"already running for {trade_date.isoformat()}")
        return
    summary = outcome.summary
    if outcome.status == "failed":
        if not as_json:
            typer.echo(
                f"failed {outcome.run_id} ({outcome.error_code}): {outcome.error_detail}",
                err=True,
            )
        raise typer.Exit(RunExit.FAILED)
    if as_json:
        return
    typer.echo(
        f"published {outcome.run_id} for {trade_date.isoformat()}: "
        f"scored {summary.get('tickers_scored', 0)}, excluded {summary.get('tickers_excluded', 0)}"
    )
    for item in summary.get("excluded", []):
        typer.echo(f"excluded {item['ticker']}: {item['reason']}")
    for pick in picks:
        typer.echo(
            f"{str(pick['side']).upper():<4} {pick['rank']} {pick['ticker']:<6} "
            f"{pick['display_score']} {pick['band']}"
        )
    if not picks:
        typer.echo("no picks today")
    typer.echo(DISCLAIMER)


def _report_trade_date_error(exc: "TradeDateError", *, as_json: bool) -> None:
    """Report a trade-date error and exit with its code; market closed returns (ADR-022, ADR-074).

    The CronJob fires on holidays, so a market-closed result is printed, publishes nothing, and
    lets the command exit 0.
    """
    if exc.exit_code != 0:
        typer.echo(f"{exc.code}: {exc}", err=True)
        raise typer.Exit(exc.exit_code) from exc
    if as_json:
        closed = {
            "status": exc.code,
            "trade_date": None if exc.day is None else exc.day.isoformat(),
            "run_id": None,
        }
        typer.echo(json.dumps(closed, sort_keys=True))
    else:
        typer.echo(f"market closed: {exc}")


@run_app.command("daily")
def run_daily(  # noqa: PLR0915 (inline pipeline wiring)
    ctx: typer.Context,
    date_: Annotated[
        str | None,
        typer.Option("--date", help="Trade date YYYY-MM-DD (default: today in New York)."),
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Print the outcome as JSON.")] = False,
    no_wait: Annotated[
        bool, typer.Option("--no-wait", help="Remote mode: enqueue and return.")
    ] = False,
) -> None:
    """Run the daily pipeline inline and publish atomically (FR-901 to FR-906).

    Remote mode (`--api-url`) enqueues through `POST /runs` and polls `GET /runs/{id}` every
    2 s, printing transitions, unless `--no-wait`.

    Prints one line per state transition, then the summary. Exit 0 published, market closed
    (no `--date` and today is not a session), or already running for the same date; 1 failed;
    2 invalid date; 3 session not complete, another date's run active, or the database
    unreachable.
    """
    import signal  # noqa: PLC0415
    from datetime import date  # noqa: PLC0415
    from types import FrameType  # noqa: PLC0415

    from sqlalchemy.exc import SQLAlchemyError  # noqa: PLC0415

    from supertrends.data import db  # noqa: PLC0415
    from supertrends.data.providers.registry import (  # noqa: PLC0415
        fundamentals_provider,
        market_provider,
    )
    from supertrends.runs import orchestrator, service  # noqa: PLC0415
    from supertrends.runs.dates import TradeDateError, resolve_trade_date  # noqa: PLC0415
    from supertrends.runs.narrator import narrator_for  # noqa: PLC0415
    from supertrends.runs.state import RunState  # noqa: PLC0415

    mode = reads.mode_of(ctx)
    if mode.remote:
        day = reads.parse_date(date_)
        remote.run_daily_remote(
            mode, day.isoformat() if day else None, as_json=as_json, no_wait=no_wait
        )
        return
    try:
        requested = date.fromisoformat(date_) if date_ else None
    except ValueError as exc:
        typer.echo(f"invalid --date: {date_}", err=True)
        raise typer.Exit(RunExit.USAGE) from exc
    try:
        trade_date = resolve_trade_date(requested)
    except TradeDateError as exc:
        _report_trade_date_error(exc, as_json=as_json)
        return
    settings = load_settings()
    try:
        cfg = load_scoring_config(Path(settings.scoring_config))
    except ConfigError as exc:
        typer.echo(f"invalid scoring config: {exc}", err=True)
        raise typer.Exit(RunExit.USAGE) from exc
    deps = orchestrator.RunDeps(
        market=market_provider(settings),
        fundamentals=fundamentals_provider(settings),
        config=cfg,
        narrator=narrator_for(settings),
        queued_timeout_seconds=settings.queued_run_timeout_seconds,
        paper_trader=_paper_trader(settings, cfg),
        identity=_identity_source(settings),
        reviewer=_reviewer(settings, cfg),
    )

    def progress(run_id: str, state: RunState) -> None:
        if not as_json:
            typer.echo(f"{run_id} {state.value}")

    def on_sigterm(signum: int, frame: FrameType | None) -> None:
        raise orchestrator.RunTerminated

    previous = signal.signal(signal.SIGTERM, on_sigterm)
    engine = db.create_db_engine(settings)
    try:
        outcome = orchestrator.execute_run(
            engine, deps, trade_date=trade_date, trigger="cli", progress=progress
        )
        picks = (
            [
                {
                    "side": r.side,
                    "rank": r.rank,
                    "ticker": r.symbol,
                    "display_score": r.display_score,
                    "confidence": r.confidence,
                    "band": r.band,
                    "disclaimer": r.disclaimer,
                }
                for r in service.recommendations_for_run(engine, outcome.run_id)
            ]
            if outcome.status == "published" and outcome.run_id
            else []
        )
    except orchestrator.RunTerminated as exc:
        typer.echo("run terminated", err=True)
        raise typer.Exit(RunExit.FAILED) from exc
    except SQLAlchemyError as exc:
        typer.echo(f"database error: {type(exc).__name__}", err=True)
        raise typer.Exit(RunExit.NOT_NOW) from exc
    finally:
        signal.signal(signal.SIGTERM, previous)
        engine.dispose()
    _report_run(outcome, picks, trade_date, as_json=as_json)


@app.command("mcp")
def mcp_command(ctx: typer.Context) -> None:
    """Serve the MCP tools over stdio (local in-process API, or --api-url remote).

    Protocol messages use stdout; logs go to stderr. Seven tools: supertrends_recommend,
    supertrends_analyze, supertrends_rank, supertrends_watchlist, supertrends_status,
    supertrends_track_record, supertrends_run. Informational market analysis only.
    """
    from supertrends.logs import configure_logging  # noqa: PLC0415
    from supertrends.mcp.server import run_stdio  # noqa: PLC0415

    mode = reads.mode_of(ctx)
    configure_logging(load_settings(), stream=sys.stderr)
    run_stdio(mode)


@app.command("llm-mock")
def llm_mock(
    bind: Annotated[str, typer.Option(help="host:port to listen on.")] = "0.0.0.0:8089",
    fail: Annotated[
        str,
        typer.Option(
            envvar="SUPERTRENDS_LLM_MOCK_FAIL",
            help="Comma-separated tickers answered with HTTP 500 (forced template fallback).",
        ),
    ] = "",
) -> None:
    """Serve a local OpenAI-compatible LLM mock (demo and development only, no network calls).

    Answers POST /v1/chat/completions with a narrative built from the evidence in the prompt and
    GET /readyz for health checks. Tickers in --fail get HTTP 500 on every attempt.
    """
    from supertrends.narrative.mock_server import make_server  # noqa: PLC0415

    host, _, port = bind.rpartition(":")
    server = make_server(host or "0.0.0.0", int(port), fail.split(","))  # noqa: S104
    typer.echo(f"llm mock on {bind}, forced failures: {fail or 'none'}", err=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


@app.command()
def backtest(
    from_: Annotated[str, typer.Option("--from", help="First session YYYY-MM-DD.")],
    to: Annotated[str, typer.Option("--to", help="Last session YYYY-MM-DD.")],
    config: Annotated[
        Path | None, typer.Option("--config", help="Scoring config (default: the settings path).")
    ] = None,
    out: Annotated[
        Path | None,
        typer.Option("--out", help="JSON output path or directory (default ./backtest-{id}.json)."),
    ] = None,
    symbols: Annotated[
        str | None, typer.Option(help="Comma separated symbols (default: the scored watchlist).")
    ] = None,
) -> None:
    """Replay the daily loop over stored history and store hypothetical results.

    Local mode only. Uses the same scoring and selection code as the daily run, point-in-time
    fundamentals and next-open entries; writes only the backtests schema. Every result is
    hypothetical. Exit 0 completed, 1 failed (for example a look-ahead check), 2 invalid
    arguments or config, 3 database unreachable.
    """
    from datetime import date  # noqa: PLC0415

    from sqlalchemy.exc import SQLAlchemyError  # noqa: PLC0415

    from supertrends.data import db  # noqa: PLC0415
    from supertrends.runs.narrator import DISCLAIMER  # noqa: PLC0415
    from supertrends.trackrecord import backtest_store as store  # noqa: PLC0415

    try:
        first, last = date.fromisoformat(from_), date.fromisoformat(to)
    except ValueError as exc:
        typer.echo(f"invalid date: {from_} {to}", err=True)
        raise typer.Exit(RunExit.USAGE) from exc
    wanted = [s.strip().upper() for s in symbols.split(",") if s.strip()] if symbols else None
    bad = [s for s in wanted or [] if not SYMBOL_RE.fullmatch(s)]
    if bad:
        typer.echo(f"invalid symbol: {', '.join(bad)}", err=True)
        raise typer.Exit(RunExit.USAGE)
    try:
        cfg = load_scoring_config(_config_path(config))
    except ConfigError as exc:
        typer.echo(f"invalid scoring config: {exc}", err=True)
        raise typer.Exit(RunExit.USAGE) from exc
    engine = db.create_db_engine(load_settings())
    try:
        result = store.run_backtest(
            engine, config=cfg, from_date=first, to_date=last, symbols=wanted
        )
        json_path, md_path = store.write_report(result, out)
    except store.BacktestUsageError as exc:
        typer.echo(f"invalid backtest: {exc}", err=True)
        raise typer.Exit(RunExit.USAGE) from exc
    except SQLAlchemyError as exc:
        typer.echo(f"database error: {type(exc).__name__}", err=True)
        raise typer.Exit(RunExit.NOT_NOW) from exc
    finally:
        engine.dispose()
    typer.echo(f"{store.LABEL}: {result.id} {result.state}")
    typer.echo(f"{first} to {last}, {len(result.symbols)} tickers, {len(result.picks)} picks")
    typer.echo(f"json: {json_path}")
    typer.echo(f"markdown: {md_path}")
    typer.echo(DISCLAIMER)
    if result.state != "completed":
        typer.echo(f"backtest failed: {result.error_detail}", err=True)
        raise typer.Exit(RunExit.FAILED)


@app.command("backtest-rules")
def backtest_rules(  # noqa: PLR0912, PLR0913, PLR0915, PLR0917 - one CLI entry point
    from_: Annotated[str, typer.Option("--from", help="First session YYYY-MM-DD.")],
    to: Annotated[str, typer.Option("--to", help="Last session YYYY-MM-DD.")],
    variants: Annotated[
        str | None,
        typer.Option(help="Comma separated variants such as E0X0,E12X2 (default: the config's)."),
    ] = None,
    config: Annotated[
        Path | None, typer.Option("--config", help="Scoring config (default: the settings path).")
    ] = None,
    rules_config: Annotated[
        Path | None,
        typer.Option(
            "--rules-config", help="Rules config (default: backtest_rules.yaml next to --config)."
        ),
    ] = None,
    out: Annotated[
        Path | None,
        typer.Option(
            "--out", help="JSON output path or directory (default ./backtest-rules.json)."
        ),
    ] = None,
    symbols: Annotated[
        str | None, typer.Option(help="Comma separated symbols (default: the scored watchlist).")
    ] = None,
    fixture: Annotated[
        bool, typer.Option("--fixture", help="Use the synthetic fixture bars, no database.")
    ] = False,
    seed: Annotated[int, typer.Option(help="Fixture seed (with --fixture).")] = 20261114,
    trades: Annotated[
        bool, typer.Option("--trades", help="Include every hypothetical trade in the JSON.")
    ] = False,
) -> None:
    """Compare entry-gate and exit-rule variants over the backtest's buy picks (ADR-143).

    Research only: live scoring, selection and picks are unchanged. Writes a JSON, Markdown and
    CSV comparison; with the database it also stores a backtest whose detail view shows the
    table. Every result is hypothetical. Exit 0 completed, 1 failed, 2 invalid arguments or
    config, 3 database unreachable.
    """
    from datetime import date  # noqa: PLC0415

    from sqlalchemy.exc import SQLAlchemyError  # noqa: PLC0415

    from supertrends.data import db  # noqa: PLC0415
    from supertrends.trackrecord import backtest_store as store  # noqa: PLC0415
    from supertrends.trackrecord import rules_backtest as rb  # noqa: PLC0415

    try:
        first, last = date.fromisoformat(from_), date.fromisoformat(to)
    except ValueError as exc:
        typer.echo(f"invalid date: {from_} {to}", err=True)
        raise typer.Exit(RunExit.USAGE) from exc
    if first > last:
        typer.echo(f"invalid backtest: --from {first} is after --to {last}", err=True)
        raise typer.Exit(RunExit.USAGE)
    wanted = [s.strip().upper() for s in symbols.split(",") if s.strip()] if symbols else None
    bad = [s for s in wanted or [] if not SYMBOL_RE.fullmatch(s)]
    if bad:
        typer.echo(f"invalid symbol: {', '.join(bad)}", err=True)
        raise typer.Exit(RunExit.USAGE)
    names = [v.strip().upper() for v in variants.split(",") if v.strip()] if variants else None
    try:
        for v in names or []:
            rb.parse_variant(v)
    except ValueError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(RunExit.USAGE) from exc
    try:
        scoring_path = _config_path(config)
        cfg = load_scoring_config(scoring_path)
        rules = rb.load_rules_config(rules_config or scoring_path.parent / "backtest_rules.yaml")
    except ConfigError as exc:
        typer.echo(f"invalid config: {exc}", err=True)
        raise typer.Exit(RunExit.USAGE) from exc
    if fixture:
        from supertrends.trackrecord import rules_fixture  # noqa: PLC0415

        try:
            comparison = rules_fixture.run_fixture_comparison(
                config=cfg,
                rules=rules,
                from_date=first,
                to_date=last,
                seed=seed,
                symbols=wanted,
                variants=names,
            )
        except ValueError as exc:
            typer.echo(f"invalid backtest: {exc}", err=True)
            raise typer.Exit(RunExit.USAGE) from exc
        results, signals = comparison.results, len(comparison.signals)
        source = f"fixture seed {seed}, bars to {comparison.data_end}"
    else:
        engine = db.create_db_engine(load_settings())
        try:
            result = store.run_backtest(
                engine,
                config=cfg,
                from_date=first,
                to_date=last,
                symbols=wanted,
                rules=rules,
                variants=names,
            )
        except store.BacktestUsageError as exc:
            typer.echo(f"invalid backtest: {exc}", err=True)
            raise typer.Exit(RunExit.USAGE) from exc
        except SQLAlchemyError as exc:
            typer.echo(f"database error: {type(exc).__name__}", err=True)
            raise typer.Exit(RunExit.NOT_NOW) from exc
        finally:
            engine.dispose()
        if result.state != "completed":
            typer.echo(f"backtest failed: {result.error_detail}", err=True)
            raise typer.Exit(RunExit.FAILED)
        results = result.rule_results
        signals = int(result.summary.get("rule_variants", {}).get("signals", 0))
        source = f"backtest {result.id}"
    doc = rb.comparison_document(
        results,
        from_date=first,
        to_date=last,
        signals=signals,
        rules=rules,
        scoring_hash=config_hash(cfg),
        source=source,
        include_trades=trades,
    )
    json_path, md_path, csv_path = rb.write_artifacts(
        doc, out if out is not None else Path("backtest-rules.json")
    )
    typer.echo(rb.render_markdown(doc))
    typer.echo(f"json: {json_path}")
    typer.echo(f"markdown: {md_path}")
    typer.echo(f"csv: {csv_path}")


def _worker_deps(settings: "Settings") -> "RunDeps":
    """Run dependencies for the worker and the demo seed: the scored watchlist (ADR-020)."""
    from supertrends.data.providers.registry import (  # noqa: PLC0415
        fundamentals_provider,
        market_provider,
    )
    from supertrends.runs import orchestrator  # noqa: PLC0415
    from supertrends.runs.narrator import narrator_for  # noqa: PLC0415

    try:
        cfg = load_scoring_config(Path(settings.scoring_config))
    except ConfigError as exc:
        typer.echo(f"invalid scoring config: {exc}", err=True)
        raise typer.Exit(RunExit.USAGE) from exc
    return orchestrator.RunDeps(
        market=market_provider(settings),
        fundamentals=fundamentals_provider(settings),
        config=cfg,
        narrator=narrator_for(settings),
        queued_timeout_seconds=settings.queued_run_timeout_seconds,
        paper_trader=_paper_trader(settings, cfg),
        identity=_identity_source(settings),
        reviewer=_reviewer(settings, cfg),
    )


@app.command()
def worker(
    poll_seconds: Annotated[
        float | None,
        typer.Option("--poll-seconds", help="Seconds between polls (default: settings)."),
    ] = None,
    once: Annotated[
        bool, typer.Option("--once", help="Process at most one queued run, then exit.")
    ] = False,
) -> None:
    """Execute runs queued by `POST /api/v1/runs` (ADR-020, ADR-075).

    Runs the same orchestrator and lock as `run daily`. `--once` exits 0 after one poll
    (`published <run_id>`, `failed <run_id>`, or `idle`); without it the loop runs until SIGTERM.
    """
    import logging  # noqa: PLC0415
    import signal  # noqa: PLC0415
    import threading  # noqa: PLC0415
    from types import FrameType  # noqa: PLC0415

    from sqlalchemy.exc import SQLAlchemyError  # noqa: PLC0415

    from supertrends.data import db  # noqa: PLC0415
    from supertrends.runs import service  # noqa: PLC0415
    from supertrends.runs import worker as worker_loop  # noqa: PLC0415

    settings = load_settings()
    deps = _worker_deps(settings)
    engine = db.create_db_engine(settings)

    def next_queued() -> "RunOutcome | None":
        return service.run_next_queued(engine, deps)

    try:
        if once:
            try:
                outcome = next_queued()
            except SQLAlchemyError as exc:
                typer.echo(f"database error: {type(exc).__name__}", err=True)
                raise typer.Exit(RunExit.NOT_NOW) from exc
            if outcome is None:
                typer.echo("idle")
            else:
                typer.echo(f"{outcome.status} {outcome.run_id}")
            return
        logging.basicConfig(level=logging.INFO)
        stop = threading.Event()

        def on_sigterm(signum: int, frame: FrameType | None) -> None:
            stop.set()

        previous = {s: signal.signal(s, on_sigterm) for s in (signal.SIGTERM, signal.SIGINT)}
        try:
            worker_loop.run_worker(
                next_queued,
                poll_seconds=poll_seconds or settings.worker_poll_seconds,
                stop=stop,
                beat=WORKER_HEARTBEAT.touch,
            )
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)
    finally:
        engine.dispose()


DEMO_DAYS = 60


DEMO_BACKTEST_DAYS = 10


def _demo_backtest(engine: "Engine", sessions: "list[date]") -> str:
    """Run a short backtest over the last seeded sessions so the demo has a hypothetical row.

    Skipped when a completed backtest exists, so a restarted seed does not pile up runs. Raises
    typer.Exit(FAILED) when the backtest does not complete.
    """
    import sqlalchemy as sa  # noqa: PLC0415

    from supertrends.data import db  # noqa: PLC0415
    from supertrends.data.models import BacktestRun  # noqa: PLC0415
    from supertrends.trackrecord import backtest_store as store  # noqa: PLC0415

    with db.session_scope(engine) as session:
        done = session.scalar(
            sa.select(sa.func.count())
            .select_from(BacktestRun)
            .where(BacktestRun.state == "completed")
        )
    if done:
        return "backtest already seeded"
    window = sessions[-DEMO_BACKTEST_DAYS:]
    result = store.run_backtest(
        engine,
        config=load_scoring_config(_config_path(None)),
        from_date=window[0],
        to_date=window[-1],
    )
    if result.state != "completed":
        typer.echo(f"demo backtest failed: {result.error_detail}", err=True)
        raise typer.Exit(RunExit.FAILED)
    return f"{store.LABEL}: {result.id} {len(result.picks)} picks"


@demo_app.command("seed")
def demo_seed(
    days: Annotated[
        int, typer.Option("--days", min=1, help="Trading days of history to replay.")
    ] = DEMO_DAYS,
) -> None:
    """Replay the last N XNYS sessions through the daily orchestrator (demo mode only).

    Seeds the watchlist, then runs each session oldest first with trigger `demo`, skipping a
    date that already has a published run, so a restarted seed resumes. The sessions end at
    SUPERTRENDS_FIXTURE_END_DATE (default: the last completed session). Exit 0 all published,
    1 a run failed, 2 not in demo mode or invalid settings, 3 database unreachable.
    """
    from datetime import date, timedelta  # noqa: PLC0415

    from sqlalchemy.exc import SQLAlchemyError  # noqa: PLC0415

    from supertrends.data import calendar, db  # noqa: PLC0415
    from supertrends.data import watchlist as wl  # noqa: PLC0415
    from supertrends.runs import orchestrator, service  # noqa: PLC0415

    try:
        settings = load_settings()
    except ConfigError as exc:
        typer.echo(f"invalid settings: {exc}", err=True)
        raise typer.Exit(RunExit.USAGE) from exc
    if not settings.demo:
        typer.echo("demo seed runs only with SUPERTRENDS_DEMO=1", err=True)
        raise typer.Exit(RunExit.USAGE)
    deps = _worker_deps(settings)
    end = (
        date.fromisoformat(settings.fixture_end_date)
        if settings.fixture_end_date
        else calendar.last_completed_session()
    )
    # Twice the calendar span of N sessions always holds N sessions (about 252 per 365 days).
    span = timedelta(days=days * 2 + 14)
    sessions = calendar.sessions_between(end - span, end)[-days:]
    engine = db.create_db_engine(settings)
    published = 0
    failed = False
    try:
        wl.seed_if_empty(wl.NamedPermissiveResolver(deps.market))
        for day in sessions:
            if service.published_run_for_date(engine, day) is not None:
                typer.echo(f"{day} already published")
                continue
            outcome = orchestrator.execute_run(engine, deps, trade_date=day, trigger="demo")
            detail = f" ({outcome.error_code})" if outcome.error_code else ""
            typer.echo(f"{day} {outcome.status}{detail}")
            if outcome.status == "published":
                published += 1
            else:
                failed = True
        if not failed:
            typer.echo(_demo_backtest(engine, sessions))
    except SQLAlchemyError as exc:
        typer.echo(f"database error: {type(exc).__name__}", err=True)
        raise typer.Exit(RunExit.NOT_NOW) from exc
    finally:
        engine.dispose()
    if failed:
        raise typer.Exit(RunExit.FAILED)
    typer.echo(f"demo seeded: {published} runs published, latest {end}")


def main() -> None:
    """Console script entry point."""
    app()


def _identity_source(settings: "Settings") -> "IdentitySource | None":
    """Company name and exchange from the Alpaca paper asset catalog when a paper key is set."""
    from supertrends.trading.service import build_identity_source  # noqa: PLC0415

    return build_identity_source(settings)


def _reviewer(settings: "Settings", cfg: "ScoringConfig") -> "Reviewer | None":
    """Advisory model reviews after publish (ADR-138). Off unless SUPERTRENDS_MODEL_REVIEW."""
    from supertrends.review.service import build_reviewer  # noqa: PLC0415

    return build_reviewer(settings, cfg)


def _paper_trader(settings: "Settings", cfg: "ScoringConfig") -> "PaperTrader":
    """The opt-in paper trader (ADR-136). Off unless SUPERTRENDS_TRADING_ENABLED and a key pair."""
    from supertrends.trading.service import build_paper_trader  # noqa: PLC0415

    return build_paper_trader(
        settings, st_atr_length=cfg.supertrend.atr_length, st_factor=cfg.supertrend.factor
    )
