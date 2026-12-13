# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Response models of the paper-trades API (ADR-136, FR-1517, FR-1518, FR-1522 and FR-1523).

Every payload carries the disclaimer and the paper notice: these are simulated paper trades on
an Alpaca paper account, never real money. No field accepts or returns a key.
"""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

PAPER_NOTICE = (
    "Simulated paper trades on an Alpaca paper account. No real money is involved, and past "
    "paper results do not predict future results."
)

__all__ = [
    "PAPER_NOTICE",
    "ActiveTradesResponse",
    "JournalResponse",
    "PaperTrade",
    "TradeListResponse",
    "TradeSummaryResponse",
    "TradingStatusResponse",
]


class _Out(BaseModel):
    model_config = ConfigDict(populate_by_name=True)


class PaperTrade(_Out):
    """One paper trade: the entry from a published pick and, once closed, its exit."""

    id: int
    run_id: str
    recommendation_id: str | None
    trade_date: dt.date = Field(description="Trade date of the run whose pick this follows.")
    symbol: str
    side: Literal["buy", "sell"]
    status: str
    alpaca_status: str | None
    skip_reason: str | None
    client_ref: str = Field(description="Deterministic idempotency reference sent to Alpaca.")
    shares: float
    notional_usd: float
    reference_price: float | None
    limit_price: float | None
    stop_price: float | None
    invalidation_level: float | None
    atr: float | None
    submitted_at: dt.datetime | None
    filled_at: dt.datetime | None
    filled_shares: float | None
    filled_avg_price: float | None
    exit_due_date: dt.date | None
    exit_reason: str | None
    exit_at: dt.datetime | None
    exit_price: float | None
    realized_pl: float | None
    last_price: float | None
    unrealized_pl: float | None


class TradeListFilters(_Out):
    run_date: dt.date | None
    status: str | None
    symbol: str | None


class TradeListResponse(_Out):
    filters: TradeListFilters
    items: list[PaperTrade]
    total: int
    limit: int
    offset: int
    paper_notice: str = PAPER_NOTICE
    disclaimer: str


class TradeStatsOut(_Out):
    """Closed-trade statistics. `small_sample` is true when `n` is under 20."""

    n: int
    small_sample: bool
    realized_pl: float
    win_rate: float | None
    avg_win: float | None
    avg_loss: float | None
    expectancy: float | None
    max_drawdown: float
    wins: int
    losses: int


class TrackRecordCompare(_Out):
    """Hit rate of buy picks at the same horizon, for comparison (positive excess return)."""

    horizon_days: int
    n: int
    hit_rate: float | None
    small_sample: bool


class TradeSummaryResponse(_Out):
    stats: TradeStatsOut
    unrealized_pl: float
    open_positions: int
    exits_by_reason: dict[str, int]
    track_record: TrackRecordCompare
    paper_notice: str = PAPER_NOTICE
    disclaimer: str


class TradingRulesOut(_Out):
    """The configured paper-trading rules (Helm `trading.*`). Percent values are percents."""

    sizing: Literal["risk", "notional"]
    risk_per_trade_pct: float
    max_position_pct: float
    notional_per_pick_usd: float
    catastrophic_stop_atr: float
    max_gap_atr: float
    max_hold_sessions: int
    max_open_positions: int
    max_daily_new_positions: int
    max_drawdown_pct: float
    allow_short: bool
    trail_stop: bool = Field(
        description="Optional stop raise: each run moves a held trade's stop toward profit."
    )


class BreakerOut(_Out):
    """Drawdown breaker. When tripped, no new entries until the owner resets it from the CLI."""

    tripped: bool
    peak_equity: float | None
    equity: float | None
    drawdown_pct: float | None
    limit_pct: float


class TradingStatusResponse(_Out):
    """`gate` is `off` (disabled), `key_missing` (enabled without a key pair), or `on`."""

    gate: Literal["off", "key_missing", "on"]
    enabled: bool
    key_configured: bool
    paper_only: bool = True
    base_url: str
    rules: TradingRulesOut
    breaker: BreakerOut
    last_sync_at: dt.datetime | None
    last_error: str | None
    last_error_at: dt.datetime | None
    paper_notice: str = PAPER_NOTICE
    disclaimer: str


ExitSignal = Literal["time", "invalidated", "stop", "sell_signal", "manual"]


class ActiveTradeOut(_Out):
    """One open paper trade and the exit check the next daily run applies to it (FR-1524).

    `exit_signal` is the exit the next run sends (or, with `exit_sent`, already sent); null means
    the trade is held. A resting stop can still fill on its own at any time.
    """

    trade: PaperTrade
    exit_signal: ExitSignal | None
    exit_sent: bool
    last_close: float | None = Field(description="Last daily close in the stored bars.")
    supertrend_line: float | None = Field(description="Daily Supertrend line at that close.")
    sessions_held: int | None = Field(description="Sessions after the fill day; null until filled.")
    stop_distance_pct: float | None = Field(description="Last close to the resting stop, percent.")
    line_distance_pct: float | None = Field(
        description="Last close to the Supertrend line, percent."
    )
    current_stop: float | None = Field(
        description="The resting stop: the planned stop, or the latest raised stop (FR-1526)."
    )


class ActiveTradesResponse(_Out):
    as_of: dt.date | None = Field(description="Date of the last stored daily bar.")
    items: list[ActiveTradeOut]
    paper_notice: str = PAPER_NOTICE
    disclaimer: str


class JournalEventOut(_Out):
    """One step in a trade's life. `detail` holds allowlisted fields only."""

    kind: str
    at: dt.datetime
    detail: dict[str, str | int | float | bool | None]


class JournalEntryOut(_Out):
    """One filled paper trade: the pick, the plan, the fill, the outcome and the timeline."""

    trade: PaperTrade
    pick_rank: int | None
    pick_score: float | None
    pick_confidence: float | None
    pick_band: str | None
    risk_per_share: float | None = Field(description="Fill to the catastrophic stop, per share.")
    initial_risk_usd: float | None
    slippage: float | None = Field(description="Fill against the signal close; positive is worse.")
    r_multiple: float | None = Field(description="Closed trades: P&L per share over the risk.")
    return_pct: float | None
    sessions_held: int | None
    fill_in_regular_hours: bool | None = Field(
        description="The fill time is inside the regular session (orders never use extended hours)."
    )
    exit_in_regular_hours: bool | None
    current_stop: float | None = Field(
        description="The resting or last stop; risk and R multiple use the planned stop."
    )
    events: list[JournalEventOut]


class JournalFiltersOut(_Out):
    symbol: str | None
    outcome: Literal["open", "closed"] | None


class JournalResponse(_Out):
    filters: JournalFiltersOut
    items: list[JournalEntryOut]
    total: int
    limit: int
    offset: int
    paper_notice: str = PAPER_NOTICE
    disclaimer: str
