# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Fixture watchlist seed for fixture deployments (TS-WL-016, TS-WL-017; S3-T12, ADR-075)."""

from __future__ import annotations

from pathlib import Path

import pytest

from supertrends.data import watchlist as wl
from supertrends.data.providers.fixture import FixtureUniverse

REPO = Path(__file__).resolve().parents[2]
FIXTURE_SEED = "config/watchlist.fixture.yaml"


def test_unit_watchlist_fixture_seed_lists_the_synthetic_universe() -> None:
    """TS-WL-016: the fixture seed holds FXA to FXL and the SPY and QQQ stand-ins, nothing else."""
    seed = wl.load_seed(REPO / FIXTURE_SEED)
    assert seed.unique_symbols() == [f"FX{c}" for c in "ABCDEFGHIJKL"]
    assert seed.benchmarks == ["SPY", "QQQ"]
    assert {*seed.unique_symbols(), *seed.benchmarks} == set(FixtureUniverse.symbols())


def test_unit_watchlist_seed_path_follows_the_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    """TS-WL-017: SUPERTRENDS_WATCHLIST_SEED picks the seed file; unset keeps the default."""
    assert wl.seed_path().name == "watchlist.seed.yaml"
    monkeypatch.setenv("SUPERTRENDS_WATCHLIST_SEED", FIXTURE_SEED)
    assert wl.seed_path() == (REPO / FIXTURE_SEED).resolve()
    monkeypatch.setenv("SUPERTRENDS_WATCHLIST_SEED", "config/missing.yaml")
    with pytest.raises(wl.ConfigError, match=r"config/missing\.yaml not found"):
        wl.seed_path()
