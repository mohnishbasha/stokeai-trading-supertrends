# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Check the demo matrix against a running demo (`make demo-verify`; ARCHITECTURE section 10).

Prints one PASS, FAIL, or SKIP line per function in the demo matrix and writes
`demo-report/index.html`. A function added in a later sprint is SKIP until that sprint adds
its check here (extend MATRIX and CHECKS in the same PR as the function). Exit 1 on any FAIL.

Environment: DEMO_BASE_URL (default http://localhost:8090), SUPERTRENDS_API_TOKEN (default the
documented dev token; never printed).
"""

from __future__ import annotations

import argparse
import html
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from supertrends.settings import DEV_API_TOKEN

BANNER = "DEMO DATA: synthetic prices, not real markets"
DEFAULT_BASE_URL = "http://localhost:8090"
FACTOR_COUNT = 12
ANALYSED_TICKERS = 3
HISTORY_DAYS = 60
MAX_BUYS, MAX_SELLS = 3, 2
ROUND_TRIP_SYMBOL = "ZZDEMO"
PAGE = 200

INGEST = "Ingest and data quality flags"
FACTORS = "All 12 factors scored, contributions sum to the composite"
PICKS = "Top 3 buys and top 2 sells, duplicate guard"
SUPERTREND = "Supertrend line, direction, flip age"
WATCHLIST = "Watchlist groups and add / remove"
HISTORY = "Replayed history (60 trading days)"

# (function, sprint that adds its check), in the order of the ARCHITECTURE demo matrix.
MATRIX: list[tuple[str, int]] = [
    (INGEST, 3),
    (FACTORS, 3),
    (PICKS, 3),
    (SUPERTREND, 3),
    ("Today, Ticker, Watchlist, Runs, Settings screens", 4),
    ("Narrative with numeric guard and template fallback", 5),
    ("Dynamic weights and event risk", 5),
    ("Track record and backtest", 6),
    ("CLI and MCP parity with the API", 7),
    (WATCHLIST, 3),
    (HISTORY, 3),
]
SPRINT_3 = [name for name, sprint in MATRIX if sprint == 3]


class CheckFailedError(Exception):
    """A demo-matrix function did not behave as specified; the message is the reason."""


@dataclass(frozen=True)
class Result:
    function: str
    status: str  # PASS, FAIL, or SKIP
    detail: str


@dataclass
class Demo:
    """The API under check, with the responses shared by several rows."""

    client: httpx.Client
    token: str
    _cache: dict[str, Any] = field(default_factory=dict)

    def get(self, path: str, **params: Any) -> Any:
        key = f"{path}?{sorted(params.items())}"
        if key not in self._cache:
            response = self.client.get(path, params=params or None)
            if response.status_code != 200:
                raise CheckFailedError(f"GET {path} returned {response.status_code}")
            self._cache[key] = response.json()
        return self._cache[key]

    def latest(self) -> dict[str, Any]:
        body: dict[str, Any] = self.get("/api/v1/recommendations/latest")
        return body

    def tickers(self) -> list[str]:
        """Up to three scored tickers: the picks first, then the top of the rankings."""
        latest = self.latest()
        names = [p["ticker"] for p in [*latest["buys"], *latest["sells"]]]
        ranked = self.get("/api/v1/rankings", limit=ANALYSED_TICKERS)["items"]
        names += [r["ticker"] for r in ranked]
        unique = list(dict.fromkeys(names))[:ANALYSED_TICKERS]
        if not unique:
            raise CheckFailedError("the latest run scored no ticker")
        return unique


def _require(condition: bool, reason: str) -> None:
    if not condition:
        raise CheckFailedError(reason)


def check_ingest(demo: Demo) -> str:
    run_id = demo.latest()["run_id"]
    run = demo.get(f"/api/v1/runs/{run_id}")
    _require(run["state"] == "published", f"latest run {run_id} is {run['state']}")
    excluded = run["summary"].get("excluded") or []
    _require(bool(excluded), "the latest run shows no excluded ticker")
    _require(all(e.get("reason") for e in excluded), "an excluded ticker has no reason")
    return "excluded: " + ", ".join(f"{e['ticker']} ({e['reason']})" for e in excluded)


def check_factors(demo: Demo) -> str:
    checked = []
    for symbol in demo.tickers():
        body = demo.get(f"/api/v1/tickers/{symbol}/analysis")
        _require(body["status"] == "scored", f"{symbol} is {body['status']}")
        _require(bool(body.get("disclaimer")), f"{symbol} analysis has no disclaimer")
        factors = body["factors"]
        _require(
            len(factors) == FACTOR_COUNT or bool(body.get("flags") or body.get("adjustments")),
            f"{symbol} has {len(factors)} factors without a stated reason",
        )
        for f in factors:
            _require(f["quality"] != "missing" or bool(f["reasons"]), f"{symbol} {f['id']}")
        total = sum(f["contribution"] for f in factors)
        _require(
            abs(total - body["composite"]) < 1e-6,
            f"{symbol}: contributions sum to {total:.6f}, composite is {body['composite']}",
        )
        checked.append(f"{symbol} {len(factors)} factors")
    return ", ".join(checked)


def check_picks(demo: Demo) -> str:
    latest = demo.latest()
    buys = [p["ticker"] for p in latest["buys"]]
    sells = [p["ticker"] for p in latest["sells"]]
    _require(bool(latest.get("disclaimer")), "the latest recommendations have no disclaimer")
    _require(len(buys) <= MAX_BUYS, f"{len(buys)} buys")
    _require(len(sells) <= MAX_SELLS, f"{len(sells)} sells")
    _require(bool(buys or sells), "the latest run has no pick")
    both = sorted(set(buys) & set(sells))
    _require(not both, f"both a buy and a sell: {', '.join(both)}")
    _require(len(set(buys)) == len(buys) and len(set(sells)) == len(sells), "a repeated pick")
    return f"{len(buys)} buys ({', '.join(buys)}), {len(sells)} sells ({', '.join(sells)})"


def check_supertrend(demo: Demo) -> str:
    checked = []
    for symbol in demo.tickers():
        st = demo.get(f"/api/v1/tickers/{symbol}/analysis")["supertrend"]
        _require(st.get("dir_d") in (1, -1), f"{symbol} daily direction {st.get('dir_d')}")
        _require(isinstance(st.get("line"), int | float), f"{symbol} has no Supertrend line")
        _require(isinstance(st.get("bars_since_flip"), int), f"{symbol} has no flip age")
        overlay = demo.get(f"/api/v1/tickers/{symbol}/bars")["overlays"]["supertrend"]
        _require(bool(overlay), f"{symbol} bars have no Supertrend overlay")
        _require(overlay[-1]["dir"] in (1, -1), f"{symbol} overlay direction {overlay[-1]['dir']}")
        checked.append(f"{symbol} dir {st['dir_d']:+d}, {st['bars_since_flip']} bars since flip")
    return ", ".join(checked)


def _listed(demo: Demo) -> list[str]:
    response = demo.client.get("/api/v1/watchlist")
    _require(response.status_code == 200, f"GET /api/v1/watchlist {response.status_code}")
    return [i["symbol"] for i in response.json()["items"]]


def check_watchlist(demo: Demo) -> str:
    auth = {"Authorization": f"Bearer {demo.token}"}
    item = f"/api/v1/watchlist/items/{ROUND_TRIP_SYMBOL}"
    groups = demo.client.get("/api/v1/watchlist").json().get("groups") or []
    _require(bool(groups), "the watchlist has no groups")
    demo.client.delete(item, headers=auth)  # leftover of an interrupted earlier check
    body = {"symbol": ROUND_TRIP_SYMBOL}
    anonymous = demo.client.post("/api/v1/watchlist/items", json=body)
    _require(anonymous.status_code == 401, f"add without the token: {anonymous.status_code}")
    added = demo.client.post("/api/v1/watchlist/items", json=body, headers=auth)
    _require(added.status_code == 201, f"add: {added.status_code}")
    _require(ROUND_TRIP_SYMBOL in _listed(demo), "the added symbol is not listed")
    removed = demo.client.delete(item, headers=auth)
    _require(removed.status_code == 204, f"remove: {removed.status_code}")
    _require(ROUND_TRIP_SYMBOL not in _listed(demo), "the removed symbol is still listed")
    return f"{len(groups)} groups; {ROUND_TRIP_SYMBOL} added and removed"


def check_history(demo: Demo) -> str:
    days: set[str] = set()
    before: str | None = None
    while True:
        params: dict[str, Any] = {"limit": PAGE}
        if before:
            params["before"] = before
        page = demo.get("/api/v1/runs", **params)
        days |= {r["trade_date"] for r in page["items"] if r["state"] == "published"}
        before = page.get("next_before")
        if not before:
            break
    _require(len(days) >= HISTORY_DAYS, f"{len(days)} published trading days")
    return f"{len(days)} published trading days"


CHECKS: dict[str, Callable[[Demo], str]] = {
    INGEST: check_ingest,
    FACTORS: check_factors,
    PICKS: check_picks,
    SUPERTREND: check_supertrend,
    WATCHLIST: check_watchlist,
    HISTORY: check_history,
}


def verify(client: httpx.Client, *, token: str) -> list[Result]:
    """One result per demo-matrix function, in matrix order."""
    demo = Demo(client, token)
    results = []
    for name, sprint in MATRIX:
        check = CHECKS.get(name)
        if check is None:
            results.append(Result(name, "SKIP", f"check added in Sprint {sprint}"))
            continue
        try:
            results.append(Result(name, "PASS", check(demo)))
        except CheckFailedError as exc:
            results.append(Result(name, "FAIL", str(exc)))
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            results.append(Result(name, "FAIL", f"{type(exc).__name__}: {exc}"))
    return results


def render(results: list[Result]) -> str:
    width = max(len(r.function) for r in results)
    lines = [f"{'STATUS':<6}  {'FUNCTION':<{width}}  DETAIL"]
    lines += [f"{r.status:<6}  {r.function:<{width}}  {r.detail}" for r in results]
    return "\n".join(lines)


def write_report(results: list[Result], report: Path, base_url: str) -> Path:
    rows = "\n".join(
        f"<tr class={r.status.lower()}><td>{r.status}</td><td>{html.escape(r.function)}</td>"
        f"<td>{html.escape(r.detail)}</td></tr>"
        for r in results
    )
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Demo verification</title>
<style>body{{font-family:system-ui,sans-serif;margin:2rem}}
.banner{{background:#7a4b00;color:#fff;padding:.5rem 1rem;font-weight:600}}
td,th{{border-bottom:1px solid #ccc;padding:.25rem .75rem;text-align:left}}
.pass td:first-child{{color:#176b2c}}.fail td:first-child{{color:#a11}}
.skip td:first-child{{color:#666}}</style></head>
<body><div class="banner">{BANNER}</div>
<h1>Demo verification</h1><p>Checked against {html.escape(base_url)}.</p>
<table><tr><th>Status</th><th>Function</th><th>Detail</th></tr>
{rows}
</table><p>Screenshots per screen are added with the UI (Sprint 4).</p></body></html>
"""
    report.mkdir(parents=True, exist_ok=True)
    path = report / "index.html"
    path.write_text(page)
    return path


def _client(base_url: str) -> httpx.Client:
    return httpx.Client(base_url=base_url, timeout=30.0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default=os.environ.get("DEMO_BASE_URL", DEFAULT_BASE_URL))
    parser.add_argument("--report", type=Path, default=Path("demo-report"))
    args = parser.parse_args(argv)
    token = os.environ.get("SUPERTRENDS_API_TOKEN") or DEV_API_TOKEN
    with _client(args.base_url) as client:
        results = verify(client, token=token)
    sys.stdout.write(render(results) + "\n")
    path = write_report(results, args.report, args.base_url)
    failed = [r for r in results if r.status == "FAIL"]
    sys.stdout.write(f"\n{len(failed)} failed; report: {path}\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
