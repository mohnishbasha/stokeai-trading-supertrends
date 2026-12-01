# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""UI serving: cache headers, SPA fallback, security headers (S4-T07; ARCHITECTURE 6.1, 9)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from supertrends.api.app import create_app
from supertrends.api.security_headers import CONTENT_SECURITY_POLICY

SHELL = (
    '<!doctype html><html><body><div id="root"></div>'
    '<script type="module" src="/assets/app-abc123.js"></script></body></html>'
)
IMMUTABLE = "public, max-age=31536000, immutable"


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    (tmp_path / "index.html").write_text(SHELL)
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app-abc123.js").write_text("console.log(1)")
    return tmp_path


@pytest.fixture
def client(dist: Path) -> TestClient:
    return TestClient(create_app(ui_dir=dist), base_url="http://localhost")


def test_ui_assets_served_with_immutable_year_long_cache(client: TestClient) -> None:
    """TS-DEP-155."""
    r = client.get("/assets/app-abc123.js")
    assert r.status_code == 200
    assert r.headers["cache-control"] == IMMUTABLE


def test_ui_index_html_served_with_no_cache(client: TestClient) -> None:
    """TS-DEP-156."""
    for path in ("/", "/index.html"):
        r = client.get(path)
        assert r.status_code == 200
        assert 'id="root"' in r.text
        assert r.headers["cache-control"] == "no-cache"


@pytest.mark.parametrize(
    "path", ["/ticker/NVDA", "/ticker/BRK.B", "/ticker/BF-B", "/date/2026-11-27", "/watchlist"]
)
def test_ui_deep_links_fall_back_to_index_html_with_200(client: TestClient, path: str) -> None:
    """TS-DEP-157."""
    r = client.get(path)
    assert r.status_code == 200
    assert r.text == SHELL
    assert r.headers["cache-control"] == "no-cache"
    assert r.headers["content-type"].startswith("text/html")


def test_ui_fallback_does_not_swallow_api_probe_or_unknown_file_paths(client: TestClient) -> None:
    """TS-DEP-158."""
    for path in ("/api/v1/nope", "/api/nope", "/assets/missing.js", "/missing.png"):
        r = client.get(path)
        assert r.status_code == 404, path
        assert r.headers["content-type"].startswith("application/problem+json"), path
    mcp = client.get("/mcp")  # the MCP endpoint (S7-T02) answers GET itself, never the UI
    assert mcp.status_code == 405
    assert mcp.headers["content-type"].startswith("application/problem+json")
    assert client.get("/healthz").json()["status"] == "ok"
    assert client.get("/metrics").status_code == 200
    assert client.get("/readyz").status_code in (200, 503)
    assert client.post("/watchlist").status_code == 405


def test_security_headers_on_every_response(client: TestClient) -> None:
    """TS-SEC-038."""
    bad_host = client.get("/", headers={"host": "evil.example"})
    assert bad_host.status_code == 421
    responses = [
        client.get("/"),
        client.get("/ticker/NVDA"),
        client.get("/assets/app-abc123.js"),
        client.get("/healthz"),
        client.get("/api/v1/nope"),
        client.get("/missing.png"),
        bad_host,
    ]
    for r in responses:
        assert r.headers["content-security-policy"] == CONTENT_SECURITY_POLICY
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["referrer-policy"] == "no-referrer"
        assert r.headers["cross-origin-opener-policy"] == "same-origin"
        assert r.headers["permissions-policy"] == "camera=(), microphone=(), geolocation=()"


def test_csp_forbids_inline_script_and_style_and_external_connect() -> None:
    """TS-SEC-039."""
    directives = {d.split()[0]: d.split()[1:] for d in CONTENT_SECURITY_POLICY.split("; ")}
    assert directives["script-src"] == ["'self'"]
    assert directives["style-src"] == ["'self'"]
    assert directives["connect-src"] == ["'self'"]
    assert directives["object-src"] == ["'none'"]
    assert directives["frame-ancestors"] == ["'none'"]
    assert directives["base-uri"] == ["'none'"]
    for banned in ("unsafe-inline", "unsafe-eval", "*", "http:", "https:"):
        assert banned not in CONTENT_SECURITY_POLICY.split()


def test_built_index_html_has_no_inline_script_or_style() -> None:
    """TS-SEC-040: checks the real bundle when it has been built."""
    index = Path(__file__).resolve().parents[2] / "ui" / "dist" / "index.html"
    if not index.is_file():
        pytest.skip("ui/dist is not built; run npm --prefix ui run build")
    html = index.read_text()
    for m in re.finditer(r"<script\b([^>]*)>(.*?)</script>", html, re.S):
        assert "src=" in m.group(1)
        assert not m.group(2).strip()
    assert not re.search(r"<style\b", html)
    assert not re.search(r"\sstyle\s*=", html)
    assert not re.search(r"\son[a-z]+\s*=", html)
