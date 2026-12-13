# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Paper-trade read endpoints under /api/v1 (ADR-136, FR-1517, FR-1518, FR-1522 to FR-1524).

Read only, open like the other reads, and never call Alpaca. No endpoint accepts a key or places
an order: orders come only from the daily run after `published`, and only when the owner opted in
server-side. Unknown query parameters are rejected with 422.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import asdict
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from supertrends.api.deps import EngineDep, ScoringConfigDep, SettingsDep
from supertrends.api.routes.read import SYMBOL_RE, reject_unknown_query
from supertrends.api.schemas import trades as m
from supertrends.data.models import PaperOrder
from supertrends.runs.narrator import DISCLAIMER
from supertrends.trading import journal, repo

router = APIRouter(dependencies=[Depends(reject_unknown_query)], tags=["trades"])

Status = Literal[
    "skipped",
    "pending",
    "submitted",
    "filled",
    "closing",
    "closed",
    "canceled",
    "rejected",
    "error",
]


def _trade(o: PaperOrder) -> m.PaperTrade:
    return m.PaperTrade(
        id=o.id,
        run_id=o.run_id,
        recommendation_id=o.recommendation_id,
        trade_date=o.trade_date,
        symbol=o.symbol,
        side="sell" if o.side == "sell" else "buy",
        status=o.status,
        alpaca_status=o.alpaca_status,
        skip_reason=o.skip_reason,
        client_ref=o.client_order_id,
        shares=float(o.shares),
        notional_usd=float(o.notional_usd),
        reference_price=o.reference_price,
        limit_price=o.limit_price,
        stop_price=o.stop_price,
        invalidation_level=o.invalidation_level,
        atr=o.atr,
        submitted_at=o.submitted_at,
        filled_at=o.filled_at,
        filled_shares=o.filled_shares,
        filled_avg_price=o.filled_avg_price,
        exit_due_date=o.exit_due_date,
        exit_reason=o.exit_reason,
        exit_at=o.exit_at,
        exit_price=o.exit_price,
        realized_pl=o.realized_pl,
        last_price=o.last_price,
        unrealized_pl=o.unrealized_pl,
    )


@router.get(
    "/trades",
    response_model=m.TradeListResponse,
    summary="Simulated paper trades (opt-in)",
)
def list_trades(  # noqa: PLR0913, PLR0917 (FastAPI parameters)
    engine: EngineDep,
    run_date: Annotated[dt.date | None, Query(description="Trade date of the run.")] = None,
    status: Status | None = None,
    symbol: Annotated[str | None, Query(pattern=SYMBOL_RE.pattern)] = None,
    limit: Annotated[int, Query(ge=1, le=repo.PAGE_MAX)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> m.TradeListResponse:
    """Paper trades, newest trade date first. Empty when paper trading was never enabled."""
    rows, total = repo.list_trades(
        engine,
        repo.TradeFilters(run_date=run_date, status=status, symbol=symbol),
        limit=limit,
        offset=offset,
    )
    return m.TradeListResponse(
        filters=m.TradeListFilters(run_date=run_date, status=status, symbol=symbol),
        items=[_trade(o) for o in rows],
        total=total,
        limit=limit,
        offset=offset,
        disclaimer=DISCLAIMER,
    )


@router.get(
    "/trades/active",
    response_model=m.ActiveTradesResponse,
    summary="Open paper trades and the exit each gets from the next run",
)
def active_trades(engine: EngineDep, cfg: ScoringConfigDep) -> m.ActiveTradesResponse:
    """Every open paper trade with its exit check: the same check the daily run applies, so a
    trade flagged here is exited by the next run (FR-1523, FR-1524).
    """
    book = journal.active_trades(
        engine, st_atr_length=cfg.supertrend.atr_length, st_factor=cfg.supertrend.factor
    )
    return m.ActiveTradesResponse(
        as_of=book.as_of,
        items=[
            m.ActiveTradeOut(
                trade=_trade(a.order),
                exit_signal=a.exit_signal,
                exit_sent=a.exit_sent,
                last_close=a.last_close,
                supertrend_line=a.supertrend_line,
                sessions_held=a.sessions_held,
                stop_distance_pct=a.stop_distance_pct,
                line_distance_pct=a.line_distance_pct,
                current_stop=a.current_stop,
            )
            for a in book.items
        ],
        disclaimer=DISCLAIMER,
    )


@router.get(
    "/trades/journal",
    response_model=m.JournalResponse,
    summary="Journal of executed paper trades",
)
def trade_journal(
    engine: EngineDep,
    symbol: Annotated[str | None, Query(pattern=SYMBOL_RE.pattern)] = None,
    outcome: Literal["open", "closed"] | None = None,
    limit: Annotated[int, Query(ge=1, le=repo.PAGE_MAX)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> m.JournalResponse:
    """One entry per filled paper trade, newest fill first (FR-1522)."""
    rows, total = journal.journal(
        engine, journal.JournalFilters(symbol=symbol, outcome=outcome), limit=limit, offset=offset
    )
    return m.JournalResponse(
        filters=m.JournalFiltersOut(symbol=symbol, outcome=outcome),
        items=[
            m.JournalEntryOut(
                trade=_trade(e.order),
                pick_rank=e.pick_rank,
                pick_score=e.pick_score,
                pick_confidence=e.pick_confidence,
                pick_band=e.pick_band,
                risk_per_share=e.risk_per_share,
                initial_risk_usd=e.initial_risk_usd,
                slippage=e.slippage,
                r_multiple=e.r_multiple,
                return_pct=e.return_pct,
                sessions_held=e.sessions_held,
                fill_in_regular_hours=e.fill_in_regular_hours,
                exit_in_regular_hours=e.exit_in_regular_hours,
                current_stop=e.current_stop,
                events=[
                    m.JournalEventOut(kind=ev.kind, at=ev.at, detail=ev.detail) for ev in e.events
                ],
            )
            for e in rows
        ],
        total=total,
        limit=limit,
        offset=offset,
        disclaimer=DISCLAIMER,
    )


@router.get(
    "/trades/summary",
    response_model=m.TradeSummaryResponse,
    summary="Paper-trade statistics with sample sizes",
)
def trades_summary(engine: EngineDep) -> m.TradeSummaryResponse:
    """Realized and unrealized P&L, win rate, averages, expectancy, max drawdown, exits by reason,
    and the track-record hit rate at the same horizon. `small_sample` marks n under 20.
    """
    s = repo.summary(engine)
    return m.TradeSummaryResponse(
        stats=m.TradeStatsOut(**asdict(s.stats)),
        unrealized_pl=s.unrealized_pl,
        open_positions=s.open_positions,
        exits_by_reason=s.exits_by_reason,
        track_record=m.TrackRecordCompare(**asdict(s.track_record)),
        disclaimer=DISCLAIMER,
    )


@router.get(
    "/trading/status",
    response_model=m.TradingStatusResponse,
    summary="Paper-trading status: off, key missing, or on",
)
def trading_status(engine: EngineDep, settings: SettingsDep) -> m.TradingStatusResponse:
    """Whether paper trading is enabled and has a key pair, the rules, and the breaker.

    Reports only whether a key is configured, never the key itself.
    """
    st = repo.status(engine, settings)
    return m.TradingStatusResponse(
        gate=st.gate,
        enabled=st.enabled,
        key_configured=st.key_configured,
        base_url=st.base_url,
        rules=m.TradingRulesOut(**asdict(st.rules)),
        breaker=m.BreakerOut(
            tripped=st.breaker.tripped,
            peak_equity=st.breaker.peak_equity,
            equity=st.breaker.equity,
            drawdown_pct=st.breaker.drawdown_pct,
            limit_pct=st.rules.max_drawdown_pct,
        ),
        last_sync_at=st.last_sync_at,
        last_error=st.last_error,
        last_error_at=st.last_error_at,
        disclaimer=DISCLAIMER,
    )
