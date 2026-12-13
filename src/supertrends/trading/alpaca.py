# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Alpaca PAPER trading client (ADR-136). The host is a constant and every request asserts it.

Shapes verified against the official docs on 2026-12-10:
https://docs.alpaca.markets/reference/postorder, https://docs.alpaca.markets/docs/orders-at-alpaca,
https://docs.alpaca.markets/reference/getorderbyclientorderid,
https://docs.alpaca.markets/reference/getallopenpositions,
https://docs.alpaca.markets/us/reference/getaccount-1.md and
https://docs.alpaca.markets/docs/paper-trading.

Order replacement (`PATCH /v2/orders/{order_id}`) checked on 2026-12-12 against
https://docs.alpaca.markets/docs/orders-at-alpaca: replacing an OTO order is not supported,
so a raised stop cancels the OTO stop leg, waits for the cancel, and sends a standalone GTC stop.

There is no setting for the base URL on purpose: a live account cannot be reached by editing
config. Redirects are not followed, and an httpx request hook refuses any other host.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from supertrends.data.identity import SymbolIdentity, exchange_label
from supertrends.data.providers.adapter_base import AdapterRuntime
from supertrends.data.providers.recording import CallRecorder
from supertrends.errors import LiveEndpointRefused, TradingRequestError

PAPER_HOST = "paper-api.alpaca.markets"
PAPER_BASE_URL = f"https://{PAPER_HOST}"
PROVIDER_NAME = "alpaca_paper"
RATE_PER_MIN = 150
TIMEOUT_SECONDS = 15.0
MAX_ATTEMPTS = 3
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
HTTP_OK_MIN = 200
HTTP_OK_MAX = 299
HTTP_NOT_FOUND = 404
CANCEL_POLLS = 5
CANCEL_POLL_SECONDS = 0.5
FINAL_STATUSES = frozenset({"filled", "canceled", "expired", "rejected", "suspended", "stopped"})


def assert_paper_host(url: httpx.URL | str) -> None:
    """Raise `LiveEndpointRefused` unless `url` is https on the Alpaca paper host."""
    parsed = httpx.URL(str(url))
    if parsed.scheme != "https" or parsed.host != PAPER_HOST or parsed.port not in {None, 443}:
        msg = f"refused a trading request to {parsed.scheme}://{parsed.host}: paper host only"
        raise LiveEndpointRefused(msg)


def _hook(request: httpx.Request) -> None:
    assert_paper_host(request.url)


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class AlpacaOrder(_Model):
    """The fields of an Alpaca order object that the app reads. Numbers arrive as strings."""

    id: str
    client_order_id: str
    status: str
    symbol: str = ""
    side: str = ""
    qty: float | None = None
    filled_qty: float = 0.0
    filled_avg_price: float | None = None
    filled_at: str | None = None
    submitted_at: str | None = None
    legs: list[AlpacaOrder] | None = None


class AlpacaPosition(_Model):
    """One open position from `GET /v2/positions`."""

    symbol: str
    qty: float
    side: str
    avg_entry_price: float
    current_price: float | None = None
    unrealized_pl: float | None = None


class AlpacaAccount(_Model):
    """The equity fields of `GET /v2/account`."""

    equity: float
    last_equity: float | None = None
    status: str = ""


class AlpacaAsset(_Model):
    """The display fields of `GET /v2/assets/{symbol}` (docs checked 2026-12-12)."""

    symbol: str
    name: str = ""
    exchange: str = ""
    asset_class: str = Field(default="", alias="class")
    status: str = ""


class OrderRequest(_Model):
    """One order to submit. Whole shares only, so a GTC protective stop leg is allowed."""

    symbol: str
    side: Literal["buy", "sell"]
    qty: int = Field(ge=1)
    type: Literal["market", "limit", "stop"]
    time_in_force: Literal["day", "gtc"]
    client_order_id: str = Field(max_length=128)
    limit_price: float | None = None
    stop_price: float | None = None
    stop_loss_price: float | None = None
    extended_hours: Literal[False] = Field(
        default=False,
        description=(
            "Always false: orders execute only in the regular session (9:30 to 16:00 ET, half "
            "days to 13:00); an order sent after the close waits for the next session."
        ),
    )

    def body(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "symbol": self.symbol,
            "side": self.side,
            "qty": str(self.qty),
            "type": self.type,
            "time_in_force": self.time_in_force,
            "client_order_id": self.client_order_id,
        }
        if self.limit_price is not None:
            out["limit_price"] = f"{self.limit_price:.2f}"
        if self.stop_price is not None:
            out["stop_price"] = f"{self.stop_price:.2f}"
        out["extended_hours"] = self.extended_hours
        if self.stop_loss_price is not None:
            out["order_class"] = "oto"
            out["stop_loss"] = {"stop_price": f"{self.stop_loss_price:.2f}"}
        return out


class AlpacaPaperClient(AdapterRuntime):
    """Thin httpx client for the Alpaca paper Trading API. Not cached; rate limited; recorded."""

    def __init__(  # noqa: PLR0913 (keyword-only test seams)
        self,
        key_id: SecretStr,
        secret_key: SecretStr,
        *,
        transport: httpx.BaseTransport | None = None,
        recorder: CallRecorder | None = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._init_runtime(
            PROVIDER_NAME,
            rate_per_min=RATE_PER_MIN,
            recorder=recorder,
            monotonic=monotonic,
            sleep=sleep,
        )
        assert_paper_host(PAPER_BASE_URL)
        self._sleep = sleep
        self._client = httpx.Client(
            base_url=PAPER_BASE_URL,
            transport=transport,
            timeout=TIMEOUT_SECONDS,
            follow_redirects=False,
            event_hooks={"request": [_hook]},
            headers={
                "APCA-API-KEY-ID": key_id.get_secret_value(),
                "APCA-API-SECRET-KEY": secret_key.get_secret_value(),
            },
        )

    def close(self) -> None:
        self._client.close()

    def _call(
        self,
        method: str,
        path: str,
        *,
        endpoint: str,
        params: Mapping[str, str] | None = None,
        body: Mapping[str, Any] | None = None,
    ) -> httpx.Response:
        attempt = 0
        while True:
            attempt += 1
            self.acquire_token()
            started = time.monotonic()
            status: int | None = None
            try:
                response = self._client.request(method, path, params=params, json=body)
                status = response.status_code
            except LiveEndpointRefused:
                raise
            except httpx.HTTPError as exc:
                if attempt >= MAX_ATTEMPTS:
                    msg = f"alpaca paper {endpoint} unreachable: {type(exc).__name__}"
                    raise TradingRequestError(msg) from exc
                self._sleep(2.0**attempt)
                continue
            finally:
                ms = (time.monotonic() - started) * 1000.0
                self.record_call(endpoint, dict(params or {}), status, ms, cache_hit=False)
            # A POST is never retried: the deterministic client_order_id makes a lookup safe.
            if status in RETRY_STATUSES and method != "POST" and attempt < MAX_ATTEMPTS:
                self._sleep(2.0**attempt)
                continue
            return response

    @staticmethod
    def _ok(response: httpx.Response, endpoint: str) -> None:
        if not HTTP_OK_MIN <= response.status_code <= HTTP_OK_MAX:
            msg = f"alpaca paper {endpoint} returned {response.status_code}"
            raise TradingRequestError(msg, status=response.status_code)

    def account(self) -> AlpacaAccount:
        r = self._call("GET", "/v2/account", endpoint="account")
        self._ok(r, "account")
        return AlpacaAccount.model_validate(r.json())

    def submit_order(self, order: OrderRequest) -> AlpacaOrder:
        r = self._call("POST", "/v2/orders", endpoint="orders.create", body=order.body())
        self._ok(r, "orders.create")
        return AlpacaOrder.model_validate(r.json())

    def get_order(self, order_id: str) -> AlpacaOrder:
        r = self._call(
            "GET", f"/v2/orders/{order_id}", endpoint="orders.get", params={"nested": "true"}
        )
        self._ok(r, "orders.get")
        return AlpacaOrder.model_validate(r.json())

    def get_by_client_order_id(self, client_order_id: str) -> AlpacaOrder | None:
        r = self._call(
            "GET",
            "/v2/orders:by_client_order_id",
            endpoint="orders.by_client_order_id",
            params={"client_order_id": client_order_id},
        )
        if r.status_code == HTTP_NOT_FOUND:
            return None
        self._ok(r, "orders.by_client_order_id")
        return AlpacaOrder.model_validate(r.json())

    def cancel_order(self, order_id: str) -> None:
        """Cancel one order. 422 (already filled or canceled) is not an error here."""
        r = self._call("DELETE", f"/v2/orders/{order_id}", endpoint="orders.cancel")
        if r.status_code in {422, HTTP_NOT_FOUND}:
            return
        self._ok(r, "orders.cancel")

    def cancel_and_wait(self, order_id: str) -> AlpacaOrder:
        """Cancel one order and poll until Alpaca reports a final status, or give up.

        Returns the last state seen: `canceled` (or another terminal status) when the cancel took,
        `filled` when the order filled first. Anything else means the cancel is not confirmed.
        """
        self.cancel_order(order_id)
        order = self.get_order(order_id)
        for _ in range(CANCEL_POLLS):
            if order.status in FINAL_STATUSES:
                break
            self._sleep(CANCEL_POLL_SECONDS)
            order = self.get_order(order_id)
        return order

    def get_asset(self, symbol: str) -> AlpacaAsset | None:
        """One asset by symbol, or None when Alpaca does not know it (404). Read only."""
        r = self._call("GET", f"/v2/assets/{symbol}", endpoint="assets.get")
        if r.status_code == HTTP_NOT_FOUND:
            return None
        self._ok(r, "assets.get")
        return AlpacaAsset.model_validate(r.json())

    def positions(self) -> list[AlpacaPosition]:
        r = self._call("GET", "/v2/positions", endpoint="positions")
        self._ok(r, "positions")
        return [AlpacaPosition.model_validate(p) for p in r.json()]


class AlpacaIdentity:
    """`IdentitySource` over the paper host's asset catalog: company name and exchange (FR-1527)."""

    def __init__(self, client: AlpacaPaperClient) -> None:
        self._client = client

    def identity(self, symbol: str) -> SymbolIdentity | None:
        asset = self._client.get_asset(symbol)
        if asset is None:
            return None
        return SymbolIdentity(name=asset.name or None, exchange=exchange_label(asset.exchange))
