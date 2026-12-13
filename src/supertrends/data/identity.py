# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Company name and listing exchange for the ticker page (FR-1527).

Display data only: nothing here feeds scoring, ranking, selection or orders.

* `exchange_label` turns a vendor code into a short display label. Alpaca reports codes such as
  `ARCA` and `NASDAQ`; Massive reports the ISO 10383 MIC (`XNAS`, `ARCX`). Unknown non-empty codes
  pass through unchanged so nothing is hidden; empty codes become None.
* `fill_identity` fills `tickers.name` and `tickers.exchange` where they are still empty, from an
  `IdentitySource`. A lookup that fails is skipped; the next run tries again. Filled values are
  never overwritten here.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

import sqlalchemy as sa
from sqlalchemy import Engine

from supertrends.data.db import session_scope
from supertrends.data.models import Ticker

log = logging.getLogger(__name__)

# Most lookups a single run makes; the rest wait for the next run.
MAX_LOOKUPS_PER_RUN = 200

EXCHANGE_LABELS: dict[str, str] = {
    # Alpaca asset `exchange` codes
    "NASDAQ": "Nasdaq",
    "NYSE": "NYSE",
    "ARCA": "NYSE Arca",
    "NYSEARCA": "NYSE Arca",
    "AMEX": "NYSE American",
    "BATS": "Cboe BZX",  # also the MIC for Cboe BZX
    "OTC": "OTC",
    "TXSE": "Texas Stock Exchange",
    # ISO 10383 MICs (Massive `primary_exchange`)
    "XNAS": "Nasdaq",
    "XNYS": "NYSE",
    "ARCX": "NYSE Arca",
    "XASE": "NYSE American",
    "XCBO": "Cboe",
    "OTCM": "OTC",
}


def exchange_label(code: str | None) -> str | None:
    """A short display label for a vendor exchange code, or None when there is no code."""
    if code is None:
        return None
    key = code.strip().upper()
    if not key:
        return None
    return EXCHANGE_LABELS.get(key, key)


@dataclass(frozen=True)
class SymbolIdentity:
    """What the ticker page shows next to the symbol."""

    name: str | None
    exchange: str | None


class IdentitySource(Protocol):
    """Looks up one symbol. None when the vendor does not know it."""

    def identity(self, symbol: str) -> SymbolIdentity | None: ...


def fill_identity(
    engine: Engine,
    source: IdentitySource,
    symbols: Iterable[str],
    *,
    max_lookups: int = MAX_LOOKUPS_PER_RUN,
) -> int:
    """Fill empty name and exchange for the given tickers. Returns how many rows changed."""
    wanted = sorted(set(symbols))
    if not wanted:
        return 0
    with session_scope(engine) as session:
        rows = session.scalars(
            sa.select(Ticker)
            .where(
                Ticker.symbol.in_(wanted),
                sa.or_(Ticker.name.is_(None), Ticker.exchange.is_(None)),
            )
            .order_by(Ticker.symbol)
            .limit(max_lookups)
        ).all()
        changed = 0
        for ticker in rows:
            try:
                found = source.identity(ticker.symbol)
            except Exception as exc:  # display data: a failed lookup never fails a run
                log.warning("identity lookup failed for %s: %s", ticker.symbol, type(exc).__name__)
                continue
            if found is None:
                continue
            touched = False
            if ticker.name is None and found.name:
                ticker.name = found.name
                touched = True
            if ticker.exchange is None and found.exchange:
                ticker.exchange = found.exchange
                touched = True
            changed += touched
        return changed


__all__ = [
    "EXCHANGE_LABELS",
    "MAX_LOOKUPS_PER_RUN",
    "IdentitySource",
    "SymbolIdentity",
    "exchange_label",
    "fill_identity",
]
