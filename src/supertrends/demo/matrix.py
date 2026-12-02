# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""The demo matrix (ARCHITECTURE section 10, Demo mode) and its checks against the API.

One `Result` per function, in matrix order: PASS, FAIL with the reason, or SKIP for a function
whose check a later sprint adds (extend MATRIX, SCREENS and CHECKS in the same PR as the
function). `verify(..., mutate=False)` is the read-only variant `GET /api/v1/demo` runs for the
`/demo` tour: the watchlist row checks the groups and the listing without the add / remove
round trip. Used by `scripts/demo_verify.py` (`make demo-verify`) and the API.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from supertrends.cli.client import ApiError, call
from supertrends.narrative.guard import check_numbers

BANNER = "DEMO DATA: synthetic prices, not real markets"
DEFAULT_BASE_URL = "http://localhost:8090"
FACTOR_COUNT = 12
ANALYSED_TICKERS = 3
HISTORY_DAYS = 60
MAX_BUYS, MAX_SELLS = 3, 2
ROUND_TRIP_SYMBOL = "ZZDEMO"
PAGE = 200
NARRATIVE_SOURCES = {"llm", "template"}
REGIMES = {"trending", "ranging", "transitional"}
MARKET_REGIMES = {"risk_on", "neutral", "risk_off"}
MARKET_ADJUSTMENT = {"risk_on": "risk-on market", "risk_off": "risk-off market"}
WEIGHT_TOTAL = 100.0
# Mirrors config/scoring.yaml `supertrend.fresh_flip_bars` and `fundamentals.earnings_window_days`.
FRESH_FLIP_BARS = 5
EARNINGS_WINDOW_DAYS = 5
# The factor cases the demo universe holds by construction (ARCHITECTURE section 10, Demo mode):
# (case, factor id, pattern one of its stated reasons must match).
FACTOR_CASES: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("divergence", "divergence", re.compile(r"\bdivergence:", re.IGNORECASE)),
    ("Fibonacci hold", "fibonacci", re.compile(r"\bretracement at .* and holding\b")),
    ("breakout", "levels", re.compile(r"^Close broke (?:above resistance|below support)\b")),
)

INGEST = "Ingest and data quality flags"
FACTORS = "All 12 factors scored, contributions sum to the composite"
PICKS = "Top 3 buys and top 2 sells, duplicate guard"
SUPERTREND = "Supertrend line, direction, flip age"
WATCHLIST = "Watchlist groups and add / remove"
HISTORY = "Replayed history (60 trading days)"
SCREENS_ROW = "Today, Ticker, Watchlist, Runs, Settings screens"
NARRATIVE = "Narrative with numeric guard and template fallback"
WEIGHTS = "Dynamic weights and event risk"
TRACK_RECORD = "Track record and backtest"
PARITY = "CLI and MCP parity with the API"

# (function, sprint that adds its check), in the order of the ARCHITECTURE demo matrix.
MATRIX: list[tuple[str, int]] = [
    (INGEST, 3),
    (FACTORS, 3),
    (PICKS, 3),
    (SUPERTREND, 3),
    (SCREENS_ROW, 4),
    (NARRATIVE, 5),
    (WEIGHTS, 5),
    (TRACK_RECORD, 6),
    (PARITY, 7),
    (WATCHLIST, 3),
    (HISTORY, 3),
]
SPRINT_3 = [name for name, sprint in MATRIX if sprint == 3]

# The UI route that shows each function (the `/demo` tour links to it). TICKER_SCREEN becomes
# the Ticker screen of the first checked ticker, or Today when the latest run scored none.
TICKER_SCREEN = "/ticker/{ticker}"
SCREENS: dict[str, str] = {
    INGEST: "/runs",
    FACTORS: TICKER_SCREEN,
    PICKS: "/",
    SUPERTREND: TICKER_SCREEN,
    SCREENS_ROW: "/",
    NARRATIVE: TICKER_SCREEN,
    WEIGHTS: "/",
    TRACK_RECORD: "/track-record",
    PARITY: "/",
    WATCHLIST: "/watchlist",
    HISTORY: "/runs",
}
# Rows checked outside the API (the screens row: Playwright in `make demo-verify`).
UI_CHECKED = {SCREENS_ROW: "checked by make demo-verify with Playwright screenshots"}


class CheckFailedError(Exception):
    """A demo-matrix function did not behave as specified; the message is the reason."""


@dataclass(frozen=True)
class Result:
    function: str
    status: str  # PASS, FAIL, or SKIP
    detail: str
    screen: str = "/"


@dataclass
class Demo:
    """The API under check, with the responses shared by several rows."""

    client: httpx.Client
    token: str
    mutate: bool = True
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


def _ranked(demo: Demo) -> list[dict[str, Any]]:
    """Every ranked (scored) ticker of the latest run, best first."""
    items: list[dict[str, Any]] = demo.get("/api/v1/rankings", limit=PAGE)["items"]
    return items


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
    return ", ".join(checked) + "; " + _factor_cases(demo)


def _factor_cases(demo: Demo) -> str:
    """Each case in FACTOR_CASES is stated by some scored ticker of the latest run."""
    found: dict[str, str] = {}
    for item in _ranked(demo):
        if len(found) == len(FACTOR_CASES):
            break
        symbol = item["ticker"]
        factors = demo.get(f"/api/v1/tickers/{symbol}/analysis")["factors"]
        reasons = {f["id"]: f.get("reasons") or [] for f in factors}
        for case, factor_id, pattern in FACTOR_CASES:
            if case not in found and any(pattern.search(r) for r in reasons.get(factor_id, [])):
                found[case] = symbol
    missing = [case for case, _, _ in FACTOR_CASES if case not in found]
    _require(not missing, f"no scored ticker shows: {', '.join(missing)}")
    return ", ".join(f"{case} {found[case]}" for case, _, _ in FACTOR_CASES)


def check_picks(demo: Demo) -> str:
    latest = demo.latest()
    buys = [p["ticker"] for p in latest["buys"]]
    sells = [p["ticker"] for p in latest["sells"]]
    _require(bool(latest.get("disclaimer")), "the latest recommendations have no disclaimer")
    _require(len(buys) == MAX_BUYS, f"{len(buys)} buys, the demo run needs exactly {MAX_BUYS}")
    _require(len(sells) == MAX_SELLS, f"{len(sells)} sells, the demo run needs exactly {MAX_SELLS}")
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
    fresh = [
        r["ticker"]
        for r in _ranked(demo)
        if isinstance(r.get("bars_since_flip"), int) and r["bars_since_flip"] <= FRESH_FLIP_BARS
    ]
    _require(bool(fresh), f"no ticker flipped within {FRESH_FLIP_BARS} bars")
    return ", ".join(checked) + f"; fresh flip: {', '.join(fresh)}"


def _listed(demo: Demo) -> list[str]:
    response = demo.client.get("/api/v1/watchlist")
    _require(response.status_code == 200, f"GET /api/v1/watchlist {response.status_code}")
    return [i["symbol"] for i in response.json()["items"]]


def check_watchlist(demo: Demo) -> str:
    auth = {"Authorization": f"Bearer {demo.token}"}
    item = f"/api/v1/watchlist/items/{ROUND_TRIP_SYMBOL}"
    groups = demo.client.get("/api/v1/watchlist").json().get("groups") or []
    _require(bool(groups), "the watchlist has no groups")
    if not demo.mutate:
        listed = _listed(demo)
        _require(bool(listed), "the watchlist lists no symbol")
        return f"{len(groups)} groups, {len(listed)} symbols listed (read-only)"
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


def _without_narrative(body: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in body.items() if k != "narrative"}


def check_narrative(demo: Demo) -> str:
    """Every pick has a narrative from a known source whose numbers all occur in the evidence.

    The demo needs at least one LLM-mock narrative and one template fallback (the mock forces an
    HTTP 500 for one pick, so that fallback names no model). The evidence pool is the pick and its
    analysis without the narrative itself: the same values the evidence document holds (ADR-091).
    A template narrative names no model.
    """
    latest = demo.latest()
    picks = [*latest["buys"], *latest["sells"]]
    _require(bool(picks), "the latest run has no pick")
    sources: dict[str, int] = {}
    for pick in picks:
        symbol = pick["ticker"]
        narrative = pick.get("narrative") or {}
        text, source = narrative.get("text") or "", str(narrative.get("source"))
        _require(bool(text.strip()), f"{symbol} has no narrative")
        _require(source in NARRATIVE_SOURCES, f"{symbol} narrative source {source}")
        if source == "template":
            _require(narrative.get("model") is None, f"{symbol} template narrative names a model")
        analysis = demo.get(f"/api/v1/tickers/{symbol}/analysis")
        pool = {"pick": _without_narrative(pick), "analysis": _without_narrative(analysis)}
        guard = check_numbers(text, pool)
        _require(guard.ok, f"{symbol} narrative has unmatched numbers {list(guard.unmatched)}")
        sources[source] = sources.get(source, 0) + 1
    _require(sources.get("llm", 0) > 0, "no pick has an LLM (mock) narrative")
    _require(sources.get("template", 0) > 0, "no pick shows the template fallback")
    counts = ", ".join(f"{n} {s}" for s, n in sorted(sources.items()))
    return f"{len(picks)} picks ({counts}), every number matched"


def check_track_record(demo: Demo) -> str:
    """Statistics over the replayed days, with sample sizes and the disclaimer, and a backtest.

    The live statistics need n above 0 for some horizon (the outcome refresh filled the replayed
    days) and every row carries `n`; the backtest list holds a completed run marked hypothetical.
    """
    record = demo.get("/api/v1/track-record")
    stats = record["stats"]
    sized = [r for r in stats if r["band"] is None and r["n"] > 0]
    _require(bool(sized), "the track record has no statistics with n above 0")
    _require(all(isinstance(r["n"], int) for r in stats), "a statistics row has no sample size")
    _require(
        bool(str(record.get("disclaimer") or "").strip()), "the track record has no disclaimer"
    )
    listing = demo.get("/api/v1/backtests")
    _require(listing.get("hypothetical") is True, "the backtest list is not hypothetical")
    _require(bool(str(listing.get("disclaimer") or "").strip()), "the backtests have no disclaimer")
    done = [b for b in listing["items"] if b["state"] == "completed"]
    _require(bool(done), "no completed backtest")
    detail = demo.get(f"/api/v1/backtests/{done[0]['id']}")
    _require(detail.get("hypothetical") is True, "the backtest detail is not hypothetical")
    horizons = sorted({r["horizon_days"] for r in sized})
    best = max(sized, key=lambda r: r["n"])
    return (
        f"{len(sized)} statistics rows over horizons {horizons}d, up to n={best['n']}; "
        f"backtest {done[0]['id']} hypothetical, {detail['picks_count']} picks"
    )


def check_weights(demo: Demo) -> str:
    """Weights sum to 100 after adjustment; regime, market regime and event risk are stated."""
    market = str(demo.latest().get("market_regime"))
    _require(market in MARKET_REGIMES, f"the latest run has market regime {market}")
    checked = []
    for symbol in demo.tickers():
        body = demo.get(f"/api/v1/tickers/{symbol}/analysis")
        total = sum(f["weight"] for f in body["factors"])
        _require(abs(total - WEIGHT_TOTAL) < 1e-6, f"{symbol} weights sum to {total:.6f}")
        regime = body.get("regime")
        _require(regime in REGIMES, f"{symbol} regime {regime}")
        _require(body.get("market_regime") == market, f"{symbol} market regime differs")
        adjustments = body.get("adjustments") or []
        expected = MARKET_ADJUSTMENT.get(market)
        _require(
            expected is None or any(a.startswith(expected) for a in adjustments),
            f"{symbol} adjustments do not list the {market} threshold shift",
        )
        thresholds = body["thresholds"]
        _require(thresholds["buy"] > thresholds["sell"], f"{symbol} thresholds {thresholds}")
        event = body.get("event_risk")
        _require(isinstance(event, bool), f"{symbol} event risk {event}")
        _require(
            not event or isinstance(body.get("days_to_earnings"), int),
            f"{symbol} has event risk without days to earnings",
        )
        checked.append(f"{symbol} {regime}, weights 100")
    return f"market {market}; " + ", ".join(checked) + "; " + _regime_and_event_cases(demo)


def _regime_and_event_cases(demo: Demo) -> str:
    """One scored ticker per regime, and a pick inside the earnings window flagged event_risk."""
    by_regime: dict[str, str] = {}
    for item in _ranked(demo):
        by_regime.setdefault(str(item.get("regime")), item["ticker"])
    missing = sorted(REGIMES - set(by_regime))
    _require(not missing, f"no scored ticker in regime {', '.join(missing)}")
    latest = demo.latest()
    events = [
        p
        for p in [*latest["buys"], *latest["sells"]]
        if p.get("event_risk") is True
        and isinstance(p.get("days_to_earnings"), int)
        and p["days_to_earnings"] <= EARNINGS_WINDOW_DAYS
    ]
    _require(bool(events), "no pick inside the earnings window flagged event_risk")
    regimes = ", ".join(f"{r} {by_regime[r]}" for r in sorted(REGIMES))
    event = events[0]
    return (
        f"{regimes}; event_risk pick {event['ticker']} ({event['days_to_earnings']}d to earnings)"
    )


MCP_TOOLS = 7
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def _mcp(demo: Demo, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """One stateless JSON-RPC request to `POST /mcp` (read-only methods only)."""
    body: dict[str, Any] = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params is not None:
        body["params"] = params
    headers = {**MCP_HEADERS, "Authorization": f"Bearer {demo.token}"}
    response = demo.client.post("/mcp", json=body, headers=headers)
    _require(response.status_code == 200, f"POST /mcp {method} returned {response.status_code}")
    out = response.json()
    _require("result" in out, f"MCP {method} returned error {out.get('error')}")
    result: dict[str, Any] = out["result"]
    return result


def _tool(demo: Demo, name: str, arguments: dict[str, Any]) -> Any:
    result = _mcp(demo, "tools/call", {"name": name, "arguments": arguments})
    _require(not result.get("isError"), f"{name} returned an error result")
    return result.get("structuredContent")


def check_parity(demo: Demo) -> str:
    """`supertrends today --json` and the MCP tools return the REST bodies (ARCHITECTURE 6.3).

    The CLI half runs the CLI's own request path (`supertrends.cli.client.call`, what `today
    --json` prints in remote mode); the MCP half calls the read-only tools over `POST /mcp`.
    With `mutate=False` (the `/demo` tour, which holds no token) only the CLI half runs:
    `/mcp` needs the bearer token, and `make demo-verify` covers the MCP half.
    """
    rest = demo.latest()
    try:
        cli = call(demo.client, "GET", "/recommendations/latest")
    except ApiError as exc:
        raise CheckFailedError(f"supertrends today --json failed: {exc.detail}") from exc
    _require(cli == rest, "supertrends today --json differs from GET /recommendations/latest")
    if not demo.mutate:
        return (
            f"supertrends today --json equals GET /recommendations/latest "
            f"(run {rest.get('run_id')}); MCP half runs in make demo-verify (read-only)"
        )
    tools = sorted(t["name"] for t in _mcp(demo, "tools/list")["tools"])
    _require(len(tools) == MCP_TOOLS, f"MCP lists {len(tools)} tools, not {MCP_TOOLS}")
    _require(
        _tool(demo, "supertrends_recommend", {}) == rest,
        "supertrends_recommend differs from GET /recommendations/latest",
    )
    symbol = demo.tickers()[0]
    _require(
        _tool(demo, "supertrends_analyze", {"ticker": symbol})
        == demo.get(f"/api/v1/tickers/{symbol}/analysis"),
        f"supertrends_analyze {symbol} differs from GET /tickers/{symbol}/analysis",
    )
    return (
        f"supertrends today --json and supertrends_recommend equal GET /recommendations/latest "
        f"(run {rest.get('run_id')}); supertrends_analyze {symbol} equals the REST analysis; "
        f"{len(tools)} MCP tools"
    )


CHECKS: dict[str, Callable[[Demo], str]] = {
    INGEST: check_ingest,
    FACTORS: check_factors,
    PICKS: check_picks,
    SUPERTREND: check_supertrend,
    NARRATIVE: check_narrative,
    WEIGHTS: check_weights,
    WATCHLIST: check_watchlist,
    HISTORY: check_history,
    TRACK_RECORD: check_track_record,
    PARITY: check_parity,
}


_FAILURES = (CheckFailedError, httpx.HTTPError, KeyError, TypeError, ValueError, IndexError)


def _screen(demo: Demo, name: str) -> str:
    screen = SCREENS.get(name, "/")
    if screen != TICKER_SCREEN:
        return screen
    try:
        return TICKER_SCREEN.format(ticker=demo.tickers()[0])
    except _FAILURES:
        return "/"


def _check(demo: Demo, name: str, sprint: int) -> tuple[str, str]:
    check = CHECKS.get(name)
    if check is None:
        return "SKIP", UI_CHECKED.get(name, f"check added in Sprint {sprint}")
    try:
        return "PASS", check(demo)
    except CheckFailedError as exc:
        return "FAIL", str(exc)
    except _FAILURES as exc:
        return "FAIL", f"{type(exc).__name__}: {exc}"


def verify(client: httpx.Client, *, token: str, mutate: bool = True) -> list[Result]:
    """One result per demo-matrix function, in matrix order, with the screen that shows it.

    `mutate=False` never writes: the watchlist row skips its add / remove round trip.
    """
    demo = Demo(client, token, mutate=mutate)
    results = []
    for name, sprint in MATRIX:
        status, detail = _check(demo, name, sprint)
        results.append(Result(name, status, detail, _screen(demo, name)))
    return results


def render(results: list[Result]) -> str:
    """The PASS / FAIL / SKIP table `make demo-verify` prints."""
    width = max(len(r.function) for r in results)
    lines = [f"{'STATUS':<6}  {'FUNCTION':<{width}}  DETAIL"]
    lines += [f"{r.status:<6}  {r.function:<{width}}  {r.detail}" for r in results]
    return "\n".join(lines)
