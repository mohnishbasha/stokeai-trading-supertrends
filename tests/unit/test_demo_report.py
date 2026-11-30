# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""`make demo-verify` drives the UI with Playwright and writes the visual report (S4-T09).

TS-UI-047: `demo-report/index.html` embeds one screenshot per screen with relative paths, so it
opens offline. The live run is CI job `demo`; here Playwright is replaced by a fake that writes
what the demo spec writes.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

import httpx
import pytest

from supertrends.demo import report as dr
from tests.unit.test_demo_mode import REPO
from tests.unit.test_demo_verify import FakeDemo, dv
from tests.unit.test_kind_loop import ci_jobs, step_index

SCREENS_ROW = "Today, Ticker, Watchlist, Runs, Settings screens"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


def _fake_ui(failing: str = "") -> Any:
    def run(base_url: str, report: Path) -> int:
        shots = report / "screens"
        shots.mkdir(parents=True, exist_ok=True)
        for name in dr.SCREEN_NAMES:
            (shots / f"{name}.png").write_bytes(PNG)
            status = "failed" if name == failing else "passed"
            result = {
                "name": name,
                "path": "/" if name == "today" else f"/{name}",
                "status": status,
                "error": "h1 missing" if status == "failed" else "",
            }
            (shots / f"{name}.json").write_text(json.dumps(result))
        return 1 if failing else 0

    return run


def _main(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *args: str) -> tuple[int, Path]:
    fake = FakeDemo()
    client = httpx.Client(base_url="http://demo", transport=httpx.MockTransport(fake))
    monkeypatch.setattr(dv, "_client", lambda base: client)
    report = tmp_path / "demo-report"
    code = dv.main(["--base-url", "http://demo", "--report", str(report), *args])
    return code, report


def test_report_embeds_one_screenshot_per_screen_with_relative_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """TS-UI-047: one <img> per screen, every src relative and present on disk (offline)."""
    monkeypatch.setattr(dv, "run_ui", _fake_ui())
    code, report = _main(tmp_path, monkeypatch)
    assert code == 0
    page = (report / "index.html").read_text()
    srcs = re.findall(r'<img[^>]* src="([^"]+)"', page)
    assert srcs == [f"screens/{name}.png" for name in dr.SCREEN_NAMES]
    for src in srcs:
        assert (report / src).is_file()
    assert "http://" not in re.sub(r"Checked against [^<]+", "", page)
    assert not re.search(r"<(link|script)\b", page)  # no external asset
    out = capsys.readouterr().out
    assert re.search(rf"PASS\s+{re.escape(SCREENS_ROW)}", out)
    summary = json.loads((report / "ui-results.json").read_text())
    assert [s["name"] for s in summary["screens"]] == dr.SCREEN_NAMES


def test_screens_row_fails_when_a_screen_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(dv, "run_ui", _fake_ui(failing="settings"))
    code, _report = _main(tmp_path, monkeypatch)
    assert code == 1
    out = capsys.readouterr().out
    line = next(x for x in out.splitlines() if SCREENS_ROW in x)
    assert line.startswith("FAIL")
    assert "settings" in line
    assert "h1 missing" in line


def test_screens_row_fails_when_playwright_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(dv, "run_ui", lambda base, report: 1)
    code, _ = _main(tmp_path, monkeypatch)
    assert code == 1
    line = next(x for x in capsys.readouterr().out.splitlines() if SCREENS_ROW in x)
    assert line.startswith("FAIL")


def test_no_ui_flag_skips_playwright(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(base: str, report: Path) -> int:
        raise AssertionError("Playwright must not run with --no-ui")

    monkeypatch.setattr(dv, "run_ui", boom)
    code, report = _main(tmp_path, monkeypatch, "--no-ui")
    assert code == 0
    line = next(x for x in capsys.readouterr().out.splitlines() if SCREENS_ROW in x)
    assert line.startswith("SKIP")
    assert "--no-ui" in line
    assert "<img" not in (report / "index.html").read_text()


def test_run_ui_invokes_the_demo_playwright_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}

    def fake_run(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        seen["cmd"], seen["env"], seen["cwd"] = cmd, kw["env"], kw.get("cwd")
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(dr.subprocess, "run", fake_run)
    assert dr.run_ui("http://localhost:18091", tmp_path / "r") == 0
    assert seen["cmd"][:4] == ["npx", "--prefix", "ui", "playwright"]
    assert seen["cmd"][4:] == ["test", "-c", "ui/playwright.demo.config.ts"]
    assert seen["env"]["DEMO_BASE_URL"] == "http://localhost:18091"
    assert seen["env"]["DEMO_REPORT_DIR"] == str((tmp_path / "r").resolve())


def test_demo_playwright_config_and_spec_cover_every_screen() -> None:
    """The demo spec visits each screen and writes screens/<name>.png and .json."""
    config = (REPO / "ui" / "playwright.demo.config.ts").read_text()
    assert "DEMO_BASE_URL" in config
    assert "webServer" not in config
    spec = (REPO / "ui" / "tests" / "e2e" / "demo" / "screens.spec.ts").read_text()
    for name in dr.SCREEN_NAMES:
        assert f'"{name}"' in spec, name
    assert "DEMO DATA: synthetic prices, not real markets" in spec
    stack = (REPO / "ui" / "playwright.config.ts").read_text()
    # The stack e2e suite (make e2e) only collects tests/e2e/stack, so it never runs the demo spec.
    assert 'testDir: "./tests/e2e/stack"' in stack


def test_ci_demo_job_installs_the_playwright_browser_before_demo_verify() -> None:
    job = ci_jobs()["demo"]
    node = step_index(job, "actions/setup-node")
    install = step_index(job, "playwright install")
    verify = step_index(job, "make demo-verify")
    assert node < install < verify
    assert "npm --prefix ui ci" in job["steps"][install]["run"]
