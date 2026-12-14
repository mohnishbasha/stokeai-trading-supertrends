# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Run a backtest against Postgres and write its results (ARCHITECTURE section 4.4, ADR-102).

Reads stored bars, fundamentals and earnings (point in time) and writes only the `backtests`
schema, plus the config document under `config_versions` (the run's foreign key). It never
writes `public.runs`, `recommendations` or `outcomes`, and never takes the run advisory lock, so
it can run next to a daily run. Every result carries `hypothetical: true` and the disclaimer.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from sqlalchemy import Engine

from supertrends.data.calendar import sessions_between
from supertrends.data.db import session_scope
from supertrends.data.fundamentals_store import FundamentalsContext, load_fundamentals_context
from supertrends.data.models import (
    BacktestEquity,
    BacktestOutcome,
    BacktestPick,
    BacktestRun,
    BarDaily,
)
from supertrends.data.snapshots import load_bundle
from supertrends.runs.ids import new_ulid
from supertrends.runs.narrator import DISCLAIMER
from supertrends.runs.repo import ensure_config_version, scored_watchlist_symbols
from supertrends.scoring.config import ScoringConfig
from supertrends.scoring.factor import FactorRegistry
from supertrends.scoring.snapshot import compute_snapshot
from supertrends.trackrecord import backtest as bt
from supertrends.trackrecord import rules_backtest as rb
from supertrends.trackrecord.stats import OutcomeRow as StatOutcome
from supertrends.trackrecord.stats import PickRecord, StatRow, compute_stats
from supertrends.version import get_commit, get_version

__all__ = [
    "LABEL",
    "BacktestResult",
    "BacktestUsageError",
    "pick_records",
    "render_markdown",
    "report_document",
    "run_backtest",
    "write_report",
]

log = logging.getLogger(__name__)

LABEL = "Backtest (hypothetical)"
DETAIL_LIMIT = 500


class BacktestUsageError(ValueError):
    """The arguments cannot describe a backtest (empty or inverted range, no symbols)."""


@dataclass(frozen=True)
class BacktestResult:
    """What one backtest produced. `state` is `completed` or `failed`."""

    id: str
    state: str
    from_date: date
    to_date: date
    config_hash: str
    symbols: list[str]
    summary: dict[str, Any]
    picks: list[bt.BacktestPickRow] = field(default_factory=list)
    equity_curve: list[bt.EquityRow] = field(default_factory=list)
    stats: list[StatRow] = field(default_factory=list)
    error_detail: str | None = None
    rule_results: list[rb.VariantResult] = field(default_factory=list)


def _validate(from_date: date, to_date: date) -> list[date]:
    if from_date > to_date:
        msg = f"--from {from_date.isoformat()} is after --to {to_date.isoformat()}"
        raise BacktestUsageError(msg)
    sessions = sessions_between(from_date, to_date)
    if not sessions:
        msg = f"no trading session between {from_date.isoformat()} and {to_date.isoformat()}"
        raise BacktestUsageError(msg)
    return sessions


def pick_records(
    backtest_id: str, config_hash: str, picks: Sequence[bt.BacktestPickRow]
) -> list[PickRecord]:
    """The picks as `PickRecord`s, the input of the live statistics functions (TS-BKT-014)."""
    return [
        PickRecord(
            recommendation_id=f"{backtest_id}:{p.trade_date}:{p.side}:{p.rank}",
            trade_date=p.trade_date,
            symbol=p.symbol,
            side=p.side,
            rank=p.rank,
            band=p.band,
            display_score=float(p.display_score),
            confidence=p.confidence,
            config_hash=config_hash,
            entry_price=p.entry_price,
            entry_date=p.entry_date,
            outcomes={
                h: StatOutcome(o.pick_return, o.benchmark_return, o.excess_return)
                for h, o in p.outcomes.items()
            },
        )
        for p in picks
    ]


def _stat_json(row: StatRow) -> dict[str, Any]:
    worst = row.worst
    return {
        "side": row.side,
        "horizon_days": row.horizon_days,
        "band": row.band,
        "n": row.n,
        "small_sample": row.small_sample,
        "hit_rate": row.hit_rate,
        "mean_excess_pct": row.mean_excess_pct,
        "median_excess_pct": row.median_excess_pct,
        "worst": None
        if worst is None
        else {
            "ticker": worst.ticker,
            "date": worst.date.isoformat(),
            "excess_pct": worst.excess_pct,
        },
    }


def report_document(result: BacktestResult) -> dict[str, Any]:
    """The JSON artifact: hypothetical label, disclaimer, parameters, statistics, picks, curve."""
    return {
        "hypothetical": True,
        "label": LABEL,
        "disclaimer": DISCLAIMER,
        "id": result.id,
        "state": result.state,
        "from_date": result.from_date.isoformat(),
        "to_date": result.to_date.isoformat(),
        "config_hash": result.config_hash,
        "tickers": result.symbols,
        "summary": result.summary,
        "stats": [_stat_json(r) for r in result.stats],
        "picks": [
            {
                "trade_date": p.trade_date.isoformat(),
                "side": p.side,
                "rank": p.rank,
                "symbol": p.symbol,
                "display_score": float(p.display_score),
                "confidence": p.confidence,
                "band": p.band,
                "entry_date": None if p.entry_date is None else p.entry_date.isoformat(),
                "entry_price": p.entry_price,
                "outcomes": {
                    str(h): {
                        "exit_date": o.exit_date.isoformat(),
                        "pick_return": o.pick_return,
                        "benchmark_return": o.benchmark_return,
                        "excess_return": o.excess_return,
                    }
                    for h, o in sorted(p.outcomes.items())
                },
            }
            for p in result.picks
        ],
        "equity_curve": [
            {"date": e.date.isoformat(), "strategy": e.strategy, "benchmark": e.benchmark}
            for e in result.equity_curve
        ],
    }


def render_markdown(result: BacktestResult) -> str:
    """The Markdown summary: label and disclaimer first, then parameters and overall statistics."""
    lines = [
        f"# {LABEL}",
        "",
        f"**Hypothetical results.** {DISCLAIMER}",
        "",
        f"- Backtest: `{result.id}` ({result.state})",
        f"- Range: {result.from_date.isoformat()} to {result.to_date.isoformat()}",
        f"- Tickers: {len(result.symbols)}",
        f"- Config hash: `{result.config_hash}`",
        f"- Picks: {len(result.picks)}",
        "",
        "## Statistics (excess return versus SPY, hypothetical)",
        "",
        "| Side | Horizon | n | Hit rate | Mean excess % | Median excess % | Small sample |",
        "|---|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {r.side} | {r.horizon_days}d | {r.n} | {r.hit_rate:.1%} | {r.mean_excess_pct:.2f} "
        f"| {r.median_excess_pct:.2f} | {'yes' if r.small_sample else 'no'} |"
        for r in result.stats
        if r.band is None
    ]
    if result.equity_curve:
        last = result.equity_curve[-1]
        lines += [
            "",
            "## Equity curve (equal weight daily buys, hold 5 sessions, hypothetical)",
            "",
            f"From 100 on {result.equity_curve[0].date.isoformat()}: strategy "
            f"{last.strategy:.2f}, SPY {last.benchmark:.2f} on {last.date.isoformat()}.",
        ]
    if result.error_detail:
        lines += ["", f"Failed: {result.error_detail}"]
    lines += [
        "",
        "Hypothetical performance is not a track record and does not predict results.",
        "",
    ]
    return "\n".join(lines)


def write_report(result: BacktestResult, out: Path | None) -> tuple[Path, Path]:
    """Write the JSON and Markdown artifacts and return their paths.

    `out` is the JSON path (the Markdown goes next to it with `.md`), a directory, or None for
    `./backtest-{id}.json`.
    """
    default = f"backtest-{result.id}.json"
    json_path = Path(default) if out is None else (out / default if out.is_dir() else out)
    md_path = json_path.with_suffix(".md")
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(
        json.dumps(report_document(result), indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    md_path.write_text(render_markdown(result), encoding="utf-8")
    return json_path, md_path


def _load_bars(engine: Engine, symbols: Sequence[str], data_end: date) -> dict[str, bt.SymbolBars]:
    wanted = sorted({*symbols, *bt.MARKET_SYMBOLS, bt.BENCHMARK})
    bars: dict[str, bt.SymbolBars] = {}
    with session_scope(engine) as session:
        for symbol in wanted:
            bundle = load_bundle(session, symbol, data_end)
            if bundle is not None:
                bars[symbol] = bt.SymbolBars.from_bundle(bundle)
    return bars


def _insert_run(
    engine: Engine, config: ScoringConfig, from_date: date, to_date: date, tickers: int
) -> tuple[str, str]:
    backtest_id = new_ulid()
    with session_scope(engine) as session:
        digest = ensure_config_version(session, config)
        session.flush()
        session.add(
            BacktestRun(
                id=backtest_id,
                from_date=from_date,
                to_date=to_date,
                config_hash=digest,
                code_version=f"{get_version()} ({get_commit()})",
                state="running",
                tickers=tickers,
                summary={"hypothetical": True},
            )
        )
    return backtest_id, digest


def _write_results(
    engine: Engine,
    result: BacktestResult,
) -> None:
    with session_scope(engine) as session:
        session.add_all(
            BacktestPick(
                backtest_id=result.id,
                trade_date=p.trade_date,
                symbol=p.symbol,
                side=p.side,
                rank=p.rank,
                display_score=p.display_score,
                confidence=p.confidence,
                band=p.band,
                evidence=p.evidence,
                entry_price=p.entry_price,
                entry_date=p.entry_date,
            )
            for p in result.picks
        )
        session.flush()
        session.add_all(
            BacktestOutcome(
                backtest_id=result.id,
                trade_date=p.trade_date,
                side=p.side,
                rank=p.rank,
                horizon_days=h,
                pick_return=o.pick_return,
                benchmark_return=o.benchmark_return,
                excess_return=o.excess_return,
            )
            for p in result.picks
            for h, o in p.outcomes.items()
        )
        session.add_all(
            BacktestEquity(
                backtest_id=result.id,
                date=e.date,
                strategy_equity=e.strategy,
                benchmark_equity=e.benchmark,
            )
            for e in result.equity_curve
        )


def _finish(engine: Engine, result: BacktestResult) -> None:
    with session_scope(engine) as session:
        session.execute(
            sa.update(BacktestRun)
            .where(BacktestRun.id == result.id)
            .values(
                state=result.state,
                finished_at=datetime.now(UTC),
                summary=result.summary,
                error_detail=result.error_detail,
            )
        )


def _summary(
    days: Sequence[bt.DayResult], picks: Sequence[bt.BacktestPickRow], stats: Sequence[StatRow]
) -> dict[str, Any]:
    return {
        "hypothetical": True,
        "disclaimer": DISCLAIMER,
        "sessions": len(days),
        "picks": len(picks),
        "buys": sum(1 for p in picks if p.side == "buy"),
        "sells": sum(1 for p in picks if p.side == "sell"),
        "stats": [_stat_json(r) for r in stats if r.band is None],
    }


def run_backtest(  # noqa: PLR0913 - keyword-only backtest parameters
    engine: Engine,
    *,
    config: ScoringConfig,
    from_date: date,
    to_date: date,
    symbols: Sequence[str] | None = None,
    registry: FactorRegistry | None = None,
    snapshot_fn: bt.SnapshotFn = compute_snapshot,
    lookahead_samples: int = bt.DEFAULT_LOOKAHEAD_SAMPLES,
    rules: rb.RulesConfig | None = None,
    variants: Sequence[str] | None = None,
) -> BacktestResult:
    """Replay `from_date` to `to_date` and store the hypothetical results; never raises on a
    replay failure (the run is stored as `failed` and the result says why).

    With `rules`, the replay's buy picks also go through the entry-gate and exit-rule variants
    (ADR-143); the comparison, without its trade list, is stored as `summary.rule_variants`.
    `symbols` None means the scored watchlist. Raises BacktestUsageError for an inverted range,
    a range without a session, or no symbols. Needs stored bars (run `supertrends ingest`).
    """
    sessions = _validate(from_date, to_date)
    if symbols is None:
        with session_scope(engine) as session:
            symbols = scored_watchlist_symbols(session)
    names = sorted({s.strip().upper() for s in symbols if s.strip()})
    if not names:
        msg = "no symbols to backtest: the scored watchlist is empty"
        raise BacktestUsageError(msg)
    backtest_id, digest = _insert_run(engine, config, from_date, to_date, len(names))
    started = time.monotonic()
    base = BacktestResult(backtest_id, "failed", from_date, to_date, digest, names, {})
    try:
        with session_scope(engine) as session:
            data_end = session.scalar(
                sa.select(sa.func.max(BarDaily.date)).where(BarDaily.symbol == bt.BENCHMARK)
            )
        if data_end is None:
            msg = f"benchmark data unavailable: no stored {bt.BENCHMARK} bars"
            raise BacktestUsageError(msg)
        bars = _load_bars(engine, names, data_end)
        if bt.BENCHMARK not in bars:  # pragma: no cover - data_end exists, so SPY has bars
            msg = f"benchmark data unavailable: {bt.BENCHMARK}"
            raise BacktestUsageError(msg)

        earnings: dict[tuple[date, str], int | None] = {}

        def fundamentals_at(syms: Sequence[str], day: date) -> dict[str, FundamentalsContext]:
            with session_scope(engine) as session:
                found = load_fundamentals_context(session, syms, day)
            earnings.update({(day, s): ctx.days_to_earnings for s, ctx in found.items()})
            return found

        days = bt.replay(
            symbols=names,
            sessions=sessions,
            bars=bars,
            config=config,
            fundamentals_at=fundamentals_at,
            registry=registry,
            snapshot_fn=snapshot_fn,
            lookahead_samples=lookahead_samples,
        )
        picks = bt.measure_outcomes(days, bars, data_end)
        curve = bt.build_equity_curve(picks, bars, data_end)
        stats = compute_stats(
            pick_records(backtest_id, digest, picks),
            small_sample_n=config.track_record.small_sample,
        )
        summary = _summary(days, picks, stats)
        rule_results: list[rb.VariantResult] = []
        if rules is not None:
            signals = rb.signals_from_days(days, earnings)
            rule_results = rb.run_variants(
                signals=signals,
                bars=bars,
                scoring=config,
                rules=rules,
                last_closed=data_end,
                variants=variants,
                lookahead_samples=lookahead_samples,
            )
            summary["rule_variants"] = rb.comparison_document(
                rule_results,
                from_date=from_date,
                to_date=to_date,
                signals=len(signals),
                rules=rules,
                scoring_hash=digest,
                source=f"backtest {backtest_id}",
            )
        summary["duration_seconds"] = round(time.monotonic() - started, 3)
        result = BacktestResult(
            backtest_id,
            "completed",
            from_date,
            to_date,
            digest,
            names,
            summary,
            picks,
            curve,
            stats,
            rule_results=rule_results,
        )
        _write_results(engine, result)
    except Exception as exc:
        log.exception("backtest %s failed", backtest_id)
        detail = f"{type(exc).__name__}: {exc}"[:DETAIL_LIMIT]
        result = BacktestResult(
            base.id,
            "failed",
            from_date,
            to_date,
            digest,
            names,
            {"hypothetical": True, "disclaimer": DISCLAIMER},
            error_detail=detail,
        )
    _finish(engine, result)
    return result
