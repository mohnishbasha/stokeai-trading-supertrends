# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Company name and listing exchange for the ticker page (FR-1527, TS-ING-903 to 908)."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import CheckConstraint, Engine, create_engine
from sqlalchemy.orm import Session

from supertrends.api.routes.status import build_status
from supertrends.data.identity import SymbolIdentity, exchange_label, fill_identity
from supertrends.data.models import Base, Ticker
from supertrends.data.providers.massive import MassiveProvider
from supertrends.runs import orchestrator
from supertrends.runs.reads import NarrativeModelUse, StatusFacts
from supertrends.scoring.config import load_scoring_config
from supertrends.settings import Settings
from supertrends.trading.alpaca import AlpacaIdentity, AlpacaPaperClient
from supertrends.trading.service import build_identity_source
from tests.contract.massive_support import json_response, make_client
from tests.unit.api.api_support import CONFIG_PATH, NOW


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    eng = create_engine(f"sqlite:///{tmp_path / 'identity.db'}")
    table = Ticker.__table__
    saved = set(table.constraints)
    for c in [c for c in table.constraints if isinstance(c, CheckConstraint)]:
        table.constraints.discard(c)
    try:
        Base.metadata.create_all(eng, tables=[table])
    finally:
        table.constraints.update(saved)
    now = dt.datetime(2026, 12, 12, tzinfo=dt.UTC)
    with Session(eng) as s:
        s.add_all(
            [
                Ticker(symbol="FXI", created_at=now, updated_at=now),
                Ticker(symbol="AAPL", name="Apple Inc.", created_at=now, updated_at=now),
                Ticker(
                    symbol="SPY",
                    name="SPDR S&P 500 ETF Trust",
                    exchange="NYSE Arca",
                    created_at=now,
                    updated_at=now,
                ),
            ]
        )
        s.commit()
    yield eng
    eng.dispose()


class _Source:
    def __init__(self, known: dict[str, SymbolIdentity], fail: set[str] | None = None) -> None:
        self.known = known
        self.fail = fail or set()
        self.asked: list[str] = []

    def identity(self, symbol: str) -> SymbolIdentity | None:
        self.asked.append(symbol)
        if symbol in self.fail:
            raise RuntimeError("vendor down")
        return self.known.get(symbol)


def _rows(engine: Engine) -> dict[str, tuple[str | None, str | None]]:
    with Session(engine) as s:
        return {t.symbol: (t.name, t.exchange) for t in s.query(Ticker)}


@pytest.mark.parametrize(
    ("code", "label"),
    [
        ("ARCA", "NYSE Arca"),
        ("NYSEARCA", "NYSE Arca"),
        ("ARCX", "NYSE Arca"),
        ("NASDAQ", "Nasdaq"),
        ("XNAS", "Nasdaq"),
        ("xnys", "NYSE"),
        ("AMEX", "NYSE American"),
        ("BATS", "Cboe BZX"),
        ("ERSX", "ERSX"),
        ("", None),
        ("  ", None),
        (None, None),
    ],
)
def test_unit_exchange_label_maps_vendor_codes(code: str | None, label: str | None) -> None:
    """TS-ING-903: Alpaca codes and ISO MICs become one display label; unknown codes pass."""
    assert exchange_label(code) == label


def test_unit_fill_identity_fills_only_empty_fields_and_never_overwrites(engine: Engine) -> None:
    """TS-ING-904: empty name and exchange are filled; a known value is kept; full rows skipped."""
    source = _Source(
        {
            "FXI": SymbolIdentity("iShares China Large-Cap ETF", "NYSE Arca"),
            "AAPL": SymbolIdentity("Vendor Apple Name", "Nasdaq"),
            "SPY": SymbolIdentity("Other", "Other"),
        }
    )
    assert fill_identity(engine, source, ["FXI", "AAPL", "SPY", "NOPE"]) == 2
    rows = _rows(engine)
    assert rows["FXI"] == ("iShares China Large-Cap ETF", "NYSE Arca")
    assert rows["AAPL"] == ("Apple Inc.", "Nasdaq")
    assert rows["SPY"] == ("SPDR S&P 500 ETF Trust", "NYSE Arca")
    assert sorted(source.asked) == ["AAPL", "FXI"]


def test_unit_fill_identity_skips_failures_and_unknowns_and_caps_lookups(engine: Engine) -> None:
    """TS-ING-905: a failed or unknown lookup leaves the row empty for the next run."""
    source = _Source({}, fail={"AAPL"})
    assert fill_identity(engine, source, ["FXI", "AAPL"]) == 0
    assert _rows(engine)["FXI"] == (None, None)
    capped = _Source({"AAPL": SymbolIdentity(None, "Nasdaq")})
    assert fill_identity(engine, capped, ["FXI", "AAPL"], max_lookups=1) == 1
    assert capped.asked == ["AAPL"]
    assert fill_identity(engine, capped, []) == 0


def test_unit_run_identity_step_never_fails_the_run(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TS-ING-906: an error in the identity step is logged, and the run goes on."""

    def boom(*_a: Any, **_k: Any) -> int:
        raise RuntimeError("db down")

    monkeypatch.setattr(orchestrator, "fill_identity", boom)
    deps: Any = type("D", (), {"identity": _Source({})})()
    orchestrator._fill_identity(engine, deps, ["FXI"])
    deps.identity = None
    orchestrator._fill_identity(engine, deps, ["FXI"])


def _alpaca(handler: Any) -> AlpacaPaperClient:
    return AlpacaPaperClient(
        SecretStr("kid"),
        SecretStr("sec"),
        transport=httpx.MockTransport(handler),
        sleep=lambda _s: None,
    )


def test_unit_alpaca_identity_reads_the_paper_asset_catalog() -> None:
    """TS-ING-907: GET /v2/assets/{symbol} on the paper host; 404 is unknown, not an error."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/v2/assets/FXI":
            return httpx.Response(
                200,
                json={
                    "id": "x",
                    "class": "us_equity",
                    "exchange": "ARCA",
                    "symbol": "FXI",
                    "name": "iShares China Large-Cap ETF",
                    "status": "active",
                    "tradable": True,
                },
            )
        return httpx.Response(404, json={"message": "asset not found"})

    source = AlpacaIdentity(_alpaca(handler))
    assert source.identity("FXI") == SymbolIdentity("iShares China Large-Cap ETF", "NYSE Arca")
    assert source.identity("ZZZZ") is None
    assert all(r.method == "GET" and r.url.host == "paper-api.alpaca.markets" for r in seen)
    assert build_identity_source(Settings()) is None
    keyed = Settings(alpaca_trading_key_id=SecretStr("k"), alpaca_trading_secret_key=SecretStr("s"))
    assert isinstance(build_identity_source(keyed), AlpacaIdentity)


def test_unit_massive_resolve_symbol_maps_primary_exchange() -> None:
    """TS-ING-908: Massive `primary_exchange` (ISO MIC) becomes the exchange label."""
    body = {
        "results": {
            "ticker": "FXI",
            "name": "iShares China Large-Cap ETF",
            "type": "ETF",
            "active": True,
            "primary_exchange": "ARCX",
        }
    }
    client, _, _ = make_client(lambda _r: json_response(body))
    info = MassiveProvider(client).resolve_symbol("FXI")
    assert info is not None
    assert (info.name, info.exchange, info.type) == (
        "iShares China Large-Cap ETF",
        "NYSE Arca",
        "etf",
    )


def test_unit_status_lists_models_that_wrote_narratives() -> None:
    """TS-API-916: Settings lists every model that wrote narrative text; none means templates."""
    cfg = load_scoring_config(CONFIG_PATH)
    settings = Settings(api_token=SecretStr("t"))
    empty = StatusFacts(latest_run=None, active_run=None, latest_bar_date=None)
    assert build_status(empty, settings, cfg, NOW).llm.models_used == []
    used = StatusFacts(
        latest_run=None,
        active_run=None,
        latest_bar_date=None,
        narrative_models=(NarrativeModelUse("gpt-x", 12, dt.date(2026, 12, 1)),),
    )
    llm = build_status(used, settings, cfg, NOW).llm
    assert [(u.model, u.narratives, u.last_trade_date) for u in llm.models_used] == [
        ("gpt-x", 12, dt.date(2026, 12, 1))
    ]
