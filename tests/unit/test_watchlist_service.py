# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Watchlist service and seed (TS-WL; SQLite stand-in, no network)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from supertrends.data import watchlist as wl
from supertrends.data.models import (
    WATCHLIST_ITEM_CAP,
    Ticker,
    WatchlistGroupMember,
    WatchlistItem,
)
from supertrends.errors import ConfigError

REPO = Path(__file__).resolve().parents[2]
SEED = REPO / "config" / "watchlist.seed.yaml"
CRYPTO = REPO / "config" / "watchlist.crypto.yaml"
HARD_REVIEW = {"CITI", "XIC", "VCX", "CBRS"}
THEMED = {
    "mega-cap-ai": "Mega-cap & AI",
    "semis-datacenters": "Semis & Datacenters",
    "healthcare": "Healthcare",
    "financials-fintech": "Financials & Fintech",
    "industrials-defense": "Industrials, Energy & Defense",
    "speculative-crypto": "Speculative & Crypto-linked",
    "etfs": "ETFs (index, sector, country)",
}
DROPPED = {"SQ", "CITI", "000660", "VIX", "XIACF", "KRKNF", "XIC", "VCX", "CBRS", "SPLG", "CFLT"}
# The review and resolution mechanism (FR-008, GD-005) is exercised with this test-only seed,
# since the shipped seed no longer carries needs_review symbols (FR-725).
REVIEW_SEED = wl.WatchlistSeed.model_validate(
    yaml.safe_load(
        """
version: 1
benchmarks: [SPY, QQQ]
groups:
  alpha:
    name: Alpha
    symbols: [NVDA, TSLA, SQ, CITI, XIC, VCX, CBRS, XIACF, KRKNF, SPLG, VIX, '000660', SPY]
  beta:
    tradingview_name: Beta
    source: https://example.invalid/beta
    symbols: [NVDA, TSLA, AAPL, QQQ]
  gamma:
    name: Gamma
    symbols: [NVDA, TSLA]
needs_review:
  SQ: Block changed its ticker from SQ to XYZ in 2025; confirm and use the current symbol
  CITI: not a US-listed ticker; Citigroup is C, which is already in this group
  '000660': SK hynix on the Korea Exchange; not a US listing, needs a provider that covers KRX
  VIX: an index, not a tradable security with volume; use as a market-regime input, do not score
  XIACF: OTC (Xiaomi); may be missing from the provider or fail the liquidity floor
  KRKNF: OTC; may be missing from the provider or fail the liquidity floor
  XIC: Toronto-listed ETF; not a US listing
  VCX: could not be identified; confirm what this is
  CBRS: could not be identified; confirm what this is
  SPLG: confirm the current symbol for this S&P 500 ETF with the provider
"""
    )
)
REVIEW_STORED = 14  # 15 unique symbols, 000660 rejected by the symbol format


@dataclass(frozen=True)
class Info:
    name: str | None = "Name"
    type: str = "stock"
    active: bool = True


class Universe:
    """Resolver that knows a fixed set of symbols."""

    def __init__(self, unknown: set[str] | None = None, types: dict[str, str] | None = None):
        self.unknown = unknown or set()
        self.types = types or {}
        self.calls: list[str] = []

    def resolve_symbol(self, symbol: str) -> Info | None:
        self.calls.append(symbol)
        if symbol in self.unknown:
            return None
        return Info(type=self.types.get(symbol, "stock"))


def _seeded(
    session: Session,
    resolver: wl.SymbolResolver | None = None,
    seed: wl.WatchlistSeed | None = None,
) -> wl.SeedResult:
    result = wl.seed_default_watchlist(session, resolver or wl.PermissiveResolver(), seed)
    assert result is not None
    session.commit()
    return result


def test_unit_watchlist_seed_load_seven_themed_groups_189_symbols_succeeds() -> None:
    """TS-WL-950 (FR-006, FR-725): seven themed lists, 189 unique symbols, nothing to review."""
    seed = wl.load_seed(SEED)
    assert {slug: group.display_name for slug, group in seed.groups.items()} == THEMED
    assert len(seed.unique_symbols()) == 189
    assert seed.benchmarks == ["SPY", "QQQ"]
    assert seed.needs_review == {}
    assert not DROPPED & set(seed.unique_symbols())
    for group in seed.groups.values():
        assert len(group.symbols) == len(set(group.symbols))  # no duplicate inside a list
    assert {"SPY", "QQQ"} <= set(seed.groups["etfs"].symbols)
    assert all(wl.SYMBOL_RE.fullmatch(s) for s in seed.unique_symbols())


def test_unit_watchlist_seed_speculative_and_dual_memberships_are_deliberate() -> None:
    """TS-WL-951 (FR-725): miners and speculative names live in one list; the only symbols in
    two lists are NVDA and AVGO (mega-cap and semis) and IREN and APLD (datacenter and crypto)."""
    seed = wl.load_seed(SEED)
    counts: dict[str, int] = {}
    for group in seed.groups.values():
        for symbol in group.symbols:
            counts[symbol] = counts.get(symbol, 0) + 1
    assert {s for s, n in counts.items() if n > 1} == {"NVDA", "AVGO", "IREN", "APLD"}
    assert {"MSTR", "COIN", "MARA", "RIOT", "DJT"} <= set(seed.groups["speculative-crypto"].symbols)


def test_unit_watchlist_seed_group_needs_a_display_name() -> None:
    """A seed group carries `name` (or the legacy `tradingview_name`); neither is refused."""
    assert wl.SeedGroup(tradingview_name="Legacy", source="x", symbols=[]).display_name == "Legacy"
    assert wl.SeedGroup(name="New", symbols=[]).display_name == "New"
    with pytest.raises(ValueError, match="name"):
        wl.SeedGroup(symbols=["AAPL"])


def test_unit_watchlist_seed_load_into_database_stores_every_group(
    watchlist_session: Session,
) -> None:
    result = _seeded(watchlist_session)
    view = wl.read_watchlist(watchlist_session)
    assert result.groups == len(view.groups) == 7
    assert [g.name for g in view.groups] == list(THEMED.values())
    assert (result.rejected, result.unresolved, result.needs_review) == ({}, {}, {})
    assert view.count == result.symbols == 189
    assert wl.get_default_watchlist(watchlist_session).name == "default"


def test_unit_watchlist_seed_multi_group_symbol_stored_once_three_memberships(
    watchlist_session: Session,
) -> None:
    _seeded(watchlist_session, seed=REVIEW_SEED)
    # NVDA is in alpha, beta, and gamma
    tickers = watchlist_session.scalar(
        select(func.count()).select_from(Ticker).where(Ticker.symbol == "NVDA")
    )
    items = watchlist_session.scalar(
        select(func.count()).select_from(WatchlistItem).where(WatchlistItem.symbol == "NVDA")
    )
    members = watchlist_session.scalar(
        select(func.count())
        .select_from(WatchlistGroupMember)
        .where(WatchlistGroupMember.symbol == "NVDA")
    )
    assert (tickers, items) == (1, 1)
    assert members is not None
    assert members >= 3
    view = wl.read_watchlist(watchlist_session)
    nvda = next(i for i in view.items if i.symbol == "NVDA")
    assert len(nvda.groups) == members


def test_unit_watchlist_seed_needs_review_symbol_flagged_not_scored(
    watchlist_session: Session,
) -> None:
    result = _seeded(watchlist_session, seed=REVIEW_SEED)
    assert set(result.needs_review) >= HARD_REVIEW
    view = {i.symbol: i for i in wl.read_watchlist(watchlist_session).items}
    for symbol in HARD_REVIEW:
        assert view[symbol].resolution == "needs_review"
        assert view[symbol].scored is False
        assert view[symbol].resolution_reason
    assert "CITI" not in wl.symbols_to_ingest(watchlist_session)
    assert "CITI" in view  # listed, not replaced by C
    assert "C" not in view


def test_unit_watchlist_seed_vix_not_scored_crypto_not_ingested(
    watchlist_session: Session,
) -> None:
    _seeded(watchlist_session, seed=REVIEW_SEED)
    vix = next(i for i in wl.read_watchlist(watchlist_session).items if i.symbol == "VIX")
    assert (vix.type, vix.scored) == ("index", False)
    assert "VIX" in wl.symbols_to_ingest(watchlist_session)
    crypto = yaml.safe_load(CRYPTO.read_text(encoding="utf-8"))
    assert crypto["status"].startswith("deferred")
    crypto_symbols = {s for g in crypto["groups"].values() for s in g["symbols"]}
    stored = {t for (t,) in watchlist_session.execute(select(Ticker.symbol))}
    assert not crypto_symbols & stored
    assert not crypto_symbols & set(wl.symbols_to_ingest(watchlist_session))


def test_unit_watchlist_seed_unresolvable_symbol_marked_unresolved_never_substituted(
    watchlist_session: Session,
) -> None:
    universe = Universe(unknown={"SQ", "XIACF", "SPLG"})
    result = _seeded(watchlist_session, universe, REVIEW_SEED)
    assert set(result.unresolved) == {"SQ", "XIACF", "SPLG", "000660"}
    view = {i.symbol: i for i in wl.read_watchlist(watchlist_session).items}
    assert view["SQ"].resolution == "unresolved"
    assert view["SQ"].resolution_reason
    assert view["SQ"].scored is False
    assert "XYZ" not in view  # SQ is never replaced by its renamed ticker
    ingest = wl.symbols_to_ingest(watchlist_session)
    assert not {"SQ", "XIACF", "SPLG"} & set(ingest)
    assert "KRKNF" in universe.calls  # attempted note symbols are validated
    assert "CITI" not in universe.calls  # hard needs_review symbols are not attempted


def test_unit_watchlist_seed_second_start_does_not_reseed_or_duplicate(
    watchlist_session: Session,
) -> None:
    _seeded(watchlist_session)
    wl.remove_item(watchlist_session, "NVDA")
    watchlist_session.commit()
    assert wl.seed_default_watchlist(watchlist_session, wl.PermissiveResolver()) is None
    view = wl.read_watchlist(watchlist_session)
    assert view.count == 188
    assert "NVDA" not in {i.symbol for i in view.items}


def test_unit_watchlist_seed_without_resolver_stores_symbols_unvalidated(
    watchlist_session: Session,
) -> None:
    result = wl.seed_default_watchlist(watchlist_session, seed=REVIEW_SEED)
    assert result is not None
    assert set(result.unresolved) == {"000660"}  # only the symbol-format reject
    assert "SQ" in result.resolved


def test_unit_watchlist_seed_invalid_file_raises_config_error(tmp_path: Path) -> None:
    bad = tmp_path / "seed.yaml"
    bad.write_text("version: 1\nbogus: true\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        wl.load_seed(bad)
    with pytest.raises(ConfigError):
        wl.load_seed(tmp_path / "missing.yaml")


def test_unit_watchlist_seed_path_found_from_repository() -> None:
    assert wl.seed_path().name == "watchlist.seed.yaml"


def test_unit_watchlist_symbol_regex_rejects_lowercase_and_overlong_returns_422() -> None:
    assert wl.normalize_symbol(" brk.b ") == "BRK.B"
    for bad in ("", "1ABC", "ABCDEFGHIJK", "A B", "A$"):
        with pytest.raises(wl.WatchlistError) as caught:
            wl.normalize_symbol(bad)
        assert caught.value.status == 422


def test_unit_watchlist_validation_fixture_provider_permissive_regex_accepts_synthetic() -> None:
    resolver = wl.PermissiveResolver()
    assert resolver.resolve_symbol("ZZZZ") is not None
    assert resolver.resolve_symbol("zz") is None


def test_unit_watchlist_add_duplicate_symbol_returns_409_no_second_row(
    watchlist_session: Session,
) -> None:
    _seeded(watchlist_session)
    with pytest.raises(wl.AlreadyExistsError):
        wl.add_item(watchlist_session, "NVDA", [], wl.PermissiveResolver())
    count = watchlist_session.scalar(
        select(func.count()).select_from(WatchlistItem).where(WatchlistItem.symbol == "NVDA")
    )
    assert count == 1


def test_unit_watchlist_add_item_groups_type_and_readd_after_remove(
    watchlist_session: Session,
) -> None:
    _seeded(watchlist_session)
    resolver = Universe(types={"ZZIDX": "index"})
    item = wl.add_item(watchlist_session, "zzidx", ["mega-cap-ai", "semis-datacenters"], resolver)
    assert item.symbol == "ZZIDX"
    assert (item.scored, item.type, item.groups) == (
        False,
        "index",
        ["mega-cap-ai", "semis-datacenters"],
    )
    wl.remove_item(watchlist_session, "ZZIDX")
    again = wl.add_item(watchlist_session, "ZZIDX", [], resolver)
    assert again.groups == []
    assert watchlist_session.get(Ticker, "ZZIDX") is not None


def test_unit_watchlist_add_unresolved_crypto_or_unknown_group_rejected(
    watchlist_session: Session,
) -> None:
    _seeded(watchlist_session)
    with pytest.raises(wl.SymbolUnresolvedError):
        wl.add_item(watchlist_session, "NOPE", [], Universe(unknown={"NOPE"}))
    with pytest.raises(wl.SymbolUnresolvedError, match="crypto"):
        wl.add_item(watchlist_session, "BTC", [], Universe(types={"BTC": "crypto"}))
    with pytest.raises(wl.WatchlistError) as caught:
        wl.add_item(watchlist_session, "ZZZ", ["no-such-group"], wl.PermissiveResolver())
    assert caught.value.errors


def test_unit_watchlist_cap_301st_item_raises_watchlist_full(watchlist_session: Session) -> None:
    _seeded(watchlist_session)
    resolver = wl.PermissiveResolver()
    start = wl.read_watchlist(watchlist_session).count
    for n in range(WATCHLIST_ITEM_CAP - start):
        wl.add_item(watchlist_session, f"Z{n}", [], resolver)
    assert wl.read_watchlist(watchlist_session).count == WATCHLIST_ITEM_CAP
    with pytest.raises(wl.WatchlistFullError, match="300"):
        wl.add_item(watchlist_session, "ONEMORE", [], resolver)
    assert wl.read_watchlist(watchlist_session).count == WATCHLIST_ITEM_CAP


def test_unit_watchlist_group_crud_create_rename_delete_group_keeps_tickers(
    watchlist_session: Session,
) -> None:
    _seeded(watchlist_session)
    group = wl.create_group(watchlist_session, "mine", "Mine", 20)
    assert group.symbols == []
    with pytest.raises(wl.AlreadyExistsError):
        wl.create_group(watchlist_session, "mine", "Again")
    with pytest.raises(wl.WatchlistError):
        wl.create_group(watchlist_session, "Bad Slug", "x" * 65)
    item = wl.set_item_groups(watchlist_session, "NVDA", ["mine"])
    assert item.groups == ["mine"]
    assert wl.set_item_groups(watchlist_session, "NVDA", []).groups == []
    wl.set_item_groups(watchlist_session, "NVDA", ["mine"])
    wl.delete_group(watchlist_session, "mine")
    view = wl.read_watchlist(watchlist_session)
    assert "NVDA" in {i.symbol for i in view.items}
    assert "mine" not in {g.slug for g in view.groups}
    with pytest.raises(wl.NotFoundError):
        wl.delete_group(watchlist_session, "mine")
    with pytest.raises(wl.NotFoundError):
        wl.set_item_groups(watchlist_session, "NOTLISTED", [])
    with pytest.raises(wl.NotFoundError):
        wl.remove_item(watchlist_session, "NOTLISTED")


def test_unit_watchlist_reads_before_seed_raise_not_found(watchlist_session: Session) -> None:
    with pytest.raises(wl.NotFoundError):
        wl.read_watchlist(watchlist_session)


def test_unit_watchlist_benchmarks_spy_qqq_ingested_even_if_removed(
    watchlist_session: Session,
) -> None:
    _seeded(watchlist_session)
    wl.remove_item(watchlist_session, "SPY")
    wl.remove_item(watchlist_session, "QQQ")
    assert "SPY" not in {i.symbol for i in wl.read_watchlist(watchlist_session).items}
    ingest = wl.symbols_to_ingest(watchlist_session)
    assert {"SPY", "QQQ"} <= set(ingest)
    assert ingest == sorted(set(ingest))
    assert watchlist_session.get(Ticker, "SPY") is not None  # row kept for bars and FKs


def test_unit_watchlist_permissive_resolver_names_from_reference_keeps_permissive_type() -> None:
    """TS-WL-651: demo seed names tickers from the fixture reference data (GD-024) while every
    regex-valid symbol still resolves with the permissive type, so scoring inputs are unchanged."""
    resolver = wl.NamedPermissiveResolver(Universe(unknown={"FXZ"}))
    named = resolver.resolve_symbol("DEH")
    assert named is not None
    assert (named.name, named.type, named.active) == ("Name", "stock", True)
    unknown = resolver.resolve_symbol("FXZ")
    assert unknown is not None
    assert unknown.name is None
    assert resolver.resolve_symbol("bad symbol!") is None
    assert wl.PermissiveResolver().resolve_symbol("DEH") == wl.PermissiveSymbol()


def test_unit_watchlist_seed_invalid_symbol_format_recorded_unresolved_never_substituted(
    watchlist_session: Session,
) -> None:
    """TS-WL-600 (GD-005): 000660 fails the symbol CHECK; it is recorded, excluded, not replaced."""
    result = _seeded(watchlist_session, seed=REVIEW_SEED)
    assert set(result.rejected) == {"000660"}
    assert result.unresolved["000660"] == wl.INVALID_SYMBOL_FORMAT == "invalid_symbol_format"
    assert wl.seed_unresolved(watchlist_session) == {"000660": "invalid_symbol_format"}
    assert watchlist_session.get(Ticker, "000660") is None
    assert "000660" not in wl.symbols_to_ingest(watchlist_session)
    assert "000660" not in {i.symbol for i in wl.read_watchlist(watchlist_session).items}
    assert wl.read_watchlist(watchlist_session).count == REVIEW_STORED  # nothing took its place


def test_unit_watchlist_default_symbols_delegates_to_symbols_to_ingest_keeping_index(
    watchlist_session: Session,
) -> None:
    """TS-WL-601 (GD-013): one ingest rule; VIX is ingested (never scored), crypto is not."""
    from supertrends.data.ingest import default_symbols  # noqa: PLC0415

    _seeded(watchlist_session, seed=REVIEW_SEED)
    assert default_symbols(watchlist_session) == wl.symbols_to_ingest(watchlist_session)
    assert "VIX" in default_symbols(watchlist_session)
    assert {"SPY", "QQQ"} <= set(default_symbols(watchlist_session))


def _legacy_database(session: Session) -> None:
    """A database seeded from an older seed, with owner edits on top."""
    _seeded(session, Universe(unknown={"SQ"}), REVIEW_SEED)
    wl.create_group(session, "mine", "Mine", 20)
    wl.add_item(session, "ZZCO", ["mine"], wl.PermissiveResolver())
    wl.set_item_groups(session, "NVDA", ["mine"])
    session.commit()


def test_unit_watchlist_reseed_dry_run_reports_plan_and_writes_nothing(
    watchlist_session: Session,
) -> None:
    """TS-WL-952 (FR-726): without apply the plan is returned and no row changes."""
    _legacy_database(watchlist_session)
    before = wl.read_watchlist(watchlist_session)
    plan = wl.reconcile_to_seed(watchlist_session, wl.PermissiveResolver(), apply=False)
    assert plan.applied is False
    assert plan.groups_removed == ["alpha", "beta", "gamma", "mine"]
    assert plan.groups_added == list(THEMED)
    assert plan.groups_kept == []
    assert "ZZCO" in plan.symbols_removed
    assert "CITI" in plan.symbols_removed
    assert "NVDA" not in plan.symbols_removed
    assert len(plan.symbols_added) == 189 - 5  # NVDA, TSLA, AAPL, SPY, QQQ are already listed
    assert plan.unresolved_cleared == ["000660"]
    watchlist_session.rollback()
    assert wl.read_watchlist(watchlist_session) == before


def test_unit_watchlist_reseed_replace_resets_groups_memberships_and_items(
    watchlist_session: Session,
) -> None:
    """TS-WL-953 (FR-726): apply leaves exactly the seed: seven groups, seed memberships, 189
    items; stale groups, owner groups, and non-seed tickers are gone."""
    _legacy_database(watchlist_session)
    result = wl.reconcile_to_seed(watchlist_session, wl.PermissiveResolver(), apply=True)
    watchlist_session.commit()
    assert result.applied is True
    view = wl.read_watchlist(watchlist_session)
    assert [(g.slug, g.name, g.position) for g in view.groups] == [
        (slug, name, n) for n, (slug, name) in enumerate(THEMED.items())
    ]
    assert view.count == 189
    seed = wl.load_seed(SEED)
    assert {i.symbol for i in view.items} == set(seed.unique_symbols())
    for group in view.groups:
        assert group.symbols == sorted(seed.groups[group.slug].symbols)
    nvda = next(i for i in view.items if i.symbol == "NVDA")
    assert nvda.groups == ["mega-cap-ai", "semis-datacenters"]
    assert wl.seed_unresolved(watchlist_session) == {}
    members = watchlist_session.scalar(select(func.count()).select_from(WatchlistGroupMember))
    assert members == result.memberships == sum(len(g.symbols) for g in seed.groups.values())


def test_unit_watchlist_reseed_keeps_ticker_rows_and_only_writes_watchlist_tables(
    watchlist_session: Session, watchlist_engine: object
) -> None:
    """TS-WL-954 (FR-726): removed symbols keep their ticker row (bars, picks, outcomes point
    at it) and the reconcile issues writes to watchlist tables only."""
    from sqlalchemy import event  # noqa: PLC0415

    _legacy_database(watchlist_session)
    writes: list[str] = []

    def record(_conn: object, _cursor: object, statement: str, *_args: object) -> None:
        verb = statement.lstrip().split(" ", 1)[0].upper()
        if verb in {"INSERT", "UPDATE", "DELETE"}:
            writes.append(statement)

    event.listen(watchlist_engine, "before_cursor_execute", record)
    try:
        wl.reconcile_to_seed(watchlist_session, wl.PermissiveResolver(), apply=True)
        watchlist_session.commit()
    finally:
        event.remove(watchlist_engine, "before_cursor_execute", record)
    for symbol in ("ZZCO", "CITI", "SQ", "VIX"):
        assert watchlist_session.get(Ticker, symbol) is not None
    allowed = ("watchlist", "tickers")
    for statement in writes:
        target = (
            statement.split()[2]
            if statement.upper().startswith(("INSERT", "DELETE"))
            else (statement.split()[1])
        )
        assert target.strip('"').startswith(allowed), statement
        if statement.upper().startswith("DELETE"):
            assert "tickers" not in target, statement


def test_unit_watchlist_reseed_twice_is_a_no_op_and_never_runs_on_start(
    watchlist_session: Session,
) -> None:
    """TS-WL-956 (FR-726): a second reseed changes nothing; the first-start seed does not
    reconcile an existing list."""
    _legacy_database(watchlist_session)
    assert wl.seed_default_watchlist(watchlist_session, wl.PermissiveResolver()) is None
    assert "mine" in {g.slug for g in wl.read_watchlist(watchlist_session).groups}
    wl.reconcile_to_seed(watchlist_session, wl.PermissiveResolver(), apply=True)
    watchlist_session.commit()
    again = wl.reconcile_to_seed(watchlist_session, wl.PermissiveResolver(), apply=True)
    assert (again.groups_removed, again.groups_added, again.symbols_added) == ([], [], [])
    assert again.symbols_removed == []
    assert again.groups_kept == list(THEMED)
