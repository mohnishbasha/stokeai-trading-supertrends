# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""An in-memory Alpaca paper Trading API behind `httpx.MockTransport` (no network)."""

from __future__ import annotations

import itertools
import json
from dataclasses import dataclass, field
from typing import Any

import httpx
from pydantic import SecretStr

from supertrends.trading.alpaca import AlpacaPaperClient


@dataclass
class FakeAlpaca:
    """Orders keyed by id; tests move them to `filled` with `fill`. Records every request."""

    equity: float = 100_000.0
    orders: dict[str, dict[str, Any]] = field(default_factory=dict)
    positions: dict[str, dict[str, Any]] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)
    fail_post_status: int | None = None
    _ids: itertools.count[int] = field(default_factory=lambda: itertools.count(1))

    def handler(self, request: httpx.Request) -> httpx.Response:  # noqa: PLR0911
        self.requests.append(request)
        path = request.url.path
        if path == "/v2/account":
            return httpx.Response(200, json={"equity": str(self.equity), "status": "ACTIVE"})
        if path == "/v2/positions":
            return httpx.Response(200, json=list(self.positions.values()))
        if path == "/v2/orders" and request.method == "POST":
            if self.fail_post_status is not None:
                return httpx.Response(self.fail_post_status, json={"message": "no"})
            return httpx.Response(200, json=self._create(json.loads(request.content)))
        if path == "/v2/orders:by_client_order_id":
            cid = request.url.params["client_order_id"]
            found = [o for o in self.orders.values() if o["client_order_id"] == cid]
            return httpx.Response(200, json=found[0]) if found else httpx.Response(404)
        if path.startswith("/v2/orders/"):
            oid = path.rsplit("/", 1)[1]
            if oid not in self.orders:
                return httpx.Response(404)
            if request.method == "DELETE":
                order = self.orders[oid]
                if order["status"] == "filled":
                    return httpx.Response(422)
                order["status"] = "canceled"
                return httpx.Response(204)
            return httpx.Response(200, json=self._nested(oid))
        return httpx.Response(404)

    def _create(self, body: dict[str, Any]) -> dict[str, Any]:
        oid = f"o{next(self._ids)}"
        order: dict[str, Any] = {
            "id": oid,
            "client_order_id": body["client_order_id"],
            "status": "accepted",
            "symbol": body["symbol"],
            "side": body["side"],
            "qty": body["qty"],
            "type": body["type"],
            "time_in_force": body["time_in_force"],
            "limit_price": body.get("limit_price"),
            "stop_price": body.get("stop_price"),
            "order_class": body.get("order_class", "simple"),
            "filled_qty": "0",
            "filled_avg_price": None,
            "submitted_at": "2026-12-10T21:00:00Z",
            "leg_ids": [],
        }
        self.orders[oid] = order
        if body.get("order_class") == "oto":
            leg_id = f"o{next(self._ids)}"
            self.orders[leg_id] = {
                "id": leg_id,
                "client_order_id": f"{body['client_order_id']}-leg",
                "status": "held",
                "symbol": body["symbol"],
                "side": "sell" if body["side"] == "buy" else "buy",
                "qty": body["qty"],
                "type": "stop",
                "stop_price": body["stop_loss"]["stop_price"],
                "filled_qty": "0",
                "filled_avg_price": None,
                "leg_ids": [],
            }
            order["leg_ids"] = [leg_id]
        return self._nested(oid)

    def _nested(self, oid: str) -> dict[str, Any]:
        order = dict(self.orders[oid])
        legs = [self.orders[i] for i in order.pop("leg_ids", [])]
        order["legs"] = [{k: v for k, v in g.items() if k != "leg_ids"} for g in legs] or None
        return order

    def fill(self, oid: str, price: float, at: str = "2026-12-11T14:30:00Z") -> None:
        order = self.orders[oid]
        order.update(
            status="filled", filled_qty=order["qty"], filled_avg_price=str(price), filled_at=at
        )
        for leg_id in order["leg_ids"]:
            if self.orders[leg_id]["status"] == "held":
                self.orders[leg_id]["status"] = "new"

    def by_cid(self, cid: str) -> dict[str, Any]:
        return next(o for o in self.orders.values() if o["client_order_id"] == cid)

    def posts(self) -> list[dict[str, Any]]:
        return [json.loads(r.content) for r in self.requests if r.method == "POST"]

    def client(self) -> AlpacaPaperClient:
        return AlpacaPaperClient(
            SecretStr("PKTESTKEYID"),
            SecretStr("paper-secret-value"),
            transport=httpx.MockTransport(self.handler),
            sleep=lambda _s: None,
        )
