# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""The read port the HTTP read endpoints depend on (S3-T09, ADR-072).

`supertrends.runs.reads.PgStore` implements it over Postgres; unit tests use an in-memory fake.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Protocol

from supertrends.runs.reads import (
    AnalysisRows,
    BarsData,
    ConfigVersionRow,
    PickExtras,
    RankingPage,
    StatusFacts,
    SupersededRun,
    TickerHistory,
    TickerInfo,
)
from supertrends.runs.service import RecommendationView, RunView, TriggerResult
from supertrends.scoring.config import ScoringConfig
from supertrends.trackrecord.queries import BacktestDetail, BacktestSummary
from supertrends.trackrecord.stats import PickRecord

__all__ = ["ReadStore"]


class ReadStore(Protocol):
    """Everything the read API needs from storage. Only `trigger` writes (a queued run)."""

    def latest_published(self) -> RunView | None: ...
    def published_for_date(self, trade_date: date) -> RunView | None: ...
    def superseded_for_date(self, trade_date: date) -> list[SupersededRun]: ...
    def picks(self, run_id: str) -> list[RecommendationView]: ...
    def pick_extras(
        self, run_id: str, picked: Sequence[str], others: Sequence[str]
    ) -> PickExtras: ...
    def ribbons(self, symbols: Sequence[str], trade_date: date) -> dict[str, str]: ...
    def rankings(
        self, run_id: str, limit: int, offset: int, group: str | None
    ) -> RankingPage | None: ...
    def ticker(self, symbol: str) -> TickerInfo | None: ...
    def analysis_rows(self, run_id: str, symbol: str) -> AnalysisRows | None: ...
    def latest_bar_date(self, symbol: str, tf: str) -> date | None: ...
    def bars(self, symbol: str, tf: str, start: date, end: date) -> BarsData: ...
    def ticker_history(
        self, symbol: str, *, start: date | None, end: date | None, limit: int
    ) -> TickerHistory: ...
    def list_runs(self, limit: int, before: str | None) -> list[RunView]: ...
    def get_run(self, run_id: str) -> RunView | None: ...
    def config_version(self, digest: str) -> ConfigVersionRow | None: ...
    def track_record_picks(
        self,
        *,
        start: date | None,
        end: date | None,
        side: str | None,
        band: str | None,
        config: str | None,
    ) -> list[PickRecord]: ...
    def backtest_list(self, limit: int) -> list[BacktestSummary]: ...
    def backtest_detail(self, backtest_id: str) -> BacktestDetail | None: ...
    def status_facts(self) -> StatusFacts: ...
    def trigger(self, config: ScoringConfig, trade_date: date) -> TriggerResult: ...
