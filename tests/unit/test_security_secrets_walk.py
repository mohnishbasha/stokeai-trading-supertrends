# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""No response, log line, or metric exposes a configured secret (TS-SEC-005, TS-SEC-800).

Seeds every secret setting with a distinctive value, walks every route in the app (read, write,
probe, metrics, OpenAPI, docs, MCP, errors) and asserts none of the values, and no part of the
DSN password, appears in any response body or header, nor in the captured log output.
"""

from __future__ import annotations

import io
import re
from pathlib import Path

from fastapi.testclient import TestClient

from supertrends.api import deps
from supertrends.api.app import create_app
from supertrends.scoring.config import load_scoring_config
from supertrends.settings import Settings
from tests.unit.api.api_support import CONFIG_PATH, NOW, make_store

DSN_PASSWORD = "dsnPassw0rdQWERTY"  # noqa: S105  # gitleaks:allow
SECRETS = {
    "api_token": "tok-SEEDED-7f3a91c2d4",  # gitleaks:allow
    "massive_api_key": "mk_SEEDED_88ab12cd34",  # gitleaks:allow
    "fundamentals_api_key": "fk_SEEDED_55ef90ab11",  # gitleaks:allow
    "alternate_api_key": "KEYID:SEEDEDSECRET66cd",  # gitleaks:allow
    "llm_api_key": "llm_SEEDED_99aa77bb22",  # gitleaks:allow
}
DSN = f"postgresql+psycopg://svc:{DSN_PASSWORD}@127.0.0.1:1/st"
NEEDLES = [*SECRETS.values(), DSN_PASSWORD, "SEEDEDSECRET66cd"]
PARAMS = {
    "run_id": "01JCX4K5M6N7P8Q9R0S1T2V3W4",
    "id": "01JCX4K5M6N7P8Q9R0S1T2V3W4",
    "hash": "sha256:" + "a" * 64,
    "ticker": "ORCL",
    "symbol": "ORCL",
    "group": "tech",
}


def _settings() -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        database_url=DSN,  # type: ignore[arg-type]
        **SECRETS,  # type: ignore[arg-type]
    )


def _client(stream: io.StringIO) -> TestClient:
    app = create_app(settings=_settings(), log_stream=stream)
    store = make_store()
    cfg = load_scoring_config(CONFIG_PATH)
    app.dependency_overrides[deps.get_store] = lambda: store
    app.dependency_overrides[deps.get_clock] = lambda: NOW
    app.dependency_overrides[deps.get_scoring_config] = lambda: cfg
    return TestClient(app, base_url="http://localhost", raise_server_exceptions=False)


def _fill(path: str) -> str:
    return re.sub(r"\{(\w+)(?::\w+)?\}", lambda m: PARAMS.get(m.group(1), "x"), path)


def _dump(response: object) -> str:
    resp = response  # httpx.Response
    headers = "\n".join(f"{k}: {v}" for k, v in resp.headers.items())  # type: ignore[attr-defined]
    return f"{resp.status_code}\n{headers}\n{resp.text}"  # type: ignore[attr-defined]


def _routes(client: TestClient) -> list[tuple[str, str]]:
    paths = client.get("/openapi.json").json()["paths"]
    return [(m.upper(), p) for p, ops in paths.items() for m in ops]


_BAD = {"Authorization": "Bearer x"}


def test_contract_security_no_api_response_contains_secret_value() -> None:
    """TS-SEC-005: every endpoint, success or error, with seeded secrets in the environment."""
    stream = io.StringIO()
    client = _client(stream)
    bodies: list[str] = []
    routes = _routes(client)
    assert len(routes) >= 20
    for method, path in routes:
        url = _fill(path)
        for headers in ({}, {"Authorization": f"Bearer {SECRETS['api_token']}"}, {"X-Dbg": "1"}):
            body = {} if method != "GET" else None
            response = client.request(method, url, headers=headers, json=body)
            bodies.append(f"{method} {url}\n{_dump(response)}")
    for url in (
        "/healthz",
        "/readyz",
        "/metrics",
        "/openapi.json",
        "/docs",
        "/api/v1/status",
        "/api/v1/config/scoring",
        "/api/v1/nope",
        "/api/v1/tickers/bad%20sym/analysis",
        "/api/v1/rankings?limit=0",
        "/",
    ):
        bodies.append(f"GET {url}\n{_dump(client.get(url))}")
    bodies.append(_dump(client.get("/healthz", headers={"Host": "evil.example"})))
    wrong = {"Authorization": "Bearer wrong"}
    bodies.append(_dump(client.post("/mcp", content=b"{}", headers=wrong)))
    bodies.append(
        _dump(
            client.post(
                "/mcp",
                content=b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}',
                headers={
                    "Authorization": f"Bearer {SECRETS['api_token']}",
                    "Accept": "application/json, text/event-stream",
                    "Content-Type": "application/json",
                },
            )
        )
    )
    joined = "\n".join(bodies)
    for needle in NEEDLES:
        assert needle not in joined, f"secret leaked in a response: {needle[:6]}..."
    # TS-SEC-800: the same walk produced log lines, and none of them carries a secret.
    logs = stream.getvalue()
    assert "http_request" in logs
    for needle in NEEDLES:
        assert needle not in logs, f"secret leaked in a log line: {needle[:6]}..."


def test_it_security_metrics_output_has_no_secret_after_traffic() -> None:
    """TS-SEC-800: `/metrics` after authenticated and failed traffic holds no secret value."""
    client = _client(io.StringIO())
    client.get("/api/v1/status")
    client.post("/api/v1/watchlist/items", json={"symbol": "ORCL"}, headers=_BAD)
    metrics = client.get("/metrics").text
    assert "supertrends_http_requests_total" in metrics or "http_requests" in metrics
    for needle in NEEDLES:
        assert needle not in metrics


def test_unit_security_settings_repr_and_dump_hide_secret_values() -> None:
    """TS-SEC-800: repr, str and the JSON dump of Settings mask every secret field."""
    settings = _settings()
    text = f"{settings!r} {settings!s} {settings.model_dump_json()}"
    for needle in NEEDLES:
        assert needle not in text


def test_unit_security_env_example_and_values_files_hold_no_seeded_secret() -> None:
    """TS-SEC-800: the committed templates never contain the seeded values (sanity of the scan)."""
    root = Path(__file__).resolve().parents[2]
    for rel in (".env.example", "deploy/helm/stokeai-supertrends/values.yaml"):
        text = (root / rel).read_text(encoding="utf-8")
        for needle in NEEDLES:
            assert needle not in text
