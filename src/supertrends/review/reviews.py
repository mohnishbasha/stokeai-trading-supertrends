# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""The three advisory reviews: one pick, one run, and the scoring config (ADR-138).

Each review turns engine output into a digest, asks the model for one JSON object, and checks
every string it would show against that digest with the narrative guard. Attempt 1 runs at
temperature 0.2 and attempt 2 at 0.0, like narratives. A review that fails both attempts is stored
as `rejected` or `error` with its reasons and is never shown.

The digests hold engine values only: ticker symbols checked against a strict pattern, numbers,
enumerated labels, and flag codes. No provider text reaches the model (prompt injection control).
A scoring suggestion names an allow-listed parameter path; the current value comes from the
config, not the model, and the suggested value must stay inside fixed bounds.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from supertrends.narrative.prompt import PromptError, render_evidence
from supertrends.review.core import (
    PROMPT_VERSION,
    Completion,
    ReviewClient,
    ReviewError,
    check_text,
    load_prompt,
    parse_object,
)
from supertrends.scoring.config import ScoringConfig
from supertrends.trackrecord.stats import StatRow

__all__ = [
    "ATTEMPT_TEMPERATURES",
    "MIN_MEASURED_PICKS",
    "STANCES",
    "TUNABLE_BOUNDS",
    "ReviewResult",
    "RunPick",
    "pick_review",
    "run_digest",
    "run_review",
    "scoring_digest",
    "scoring_review",
    "tunables",
]

ATTEMPT_TEMPERATURES = (0.2, 0.0)
STANCES = ("supports", "mixed", "questions")
MAX_CONCERNS = 3
MAX_SUGGESTIONS = 3
SUMMARY_CHARS = 420
ITEM_CHARS = 220
MIN_MEASURED_PICKS = 20
SCORING_HORIZON = 5
_TICKER = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,11}$")
_FLAG = re.compile(r"^[a-z_]{1,40}$")
_LABEL = re.compile(r"^[A-Za-z0-9_/ ]{1,32}$")

# Parameter paths a scoring suggestion may name, with the (low, high) range a suggestion must
# stay inside. Weights are relative points, thresholds are display-score or confidence points.
TUNABLE_BOUNDS: Mapping[str, tuple[float, float]] = {
    **{f"weights.{name}": (0.0, 40.0) for name in (
        "supertrend", "sma", "macd", "divergence", "mean_reversion", "fibonacci", "levels",
        "volatility", "volume_osc", "flow", "fundamentals", "ripster",
    )},
    "thresholds.buy_display_min": (50.0, 90.0),
    "thresholds.sell_display_max": (10.0, 50.0),
    "thresholds.min_confidence": (30.0, 90.0),
    "selection.max_buys": (0.0, 10.0),
    "selection.max_sells": (0.0, 10.0),
}  # fmt: skip
_INTEGER_PATHS = frozenset({"selection.max_buys", "selection.max_sells"})


@dataclass(frozen=True)
class ReviewResult:
    """What one review produced. `body` is shown only when `status` is `accepted`."""

    status: str
    body: Mapping[str, Any] = field(default_factory=dict)
    model: str | None = None
    prompt_version: str = PROMPT_VERSION
    reasons: tuple[str, ...] = ()
    tokens_in: int | None = None
    tokens_out: int | None = None
    latency_ms: float | None = None


@dataclass(frozen=True)
class RunPick:
    """One published pick as the run review sees it: engine values only."""

    ticker: str
    side: str
    rank: int
    display_score: float
    confidence: float
    band: str
    regime: str | None
    flags: tuple[str, ...]


def _num(value: float) -> float:
    return round(float(value), 1)


def _concerns(value: Any, digest: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    if value is None:
        return [], []
    if not isinstance(value, list) or len(value) > MAX_CONCERNS:
        return [], ["concerns:shape"]
    problems: list[str] = []
    for i, item in enumerate(value):
        problems += check_text(
            item, digest, field=f"concerns[{i}]", max_chars=ITEM_CHARS, max_sentences=2
        )
    return [" ".join(str(v).split()) for v in value], problems


def _summary(answer: Mapping[str, Any], digest: Mapping[str, Any]) -> tuple[str, list[str]]:
    value = answer.get("summary")
    problems = check_text(value, digest, field="summary", max_chars=SUMMARY_CHARS, max_sentences=3)
    return (" ".join(value.split()) if isinstance(value, str) else ""), problems


def _attempts(
    client: ReviewClient,
    system: str,
    user: str,
    check: Callable[[dict[str, Any]], tuple[dict[str, Any], list[str]]],
) -> ReviewResult:
    """Ask up to twice; return the first answer that passes `check`."""
    reasons: list[str] = []
    status = "error"
    last: Completion | None = None
    latency = 0.0
    for temperature in ATTEMPT_TEMPERATURES:
        try:
            last = client.complete(system, user, temperature=temperature)
            latency += last.latency_ms
            body, problems = check(parse_object(last.text))
        except ReviewError as exc:
            status = "rejected" if exc.kind == "shape" else "error"
            reasons.append(f"{exc.kind}:{exc.detail}"[:120])
            continue
        if not problems:
            return ReviewResult(
                status="accepted",
                body=body,
                model=last.model,
                reasons=tuple(reasons),
                tokens_in=last.tokens_in,
                tokens_out=last.tokens_out,
                latency_ms=latency,
            )
        status = "rejected"
        reasons.extend(problems[:8])
    return ReviewResult(
        status=status,
        model=last.model if last else client.model,
        reasons=tuple(reasons),
        tokens_in=last.tokens_in if last else None,
        tokens_out=last.tokens_out if last else None,
        latency_ms=latency or None,
    )


# ---- 1. pick review ------------------------------------------------------------------------


def pick_review(client: ReviewClient, evidence: Mapping[str, Any]) -> ReviewResult:
    """A second reading of one pick's evidence document (FR-1529)."""
    try:
        user = "Evidence:\n" + render_evidence(evidence)
    except (PromptError, KeyError, TypeError) as exc:
        return ReviewResult(status="skipped", reasons=(f"evidence:{type(exc).__name__}",))

    def check(answer: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
        stance = answer.get("stance")
        problems = [] if stance in STANCES else ["stance:invalid"]
        summary, more = _summary(answer, evidence)
        concerns, extra = _concerns(answer.get("concerns"), evidence)
        body = {"stance": stance, "summary": summary, "concerns": concerns}
        return body, problems + more + extra

    return _attempts(client, load_prompt("pick"), user, check)


# ---- 2. run review -------------------------------------------------------------------------


def run_digest(
    trade_date: str, picks: Sequence[RunPick], summary: Mapping[str, Any]
) -> dict[str, Any]:
    """The run review's input: the published picks and run counts, engine values only."""
    rows = []
    for p in picks:
        if not _TICKER.fullmatch(p.ticker) or p.side not in ("buy", "sell"):
            continue
        rows.append(
            {
                "ticker": p.ticker,
                "side": p.side,
                "rank": p.rank,
                "display_score": _num(p.display_score),
                "confidence": _num(p.confidence),
                "band": p.band if _LABEL.fullmatch(p.band) else "unknown",
                "regime": p.regime if p.regime and _LABEL.fullmatch(p.regime) else "unknown",
                "flags": [f for f in p.flags if _FLAG.fullmatch(f)],
            }
        )
    counts = {
        key: summary[key]
        for key in ("tickers_total", "tickers_scored", "tickers_excluded")
        if isinstance(summary.get(key), int)
    }
    return {
        "date": trade_date,
        "buys": sum(1 for r in rows if r["side"] == "buy"),
        "sells": sum(1 for r in rows if r["side"] == "sell"),
        "counts": counts,
        "picks": rows,
    }


def _render_run(digest: Mapping[str, Any]) -> str:
    counts = digest["counts"]
    lines = [
        f"run {digest['date']}: {digest['buys']} bullish labels, {digest['sells']} bearish labels",
        "tickers: " + ", ".join(f"{k.removeprefix('tickers_')} {v}" for k, v in counts.items()),
    ]
    for r in digest["picks"]:
        flags = ", ".join(r["flags"]) or "none"
        lines.append(
            f"- {r['ticker']} {r['side']} rank {r['rank']}: display score {r['display_score']}, "
            f"band {r['band']}, confidence {r['confidence']}, regime {r['regime']}, flags {flags}"
        )
    return "\n".join(lines)


def run_review(client: ReviewClient, digest: Mapping[str, Any]) -> ReviewResult:
    """A second reading of one run's published picks as a set (FR-1530)."""
    if not digest.get("picks"):
        return ReviewResult(status="skipped", reasons=("no_picks",))

    def check(answer: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
        summary, problems = _summary(answer, digest)
        concerns, extra = _concerns(answer.get("concerns"), digest)
        return {"summary": summary, "concerns": concerns}, problems + extra

    return _attempts(client, load_prompt("run"), "Run digest:\n" + _render_run(digest), check)


# ---- 3. scoring suggestions ----------------------------------------------------------------


def tunables(config: ScoringConfig) -> dict[str, float]:
    """The current value of every allow-listed path, read from the config."""
    raw = config.model_dump()
    out: dict[str, float] = {}
    for path in TUNABLE_BOUNDS:
        node: Any = raw
        for part in path.split("."):
            node = node.get(part) if isinstance(node, Mapping) else None
        if isinstance(node, int | float) and not isinstance(node, bool):
            out[path] = float(node)
    return out


def scoring_digest(config: ScoringConfig, stats: Sequence[StatRow]) -> dict[str, Any]:
    """The scoring review's input: the measured track record and the tunable values."""
    rows = [
        {
            "side": r.side,
            "band": r.band or "all",
            "horizon_days": r.horizon_days,
            "n": r.n,
            "hit_rate_pct": _num(r.hit_rate * 100),
            "mean_excess_pct": _num(r.mean_excess_pct),
            "median_excess_pct": _num(r.median_excess_pct),
            "small_sample": r.small_sample,
        }
        for r in stats
        if r.horizon_days == SCORING_HORIZON and r.n > 0
    ]
    return {
        "scoring_version": config.scoring.version,
        "horizon_days": SCORING_HORIZON,
        "measured": sum(r["n"] for r in rows if r["band"] == "all"),
        "track_record": rows,
        "tunables": tunables(config),
    }


def _render_scoring(digest: Mapping[str, Any]) -> str:
    lines = [
        f"scoring version {digest['scoring_version']}, "
        f"{digest['measured']} picks measured at {digest['horizon_days']} days",
        "track record (side, band: n, hit rate %, mean excess %, median excess %):",
    ]
    lines.extend(
        f"- {r['side']} {r['band']}: n {r['n']}, hit {r['hit_rate_pct']}, "
        f"mean {r['mean_excess_pct']}, median {r['median_excess_pct']}"
        + (", small sample" if r["small_sample"] else "")
        for r in digest["track_record"]
    )
    lines.append("tunable paths (current value):")
    lines.extend(f"- {path}: {value:g}" for path, value in digest["tunables"].items())
    return "\n".join(lines)


def _suggestion(
    item: Any, i: int, digest: Mapping[str, Any]
) -> tuple[dict[str, Any] | None, list[str]]:
    where = f"suggestions[{i}]"
    if not isinstance(item, Mapping):
        return None, [f"{where}:shape"]
    path, value = item.get("path"), item.get("suggested")
    if not isinstance(path, str) or path not in TUNABLE_BOUNDS:
        return None, [f"{where}:path"]
    current = digest["tunables"].get(path)
    if current is None:
        return None, [f"{where}:path"]
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return None, [f"{where}:value"]
    low, high = TUNABLE_BOUNDS[path]
    problems = []
    if not low <= value <= high or value == current:
        problems.append(f"{where}:bounds")
    if path in _INTEGER_PATHS and float(value) != int(value):
        problems.append(f"{where}:integer")
    pool = {**digest, "suggested": value}
    problems += check_text(
        item.get("reason"), pool, field=f"{where}.reason", max_chars=ITEM_CHARS, max_sentences=2
    )
    reason = item.get("reason")
    return {
        "path": path,
        "current": current,
        "suggested": float(value),
        "reason": " ".join(reason.split()) if isinstance(reason, str) else "",
    }, problems


def scoring_review(client: ReviewClient, digest: Mapping[str, Any]) -> ReviewResult:
    """Suggested scoring-config changes for the owner to judge (FR-1531). Never applied."""
    if digest["measured"] < MIN_MEASURED_PICKS:
        return ReviewResult(status="skipped", reasons=(f"measured:{digest['measured']}",))

    def check(answer: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
        summary, problems = _summary(answer, digest)
        raw = answer.get("suggestions") or []
        if not isinstance(raw, list) or len(raw) > MAX_SUGGESTIONS:
            return {}, [*problems, "suggestions:shape"]
        suggestions = []
        for i, item in enumerate(raw):
            parsed, more = _suggestion(item, i, digest)
            problems += more
            if parsed is not None:
                suggestions.append(parsed)
        paths = [s["path"] for s in suggestions]
        if len(set(paths)) != len(paths):
            problems.append("suggestions:duplicate")
        body = {
            "summary": summary,
            "suggestions": suggestions,
            "scoring_version": digest["scoring_version"],
            "measured": digest["measured"],
        }
        return body, problems

    user = "Digest:\n" + _render_scoring(digest)
    return _attempts(client, load_prompt("scoring"), user, check)
