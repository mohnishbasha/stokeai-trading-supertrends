# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""`scripts/demo_verify.py` against a faked demo API (TS-DEP-033; S3-T13).

The live check is CI job `demo` (`make demo && make demo-verify`).
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest

from supertrends.settings import DEV_API_TOKEN

REPO = Path(__file__).resolve().parents[2]
TICKERS = ["FXA", "FXB", "FXC"]


def _load() -> ModuleType:
    path = REPO / "scripts" / "demo_verify.py"
    spec = importlib.util.spec_from_file_location("demo_verify", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["demo_verify"] = module
    spec.loader.exec_module(module)
    return module


dv = _load()


def _analysis(symbol: str, *, broken: str = "") -> dict[str, Any]:
    weight = 90.0 / 12 if broken == "weights" else 100.0 / 12
    factors = [
        {"id": f"f{i}", "contribution": 0.5, "weight": weight, "quality": "ok", "reasons": []}
        for i in range(12)
    ]
    # The demo factor cases (S9, GD-025): FXA a divergence, FXB a Fibonacci hold, FXC a breakout.
    cases = {
        "FXA": ("divergence", "Regular bullish RSI divergence: price low 9.0 then 8.5"),
        "FXB": ("fibonacci", "Price is within 0.50 ATR of the 61.80 percent retracement at 9.10 "
                             "and holding"),
        "FXC": ("levels", "Close broke above resistance at 10.5 on relative volume 2.1"),
    }  # fmt: skip
    if symbol in cases and not (broken == "no_breakout" and symbol == "FXC"):
        factor_id, reason = cases[symbol]
        factors[0] = {**factors[0], "id": factor_id, "reasons": [reason]}
    return {
        "ticker": symbol,
        "status": "scored",
        "composite": 6.0 + (1.0 if broken == "sum" else 0.0),
        "factors": factors,
        "supertrend": {"dir_d": 1, "line": 10.0, "bars_since_flip": 4},
        "regime": "trending",
        "market_regime": "risk_on",
        "adjustments": ["trending regime", "risk-on market: sell threshold -5"],
        "thresholds": {"buy": 65.0, "sell": 30.0},
        "event_risk": False,
        "days_to_earnings": None,
        "disclaimer": "Not investment advice.",
    }


def _pick(symbol: str, *, broken: str = "") -> dict[str, Any]:
    score = 99.9 if broken == "narrative" else 6.0
    text = f"{symbol} has a composite of {score} with the Supertrend line at 10.0."
    llm = symbol == "FXA" or (broken == "no_fallback")
    narrative = {
        "text": text,
        "source": "llm" if llm else "template",
        "model": "mock" if llm else None,
    }
    event = symbol == "FXB" and broken != "no_event"
    return {"ticker": symbol, "narrative": narrative, "event_risk": event,
            "days_to_earnings": 2 if event else None}  # fmt: skip


REGIMES = {"FXA": "trending", "FXB": "ranging", "FXC": "transitional"}


class FakeDemo:
    """Just enough of the API for the Sprint 3 rows of the demo matrix."""

    def __init__(self, *, broken: str = "", runs: int = 60) -> None:
        self.broken = broken
        self.runs = runs
        self.watchlist: set[str] = set(TICKERS)

    def __call__(self, request: httpx.Request) -> httpx.Response:  # noqa: PLR0911, PLR0912
        path, method = request.url.path, request.method
        authed = request.headers.get("Authorization") == f"Bearer {DEV_API_TOKEN}"
        if path == "/api/v1/recommendations/latest":
            buys = [_pick(t, broken=self.broken) for t in TICKERS]
            if self.broken == "picks_short":
                buys = buys[:2]
            sells = [
                _pick("FXA" if self.broken == "duplicate" else "FXK", broken=self.broken),
                _pick("FXL", broken=self.broken),
            ]
            return httpx.Response(200, json={"run_id": "R60", "buys": buys, "sells": sells,
                                             "market_regime": "risk_on",
                                             "disclaimer": "Not investment advice."})  # fmt: skip
        if path == "/api/v1/runs/R60":
            excluded = [] if self.broken == "excluded" else [{"ticker": "FXZ", "reason": "no_data"}]
            return httpx.Response(200, json={"id": "R60", "state": "published",
                                             "summary": {"excluded": excluded}})  # fmt: skip
        if path == "/api/v1/runs":
            before = request.url.params.get("before")
            start = int(before) if before else self.runs
            items = [{"id": f"R{i}", "trade_date": f"d{i}", "state": "published"}
                     for i in range(start, max(start - 50, 0), -1)]  # fmt: skip
            nxt = str(start - 50) if start > 50 else None
            return httpx.Response(200, json={"items": items, "next_before": nxt})
        if path == "/api/v1/track-record":
            n = 0 if self.broken == "no_stats" else 58
            stats = [{"side": "buy", "horizon_days": h, "band": None, "n": n,
                      "small_sample": False, "hit_rate": 0.5, "mean_excess_pct": 0.4,
                      "median_excess_pct": 0.3, "worst": None} for h in (1, 5, 10, 20)]  # fmt: skip
            disclaimer = "" if self.broken == "no_disclaimer" else "Not investment advice."
            body = {"stats": stats, "disclaimer": disclaimer, "benchmark": "SPY"}
            return httpx.Response(200, json=body)
        if path == "/api/v1/backtests":
            state = "failed" if self.broken == "backtest" else "completed"
            return httpx.Response(200, json={"items": [{"id": "BT1", "state": state}],
                                             "hypothetical": True, "label": "Backtest",
                                             "disclaimer": "Not investment advice."})  # fmt: skip
        if path == "/api/v1/backtests/BT1":
            return httpx.Response(200, json={"id": "BT1", "hypothetical": True,
                                             "picks_count": 30})  # fmt: skip
        if path == "/api/v1/rankings":
            items = [{"ticker": t, "regime": REGIMES[t], "bars_since_flip": 9} for t in TICKERS]
            if self.broken == "no_ranging":
                items[1]["regime"] = "trending"
            if self.broken != "no_flip":
                items[1]["bars_since_flip"] = 2
            return httpx.Response(200, json={"items": items})
        if path.endswith("/analysis"):
            symbol = path.split("/")[-2]
            return httpx.Response(200, json=_analysis(symbol, broken=self.broken))
        if path.endswith("/bars"):
            point = {"t": "2026-11-13", "value": 10.0, "dir": 0 if self.broken == "st" else 1}
            return httpx.Response(200, json={"bars": [{"t": "2026-11-13", "c": 11.0}],
                                             "overlays": {"supertrend": [point]}})  # fmt: skip
        if path == "/api/v1/watchlist":
            items = [{"symbol": s} for s in sorted(self.watchlist)]
            return httpx.Response(200, json={"items": items, "groups": [{"slug": "synthetic"}]})
        if path == "/api/v1/watchlist/items" and method == "POST":
            if not authed:
                return httpx.Response(401, json={})
            self.watchlist.add(json.loads(request.content)["symbol"])
            return httpx.Response(201, json={})
        if path.startswith("/api/v1/watchlist/items/") and method == "DELETE":
            if not authed:
                return httpx.Response(401, json={})
            if self.broken != "remove":
                self.watchlist.discard(path.rsplit("/", 1)[-1])
            return httpx.Response(204)
        if path == "/mcp" and method == "POST":
            return self.mcp(request)
        return httpx.Response(404, json={})

    def mcp(self, request: httpx.Request) -> httpx.Response:
        """Stateless MCP: tools/list and the two read tools the parity row calls."""
        if request.headers.get("Authorization") != f"Bearer {DEV_API_TOKEN}":
            return httpx.Response(401, json={})
        rpc = json.loads(request.content)
        if rpc["method"] == "tools/list":
            count = 6 if self.broken == "mcp_tools" else 7
            result: dict[str, Any] = {"tools": [{"name": f"t{i}"} for i in range(count)]}
        else:
            name, args = rpc["params"]["name"], rpc["params"]["arguments"]
            path = (
                f"/api/v1/tickers/{args['ticker']}/analysis"
                if name == "supertrends_analyze"
                else "/api/v1/recommendations/latest"
            )
            body = self(httpx.Request("GET", f"http://demo{path}")).json()
            if self.broken == "mcp_drift":
                body = {**body, "run_id": "OTHER"}
            result = {"structuredContent": body, "isError": False}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": rpc["id"], "result": result})


def _client(fake: FakeDemo) -> httpx.Client:
    return httpx.Client(base_url="http://demo", transport=httpx.MockTransport(fake))


def test_demo_verify_rows_up_to_sprint_7_pass_and_later_rows_skip() -> None:
    """TS-DEP-033: one line per function; rows checked by Sprint 7 PASS, later rows SKIP.

    The screens row is SKIP here: Playwright checks it in `make demo-verify`.
    """
    results = dv.verify(_client(FakeDemo()), token=DEV_API_TOKEN)
    by_name = {r.function: r for r in results}
    assert [r.function for r in results] == [f for f, _ in dv.MATRIX]
    due = [f for f, sprint in dv.MATRIX if sprint <= 7 and f != dv.SCREENS_ROW]
    for name in due:
        assert by_name[name].status == "PASS", (name, by_name[name].detail)
    assert {r.status for r in results if r.function not in due} == {"SKIP"}
    assert "FXZ" in by_name["Ingest and data quality flags"].detail
    table = dv.render(results).splitlines()
    rows = [line for line in table if line.startswith(("PASS", "FAIL", "SKIP"))]
    assert len(rows) == len(results)


@pytest.mark.parametrize(
    ("broken", "function"),
    [
        ("excluded", "Ingest and data quality flags"),
        ("sum", "All 12 factors scored, contributions sum to the composite"),
        ("duplicate", "Top 3 buys and top 2 sells, duplicate guard"),
        ("picks_short", "Top 3 buys and top 2 sells, duplicate guard"),
        ("no_breakout", "All 12 factors scored, contributions sum to the composite"),
        ("no_flip", "Supertrend line, direction, flip age"),
        ("no_fallback", "Narrative with numeric guard and template fallback"),
        ("no_ranging", "Dynamic weights and event risk"),
        ("no_event", "Dynamic weights and event risk"),
        ("st", "Supertrend line, direction, flip age"),
        ("remove", "Watchlist groups and add / remove"),
        ("narrative", "Narrative with numeric guard and template fallback"),
        ("weights", "Dynamic weights and event risk"),
        ("no_stats", "Track record and backtest"),
        ("no_disclaimer", "Track record and backtest"),
        ("backtest", "Track record and backtest"),
        ("mcp_tools", "CLI and MCP parity with the API"),
        ("mcp_drift", "CLI and MCP parity with the API"),
    ],
)
def test_demo_verify_each_broken_function_fails_only_its_row(broken: str, function: str) -> None:
    """TS-DEP-033: a broken function is FAIL with a reason; the other rows are unaffected."""
    results = dv.verify(_client(FakeDemo(broken=broken)), token=DEV_API_TOKEN)
    failed = [r for r in results if r.status == "FAIL"]
    assert [r.function for r in failed] == [function]
    assert failed[0].detail


def test_demo_verify_replayed_history_needs_60_published_days() -> None:
    """TS-DEP-035: the seed published 60 trading days (pages followed through next_before)."""
    ok = {r.function: r for r in dv.verify(_client(FakeDemo()), token=DEV_API_TOKEN)}
    assert ok["Replayed history (60 trading days)"].status == "PASS"
    short = {r.function: r for r in dv.verify(_client(FakeDemo(runs=59)), token=DEV_API_TOKEN)}
    assert short["Replayed history (60 trading days)"].status == "FAIL"


def test_demo_verify_main_exits_nonzero_on_fail_and_writes_the_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """TS-DEP-033: exit 0 when nothing fails, 1 on any FAIL; demo-report/index.html is written."""
    for fake, code in ((FakeDemo(), 0), (FakeDemo(broken="sum"), 1)):
        monkeypatch.setattr(dv, "_client", lambda base, f=fake: _client(f))
        report = tmp_path / f"r{code}"
        assert dv.main(["--base-url", "http://demo", "--report", str(report), "--no-ui"]) == code
        html = (report / "index.html").read_text()
        assert "DEMO DATA: synthetic prices, not real markets" in html
        assert ("FAIL" in html) is (code == 1)
    out = capsys.readouterr().out
    assert "PASS" in out
    assert DEV_API_TOKEN not in out


def test_demo_verify_track_record_row_reports_sample_sizes_and_the_hypothetical_backtest() -> None:
    """S6-T03: stats with n above 0, the disclaimer, and a completed hypothetical backtest."""
    results = {r.function: r for r in dv.verify(_client(FakeDemo()), token=DEV_API_TOKEN)}
    row = results["Track record and backtest"]
    assert row.status == "PASS", row.detail
    assert "n=58" in row.detail
    assert "backtest BT1 hypothetical, 30 picks" in row.detail
