# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Check that the recorded Massive responses still parse into the provider models (TS-ING-040).

Every adapter method is replayed over the recorded directory through the real client and
parser. A response whose shape drifted (renamed field, wrong type, impossible bar) surfaces as
`ProviderDataError` or an empty result and is reported. `scripts/validate-fixtures.sh` runs
this as `python -m tests.contract.validate_recorded`; it exits 1 on any problem.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from datetime import date
from pathlib import Path

from supertrends.data.providers.massive import MassiveFundamentals, MassiveProvider
from supertrends.errors import ProviderError
from tests.contract.massive_support import FIXTURES, make_client, make_recorded_handler

SYMBOL = "AAA"
START = date(2026, 1, 5)
END = date(2026, 3, 27)


def validate_massive(directory: Path = FIXTURES) -> list[str]:
    """Problems found replaying the recorded Massive responses in `directory` (empty when ok)."""
    client, _, _ = make_client(make_recorded_handler(directory))
    market = MassiveProvider(client)
    fundamentals = MassiveFundamentals(client)
    checks: dict[str, Callable[[], object]] = {
        "daily_bars": lambda: market.daily_bars(SYMBOL, START, END),
        "intraday_bars": lambda: market.intraday_bars(SYMBOL, START, date(2026, 1, 6)),
        "grouped_daily": lambda: market.grouped_daily(START),
        "corporate_actions.split": lambda: [
            a for a in market.corporate_actions(SYMBOL, START, END) if a.kind == "split"
        ],
        "corporate_actions.dividend": lambda: [
            a for a in market.corporate_actions(SYMBOL, START, END) if a.kind == "dividend"
        ],
        "resolve_symbol": lambda: market.resolve_symbol(SYMBOL),
        "quarterly_financials": lambda: fundamentals.quarterly_financials(SYMBOL, date(2025, 1, 1)),
    }
    problems: list[str] = []
    for name, call in checks.items():
        try:
            result = call()
        except (ProviderError, OSError, ValueError, KeyError, TypeError) as exc:
            problems.append(f"{name}: {type(exc).__name__}: {exc}")
            continue
        if not result:
            problems.append(f"{name}: recorded response parsed to no data")
    return problems


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    directory = Path(args[0]) if args else FIXTURES
    problems = validate_massive(directory)
    for problem in problems:
        sys.stderr.write(f"x recorded massive fixture: {problem}\n")
    if problems:
        return 1
    sys.stdout.write(f"ok recorded massive fixtures parse ({directory.name})\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
