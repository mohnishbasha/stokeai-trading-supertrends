# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Check the demo matrix against a running demo (`make demo-verify`; ARCHITECTURE section 10).

Prints one PASS, FAIL, or SKIP line per function in the demo matrix and writes
`demo-report/index.html`. The checks live in `supertrends.demo.matrix` (shared with
`GET /api/v1/demo`); a function added in a later sprint is SKIP until that sprint adds its check
there. The screens row comes from the demo Playwright spec, which saves one screenshot per screen
into `demo-report/screens/` (`--no-ui` skips it). Exit 1 on any FAIL.

Environment: DEMO_BASE_URL (default http://localhost:8090), SUPERTRENDS_API_TOKEN (default the
documented dev token; never printed).
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import replace
from pathlib import Path

import httpx

from supertrends.demo.matrix import (
    BANNER,
    CHECKS,
    DEFAULT_BASE_URL,
    MATRIX,
    SCREENS_ROW,
    SPRINT_3,
    Demo,
    Result,
    render,
    verify,
)
from supertrends.demo.report import Screen, clear_screens, run_ui, ui_result, write_report
from supertrends.settings import DEV_API_TOKEN

__all__ = [
    "BANNER",
    "CHECKS",
    "MATRIX",
    "SPRINT_3",
    "Demo",
    "Result",
    "main",
    "render",
    "run_ui",
    "verify",
    "write_report",
]


def _client(base_url: str) -> httpx.Client:
    return httpx.Client(base_url=base_url, timeout=30.0)


def _with_ui(
    results: list[Result], base_url: str, report: Path
) -> tuple[list[Result], list[Screen]]:
    clear_screens(report)
    status, detail, screens = ui_result(report, run_ui(base_url, report))
    return [replace(r, status=status, detail=detail) if r.function == SCREENS_ROW else r
            for r in results], screens  # fmt: skip


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default=os.environ.get("DEMO_BASE_URL", DEFAULT_BASE_URL))
    parser.add_argument("--report", type=Path, default=Path("demo-report"))
    parser.add_argument("--no-ui", action="store_true", help="skip the Playwright screens check")
    args = parser.parse_args(argv)
    token = os.environ.get("SUPERTRENDS_API_TOKEN") or DEV_API_TOKEN
    with _client(args.base_url) as client:
        results = verify(client, token=token)
    screens: list[Screen] | None = None
    if args.no_ui:
        results = [replace(r, detail="UI not driven (--no-ui)") if r.function == SCREENS_ROW
                   else r for r in results]  # fmt: skip
    else:
        results, screens = _with_ui(results, args.base_url, args.report)
    sys.stdout.write(render(results) + "\n")
    path = write_report(results, args.report, args.base_url, screens)
    failed = [r for r in results if r.status == "FAIL"]
    sys.stdout.write(f"\n{len(failed)} failed; report: {path}\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
