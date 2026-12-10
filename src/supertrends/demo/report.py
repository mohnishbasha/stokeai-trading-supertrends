# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""The visual report of `make demo-verify`: Playwright screenshots and `demo-report/index.html`.

`run_ui` runs the demo Playwright spec (`ui/tests/e2e/demo/screens.spec.ts`) against the running
demo. For each screen in SCREEN_NAMES it writes `screens/<name>.png` (full page) and
`screens/<name>.json` (`{name, path, status, error}`) under the report directory. `ui_result`
turns those files into the status of the screens row; `write_report` embeds the screenshots
with relative paths and inline CSS only, so the report opens offline.
"""

from __future__ import annotations

import html
import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from supertrends.demo.matrix import BANNER, Result

SCREEN_NAMES = ["today", "ticker", "watchlist", "track-record", "runs", "settings", "demo"]
PLAYWRIGHT = ["npx", "--prefix", "ui", "playwright", "test", "-c", "ui/playwright.demo.config.ts"]
SCREENS_DIR = "screens"
UI_RESULTS = "ui-results.json"


@dataclass(frozen=True)
class Screen:
    name: str
    path: str
    status: str  # Playwright test status: passed, failed, timedOut, ...
    error: str
    screenshot: str  # relative to the report directory, "" when none was taken


def clear_screens(report: Path) -> None:
    """Remove the screenshots of an earlier run so the report shows only this one."""
    shutil.rmtree(report / SCREENS_DIR, ignore_errors=True)


def run_ui(base_url: str, report: Path) -> int:
    """Run the demo Playwright spec against `base_url`; the exit code of Playwright."""
    env = {
        **os.environ,
        "DEMO_BASE_URL": base_url,
        "DEMO_REPORT_DIR": str(report.resolve()),
    }
    try:
        return subprocess.run(PLAYWRIGHT, env=env, check=False).returncode  # noqa: S603
    except OSError:
        return 127  # npx not installed: every screen is missing, so the row fails


def _load(report: Path, name: str) -> Screen:
    shot = report / SCREENS_DIR / f"{name}.png"
    screenshot = f"{SCREENS_DIR}/{name}.png" if shot.is_file() else ""
    try:
        data: dict[str, Any] = json.loads((report / SCREENS_DIR / f"{name}.json").read_text())
    except (OSError, ValueError):
        return Screen(name, "", "missing", "no result written", screenshot)
    return Screen(
        name,
        str(data.get("path", "")),
        str(data.get("status", "missing")),
        str(data.get("error", "")),
        screenshot,
    )


def ui_result(report: Path, exit_code: int) -> tuple[str, str, list[Screen]]:
    """Status and detail of the screens row from the files the demo spec wrote.

    Also writes `ui-results.json` with the exit code and every screen.
    """
    screens = [_load(report, name) for name in SCREEN_NAMES]
    report.mkdir(parents=True, exist_ok=True)
    summary = {"exit_code": exit_code, "screens": [s.__dict__ for s in screens]}
    (report / UI_RESULTS).write_text(json.dumps(summary, indent=2) + "\n")
    failed = [s for s in screens if s.status != "passed"]
    if not failed and exit_code == 0:
        names = ", ".join(f"{s.name} ({s.path})" if s.name == "ticker" else s.name for s in screens)
        return "PASS", f"{len(screens)} screens with the banner and the h1: {names}", screens
    if not failed:
        return "FAIL", f"Playwright exited {exit_code}", screens
    reasons = "; ".join(f"{s.name}: {s.error or s.status}" for s in failed)
    return "FAIL", f"{len(failed)} of {len(screens)} screens failed: {reasons}", screens


def _figures(screens: list[Screen]) -> str:
    figures = []
    for s in screens:
        if not s.screenshot:
            continue
        caption = html.escape(" ".join(x for x in (s.name, s.path, s.status.upper()) if x))
        figures.append(
            f'<figure><img loading="lazy" alt="{html.escape(s.name)} screen" '
            f'src="{html.escape(s.screenshot)}"><figcaption>{caption}</figcaption></figure>'
        )
    return "\n".join(figures)


def write_report(
    results: list[Result], report: Path, base_url: str, screens: list[Screen] | None = None
) -> Path:
    """Write `index.html`: the banner, the matrix table, and one screenshot per screen."""
    rows = "\n".join(
        f"<tr class={r.status.lower()}><td>{r.status}</td><td>{html.escape(r.function)}</td>"
        f"<td>{html.escape(r.detail)}</td></tr>"
        for r in results
    )
    if screens is None:
        shots = "<p>The UI was not driven (--no-ui), so there are no screenshots.</p>"
    else:
        shots = _figures(screens) or "<p>Playwright took no screenshot.</p>"
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Demo verification</title>
<style>body{{font-family:system-ui,sans-serif;margin:2rem}}
.banner{{background:#7a4b00;color:#fff;padding:.5rem 1rem;font-weight:600}}
td,th{{border-bottom:1px solid #ccc;padding:.25rem .75rem;text-align:left}}
.pass td:first-child{{color:#176b2c}}.fail td:first-child{{color:#a11}}
.skip td:first-child{{color:#666}}
figure{{margin:2rem 0}}img{{max-width:100%;border:1px solid #ccc}}
figcaption{{font-weight:600;margin-top:.25rem}}</style></head>
<body><div class="banner">{BANNER}</div>
<h1>Demo verification</h1><p>Checked against {html.escape(base_url)}.</p>
<table><tr><th>Status</th><th>Function</th><th>Detail</th></tr>
{rows}
</table>
<h2>Screens</h2>
{shots}
</body></html>
"""
    report.mkdir(parents=True, exist_ok=True)
    path = report / "index.html"
    path.write_text(page)
    return path
