# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Point-in-time inputs of Factor 11 from stored quarterly financials (FR-115, FR-314; S5-T04).

`visible_rows` keeps the rows whose `known_at` falls on or before the scoring date, so live
scoring and a backtest never see a number early. `derive_fundamentals_inputs` turns the visible
rows (and daily closes for the valuation) into the mapping `scoring.factors.fundamentals` reads:

* revenue and EPS growth YoY: latest quarter against the quarter one year earlier (EPS growth is
  relative to the absolute prior EPS; a zero prior EPS gives None);
* gross margin change: percentage points against the quarter one year earlier;
* FCF margin: TTM free cash flow over TTM revenue (four quarters required);
* net debt / EBITDA: latest net debt over TTM EBITDA, using the `ebitda` metric when present and
  operating income (`operating_margin` x `revenue`) as the proxy otherwise (ADR-095). A
  non-positive EBITDA gives 4.0 when net debt is positive and 0.0 otherwise (the clamps of the
  sub-score);
* valuation: percentile of today's trailing P/E among the daily P/E values of the last 3 years,
  each using only the quarters known on that day (ADR-027); trailing EPS <= 0 switches to EV/Sales
  (market cap plus net debt over TTM revenue). Fewer than `MIN_VALUATION_SAMPLES` sessions of
  history gives None.

Pure: no I/O, clock or randomness.
"""

from __future__ import annotations

import bisect
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

__all__ = [
    "MIN_VALUATION_SAMPLES",
    "QuarterRow",
    "derive_fundamentals_inputs",
    "visible_rows",
]

MIN_VALUATION_SAMPLES = 60
VALUATION_HISTORY_DAYS = 3 * 366
YEAR_DAYS = 365
YEAR_TOLERANCE_DAYS = 25
TTM_QUARTERS = 4
NET_DEBT_CAP = 4.0


@dataclass(frozen=True)
class QuarterRow:
    """One stored quarter: `metrics` as in `QuarterlyFinancials`."""

    period_end: date
    known_at: datetime
    metrics: Mapping[str, float | None]


def _known_day(row: QuarterRow) -> date:
    stamp = row.known_at if row.known_at.tzinfo else row.known_at.replace(tzinfo=UTC)
    return stamp.astimezone(UTC).date()


def visible_rows(rows: Sequence[QuarterRow], as_of: date) -> list[QuarterRow]:
    """Rows known on or before `as_of` (end of that UTC day), ordered by `period_end`."""
    return sorted((r for r in rows if _known_day(r) <= as_of), key=lambda r: r.period_end)


def _metric(row: QuarterRow, key: str) -> float | None:
    value = row.metrics.get(key)
    return None if value is None else float(value)


def _year_ago(rows: Sequence[QuarterRow], latest: QuarterRow) -> QuarterRow | None:
    target = latest.period_end - timedelta(days=YEAR_DAYS)
    near = [r for r in rows if abs((r.period_end - target).days) <= YEAR_TOLERANCE_DAYS]
    return min(near, key=lambda r: abs((r.period_end - target).days)) if near else None


def _ratio_growth(now: float | None, before: float | None) -> float | None:
    if now is None or before is None or before == 0:
        return None
    return (now - before) / abs(before)


def _ttm(rows: Sequence[QuarterRow], key: str) -> float | None:
    last = rows[-TTM_QUARTERS:]
    if len(last) < TTM_QUARTERS:
        return None
    values = [_metric(r, key) for r in last]
    return (
        None if any(v is None for v in values) else float(sum(v for v in values if v is not None))
    )


def _operating_income(row: QuarterRow) -> float | None:
    revenue, margin = _metric(row, "revenue"), _metric(row, "operating_margin")
    return None if revenue is None or margin is None else revenue * margin


def _ttm_ebitda(rows: Sequence[QuarterRow]) -> float | None:
    last = rows[-TTM_QUARTERS:]
    if len(last) < TTM_QUARTERS:
        return None
    values = [_metric(r, "ebitda") for r in last]
    if all(v is not None for v in values):
        return float(sum(v for v in values if v is not None))
    proxy = [_operating_income(r) for r in last]
    return None if any(v is None for v in proxy) else float(sum(v for v in proxy if v is not None))


def _net_debt_ratio(rows: Sequence[QuarterRow]) -> float | None:
    net_debt, ebitda = _metric(rows[-1], "net_debt"), _ttm_ebitda(rows)
    if net_debt is None or ebitda is None:
        return None
    if ebitda <= 0:
        return NET_DEBT_CAP if net_debt > 0 else 0.0
    return net_debt / ebitda


def _percentile(values: Sequence[float], current: float) -> float:
    below = sum(1 for v in values if v < current)
    equal = sum(1 for v in values if v == current)
    return 100.0 * (below + 0.5 * equal) / len(values)


def _valuation(
    rows: Sequence[QuarterRow], closes: Sequence[tuple[date, float]], as_of: date
) -> tuple[float | None, str | None]:
    """`(percentile, basis)`; `(None, basis)` without enough history or inputs."""
    if not rows:
        return None, None
    ttm_eps_now = _ttm(rows, "eps_diluted")
    basis = "trailing_pe" if ttm_eps_now is not None and ttm_eps_now > 0 else "ev_sales"
    by_known = sorted(rows, key=_known_day)
    known_days = [_known_day(r) for r in by_known]
    start = as_of - timedelta(days=VALUATION_HISTORY_DAYS)
    samples: list[tuple[date, float]] = [(d, c) for d, c in sorted(closes) if start < d <= as_of]
    values: list[float] = []
    # The multiple's inputs change only when a new quarter becomes known, so the sorted prefix
    # and its trailing sums are computed once per known-row count, not once per sampled day.
    priced: dict[int, Callable[[float], float | None] | None] = {}
    for day, close in samples:
        known = bisect.bisect_right(known_days, day)
        if known == 0:
            continue
        if known not in priced:
            prefix = sorted(by_known[:known], key=lambda r: r.period_end)
            priced[known] = _multiple_fn(prefix, basis)
        price = priced[known]
        value = None if price is None else price(close)
        if value is not None:
            values.append(value)
    if len(values) < MIN_VALUATION_SAMPLES:
        return None, basis
    current = _multiple(rows, samples[-1][1], basis)
    if current is None:
        return None, basis
    return _percentile(values, current), basis


def _multiple_fn(prefix: Sequence[QuarterRow], basis: str) -> Callable[[float], float | None]:
    """The multiple as a function of the close, with the quarter inputs fixed."""
    if basis == "trailing_pe":
        eps = _ttm(prefix, "eps_diluted")
        if eps is None or eps <= 0:
            return lambda close: None
        return lambda close: close / eps
    revenue, shares = _ttm(prefix, "revenue"), _metric(prefix[-1], "shares")
    if revenue is None or revenue <= 0 or shares is None or shares <= 0:
        return lambda close: None
    net_debt = _metric(prefix[-1], "net_debt") or 0.0
    return lambda close: (close * shares + net_debt) / revenue


def _multiple(prefix: Sequence[QuarterRow], close: float, basis: str) -> float | None:
    return _multiple_fn(prefix, basis)(close)


def derive_fundamentals_inputs(
    rows: Sequence[QuarterRow], closes: Sequence[tuple[date, float]], as_of: date
) -> dict[str, Any] | None:
    """The Factor 11 inputs as of `as_of`, or None when no quarter is known yet.

    `closes` are `(session date, close)` pairs; they feed the valuation percentile only.
    """
    seen = visible_rows(rows, as_of)
    if not seen:
        return None
    latest = seen[-1]
    prior = _year_ago(seen, latest)
    fcf, revenue = _ttm(seen, "fcf"), _ttm(seen, "revenue")
    gm_now = _metric(latest, "gross_margin")
    gm_before = None if prior is None else _metric(prior, "gross_margin")
    percentile, basis = _valuation(seen, closes, as_of)
    return {
        "period_end": latest.period_end.isoformat(),
        "known_at": _known_stamp(latest),
        "age_days": (as_of - latest.period_end).days,
        "revenue_growth_yoy": None
        if prior is None
        else _ratio_growth(_metric(latest, "revenue"), _metric(prior, "revenue")),
        "eps_growth_yoy": None
        if prior is None
        else _ratio_growth(_metric(latest, "eps_diluted"), _metric(prior, "eps_diluted")),
        "gross_margin_change_pts": None
        if gm_now is None or gm_before is None
        else (gm_now - gm_before) * 100.0,
        "fcf_margin_ttm": None if fcf is None or not revenue else fcf / revenue,
        "net_debt_to_ebitda": _net_debt_ratio(seen),
        "valuation_percentile": percentile,
        "valuation_basis": basis,
    }


def _known_stamp(row: QuarterRow) -> str:
    stamp = row.known_at if row.known_at.tzinfo else row.known_at.replace(tzinfo=UTC)
    return stamp.astimezone(UTC).isoformat()
