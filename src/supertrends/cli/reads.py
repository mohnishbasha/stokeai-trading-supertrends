# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Read commands that work in both modes: today, analyze, rank, status, track-record (S7-T01).

Each command calls the API route through `supertrends.cli.client` (in process or remote) and
either prints the API body as one JSON document (`--json`) or renders it as text. Text output
that shows a pick always ends with the disclaimer paragraph from the response.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from typing import Annotated, Any

import typer

from supertrends.cli.client import ApiError, Exit, Mode, api_client, call

__all__ = ["RANK_TOP_MAX", "mode_of", "register"]

SYMBOL_RE = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")
RANK_TOP_DEFAULT = 20
RANK_TOP_MAX = 300
RANK_PAGE = 200  # `GET /rankings` caps `limit` at 200
TRACK_RECORD_PAGE = 100
ARROW = {"buy": "BUY ↑", "sell": "SELL ↓"}

JsonOpt = Annotated[bool, typer.Option("--json", help="Print one JSON document (API schema).")]
DateOpt = Annotated[str | None, typer.Option("--date", help="Trade date YYYY-MM-DD.")]


def mode_of(ctx: typer.Context) -> Mode:
    """The mode the root callback stored (in-process by default)."""
    obj = ctx.find_root().obj
    return obj if isinstance(obj, Mode) else Mode()


def fail(message: str, code: Exit) -> typer.Exit:
    """Print `message` to stderr and return the exit to raise."""
    typer.echo(message, err=True)
    return typer.Exit(int(code))


def parse_date(value: str | None, flag: str = "--date") -> dt.date | None:
    if value is None:
        return None
    try:
        return dt.date.fromisoformat(value)
    except ValueError:
        raise fail(f"invalid {flag} {value!r}: expected YYYY-MM-DD", Exit.USAGE) from None


def parse_symbol(value: str) -> str:
    symbol = value.strip().upper()
    if not SYMBOL_RE.fullmatch(symbol):
        raise fail(f"invalid symbol {value!r}", Exit.USAGE)
    return symbol


def fetch(ctx: typer.Context, path: str, params: dict[str, Any] | None = None) -> Any:
    """GET one route; an API error becomes its exit code with the detail on stderr."""
    try:
        with api_client(mode_of(ctx)) as client:
            return call(client, "GET", path, params=params)
    except ApiError as exc:
        raise fail(str(exc), exc.exit_code) from exc


def emit_json(body: Any) -> None:
    typer.echo(json.dumps(body, separators=(",", ":"), ensure_ascii=False))


def _fmt(value: Any, spec: str = ".1f") -> str:
    return "-" if value is None else format(value, spec)


def _st_state(block: dict[str, Any]) -> str:
    def word(d: Any) -> str:
        return {1: "up", -1: "down"}.get(d, "-")

    flip = block.get("bars_since_flip")
    since = f", {flip} bars since flip" if flip is not None else ""
    return f"daily {word(block.get('dir_d'))}, weekly {word(block.get('dir_w'))}{since}"


def _render_pick(p: dict[str, Any]) -> list[str]:
    inv = p.get("invalidation") or {}
    levels = p.get("levels") or {}
    move = levels.get("expected_move_1d")
    lines = [
        f"#{p['rank']} {ARROW[p['side']]} {p['ticker']}  score {_fmt(p['display_score'])} "
        f"({p['band']}), confidence {p['confidence']}",
        f"   Supertrend: {_st_state(p.get('supertrend') or {})}",
        f"   Invalidation: {_fmt(inv.get('level'), '.2f')} ({inv.get('rule') or '-'})",
    ]
    if move is not None:
        lines.append(f"   Expected 1-day move: ±{_fmt(move, '.2f')}")
    narrative = p.get("narrative") or {}
    if narrative.get("text"):
        lines.append(f"   {narrative['text']}")
    return lines


def render_today(body: dict[str, Any]) -> str:
    out = [
        f"Super Trends picks for {body['date']} (run {body['run_id']}, "
        f"regime {body.get('market_regime') or '-'})",
        "",
    ]
    picks = [*body["buys"], *body["sells"]]
    if not picks:
        out.append("No ticker qualified today.")
    for pick in picks:
        out.extend(_render_pick(pick))
        out.append("")
    if body["also_qualified"]:
        also = ", ".join(f"{a['ticker']} ({a['side']})" for a in body["also_qualified"])
        out.append(f"Also qualified: {also}")
    misses = body.get("nearest_miss") or {}
    for side in ("buy", "sell"):
        miss = misses.get(side)
        if miss:
            out.append(
                f"Nearest {side} miss: {miss['ticker']} {_fmt(miss['display_score'])} "
                f"({miss['reason']})"
            )
    out.extend(["", body["disclaimer"]])
    return "\n".join(out)


def render_analysis(body: dict[str, Any]) -> str:
    out = [
        f"{body['ticker']} {body.get('name') or ''}".rstrip()
        + f" on {body['date']} (run {body['run_id']})",
        f"Status: {body['status']}"
        + (f" ({body['exclusion_reason']})" if body.get("exclusion_reason") else ""),
        f"Score {_fmt(body.get('display_score'))} band {body.get('band') or '-'} "
        f"confidence {_fmt(body.get('confidence'), 'd')} regime {body.get('regime') or '-'} "
        f"market {body.get('market_regime') or '-'}",
        "",
        f"{'factor':<16}{'score':>8}{'weight':>8}{'contrib':>9}  quality  reasons",
    ]
    for f in body["factors"]:
        reasons = "; ".join(f["reasons"])
        out.append(
            f"{f['id']:<16}{_fmt(f['score']):>8}{_fmt(f['weight']):>8}"
            f"{_fmt(f['contribution'], '.2f'):>9}  {f['quality']:<8} {reasons}"
        )
    out.append("")
    out.append(f"Supertrend: {_st_state(body.get('supertrend') or {})}")
    levels = body.get("levels") or {}
    if levels:
        out.append("Levels: " + ", ".join(f"{k} {v}" for k, v in sorted(levels.items())))
    if body.get("adjustments"):
        out.append("Adjustments: " + json.dumps(body["adjustments"], ensure_ascii=False))
    narrative = body.get("narrative") or {}
    if narrative.get("text"):
        out.extend(["", narrative["text"]])
    out.extend(["", body["disclaimer"]])
    return "\n".join(out)


def render_rank(body: dict[str, Any]) -> str:
    out = [
        f"Rankings for {body['date']} (run {body['run_id']}): "
        f"{len(body['items'])} of {body['total']}",
        f"{'rank':>4}  {'ticker':<8}{'score':>7}  {'band':<12}{'conf':>5}  picked",
    ]
    for item in body["items"]:
        picked = ARROW.get(item.get("picked") or "", item.get("picked") or "")
        out.append(
            f"{item['rank']:>4}  {item['ticker']:<8}{_fmt(item['display_score']):>7}  "
            f"{item['band']:<12}{item['confidence']:>5}  {picked}"
        )
    out.extend(["", body["disclaimer"]])
    return "\n".join(out)


def render_status(body: dict[str, Any]) -> str:
    lic = body["license"]
    latest = body.get("latest_run")
    active = body.get("active_run")
    fresh = body["data_freshness"]
    prov = body["providers"]
    llm = body["llm"]
    out = [
        f"supertrends {body['version']} ({body['commit']}) env {body['env']}"
        + (" [demo]" if body.get("demo") else ""),
        f"{lic['notice']} {lic['source_url']}",
        "latest run: "
        + (
            f"{latest['id']} {latest['trade_date']} {latest['state']}"
            if latest
            else "none (no run yet)"
        ),
        "active run: "
        + (f"{active['id']} {active['trade_date']} {active['state']}" if active else "none"),
        f"last completed session: {body['last_completed_session']}; latest bars "
        f"{fresh.get('latest_bar_date') or '-'}; stale tickers {fresh['stale_tickers']}",
        f"market provider: {prov['market']['name']} {prov['market']['status']}",
        f"fundamentals provider: {prov['fundamentals']['name']} {prov['fundamentals']['status']}",
        f"narrative: {llm['provider']} {llm['status']}",
        f"scoring: version {body['scoring']['version']} {body['scoring']['hash']}",
        f"next scheduled run: {body.get('next_scheduled_run') or '-'}",
    ]
    return "\n".join(out)


def render_track_record(body: dict[str, Any]) -> str:
    out = [
        "Track record (published picks, measured against SPY)",
        f"{'side':<5}{'horizon':>8}  {'band':<12}{'n':>5}{'hit':>7}{'mean':>8}{'median':>8}",
    ]
    for s in body["stats"]:
        label = "  small sample" if s["small_sample"] else ""
        out.append(
            f"{s['side']:<5}{s['horizon_days']:>7}d  {s['band'] or 'all':<12}{s['n']:>5}"
            f"{s['hit_rate'] * 100:>6.0f}%{s['mean_excess_pct']:>7.2f}%"
            f"{s['median_excess_pct']:>7.2f}%{label}"
        )
    out.extend(["", body["disclaimer"]])
    return "\n".join(out)


def today(ctx: typer.Context, date: DateOpt = None, as_json: JsonOpt = False) -> None:
    """Today's picks (or a date's): cards, also qualified, nearest miss, disclaimer."""
    day = parse_date(date)
    body = (
        fetch(ctx, "/recommendations", {"date": day.isoformat()})
        if day
        else fetch(ctx, "/recommendations/latest")
    )
    if as_json:
        emit_json(body)
    else:
        typer.echo(render_today(body))


def analyze(
    ctx: typer.Context,
    ticker: Annotated[str, typer.Argument(help="Ticker symbol.")],
    date: DateOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """Factor table, levels, regime, and adjustments of one ticker."""
    symbol = parse_symbol(ticker)
    day = parse_date(date)
    body = fetch(ctx, f"/tickers/{symbol}/analysis", {"date": day.isoformat() if day else None})
    if as_json:
        emit_json(body)
    else:
        typer.echo(render_analysis(body))


def rank(
    ctx: typer.Context,
    date: DateOpt = None,
    top: Annotated[
        int, typer.Option("--top", min=1, max=RANK_TOP_MAX, help="Rows to show (max 300).")
    ] = RANK_TOP_DEFAULT,
    group: Annotated[str | None, typer.Option("--group", help="Watchlist group slug.")] = None,
    as_json: JsonOpt = False,
) -> None:
    """The ranked table of every scored ticker."""
    day = parse_date(date)
    params: dict[str, Any] = {"date": day.isoformat() if day else None, "group": group}
    body = fetch(ctx, "/rankings", {**params, "limit": min(top, RANK_PAGE), "offset": 0})
    items = list(body["items"])
    while len(items) < min(top, body["total"]):
        page = fetch(
            ctx,
            "/rankings",
            {
                **params,
                "date": body["date"],
                "limit": min(top - len(items), RANK_PAGE),
                "offset": len(items),
            },
        )
        if not page["items"]:
            break
        items.extend(page["items"])
    body = {**body, "items": items[:top], "limit": top, "offset": 0}
    if as_json:
        emit_json(body)
    else:
        typer.echo(render_rank(body))


def status(ctx: typer.Context, as_json: JsonOpt = False) -> None:
    """Version, license notice, latest run, freshness, provider and LLM health.

    Exits 3 when nothing has been published yet or the API is not ready.
    """
    body = fetch(ctx, "/status")
    if as_json:
        emit_json(body)
    else:
        typer.echo(render_status(body))
    latest = body.get("latest_run")
    if latest is None or latest.get("published_at") is None:
        raise typer.Exit(int(Exit.NOT_READY))


def track_record(  # noqa: PLR0913, PLR0917 (CLI flags)
    ctx: typer.Context,
    from_: Annotated[str | None, typer.Option("--from", help="First trade date.")] = None,
    to: Annotated[str | None, typer.Option("--to", help="Last trade date.")] = None,
    side: Annotated[str | None, typer.Option("--side", help="buy or sell.")] = None,
    band: Annotated[str | None, typer.Option("--band", help="Band filter.")] = None,
    config: Annotated[str | None, typer.Option("--config", help="Config hash sha256:...")] = None,
    refresh: Annotated[
        bool, typer.Option("--refresh", help="Measure outcomes first (local only).")
    ] = False,
    as_json: JsonOpt = False,
) -> None:
    """Hit rate and excess return of past picks, with sample sizes."""
    if side is not None and side not in ("buy", "sell"):
        raise fail(f"invalid --side {side!r}: expected buy or sell", Exit.USAGE)
    start, end = parse_date(from_, "--from"), parse_date(to, "--to")
    if refresh:
        if mode_of(ctx).remote:
            raise fail("--refresh is local only", Exit.USAGE)
        _refresh_outcomes()
    params = {
        "from": start.isoformat() if start else None,
        "to": end.isoformat() if end else None,
        "side": side,
        "band": band,
        "config": config,
        "limit": TRACK_RECORD_PAGE,
    }
    body = fetch(ctx, "/track-record", params)
    if as_json:
        emit_json(body)
    else:
        typer.echo(render_track_record(body))


def _refresh_outcomes() -> None:
    from sqlalchemy.exc import SQLAlchemyError  # noqa: PLC0415 (keeps CLI start-up fast)

    from supertrends.data import db  # noqa: PLC0415
    from supertrends.trackrecord.outcomes import refresh_outcomes  # noqa: PLC0415

    engine = db.create_db_engine()
    try:
        result = refresh_outcomes(engine)
    except SQLAlchemyError as exc:
        raise fail(f"database error: {type(exc).__name__}", Exit.NOT_READY) from exc
    finally:
        engine.dispose()
    typer.echo(
        f"outcomes refreshed: entries_filled={result.entries_filled} "
        f"outcomes_inserted={result.outcomes_inserted}",
        err=True,
    )


def register(app: typer.Typer) -> None:
    """Add the read commands to the root app."""
    app.command("today")(today)
    app.command("analyze")(analyze)
    app.command("rank")(rank)
    app.command("status")(status)
    app.command("track-record")(track_record)
