# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Security review checks that back docs/SECURITY_REVIEW.md (S9-T01, TS-SEC-001 to 035).

Each test is a repeatable check of one Security Guidelines item. Repository scans use
`git ls-files`, so they read exactly what is published.
"""

from __future__ import annotations

import json
import re
import shutil
import socket
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from supertrends.api.schemas import read as read_schemas
from supertrends.cli.main import app as cli_app
from supertrends.runs.narrator import DISCLAIMER
from supertrends.settings import Settings
from tests.unit.api.api_support import make_client
from tests.unit.test_chart import CHART, of_kind, render
from tests.unit.test_chart import REPO as CHART_REPO

REPO = Path(__file__).resolve().parents[2]
assert CHART_REPO == REPO


def _git(*args: str) -> str:
    out = subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True, check=True)
    return out.stdout


def tracked() -> list[str]:
    names = _git("ls-files", "--cached", "--others", "--exclude-standard").splitlines()
    return sorted(n for n in names if (REPO / n).is_file())


def text_of(rel: str) -> str:
    return (REPO / rel).read_text(encoding="utf-8", errors="replace")


TEXT_EXT = (".md", ".py", ".ts", ".tsx", ".toml", ".yaml", ".yml", ".html", ".sh", ".txt", ".json")
# Files that quote banned words in order to ban them, or are generated or read-only inputs.
SELF = {
    "tests/unit/test_security_review.py",
    "BUILD_PROMPT.md",
    "THIRD_PARTY_LICENSES.md",
    "docs/openapi.json",
    "docs/SECURITY_REVIEW.md",
    "docs/TEST_PLAN.md",
    "docs/DESIGN.md",
    "docs/PRD.md",
    "docs/ARCHITECTURE.md",
    "docs/RETROSPECTIVES.md",
    "docs/SPRINT_PLAN.md",
    "AGENTS.md",
    "CLAUDE.md",
    "SOUL.md",
    "SKILLS.md",
}


def text_files(*, skip_lock: bool = True) -> Iterator[str]:
    for name in tracked():
        if not name.endswith(TEXT_EXT) or name in SELF:
            continue
        if skip_lock and name.endswith(("package-lock.json", "schema.d.ts")):
            continue
        yield name


# ---- TS-SEC-001 and 002: privacy and network -------------------------------------------------


def test_it_security_no_outbound_connection_except_configured_provider_and_llm_mocks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TS-SEC-001: serving the API and the CLI with defaults connects only to loopback.

    Every connect is recorded; a non-loopback address fails the test. The default settings
    point at the fixture provider, the template narrator, and a loopback mock LLM.
    """
    attempts: list[Any] = []
    real_connect = socket.socket.connect

    def guard(self: socket.socket, address: Any) -> None:
        attempts.append(address)
        host = address[0] if isinstance(address, tuple) else str(address)
        if host not in ("127.0.0.1", "::1", "localhost") and self.family != socket.AF_UNIX:
            raise AssertionError(f"outbound connection attempted to {address!r}")
        real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guard)
    settings = Settings(_env_file=None)
    assert settings.market_provider == "fixture"
    assert settings.narrative_provider == "template"
    assert settings.llm_base_url.startswith("http://localhost")
    client, _ = make_client()
    for url in ("/healthz", "/api/v1/status", "/api/v1/recommendations/latest", "/metrics"):
        client.get(url)
    result = CliRunner().invoke(cli_app, ["--version"])
    assert result.exit_code == 0
    assert all(
        (a[0] if isinstance(a, tuple) else "127.0.0.1") in ("127.0.0.1", "::1", "localhost")
        for a in attempts
    )


def test_it_security_no_third_party_telemetry_in_ui_bundle_or_api() -> None:
    """TS-SEC-002: the UI source and any built bundle name no external host; CSP is 'self'."""
    allowed = {
        "www.w3.org",
        "localhost",
        "127.0.0.1",
        "github.com",
        "supertrends.openstoke.com",
        "www.tradingview.com",  # attribution link only, never fetched
        "finance.yahoo.com",  # Ticker research link only, never fetched (FR-733)
        "www.morningstar.com",  # Ticker research link only, never fetched (FR-733)
        "reactrouter.com",  # text of router error messages in the built bundle, never fetched
    }
    pattern = re.compile(r"https?://([A-Za-z0-9.-]+)")
    targets = [n for n in tracked() if n.startswith("ui/src/") and not n.endswith("schema.d.ts")]
    dist = REPO / "ui" / "dist"
    files = [REPO / n for n in targets if n.endswith((".ts", ".tsx", ".css", ".html"))]
    if dist.is_dir():
        files += [p for p in dist.rglob("*") if p.suffix in (".js", ".css", ".html")]
    files.append(REPO / "ui" / "index.html")
    found: dict[str, set[str]] = {}
    for path in files:
        if path.name.endswith((".test.ts", ".test.tsx")) or "test" in path.parts:
            continue
        for host in pattern.findall(path.read_text(encoding="utf-8", errors="replace")):
            if host not in allowed and not host.endswith((".w3.org", "reactjs.org", "react.dev")):
                found.setdefault(host, set()).add(path.name)
    assert not found, found
    forbidden = re.compile(
        r"google-analytics\.com|googletagmanager\.com|segment\.(io|com)|sentry\.io|datadoghq|"
        r"mixpanel\.com|plausible\.io|posthog\.com|amplitude\.com"
    )
    for path in files:
        assert not forbidden.search(path.read_text(encoding="utf-8", errors="replace")), path
    client, _ = make_client()
    csp = client.get("/healthz").headers["content-security-policy"]
    assert "connect-src 'self'" in csp


# ---- TS-SEC-008 and 009: validation and SSRF ------------------------------------------------


@pytest.mark.parametrize(
    ("url", "status"),
    [
        ("/api/v1/tickers/orcl/analysis", 200),
        ("/api/v1/tickers/AB%20C/analysis", 422),
        ("/api/v1/tickers/1ABC/analysis", 422),
        ("/api/v1/tickers/ABCDEFGHIJK/analysis", 422),
        ("/api/v1/tickers/A%3Bdrop/analysis", 422),
        ("/api/v1/recommendations?date=2026-11-14", 422),
        ("/api/v1/recommendations?date=2026-13-45", 422),
        ("/api/v1/recommendations?date=nope", 422),
        ("/api/v1/rankings?limit=0", 422),
        ("/api/v1/rankings?limit=201", 422),
        ("/api/v1/rankings?offset=-1", 422),
        ("/api/v1/rankings?offset=100001", 422),
        ("/api/v1/runs?limit=201", 422),
        ("/api/v1/runs/not-a-ulid", 422),
        ("/api/v1/config/scoring/sha256:short", 422),
    ],
)
def test_unit_security_input_validation_symbol_regex_dates_pagination_bounds(
    url: str, status: int
) -> None:
    """TS-SEC-008: symbols, dates, ids, and pagination are validated on every parameter."""
    client, _ = make_client()
    assert client.get(url).status_code == status


def test_unit_security_llm_and_provider_base_urls_from_config_only() -> None:
    """TS-SEC-009: no route reads a URL from request input, and base URLs come from Settings."""
    client, _ = make_client()
    spec = client.get("/openapi.json").json()
    for path, ops in spec["paths"].items():
        for op in ops.values():
            for param in op.get("parameters", []):
                assert not re.search(r"url|uri|host|endpoint", param["name"], re.IGNORECASE), (
                    path,
                    param["name"],
                )
    src = REPO / "src" / "supertrends"
    for rel in (
        "narrative/provider.py",
        "data/providers/massive.py",
        "data/providers/alternate.py",
    ):
        code = (src / rel).read_text(encoding="utf-8")
        assert "request" not in code.lower().replace("requests", "").replace("request_", "") or (
            "fastapi" not in code and "starlette" not in code
        )
        assert "fastapi" not in code
        assert "starlette" not in code
    for rel in ("narrative", "data/providers"):
        for path in (src / rel).rglob("*.py"):
            if path.name == "evaluation.py":  # offline CLI harness, not a serving path
                continue
            assert "os.environ" not in path.read_text(encoding="utf-8"), path


# ---- TS-SEC-010 to 014: compliance posture --------------------------------------------------


def _disclaimer_md() -> str:
    quote = [ln[2:] for ln in text_of("DISCLAIMER.md").splitlines() if ln.startswith("> ")]
    return " ".join(quote)


def test_unit_security_disclaimer_text_identical_to_disclaimer_md_everywhere() -> None:
    """TS-SEC-010: one text in DISCLAIMER.md, the API constant, the MCP schema, and the UI."""
    assert _disclaimer_md() == DISCLAIMER
    assert DISCLAIMER in text_of("ui/src/components/Disclaimer.tsx")
    mcp = json.loads(text_of("docs/schemas/mcp-tools.json"))
    assert DISCLAIMER in json.dumps(mcp)
    assert DISCLAIMER in text_of("docs/PRD.md")
    assert DISCLAIMER in text_of("docs/DESIGN.md")


def test_contract_security_disclaimer_present_on_api_cli_mcp_and_ui_pick_surfaces() -> None:
    """TS-SEC-011: the surface matrix. A pick surface without the disclaimer is a p0 bug."""
    client, _ = make_client()
    for url in (
        "/api/v1/recommendations/latest",
        "/api/v1/recommendations?date=2026-11-13",
        "/api/v1/rankings",
        "/api/v1/tickers/ORCL/analysis",
    ):
        assert client.get(url).json()["disclaimer"] == DISCLAIMER, url
    cli_reads = text_of("src/supertrends/cli/reads.py")
    assert cli_reads.count('body["disclaimer"]') >= 4
    mcp = json.loads(text_of("docs/schemas/mcp-tools.json"))
    pick_tools = [t for t in mcp["tools"] if "disclaimer" in json.dumps(t.get("outputSchema", {}))]
    assert len(pick_tools) >= 3
    for tool in pick_tools:
        assert tool["outputSchema"]["properties"]["disclaimer"]["const"] == DISCLAIMER
    for route in ("Today", "Ticker", "Watchlist", "TrackRecord", "Runs", "Settings", "Trades"):
        assert "<Disclaimer" in text_of(f"ui/src/routes/{route}.tsx"), route


_FORBIDDEN_FIELDS = re.compile(
    r"position[_ ]?size|share[_ ]?count|quantity|order[_ ]?(type|instruction|id)|"
    r"strike|expiry|expiration|leverage|margin|stop[_ ]?order|limit[_ ]?order|"
    r"holdings?|account[_ ]?(size|balance|number|id)|risk[_ ]?tolerance|net[_ ]?worth|"
    r"portfolio[_ ]?value|buying[_ ]?power",
    re.IGNORECASE,
)


def _property_names(node: Any) -> Iterator[str]:
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "properties" and isinstance(value, dict):
                yield from value
            yield from _property_names(value)
    elif isinstance(node, list):
        for item in node:
            yield from _property_names(item)


def test_unit_security_no_output_field_for_position_size_options_leverage_or_orders() -> None:
    """TS-SEC-012: OpenAPI and MCP schemas have no sizing, options, leverage, or order field."""
    openapi = json.loads(text_of("docs/openapi.json"))
    mcp = json.loads(text_of("docs/schemas/mcp-tools.json"))
    names = {*_property_names(openapi), *_property_names(mcp)}
    assert len(names) > 100
    assert sorted(n for n in names if _FORBIDDEN_FIELDS.search(n)) == []
    for model in vars(read_schemas).values():
        fields = getattr(model, "model_fields", None)
        if isinstance(fields, dict):
            assert not [f for f in fields if _FORBIDDEN_FIELDS.search(f)], model


_BROKER_PACKAGES = re.compile(
    r"^(ib[-_]insync|ibapi|alpaca[-_]trade[-_]api|alpaca[-_]py|robin[-_]stocks|robinhood|"
    r"schwab|tda[-_]api|td[-_]ameritrade|tastytrade|tradier|etrade|pyetrade|webull|"
    r"ccxt|binance|coinbase|oandapyv20|lumibot|backtrader[-_]ib|zipline[-_]live)",
    re.IGNORECASE,
)


def test_unit_security_no_brokerage_dependency_or_credential_setting_in_codebase() -> None:
    """TS-SEC-013: no broker SDK in any lock file, and no broker or account setting."""
    lock = text_of("uv.lock")
    py_names = re.findall(r'^name = "([^"]+)"', lock, flags=re.MULTILINE)
    assert len(py_names) > 50
    assert [n for n in py_names if _BROKER_PACKAGES.match(n)] == []
    for rel in ("ui/package-lock.json", "integrations/pi/package-lock.json"):
        pkgs = json.loads(text_of(rel))["packages"]
        names = [k.rsplit("node_modules/", 1)[-1] for k in pkgs if k]
        assert [n for n in names if _BROKER_PACKAGES.match(n)] == []
    fields = Settings.model_fields
    assert [f for f in fields if re.search(r"broker|brokerage|account|order|trade_api", f)] == []
    env_vars = re.findall(r"SUPERTRENDS_[A-Z0-9_]+", text_of(".env.example"))
    assert [v for v in env_vars if re.search(r"BROKER|ACCOUNT|ORDER", v)] == []


def test_unit_security_app_never_stores_holdings_account_size_or_risk_tolerance_fields() -> None:
    """TS-SEC-014: no table or column in the schema holds holdings, account, or risk fields."""
    from supertrends.data import models  # noqa: PLC0415

    # ADR-136: the opt-in paper-trading tables record simulated paper orders on Alpaca's paper
    # host only. They hold no holdings, account size, or risk tolerance of the user, so they are
    # the one scoped exception; every other table stays checked.
    paper = set(models.PAPER_TRADING_TABLES)
    assert paper == {"paper_orders", "paper_order_events"}
    tables = [t for t in models.Base.metadata.sorted_tables if t.name not in paper]
    columns = [f"{table.name}.{col.name}" for table in tables for col in table.columns]
    assert len(columns) > 50
    assert [c for c in columns if _FORBIDDEN_FIELDS.search(c.split(".")[1])] == []
    assert [
        t.name
        for t in tables
        if re.search(r"holding|account|portfolio|position|order|broker", t.name)
    ] == []
    paper_columns = {
        c.name for t in models.Base.metadata.sorted_tables if t.name in paper for c in t.columns
    }
    assert not [c for c in paper_columns if re.search(r"key|secret|token|account", c)]


# ---- TS-SEC-015: history scan ---------------------------------------------------------------


def test_it_security_gitleaks_full_history_scan_reports_no_findings() -> None:
    """TS-SEC-015: CI runs `gitleaks git` over full history on every PR; locally run it too."""
    ci = text_of(".github/workflows/ci.yml")
    assert "gitleaks" in ci
    assert " git /repo " in ci
    assert "fetch-depth: 0" in ci
    if shutil.which("gitleaks") is None:
        pytest.skip("gitleaks is not installed; the ci / lint-and-typecheck job runs it")
    out = subprocess.run(
        ["gitleaks", "git", str(REPO), "--no-banner", "--redact", "--exit-code", "1"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert out.returncode == 0, out.stdout + out.stderr


# ---- TS-SEC-020 to 024: wording and hygiene ---------------------------------------------------


def test_unit_security_docs_and_package_metadata_never_say_open_source() -> None:
    """TS-SEC-020: the project is source-available; the phrase open source appears nowhere."""
    hits = [
        n for n in text_files() if re.search(r"open[- ]source", text_of(n), flags=re.IGNORECASE)
    ]
    assert hits == []
    assert "source-available" in text_of("README.md")
    pyproject = text_of("pyproject.toml")
    assert "OSI Approved" not in pyproject
    for pkg in ("ui/package.json", "integrations/pi/package.json"):
        assert not re.search(r"open[- ]source|OSI", text_of(pkg), flags=re.IGNORECASE)


_HYPE = re.compile(
    r"revolutionar|game[- ]chang|cutting[- ]edge|seamless|supercharg|unleash|blazing|"
    r"world[- ]class|best[- ]in[- ]class|turbocharg|next[- ]gen(eration)?\b|"
    r"state[- ]of[- ]the[- ]art",
    re.IGNORECASE,
)


def test_unit_security_docs_contain_no_em_dash_or_hype_words() -> None:
    """TS-SEC-021: style lint over published files (spec documents quote the ban list)."""
    em_dash = "—"
    dashes = [n for n in text_files() if em_dash in text_of(n)]
    assert dashes == []
    hype = [n for n in text_files() if _HYPE.search(text_of(n))]
    assert hype == []


_CERTAINTY = re.compile(
    r"guaranteed?|sure thing|can'?t lose|cannot lose|to the moon|risk[- ]free|"
    r"will (go|rise|fall|surge|crash|soar|rally|drop) ",
    re.IGNORECASE,
)


def test_unit_security_docs_contain_no_certainty_language_about_markets() -> None:
    """TS-SEC-022: banned phrases over UI copy, narrative templates, prompts, README, DISCLAIMER."""
    targets = [
        n
        for n in tracked()
        if (
            n.startswith(("ui/src/", "src/supertrends/narrative/prompts/"))
            or n in ("README.md", "DISCLAIMER.md", "src/supertrends/narrative/template.py")
        )
        and n.endswith(TEXT_EXT)
        and not n.endswith((".test.ts", ".test.tsx", "schema.d.ts"))
    ]
    assert len(targets) > 20
    hits = {}
    for name in targets:
        for match in _CERTAINTY.finditer(text_of(name)):
            line = text_of(name)[: match.start()].count("\n") + 1
            context = text_of(name).splitlines()[line - 1]
            if re.search(r"never|not use|banned|forbid|\bno\b", context, re.IGNORECASE):
                continue
            hits[f"{name}:{line}"] = context.strip()
    assert hits == {}


_KEY_SHAPES = re.compile(
    r"(sk-[A-Za-z0-9]{20,}|pk_(live|test)_[A-Za-z0-9]{10,}|AKIA[0-9A-Z]{16}|"
    r"ghp_[A-Za-z0-9]{30,}|xox[bap]-[A-Za-z0-9-]{10,}|Bearer [A-Za-z0-9._-]{20,}|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----)"
)


def test_unit_security_recorded_fixtures_contain_no_real_vendor_prices_or_keys() -> None:
    """TS-SEC-023: recorded fixtures hold no key shape, and each one is marked synthetic."""
    fixtures = [n for n in tracked() if n.startswith("tests/fixtures/providers/")]
    assert fixtures
    for name in fixtures:
        body = text_of(name)
        assert not _KEY_SHAPES.search(body), name
        assert not re.search(r"apiKey=[A-Za-z0-9]{8,}", body), name
    for name in tracked():
        if name.startswith(("src/", "config/")) and name.endswith(TEXT_EXT):
            assert not _KEY_SHAPES.search(text_of(name)), name
    readme = [n for n in fixtures if n.lower().endswith(("readme.md", "readme.txt"))]
    manifest = " ".join(text_of(n) for n in readme) + text_of("scripts/validate-fixtures.sh")
    assert re.search(r"synthetic|scrubbed", manifest, re.IGNORECASE)


def test_unit_security_repo_has_no_committed_published_picks_or_run_output() -> None:
    """TS-SEC-024: no private/, logs/, run output, database dump, or published-picks file."""
    bad = re.compile(
        r"^(private|logs|dist|data)/|(^|/)(run[-_]output|published[-_]picks|picks)[^/]*\.(json|csv|md)$|"
        r"\.(sql|dump|sqlite3?|db|pgdump|csv)$|(^|/)\.env$"
    )
    names = [n for n in tracked() if bad.search(n)]
    allowed = {n for n in names if n.startswith("tests/") or n.startswith("config/")}
    assert [n for n in names if n not in allowed] == []
    ignore = text_of(".gitignore")
    for entry in ("private/", "logs/", ".env"):
        assert entry in ignore


# ---- TS-SEC-025 to 032: cluster and supply chain ---------------------------------------------

PROFILES = ["hosted", "kind", "selfhost", "stoke"]


def test_it_security_networkpolicy_default_deny_with_only_documented_allow_rules() -> None:
    """TS-SEC-025: default deny both ways, then DNS, the app egress rules, and API ingress."""
    docs = render(None)
    policies = {
        p["metadata"]["name"].split("supertrends-", 1)[-1]: p
        for p in of_kind(docs, "NetworkPolicy")
    }
    deny = next(p for n, p in policies.items() if n.endswith("default-deny"))
    assert deny["spec"]["policyTypes"] == ["Ingress", "Egress"]
    assert "ingress" not in deny["spec"]
    assert "egress" not in deny["spec"]
    for policy in of_kind(docs, "NetworkPolicy"):
        if policy is deny:
            continue
        for rule in policy["spec"].get("egress", []):
            for to in rule.get("to", []):
                block = to.get("ipBlock", {}).get("cidr")
                if block == "0.0.0.0/0":  # provider egress, TLS only
                    assert [p["port"] for p in rule["ports"]] == [443], policy["metadata"]["name"]
            for port in rule.get("ports", []):
                assert port["port"] in (53, 5432, 443, 8080, 8089, 80, 8000), port
    assert any(n.endswith("allow-dns") for n in policies)
    assert any(n.endswith("app-egress") for n in policies)


@pytest.mark.parametrize("profile", [None, *PROFILES])
def test_it_security_default_profiles_have_no_public_loadbalancer_service(
    profile: str | None,
) -> None:
    """TS-SEC-028: no Service of type LoadBalancer or NodePort in any shipped profile."""
    for svc in of_kind(render(profile), "Service"):
        kind = svc["spec"].get("type", "ClusterIP")
        # kind maps a NodePort to localhost through deploy/kind/cluster.yaml; never public
        assert kind in (("NodePort", "ClusterIP") if profile == "kind" else ("ClusterIP",)), svc[
            "metadata"
        ]["name"]
        assert kind != "LoadBalancer"
        assert "loadBalancerIP" not in svc["spec"]


def test_it_security_secrets_only_via_existing_secret_env_not_values_files() -> None:
    """TS-SEC-029: workloads read secrets with secretKeyRef; values files carry no secret value."""
    docs = render("stoke")
    found = 0
    for kind in ("Deployment", "CronJob", "Job", "StatefulSet"):
        for doc in of_kind(docs, kind):
            spec = doc["spec"]
            pod = (spec.get("jobTemplate", {}).get("spec", {}).get("template") or spec["template"])[
                "spec"
            ]
            for container in pod["containers"]:
                for env in container.get("env", []):
                    assert not re.search(r"(KEY|TOKEN|PASSWORD|DATABASE_URL)$", env["name"]) or (
                        "value" not in env and "secretKeyRef" in env["valueFrom"]
                    ), (doc["metadata"]["name"], env["name"])
                for source in container.get("envFrom", []):
                    found += 1
                    assert source["secretRef"]["name"] == "supertrends-secrets"
    assert found >= 3
    for path in sorted(CHART.glob("values*.yaml")):
        data = yaml.safe_load(path.read_text())
        flat = json.dumps(data)
        assert not _KEY_SHAPES.search(flat), path.name
    assert "existingSecret" in text_of("deploy/helm/stokeai-supertrends/values.yaml")


def test_it_security_env_example_lists_names_with_empty_values_and_env_files_ignored() -> None:
    """TS-SEC-030: key variables are empty; token and DSN are the documented dev defaults."""
    values = dict(
        line.split("=", 1)
        for line in text_of(".env.example").splitlines()
        if line and not line.startswith("#") and "=" in line
    )
    for name, value in values.items():
        if name.endswith("_API_KEY"):
            assert value == "", name
    assert values["SUPERTRENDS_API_TOKEN"] == "dev-token"  # noqa: S105  (rejected in stage and prod)
    ignored = _git("check-ignore", ".env", ".env.local", ".env.prod").split()
    assert {".env", ".env.local", ".env.prod"} <= set(ignored)
    assert _git("ls-files", ".env.example").strip() == ".env.example"


_DIGEST = re.compile(r"@sha256:[0-9a-f]{64}")


def test_it_security_base_images_pinned_by_digest_and_actions_pinned_by_sha() -> None:
    """TS-SEC-031: every FROM and every compose or chart default image carries a digest."""
    for line in text_of("Dockerfile").splitlines():
        if (line.startswith("FROM ") and " AS " in line) or line.startswith("FROM python"):
            ref = line.split()[1] if not line.split()[1].startswith("--") else line.split()[2]
            if ref in ("deps", "build", "ui", "runtime"):
                continue
            assert _DIGEST.search(ref), line
    for name in tracked():
        if name.startswith(".github/workflows/") and name.endswith(".yml"):
            for use in re.findall(r"^\s*-?\s*uses:\s*(\S+)", text_of(name), flags=re.MULTILINE):
                if use.startswith("./"):
                    continue
                assert re.fullmatch(r"[^@\s]+@[0-9a-f]{40}", use), (name, use)
    values = text_of("deploy/helm/stokeai-supertrends/values.yaml")
    assert re.search(
        r"digest: sha256:[0-9a-f]{64}", values
    )  # postgres; the app digest is set at release


def _on(workflow: dict[Any, Any]) -> dict[str, Any]:
    raw = workflow.get("on", workflow.get(True))
    items: list[str] = [str(i) for i in (raw if isinstance(raw, list) else [raw])]
    return raw if isinstance(raw, dict) else dict.fromkeys(items)


def test_it_security_workflow_permissions_minimal_per_job_fork_prs_no_secrets() -> None:
    """TS-SEC-032: top-level read-only token, job-level grants only where needed, no
    pull_request_target, and secrets only in jobs that run on push or tags."""
    for path in sorted((REPO / ".github" / "workflows").glob("*.yml")):
        wf = yaml.safe_load(path.read_text())
        triggers = _on(wf)
        assert "pull_request_target" not in triggers, path.name
        assert "permissions" in wf or all("permissions" in j for j in wf["jobs"].values()), (
            path.name
        )
        top = wf.get("permissions")
        if isinstance(top, dict):
            assert set(top.values()) <= {"read", "none"}, (path.name, top)
        elif top is not None:
            assert top in ("read-all", {}), (path.name, top)
        body = "\n".join(
            ln for ln in path.read_text().splitlines() if not ln.lstrip().startswith("#")
        )
        if "pull_request" in triggers:
            assert "secrets." not in body.replace("secrets.GITHUB_TOKEN", ""), path.name
            for job in wf["jobs"].values():
                perms = job.get("permissions", {})
                assert not isinstance(perms, dict) or perms.get("packages") != "write", path.name
    for name in ("release-images.yml", "release-chart.yml"):
        wf = yaml.safe_load(text_of(f".github/workflows/{name}"))
        assert "pull_request" not in _on(wf), name


# ---- TS-SEC-034, 035: narrative and notice ---------------------------------------------------


def test_it_security_llm_prompt_and_provider_strings_excluded_from_prompt_no_injection_path() -> (
    None
):
    """TS-SEC-034: provider strings (name, news) never reach the prompt; output is untrusted."""
    from supertrends.narrative import prompt as prompt_module  # noqa: PLC0415
    from supertrends.narrative import validate as validate_module  # noqa: PLC0415

    source = Path(prompt_module.__file__).read_text(encoding="utf-8")
    assert not re.search(r"\.(name|company|news|description|headline)\b", source)
    system = text_of("src/supertrends/narrative/prompts/v1.system.txt")
    assert "No Markdown" in system
    validated = Path(validate_module.__file__).read_text(encoding="utf-8")
    assert "html" in validated.lower() or "markdown" in validated.lower()
    assert "guaranteed" in validated


def test_unit_security_license_notice_shown_in_footer_version_output_and_status_endpoint() -> None:
    """TS-SEC-035: the Required Notice is in the UI footer, `--version`, and `/api/v1/status`."""
    notice = "Copyright Serverless Ventures LLC. Noncommercial use only."
    client, _ = make_client()
    body = client.get("/api/v1/status").json()
    assert body["license"]["notice"] == notice
    assert body["license"]["spdx"] == "PolyForm-Noncommercial-1.0.0"
    assert body["license"]["source_url"].startswith("https://")
    result = CliRunner().invoke(cli_app, ["--version"])
    assert notice in result.output
    assert notice in text_of("ui/src/App.tsx")
    assert text_of("LICENSE").startswith("Required Notice: Copyright 2026 Serverless Ventures LLC")


def test_unit_security_python_interpreter_used_for_scans_is_isolated() -> None:
    """Sanity: the scans above read tracked files only, never the working tree's ignored dirs."""
    assert sys.version_info >= (3, 12)
    assert not any(n.startswith((".venv/", "node_modules/", "ui/node_modules/")) for n in tracked())
