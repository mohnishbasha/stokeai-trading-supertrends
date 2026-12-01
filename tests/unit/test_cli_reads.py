# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""CLI read and remote commands (S7-T01, TS-CLI-002 to 008, 013, 014, 016 to 019, 022)."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import Any

import httpx
import pytest
import typer
from typer.main import get_command
from typer.testing import CliRunner

from supertrends.api.schemas.read import (
    AnalysisResponse,
    RankingsResponse,
    RecommendationsResponse,
    StatusResponse,
    TrackRecordResponse,
)
from supertrends.cli import client as cli_client
from supertrends.cli import remote
from supertrends.cli.main import app
from supertrends.cli.reads import mode_of
from supertrends.logs import configure_logging
from supertrends.runs.narrator import DISCLAIMER
from supertrends.settings import Settings
from tests.unit.api.api_support import (
    RUN_ID,
    TRADE_DATE,
    FakeStore,
    RankingPage,
    make_client,
    make_store,
    run_view,
)

runner = CliRunner()


@pytest.fixture
def store() -> Iterator[FakeStore]:
    """An in-process API over the dict-backed store, as local mode sees it."""
    fake = make_store()

    def local(_mode: cli_client.Mode) -> Any:
        test_client, _ = make_client(fake)
        configure_logging(Settings(), stream=sys.stderr)  # as local mode does: stdout is results
        return test_client

    cli_client.set_local_factory(local)
    yield fake
    cli_client.set_local_factory(None)


def invoke(*args: str, env: dict[str, str] | None = None) -> Any:
    return runner.invoke(app, list(args), env=env)


def api_json(path: str, store: FakeStore) -> Any:
    client, _ = make_client(store)
    return client.get(f"/api/v1{path}").json()


def _walk(cmd: Any, path: list[str]) -> Iterator[list[str]]:
    sub = getattr(cmd, "commands", None)
    if not sub:
        yield path
        return
    for name, child in sub.items():
        yield from _walk(child, [*path, name])


def test_unit_cli_every_command_has_help_text() -> None:
    """TS-CLI-002."""
    paths = list(_walk(get_command(app), []))
    names = {" ".join(p) for p in paths}
    for expected in (
        "today",
        "analyze",
        "rank",
        "status",
        "track-record",
        "watchlist list",
        "watchlist add",
        "watchlist remove",
        "run daily",
        "config show",
    ):
        assert expected in names
    for path in paths:
        result = invoke(*path, "--help")
        assert result.exit_code == 0, (path, result.output)
        assert "Usage:" in result.output


def test_unit_cli_today_json_validates_against_api_schema(store: FakeStore) -> None:
    """TS-CLI-003 and TS-CLI-004: `today --json` is the API body."""
    result = invoke("today", "--json")
    assert result.exit_code == 0, result.output
    body = json.loads(result.stdout)
    RecommendationsResponse.model_validate(body)
    assert body == api_json("/recommendations/latest", store)
    dated = invoke("today", "--date", TRADE_DATE.isoformat(), "--json")
    assert json.loads(dated.stdout) == api_json(f"/recommendations?date={TRADE_DATE}", store)


def test_unit_cli_today_text_output_includes_disclaimer(store: FakeStore) -> None:
    """TS-CLI-005: the disclaimer is the last paragraph."""
    result = invoke("today")
    assert result.exit_code == 0, result.output
    assert "ORCL" in result.stdout
    assert "BUY ↑" in result.stdout
    assert result.stdout.rstrip().endswith(DISCLAIMER)


def test_unit_cli_today_without_published_run_exits_3(store: FakeStore) -> None:
    store.published.clear()
    result = invoke("today")
    assert result.exit_code == 3
    assert "no-published-run" in result.stderr


def test_unit_cli_analyze_ticker_date_json_validates(store: FakeStore) -> None:
    """TS-CLI-006, plus the invalid-symbol (2) and unknown-ticker (1) exits."""
    result = invoke("analyze", "orcl", "--json")
    assert result.exit_code == 0, result.output
    body = json.loads(result.stdout)
    AnalysisResponse.model_validate(body)
    assert body == api_json("/tickers/ORCL/analysis", store)
    text = invoke("analyze", "ORCL")
    assert "factor" in text.stdout
    assert text.stdout.rstrip().endswith(DISCLAIMER)
    assert invoke("analyze", "not a symbol!").exit_code == 2
    missing = invoke("analyze", "ZZZZ")
    assert missing.exit_code == 1
    assert "not-found" in missing.stderr


def _ranking_store(store: FakeStore, n: int) -> None:
    template = store.rankings_by_run[RUN_ID].rows[0]
    rows = [replace(template, rank=i + 1, ticker=f"T{i:03d}") for i in range(n)]
    store.rankings_by_run[RUN_ID] = RankingPage(n, rows)


def test_unit_cli_rank_top_n_limits_rows(store: FakeStore) -> None:
    """TS-CLI-007: `--top` limits rows and pages past the API's 200 cap."""
    _ranking_store(store, 250)
    result = invoke("rank", "--top", "3", "--json")
    assert result.exit_code == 0, result.output
    body = RankingsResponse.model_validate(json.loads(result.stdout))
    assert [i.rank for i in body.items] == [1, 2, 3]
    big = RankingsResponse.model_validate(
        json.loads(invoke("rank", "--top", "240", "--json").stdout)
    )
    assert len(big.items) == 240
    assert big.items[-1].rank == 240
    assert invoke("rank", "--top", "301").exit_code == 2
    text = invoke("rank", "--top", "2")
    assert text.stdout.rstrip().endswith(DISCLAIMER)


def test_unit_cli_track_record_prints_sample_sizes(store: FakeStore) -> None:
    """TS-CLI-013."""
    result = invoke("track-record", "--json")
    assert result.exit_code == 0, result.output
    TrackRecordResponse.model_validate(json.loads(result.stdout))
    text = invoke("track-record", "--side", "buy")
    assert text.exit_code == 0, text.output
    assert "small sample" in text.stdout
    assert " n " in text.stdout or "    n" in text.stdout
    assert text.stdout.rstrip().endswith(DISCLAIMER)
    assert invoke("track-record", "--side", "long").exit_code == 2


def test_unit_cli_status_prints_latest_run_and_freshness(store: FakeStore) -> None:
    """TS-CLI-014: exit 0 with a published run, 3 without one."""
    result = invoke("status")
    assert result.exit_code == 0, result.output
    assert RUN_ID in result.stdout
    assert "latest bars" in result.stdout
    assert "Noncommercial" in result.stdout
    body = json.loads(invoke("status", "--json").stdout)
    StatusResponse.model_validate(body)
    store.published.clear()
    assert invoke("status").exit_code == 3
    store.published = {TRADE_DATE: run_view(state="scoring", published_at=None)}
    assert invoke("status", "--json").exit_code == 3


def test_unit_cli_config_show_json_matches_api(store: FakeStore) -> None:
    result = invoke("config", "show", "--json")
    assert result.exit_code == 0, result.output
    body = json.loads(result.stdout)
    assert body["hash"] == api_json("/config/scoring", store)["hash"]


def test_unit_cli_usage_error_exits_2(store: FakeStore) -> None:
    """TS-CLI-016."""
    assert invoke("today", "--date", "13/11/2026").exit_code == 2
    assert invoke("today", "--no-such-flag").exit_code == 2
    assert invoke("--log-level", "loud", "today").exit_code == 2
    assert (
        invoke("track-record", "--refresh", env={"SUPERTRENDS_API_URL": "http://api"}).exit_code
        == 2
    )


def test_unit_cli_runtime_error_exits_1(store: FakeStore) -> None:
    """TS-CLI-017: an API 500 is exit 1 with the problem on stderr."""

    def boom() -> Any:
        raise RuntimeError("boom")

    store.latest_published = boom  # type: ignore[method-assign]
    result = invoke("today")
    assert result.exit_code == 1
    assert "internal" in result.stderr or "500" in result.stderr


# --- remote mode -------------------------------------------------------------------------


Handler = Callable[[httpx.Request], httpx.Response]


@pytest.fixture
def remote_api(monkeypatch: pytest.MonkeyPatch) -> Callable[[Handler], list[httpx.Request]]:
    """Route remote-mode requests to a handler and record them."""

    def install(handler: Handler) -> list[httpx.Request]:
        seen: list[httpx.Request] = []

        def record(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return handler(request)

        real = cli_client._remote_client

        def fake(mode: cli_client.Mode) -> httpx.Client:
            built = real(mode)
            return httpx.Client(
                base_url=built.base_url,
                headers=built.headers,
                transport=httpx.MockTransport(record),
            )

        monkeypatch.setattr(cli_client, "_remote_client", fake)
        monkeypatch.setattr(remote, "POLL_SECONDS", 0)
        return seen

    return install


def _problem(status: int, slug: str, **extra: Any) -> httpx.Response:
    body = {"type": f"urn:supertrends:problem:{slug}", "title": slug, "status": status, **extra}
    return httpx.Response(status, json=body, headers={"content-type": "application/problem+json"})


def test_unit_cli_remote_mode_api_url_and_token_env_used(
    remote_api: Callable[[Handler], list[httpx.Request]], store: FakeStore
) -> None:
    """TS-CLI-018: `--api-url` picks the host; the token env becomes the bearer header."""
    payload = api_json("/recommendations/latest", store)
    seen = remote_api(lambda _r: httpx.Response(200, json=payload))
    env = {"SUPERTRENDS_API_TOKEN": "remote-secret-token"}
    result = invoke("--api-url", "http://api.example:9000", "today", "--json", env=env)
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == payload
    assert str(seen[0].url) == "http://api.example:9000/api/v1/recommendations/latest"
    assert seen[0].headers["authorization"] == "Bearer remote-secret-token"
    # TS-CLI-022: the token never reaches stdout or stderr
    assert "remote-secret-token" not in result.output


def test_unit_cli_watchlist_list_add_remove_roundtrip(
    remote_api: Callable[[Handler], list[httpx.Request]],
) -> None:
    """TS-CLI-008 (remote mode; local mode is covered by the watchlist integration tests)."""
    symbols: set[str] = {"ORCL"}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            symbol = json.loads(request.content)["symbol"].upper()
            symbols.add(symbol)
            return httpx.Response(201, json={"symbol": symbol})
        if request.method == "DELETE":
            symbols.discard(request.url.path.rsplit("/", 1)[-1])
            return httpx.Response(204)
        items = [
            {"symbol": s, "resolution": "resolved", "resolution_reason": None}
            for s in sorted(symbols)
        ]
        groups = [{"slug": "core", "name": "Core", "symbols": sorted(symbols)}]
        return httpx.Response(
            200,
            json={
                "name": "default",
                "count": len(symbols),
                "max": 300,
                "groups": groups,
                "items": items,
            },
        )

    seen = remote_api(handler)
    env = {"SUPERTRENDS_API_URL": "http://api", "SUPERTRENDS_API_TOKEN": "tok"}
    assert invoke("watchlist", "add", "msft", "--group", "core", env=env).exit_code == 0
    listed = invoke("watchlist", "list", env=env)
    assert "MSFT" in listed.stdout
    assert invoke("watchlist", "remove", "MSFT", env=env).exit_code == 0
    assert "MSFT" not in invoke("watchlist", "list", env=env).stdout
    assert json.loads(seen[0].content) == {"symbol": "msft", "groups": ["core"]}
    assert seen[0].headers["authorization"] == "Bearer tok"


def test_unit_cli_remote_mode_write_without_token_exits_1_with_message(
    remote_api: Callable[[Handler], list[httpx.Request]],
) -> None:
    """TS-CLI-019."""
    seen = remote_api(lambda _r: _problem(401, "unauthorized", detail="missing bearer token"))
    result = invoke("--api-url", "http://api", "watchlist", "add", "MSFT")
    assert result.exit_code == 1
    assert "unauthorized" in result.stderr
    assert "authorization" not in seen[0].headers


def test_unit_cli_remote_unreachable_exits_1(
    remote_api: Callable[[Handler], list[httpx.Request]],
) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    remote_api(refuse)
    result = invoke("--api-url", "http://api", "status")
    assert result.exit_code == 1
    assert "unreachable" in result.stderr


def _run_handler(states: list[str], final: str = "published") -> Handler:
    polls = iter(range(len(states) + 1))

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(
                202, json={"run_id": "r1", "state": "queued", "trade_date": "2026-11-13"}
            )
        n = min(next(polls), len(states))
        seq = [*states[:n], *([final] if n == len(states) else [])]
        transitions = [
            {"seq": i, "from": None, "to": s, "at": "2026-11-16T22:00:00Z"}
            for i, s in enumerate(seq)
        ]
        detail = {
            "id": "r1",
            "trade_date": "2026-11-13",
            "state": seq[-1] if seq else "queued",
            "error_code": "data-missing" if final == "failed" else None,
            "error_detail": "no bars" if final == "failed" else None,
            "summary": {"tickers_scored": 3, "tickers_excluded": 1, "buys": ["ORCL"], "sells": []},
            "transitions": transitions,
        }
        return httpx.Response(200, json=detail)

    return handler


def test_unit_cli_remote_run_daily_polls_and_prints_transitions(
    remote_api: Callable[[Handler], list[httpx.Request]],
) -> None:
    remote_api(_run_handler(["queued", "ingesting", "scoring"]))
    env = {"SUPERTRENDS_API_URL": "http://api", "SUPERTRENDS_API_TOKEN": "tok"}
    result = invoke("run", "daily", "--date", "2026-11-13", env=env)
    assert result.exit_code == 0, result.output
    for state in ("queued", "ingesting", "scoring", "published"):
        assert f"r1 {state}" in result.stdout
    assert result.stdout.rstrip().endswith(DISCLAIMER)


def test_unit_cli_remote_run_daily_failed_exits_1(
    remote_api: Callable[[Handler], list[httpx.Request]],
) -> None:
    remote_api(_run_handler(["queued"], final="failed"))
    result = invoke("--api-url", "http://api", "run", "daily")
    assert result.exit_code == 1
    assert "data-missing" in result.stderr


def test_unit_cli_remote_run_daily_no_wait_and_market_closed(
    remote_api: Callable[[Handler], list[httpx.Request]],
) -> None:
    remote_api(_run_handler([]))
    queued = invoke("--api-url", "http://api", "run", "daily", "--no-wait", "--json")
    assert queued.exit_code == 0
    assert json.loads(queued.stdout)["state"] == "queued"
    remote_api(lambda _r: httpx.Response(200, json={"run_id": None, "state": "market_closed"}))
    closed = invoke("--api-url", "http://api", "run", "daily")
    assert closed.exit_code == 0
    assert "market closed" in closed.stdout


@pytest.mark.parametrize(
    ("active_date", "requested", "code"),
    [("2026-11-13", "2026-11-13", 0), ("2026-11-12", "2026-11-13", 3)],
)
def test_unit_cli_remote_run_daily_already_running(
    remote_api: Callable[[Handler], list[httpx.Request]],
    active_date: str,
    requested: str,
    code: int,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return _problem(409, "run-in-progress", active_run_id="r0")
        return httpx.Response(200, json={"id": "r0", "trade_date": active_date, "state": "scoring"})

    remote_api(handler)
    result = invoke("--api-url", "http://api", "run", "daily", "--date", requested)
    assert result.exit_code == code, result.output


@pytest.mark.parametrize(
    ("status", "slug", "code"),
    [
        (409, "session-not-complete", 3),
        (422, "validation-error", 2),
        (503, "not-ready", 3),
        (502, "bad-gateway", 1),
    ],
)
def test_unit_cli_exit_code_mapping(
    remote_api: Callable[[Handler], list[httpx.Request]], status: int, slug: str, code: int
) -> None:
    remote_api(lambda _r: _problem(status, slug))
    assert invoke("--api-url", "http://api", "today").exit_code == code


def test_unit_cli_mode_defaults_to_local() -> None:
    ctx = typer.Context(get_command(app))
    assert mode_of(ctx).remote is False
