# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Paper-only Alpaca client (TS-TRD-001 to TS-TRD-006, ADR-136)."""

from __future__ import annotations

import inspect

import httpx
import pytest
from pydantic import SecretStr

from supertrends.data.providers.recording import InMemoryCallRecorder
from supertrends.errors import LiveEndpointRefused
from supertrends.settings import Settings
from supertrends.trading import alpaca
from supertrends.trading.alpaca import (
    PAPER_BASE_URL,
    AlpacaPaperClient,
    OrderRequest,
    assert_paper_host,
)
from tests.unit.trading.fake_alpaca import FakeAlpaca


def test_unit_trading_base_url_is_the_paper_host_constant() -> None:
    """TS-TRD-001: the only base URL is the paper host, and no setting can change it."""
    assert PAPER_BASE_URL == "https://paper-api.alpaca.markets"
    assert not [f for f in Settings.model_fields if "trading" in f and "url" in f]
    source = inspect.getsource(alpaca)
    assert "https://api.alpaca.markets" not in source


@pytest.mark.parametrize(
    "url",
    [
        "https://api.alpaca.markets/v2/orders",
        "http://paper-api.alpaca.markets/v2/orders",
        "https://paper-api.alpaca.markets.evil.example/v2/orders",
        "https://paper-api.alpaca.markets:8443/v2/orders",
        "https://data.alpaca.markets/v2/orders",
    ],
)
def test_unit_trading_assert_paper_host_refuses_any_other_host(url: str) -> None:
    """TS-TRD-002: a live, plain-http, look-alike or other host is refused."""
    with pytest.raises(LiveEndpointRefused):
        assert_paper_host(url)
    assert_paper_host("https://paper-api.alpaca.markets/v2/orders")


def test_unit_trading_client_refuses_a_request_to_a_non_paper_host() -> None:
    """TS-TRD-002: the request hook refuses before anything is sent, even with an absolute URL."""
    sent: list[httpx.Request] = []
    client = AlpacaPaperClient(
        SecretStr("k"),
        SecretStr("s"),
        transport=httpx.MockTransport(lambda r: sent.append(r) or httpx.Response(200)),
    )
    with pytest.raises(LiveEndpointRefused):
        client._client.get("https://api.alpaca.markets/v2/account")
    assert sent == []


def test_unit_trading_client_does_not_follow_redirects() -> None:
    """TS-TRD-002: a redirect to the live host is never followed."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "https://api.alpaca.markets/v2/account"})

    client = AlpacaPaperClient(
        SecretStr("k"), SecretStr("s"), transport=httpx.MockTransport(handler), sleep=lambda _: None
    )
    with pytest.raises(Exception, match="302"):
        client.account()


def test_unit_trading_client_sends_key_headers_and_records_calls_without_secrets() -> None:
    """TS-TRD-003: auth goes in APCA headers; recorded calls never hold the key."""
    fake = FakeAlpaca()
    recorder = InMemoryCallRecorder()
    client = AlpacaPaperClient(
        SecretStr("PKID"),
        SecretStr("topsecret"),
        transport=httpx.MockTransport(fake.handler),
        recorder=recorder,
    )
    assert client.account().equity == 100_000.0
    request = fake.requests[0]
    assert request.headers["APCA-API-KEY-ID"] == "PKID"
    assert request.headers["APCA-API-SECRET-KEY"] == "topsecret"
    assert recorder.calls[0].provider == "alpaca_paper"
    assert "topsecret" not in repr(recorder.calls)


def test_unit_trading_order_body_is_an_oto_limit_with_a_stop_leg() -> None:
    """TS-TRD-004: entry is a GTC limit (gap guard) with a catastrophic stop leg, whole shares."""
    body = OrderRequest(
        symbol="AAPL",
        side="buy",
        qty=58,
        type="limit",
        time_in_force="gtc",
        client_order_id="st-20261210-AAPL-buy-entry",
        limit_price=132.5,
        stop_loss_price=121.0,
    ).body()
    assert body == {
        "symbol": "AAPL",
        "side": "buy",
        "qty": "58",
        "type": "limit",
        "time_in_force": "gtc",
        "client_order_id": "st-20261210-AAPL-buy-entry",
        "limit_price": "132.50",
        "extended_hours": False,
        "order_class": "oto",
        "stop_loss": {"stop_price": "121.00"},
    }


def test_unit_trading_post_is_never_retried_but_get_is() -> None:
    """TS-TRD-005: a 503 on POST is returned once (idempotent lookup instead); GET retries."""
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        return httpx.Response(503)

    client = AlpacaPaperClient(
        SecretStr("k"), SecretStr("s"), transport=httpx.MockTransport(handler), sleep=lambda _: None
    )
    order = OrderRequest(
        symbol="A", side="buy", qty=1, type="market", time_in_force="day", client_order_id="x"
    )
    with pytest.raises(Exception, match="503"):
        client.submit_order(order)
    assert calls == ["POST"]
    calls.clear()
    with pytest.raises(Exception, match="503"):
        client.positions()
    assert calls == ["GET", "GET", "GET"]


def test_unit_trading_lookup_by_client_order_id_returns_none_on_404() -> None:
    """TS-TRD-006: an unknown client_order_id is None, not an error."""
    assert FakeAlpaca().client().get_by_client_order_id("missing") is None
