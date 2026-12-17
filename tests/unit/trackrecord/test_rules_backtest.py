# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Entry-gate and exit-rule backtest (S10-T17 and S10-T19, ADR-143, TEST_PLAN TS-BKT-980 to
TS-BKT-999 and TS-BKT-1000 to TS-BKT-1006).

Synthetic bars with stubbed per-bar features pin each rule exactly; the real indicators are
checked for truncation invariance on a random bundle.
"""

from __future__ import annotations

import json
import math
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from supertrends.errors import ConfigError
from supertrends.indicators.registry import Bundle
from supertrends.runs.narrator import DISCLAIMER
from supertrends.scoring.config import ScoringConfig, load_scoring_config
from supertrends.trackrecord import rules_backtest as rb
from supertrends.trackrecord.backtest import LookaheadError, SymbolBars
from tests.unit.indicators.lookahead_support import make_bundle

ROOT = Path(__file__).resolve().parents[3]
N = 20
SIGNAL = 2
DATES = [d for d in (date(2026, 1, 5) + timedelta(days=k) for k in range(40)) if d.weekday() < 5][
    :N
]


@pytest.fixture(scope="module")
def cfg() -> ScoringConfig:
    return load_scoring_config(ROOT / "config" / "scoring.yaml")


@pytest.fixture(scope="module")
def rules() -> rb.RulesConfig:
    return rb.load_rules_config(ROOT / "config" / "backtest_rules.yaml")


@pytest.fixture(autouse=True)
def no_resistance(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rb, "nearest_resistance", lambda *_a, **_k: None)


def _series(default: float, overrides: dict[int, float] | None = None) -> np.ndarray:
    out = np.full(N, default, dtype=np.float64)
    for k, v in (overrides or {}).items():
        out[k] = v
    return out


class Scenario:
    """Bars plus stubbed features. Line 98, ATR 2, trend up, flipped 2 bars ago, opens 100."""

    def __init__(
        self,
        closes: dict[int, float] | None = None,
        opens: dict[int, float] | None = None,
        highs: dict[int, float] | None = None,
        **features: dict[int, float],
    ) -> None:
        self.o = _series(100.0, opens)
        self.c = _series(100.0, closes)
        self.h = np.maximum(self.o, self.c) + 0.5
        for k, v in (highs or {}).items():
            self.h[k] = v
        self.l = np.minimum(self.o, self.c) - 0.5
        base = {
            "line": 98.0,
            "direction": 1.0,
            "st_atr": 2.0,
            "since_flip": 2.0,
            "rsi": 50.0,
            "cloud_top": 99.5,
            "cloud_bot": math.nan,
            "chandelier_atr": math.nan,
        }
        self.f = {k: _series(v, features.get(k)) for k, v in base.items()}
        self.f["distance"] = (self.c - self.f["line"]) / self.f["st_atr"]
        for k, v in features.get("distance", {}).items():
            self.f["distance"][k] = v

    def bars(self) -> SymbolBars:
        empty = np.zeros(0)
        return SymbolBars.from_bundle(
            Bundle(
                np.array([d.isoformat() for d in DATES], dtype="datetime64[D]"),
                self.o,
                self.h,
                self.l,
                self.c,
                np.full(N, 1e6),
                np.zeros(0, dtype=np.int64),
                np.zeros(0, dtype="datetime64[m]"),
                empty,
                empty,
                empty,
                empty,
            )
        )

    def features_fn(self) -> rb.FeaturesFn:
        def fn(bundle: Bundle, _s: ScoringConfig, _r: rb.RulesConfig) -> rb.Features:
            n = len(bundle)
            return rb.Features(**{k: v[:n].copy() for k, v in self.f.items()})

        return fn

    def run(
        self,
        cfg: ScoringConfig,
        rules: rb.RulesConfig,
        variants: list[str],
        signals: list[int] | None = None,
    ) -> dict[str, rb.VariantResult]:
        results = rb.run_variants(
            signals=[rb.Signal(DATES[i], "AAA") for i in (signals or [SIGNAL])],
            bars={"AAA": self.bars()},
            scoring=cfg,
            rules=rules,
            last_closed=DATES[-1],
            variants=variants,
            features_fn=self.features_fn(),
            lookahead_samples=50,
        )
        return {r.variant: r for r in results}


def _one(result: rb.VariantResult) -> rb.Trade:
    assert len(result.trades) == 1, result.skipped
    return result.trades[0]


# Entry gates -------------------------------------------------------------------------------


def test_e1_fresh_flip_enters_at_next_open(cfg: ScoringConfig, rules: rb.RulesConfig) -> None:
    out = Scenario(opens={3: 100.4}).run(cfg, rules, ["E1X0"])
    t = _one(out["E1X0"])
    assert (t.decision_date, t.entry_date, t.entry_price) == (DATES[2], DATES[3], 100.4)
    assert t.deferred is False
    assert t.entry_distance_atr == pytest.approx(1.0)
    assert t.risk == pytest.approx(2.4)  # entry minus the decision-day line


@pytest.mark.parametrize(
    "scenario",
    [
        Scenario(since_flip={SIGNAL: 4.0}),  # flipped too long ago
        Scenario(closes={SIGNAL: 101.5}),  # 1.75 ATR above the line
        Scenario(direction={SIGNAL: -1.0}),  # trend down
    ],
    ids=["old_flip", "stretched", "down"],
)
def test_e1_skips_a_pick_that_is_not_a_fresh_flip(
    cfg: ScoringConfig, rules: rb.RulesConfig, scenario: Scenario
) -> None:
    out = scenario.run(cfg, rules, ["E0X0", "E1X0"])
    assert out["E1X0"].trades == []
    assert out["E1X0"].skipped == {"not_fresh_flip": 1}
    assert len(out["E0X0"].trades) == 1  # the baseline still takes it


def test_e2_takes_an_unstretched_pick_now(cfg: ScoringConfig, rules: rb.RulesConfig) -> None:
    t = _one(Scenario().run(cfg, rules, ["E2X0"])["E2X0"])
    assert (t.decision_date, t.deferred) == (DATES[SIGNAL], False)


def test_e2_defers_a_stretched_pick_and_fills_on_the_pullback(
    cfg: ScoringConfig, rules: rb.RulesConfig
) -> None:
    sc = Scenario(closes={2: 104.5, 3: 103.0, 4: 101.0, 5: 99.2}, opens={6: 99.3})
    out = sc.run(cfg, rules, ["E0X0", "E2X0"])
    t = _one(out["E2X0"])
    assert (t.decision_date, t.entry_date, t.entry_price, t.deferred) == (
        DATES[5],
        DATES[6],
        99.3,
        True,
    )
    assert out["E2X0"].metrics["deferred_fills"] == 1
    assert _one(out["E0X0"]).entry_date == DATES[3]


def test_e2_deferred_pick_expires_without_a_pullback(
    cfg: ScoringConfig, rules: rb.RulesConfig
) -> None:
    sc = Scenario(closes=dict.fromkeys(range(N), 104.5))
    out = sc.run(cfg, rules, ["E2X0"], signals=[SIGNAL, SIGNAL + 3])
    assert out["E2X0"].trades == []
    # the second pick falls inside the first one's pullback window
    assert out["E2X0"].skipped == {"already_in_position": 1, "expired": 1}


def test_e2_pullback_after_the_window_does_not_fill(
    cfg: ScoringConfig, rules: rb.RulesConfig
) -> None:
    window = rules.entry.no_chase.pullback_sessions
    closes = dict.fromkeys(range(N), 104.5) | {SIGNAL + window + 1: 99.0}
    out = Scenario(closes=closes).run(cfg, rules, ["E2X0"])
    assert out["E2X0"].skipped == {"expired": 1}


def test_e2_deferred_pick_is_dropped_when_the_trend_breaks(
    cfg: ScoringConfig, rules: rb.RulesConfig
) -> None:
    sc = Scenario(closes={2: 104.5, 3: 104.0}, direction={4: -1.0})
    assert sc.run(cfg, rules, ["E2X0"])["E2X0"].skipped == {"trend_broken": 1}


def test_chase_reasons_cover_distance_rsi_and_reward_risk(
    cfg: ScoringConfig, rules: rb.RulesConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    sc = Scenario(closes={2: 104.5}, rsi={2: 80.0})
    bars = sc.bars()
    feats = sc.features_fn()(bars.bundle, cfg, rules)
    ctx = rb._Context(
        bars={"AAA": bars}, features={"AAA": feats}, scoring=cfg, rules=rules, last={"AAA": N - 1}
    )
    assert rb.chase_reasons(ctx, "AAA", 2) == ["stretched", "rsi"]
    assert rb.chase_reasons(ctx, "AAA", 1) == []
    # nearest resistance 100.5 over a close of 100 and a line of 98: R:R 0.25 < 1.5
    monkeypatch.setattr(rb, "nearest_resistance", lambda *_a, **_k: 100.5)
    ctx = rb._Context(
        bars={"AAA": bars}, features={"AAA": feats}, scoring=cfg, rules=rules, last={"AAA": N - 1}
    )
    assert rb.chase_reasons(ctx, "AAA", 1) == ["reward_risk"]


def test_e12_needs_both_gates(cfg: ScoringConfig, rules: rb.RulesConfig) -> None:
    out = Scenario(rsi={SIGNAL: 80.0}, closes={4: 99.0}).run(cfg, rules, ["E1X0", "E12X0"])
    assert _one(out["E1X0"]).deferred is False
    t = _one(out["E12X0"])
    assert (t.decision_date, t.deferred) == (DATES[4], True)


def test_one_position_per_symbol(cfg: ScoringConfig, rules: rb.RulesConfig) -> None:
    out = Scenario().run(cfg, rules, ["E0X0"], signals=[SIGNAL, SIGNAL + 2])
    assert len(out["E0X0"].trades) == 1
    assert out["E0X0"].skipped == {"already_in_position": 1}


# Exit rules --------------------------------------------------------------------------------


def test_x0_exits_at_next_open_after_a_close_below_the_line(
    cfg: ScoringConfig, rules: rb.RulesConfig
) -> None:
    t = _one(Scenario(closes={8: 97.0}, opens={9: 96.8}).run(cfg, rules, ["E0X0"])["E0X0"])
    assert (t.exit_date, t.exit_reason) == (DATES[9], "supertrend")
    assert t.return_pct == pytest.approx(-3.2)
    assert t.hold_sessions == 6
    assert t.stopped_at_loss is True


def test_x1_moves_the_stop_to_break_even_at_1r(cfg: ScoringConfig, rules: rb.RulesConfig) -> None:
    # entry 100, 1R = 2: a close of 102.5 lifts the stop to 100; 99.8 is above the line (98)
    sc = Scenario(closes={5: 102.5, 8: 99.8}, opens={9: 99.7})
    out = sc.run(cfg, rules, ["E0X0", "E0X1"])
    t = _one(out["E0X1"])
    assert (t.exit_date, t.exit_reason, t.legs[0].fraction) == (DATES[9], "breakeven", 1.0)
    assert _one(out["E0X0"]).exit_reason == "open"  # the baseline still holds


def test_x1_without_break_even_stops_on_the_ratcheted_line(
    cfg: ScoringConfig, rules: rb.RulesConfig
) -> None:
    sc = Scenario(line=dict.fromkeys(range(6, N), 99.0), closes={7: 98.5})
    t = _one(sc.run(cfg, rules, ["E0X1"])["E0X1"])
    assert (t.exit_date, t.exit_reason) == (DATES[8], "stop")


def test_x1_takes_half_off_at_2r_then_trails(cfg: ScoringConfig, rules: rb.RulesConfig) -> None:
    sc = Scenario(closes={5: 104.5, 9: 99.5}, opens={6: 104.8, 10: 99.4})
    t = _one(sc.run(cfg, rules, ["E0X1"])["E0X1"])
    assert [(leg.fraction, leg.index, leg.price, leg.reason) for leg in t.legs] == [
        (0.5, 6, 104.8, "take_profit"),
        (0.5, 10, 99.4, "trail"),
    ]
    assert t.exit_reason == "trail"
    assert t.return_pct == pytest.approx(2.1)
    assert t.r_multiple == pytest.approx(1.05)
    assert sum(t.daily_pnl.values()) == pytest.approx(0.021)


def test_x1_take_profit_is_the_first_resistance_when_below_2r(
    cfg: ScoringConfig, rules: rb.RulesConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rb, "nearest_resistance", lambda *_a, **_k: 103.0)
    t = _one(Scenario(closes={5: 103.2}).run(cfg, rules, ["E0X1"])["E0X1"])
    assert t.legs[0].reason == "take_profit"
    assert t.legs[0].index == 6


def test_x2_trails_the_rest_with_a_chandelier_stop(
    cfg: ScoringConfig, rules: rb.RulesConfig
) -> None:
    sc = Scenario(
        closes={5: 104.5, 6: 105.0, 7: 109.0, 8: 106.5},
        highs={7: 110.0},
        chandelier_atr=dict.fromkeys(range(N), 1.0),
    )
    out = sc.run(cfg, rules, ["E0X1", "E0X2"])
    t = _one(out["E0X2"])
    # highest high 110 - 3 x ATR(22) 1.0 = 107 > the close of 106.5
    assert [leg.reason for leg in t.legs] == ["take_profit", "trail"]
    assert t.exit_date == DATES[9]
    assert _one(out["E0X1"]).exit_reason == "open"  # X1 trails the line (stop 100)


def test_x3_exits_on_a_close_below_the_cloud(cfg: ScoringConfig, rules: rb.RulesConfig) -> None:
    sc = Scenario(closes={6: 98.5}, opens={7: 98.6}, cloud_bot=dict.fromkeys(range(N), 99.0))
    out = sc.run(cfg, rules, ["E0X1", "E0X3"])
    t = _one(out["E0X3"])
    assert (t.exit_date, t.exit_reason, t.stopped_at_loss) == (DATES[7], "cloud", True)
    assert _one(out["E0X1"]).exit_reason == "open"


def test_open_trade_is_marked_at_the_last_close(cfg: ScoringConfig, rules: rb.RulesConfig) -> None:
    out = Scenario(closes={N - 1: 101.0}).run(cfg, rules, ["E0X0"])
    t = _one(out["E0X0"])
    assert (t.exit_date, t.exit_reason, t.return_pct) == (None, "open", pytest.approx(1.0))
    assert out["E0X0"].metrics["open_at_end"] == 1


def test_costs_are_charged_per_side(cfg: ScoringConfig, rules: rb.RulesConfig) -> None:
    data = rules.model_dump()
    data["portfolio"]["cost_bps_per_side"] = 10
    costly = rb.RulesConfig.model_validate(data)
    sc = Scenario(closes={8: 97.0}, opens={9: 96.8})
    base = _one(sc.run(cfg, rules, ["E0X0"])["E0X0"]).return_pct
    assert _one(sc.run(cfg, costly, ["E0X0"])["E0X0"]).return_pct == pytest.approx(base - 0.2)


# No look-ahead -----------------------------------------------------------------------------


def test_leaky_features_raise_lookahead_error(cfg: ScoringConfig, rules: rb.RulesConfig) -> None:
    sc = Scenario(closes={k: 100.0 + k for k in range(N)})
    honest = sc.features_fn()

    def leaky(bundle: Bundle, s: ScoringConfig, r: rb.RulesConfig) -> rb.Features:
        f = honest(bundle, s, r)
        mean = float(bundle.close.mean())  # uses every bar, the future included
        return rb.Features(**{**f.__dict__, "line": np.full(len(bundle), mean)})

    with pytest.raises(LookaheadError, match="look-ahead"):
        rb.run_variants(
            signals=[rb.Signal(DATES[SIGNAL], "AAA")],
            bars={"AAA": sc.bars()},
            scoring=cfg,
            rules=rules,
            last_closed=DATES[-1],
            variants=["E0X0"],
            features_fn=leaky,
        )


def test_future_bars_do_not_change_the_entry_decision(
    cfg: ScoringConfig, rules: rb.RulesConfig
) -> None:
    calm = Scenario(closes={2: 104.5, 4: 99.2})
    wild = Scenario(closes={2: 104.5, 4: 99.2, 9: 150.0, 12: 40.0})
    a = _one(calm.run(cfg, rules, ["E2X1"])["E2X1"])
    b = _one(wild.run(cfg, rules, ["E2X1"])["E2X1"])
    assert (a.decision_date, a.entry_date, a.entry_price, a.risk) == (
        b.decision_date,
        b.entry_date,
        b.entry_price,
        b.risk,
    )


def test_live_indicator_features_are_truncation_invariant(
    cfg: ScoringConfig, rules: rb.RulesConfig
) -> None:
    sb = SymbolBars.from_bundle(make_bundle(7, 320, intraday_from=None))
    feats = rb.compute_features(sb.bundle, cfg, rules)
    for i in (60, 150, 233, 319):
        rb.check_lookahead("AAA", sb, feats, i, cfg, rules)


def test_run_variants_on_live_indicators(
    cfg: ScoringConfig, rules: rb.RulesConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.undo()  # the real levels indicator
    sb = SymbolBars.from_bundle(make_bundle(11, 400, intraday_from=None))
    signals = [rb.Signal(sb.dates[i], "AAA") for i in range(260, 390, 7)]
    results = rb.run_variants(
        signals=signals, bars={"AAA": sb}, scoring=cfg, rules=rules, last_closed=sb.dates[-1]
    )
    assert [r.variant for r in results] == rules.variants
    for r in results:
        assert len(r.trades) + sum(r.skipped.values()) == len(signals)
        for t in r.trades:
            assert t.entry_date > t.decision_date >= t.signal_date
    baseline = results[0]
    assert baseline.variant == "E0X0"
    assert baseline.trades


# Config, metrics and reports ---------------------------------------------------------------


def test_rules_config_and_variant_names(rules: rb.RulesConfig, tmp_path: Path) -> None:
    assert len(rules.variants) == 27
    assert rb.parse_variant("eax4") == ("EA", "X4")
    assert rb.parse_variant("e12x3") == ("E12", "X3")
    for bad in ("E3X0", "E0X9", "E0", "X1"):
        with pytest.raises(ValueError, match="unknown variant"):
            rb.parse_variant(bad)
    assert rb.rules_hash(rules).startswith("sha256:")
    with pytest.raises(ConfigError, match="not found"):
        rb.load_rules_config(tmp_path / "missing.yaml")
    bad_file = tmp_path / "bad.yaml"
    bad_file.write_text("version: 1\nvariants: [E0X0]\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="invalid"):
        rb.load_rules_config(bad_file)


def test_unknown_variant_is_rejected(cfg: ScoringConfig, rules: rb.RulesConfig) -> None:
    with pytest.raises(ValueError, match="unknown variant"):
        Scenario().run(cfg, rules, ["E5X0"])


def test_metrics_and_equity_curve(cfg: ScoringConfig, rules: rb.RulesConfig) -> None:
    sc = Scenario(closes={5: 104.5, 9: 99.5}, opens={6: 104.8, 10: 99.4})
    m = sc.run(cfg, rules, ["E0X1"])["E0X1"].metrics
    assert m["trades"] == 1
    assert m["win_rate"] == 1.0
    assert m["avg_r"] == pytest.approx(1.05)
    assert m["expectancy_pct"] == pytest.approx(2.1)
    assert m["profit_factor"] is None  # no losing trade
    assert m["total_return_pct"] == pytest.approx(0.21)  # 10% of the book per position
    assert m["max_drawdown_pct"] <= 0.0
    assert m["avg_entry_distance_atr"] == pytest.approx(1.0)
    assert m["avg_hold_sessions"] == 7
    assert m["stopped_at_loss_pct"] == 0.0
    # highest high before the exit 105.3 on an entry of 100: 2.1% kept of a 5.3% excursion
    assert m["mfe_captured"] == pytest.approx(2.1 / 5.3)
    # CAGR annualizes over the window from the first signal, not from the first fill
    trades = sc.run(cfg, rules, ["E0X1"])["E0X1"].trades
    early = trades[0].entry_date - timedelta(days=365)
    from_fill = rb._metrics(trades, 0.1)["cagr_pct"]
    from_window = rb._metrics(trades, 0.1, start=early)["cagr_pct"]
    assert 0 < from_window < from_fill
    empty = rb._metrics([], 0.1)
    assert (empty["trades"], empty["win_rate"], empty["cagr_pct"]) == (0, None, None)


def test_comparison_document_is_labelled_hypothetical(
    cfg: ScoringConfig, rules: rb.RulesConfig, tmp_path: Path
) -> None:
    results = Scenario(closes={8: 97.0}).run(cfg, rules, ["E0X0", "E1X1"])
    doc = rb.comparison_document(
        list(results.values()),
        from_date=DATES[0],
        to_date=DATES[-1],
        signals=1,
        rules=rules,
        scoring_hash="sha256:abc",
        source="test",
        include_trades=True,
    )
    assert doc["hypothetical"] is True
    assert doc["label"] == rb.LABEL
    assert doc["disclaimer"] == DISCLAIMER
    assert [v["baseline"] for v in doc["variants"]] == [True, False]
    assert doc["variants"][0]["trade_list"][0]["exit_reason"] == "supertrend"
    md = rb.render_markdown(doc)
    assert "**Hypothetical results.**" in md
    assert DISCLAIMER in md
    assert "| E0X0 |" in md
    csv = rb.render_csv(doc)
    assert csv.splitlines()[0] == f"# {rb.LABEL}"
    assert csv.splitlines()[2].startswith("E0X0,E0,X0,1,")
    paths = rb.write_artifacts(doc, tmp_path)
    assert [p.suffix for p in paths] == [".json", ".md", ".csv"]
    assert json.loads(paths[0].read_text(encoding="utf-8"))["hypothetical"] is True


def test_signals_from_days_keeps_buy_picks() -> None:
    class Pick:
        def __init__(self, symbol: str, side: str, rank: int = 1) -> None:
            self.symbol, self.side, self.rank = symbol, side, rank

    class Day:
        def __init__(self, d: date, picks: list[Any]) -> None:
            self.trade_date, self.picks = d, picks

    days = [Day(DATES[0], [Pick("AAA", "buy"), Pick("BBB", "short")]), Day(DATES[1], [])]
    assert rb.signals_from_days(days) == [rb.Signal(DATES[0], "AAA", rank=1)]
    known = {(DATES[0], "AAA"): 4}
    assert rb.signals_from_days(days, known) == [
        rb.Signal(DATES[0], "AAA", rank=1, days_to_earnings=4)
    ]


# S10-T19 filters and X4 ---------------------------------------------------------------------


def _run_signal(
    cfg: ScoringConfig,
    rules: rb.RulesConfig,
    variants: list[str],
    signal: rb.Signal,
    market: Scenario | None = None,
) -> dict[str, rb.VariantResult]:
    sc = Scenario()
    bars = {"AAA": sc.bars()}
    spy = market.bars() if market is not None else None
    if spy is not None:
        bars["SPY"] = spy

    def fn(bundle: Bundle, s: ScoringConfig, r: rb.RulesConfig) -> rb.Features:
        source = market if spy is not None and bundle is spy.bundle else sc
        assert source is not None
        return source.features_fn()(bundle, s, r)

    results = rb.run_variants(
        signals=[signal],
        bars=bars,
        scoring=cfg,
        rules=rules,
        last_closed=DATES[-1],
        variants=variants,
        features_fn=fn,
        lookahead_samples=50,
    )
    return {r.variant: r for r in results}


def test_et_takes_only_the_top_ranked_pick(cfg: ScoringConfig, rules: rb.RulesConfig) -> None:
    top = _run_signal(cfg, rules, ["ETX2"], rb.Signal(DATES[SIGNAL], "AAA", rank=1))
    assert len(top["ETX2"].trades) == 1
    for rank in (2, None):
        out = _run_signal(cfg, rules, ["E0X2", "ETX2"], rb.Signal(DATES[SIGNAL], "AAA", rank=rank))
        assert out["ETX2"].skipped == {"not_top_ranked": 1}
        assert len(out["E0X2"].trades) == 1


def test_em_needs_the_market_supertrend_up(cfg: ScoringConfig, rules: rb.RulesConfig) -> None:
    sig = rb.Signal(DATES[SIGNAL], "AAA", rank=1)
    up = _run_signal(cfg, rules, ["EMX2"], sig, market=Scenario())
    assert len(up["EMX2"].trades) == 1
    down = _run_signal(cfg, rules, ["EMX2"], sig, market=Scenario(direction={SIGNAL: -1.0}))
    assert down["EMX2"].skipped == {"market_down": 1}
    missing = _run_signal(cfg, rules, ["EMX2"], sig)
    assert missing["EMX2"].skipped == {"no_market_data": 1}


def test_ew_needs_the_weekly_supertrend_up(
    cfg: ScoringConfig, rules: rb.RulesConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    sig = rb.Signal(DATES[SIGNAL], "AAA", rank=1)
    for value, expected in (
        (1.0, {}),
        (-1.0, {"weekly_down": 1}),
        (math.nan, {"no_weekly_data": 1}),
    ):
        monkeypatch.setattr(rb, "weekly_direction", lambda *_a, v=value, **_k: v)
        assert _run_signal(cfg, rules, ["EWX2"], sig)["EWX2"].skipped == expected


def test_weekly_direction_uses_only_bars_up_to_the_signal(cfg: ScoringConfig) -> None:
    bundle = make_bundle(5, 320, intraday_from=None)
    assert math.isnan(rb.weekly_direction(bundle, 30, cfg, 20))  # about 6 weeks of bars
    for i in (150, 233, 319):
        full = rb.weekly_direction(bundle, i, cfg, 20)
        cut = rb.weekly_direction(bundle.head(i + 1), i, cfg, 20)
        assert full in {1.0, -1.0}
        assert full == cut


@pytest.mark.parametrize(("dte", "skipped"), [(3, True), (5, True), (6, False), (None, False)])
def test_ee_skips_picks_with_earnings_soon(
    cfg: ScoringConfig, rules: rb.RulesConfig, dte: int | None, skipped: bool
) -> None:
    sig = rb.Signal(DATES[SIGNAL], "AAA", rank=1, days_to_earnings=dte)
    out = _run_signal(cfg, rules, ["EEX2"], sig)["EEX2"]
    assert out.skipped == ({"earnings_soon": 1} if skipped else {})


def test_ea_applies_every_filter(
    cfg: ScoringConfig, rules: rb.RulesConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rb, "weekly_direction", lambda *_a, **_k: 1.0)
    sig = rb.Signal(DATES[SIGNAL], "AAA", rank=1, days_to_earnings=2)
    out = _run_signal(cfg, rules, ["EAX2", "ETX2"], sig, market=Scenario())
    assert out["EAX2"].skipped == {"earnings_soon": 1}
    assert len(out["ETX2"].trades) == 1


def test_x4_takes_the_partial_at_one_and_a_half_r(
    cfg: ScoringConfig, rules: rb.RulesConfig
) -> None:
    # entry 100 at the next open, line 98: 1R = 2, X4 target 103, X2 target 104
    sc = Scenario(closes={5: 103.2}, opens={6: 103.3})
    out = sc.run(cfg, rules, ["E0X2", "E0X4"])
    x4 = _one(out["E0X4"])
    assert x4.legs[0] == rb.Leg(rules.exit.take_profit_fraction, 6, 103.3, "take_profit")
    assert all(leg.reason != "take_profit" for leg in _one(out["E0X2"]).legs)
