# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Demo mode wiring: Compose file, demo watchlist, Make targets, CI job (TS-DEP-032; S3-T13)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from supertrends.data import watchlist as wl
from supertrends.data.providers.fixture import FixtureUniverse
from tests.unit.test_kind_loop import ci_jobs, make_dry_run, step_index

REPO = Path(__file__).resolve().parents[2]
DEMO = REPO / "deploy" / "compose" / "docker-compose.demo.yml"
DEMO_SEED = "config/watchlist.demo.yaml"


def services() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(DEMO.read_text())["services"]
    return data


def test_compose_demo_runs_app_worker_and_a_one_shot_seed_in_demo_mode() -> None:
    """TS-DEP-032: one image; SUPERTRENDS_DEMO=1 on the fixture provider; the app starts after
    the seed so the latest run is populated when `make demo` prints the URL."""
    svc = services()
    assert {"app", "worker", "migrate", "seed", "postgres", "llm-mock"} <= set(svc)
    image = svc["app"]["image"]
    for name in ("app", "worker", "migrate", "seed", "llm-mock"):
        s = svc[name]
        assert s["image"] == image, name
        assert s["read_only"] is True, name
        assert s["user"] == "10001:10001", name
        assert s["cap_drop"] == ["ALL"], name
    assert svc["seed"]["command"] == ["demo", "seed"]
    assert svc["seed"]["restart"] == "no"
    assert svc["seed"]["depends_on"] == {
        "migrate": {"condition": "service_completed_successfully"},
        "llm-mock": {"condition": "service_healthy"},
    }
    assert svc["app"]["depends_on"]["seed"] == {"condition": "service_completed_successfully"}
    for name in ("app", "worker", "seed"):
        env = svc[name]["environment"]
        assert env["SUPERTRENDS_DEMO"] == "1", name
        assert env["SUPERTRENDS_MARKET_PROVIDER"] == "fixture", name
        assert env["SUPERTRENDS_FUNDAMENTALS_PROVIDER"] == "fixture", name
        assert env["SUPERTRENDS_WATCHLIST_SEED"] == DEMO_SEED, name
        assert not any("API_KEY" in k for k in env), name  # no key, no network
    assert "ports" not in svc["postgres"]


def test_compose_demo_llm_mock_writes_narratives_with_one_forced_fallback() -> None:
    """TS-DEP-652 (GD-020, GD-026): the demo points the narrative writer at the in-network LLM
    mock (same image, no key, no published port) and forces one ticker to fall back."""
    svc = services()
    mock = svc["llm-mock"]
    assert mock["command"][:1] == ["llm-mock"]
    assert "ports" not in mock
    assert mock["environment"]["SUPERTRENDS_LLM_MOCK_FAIL"] == "DAB"
    assert "healthcheck" in mock
    for name in ("app", "worker", "seed"):
        env = svc[name]["environment"]
        assert env["SUPERTRENDS_NARRATIVE_PROVIDER"] == "openai_compatible", name
        assert env["SUPERTRENDS_LLM_BASE_URL"] == "http://llm-mock:8089/v1", name
        assert env["SUPERTRENDS_LLM_MODEL"] == "supertrends-llm-mock", name


def test_demo_watchlist_is_the_fixture_universe_plus_one_ticker_without_data() -> None:
    """TS-DEP-032, TS-DEP-651: the demo seed adds the demo-only case symbols (GD-021, GD-025)
    and one symbol the fixture provider has no bars for, so the latest run shows an excluded
    ticker with its reason (demo matrix row 1). The golden universe stays untouched."""
    demo = wl.load_seed(REPO / DEMO_SEED)
    universe = set(FixtureUniverse.symbols())
    demo_only = set(FixtureUniverse.demo_symbols())
    assert demo_only == {"DBA", "DEH", "DMF", "DFJ", "DAB"}
    assert not demo_only & universe
    extra = set(demo.unique_symbols()) - universe - demo_only
    assert extra == {"FXZ"}
    assert demo_only <= set(demo.unique_symbols())
    assert set(demo.unique_symbols()) | set(demo.benchmarks) >= universe


def test_make_demo_builds_starts_and_prints_the_url() -> None:
    """TS-DEP-032: `make demo` builds the image, waits for the stack, and prints the URL."""
    out = make_dry_run("demo")
    assert "docker build" in out or "make image" in out or "buildx" in out
    assert "docker-compose.demo.yml" in out
    assert "up -d --wait" in out
    assert "http://localhost:" in out


def test_make_demo_verify_and_demo_down() -> None:
    """TS-DEP-033: `make demo-verify` runs the script; `make demo-down` removes the volumes."""
    verify = make_dry_run("demo-verify")
    assert "scripts/demo_verify.py" in verify
    assert "--base-url http://localhost:" in verify
    down = make_dry_run("demo-down")
    assert "docker-compose.demo.yml" in down
    assert "down -v" in down


def test_ci_demo_job_runs_make_demo_then_demo_verify_and_uploads_the_report() -> None:
    """TS-DEP-032: CI runs `make demo` and `make demo-verify` on every PR from Sprint 3."""
    job = ci_jobs()["demo"]
    demo, verify = step_index(job, "make demo\n"), step_index(job, "make demo-verify")
    assert demo < verify
    upload = job["steps"][step_index(job, "upload-artifact")]
    assert upload["if"] == "always()"
    assert upload["with"]["path"] == "demo-report/"
    assert "make demo-down" in job["steps"][-1]["run"]
