# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""docs/RUNBOOK.md covers every alert rule (S9-T05, TS-DOC-850, TS-DOC-851)."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
RULES = REPO / "deploy" / "prometheus" / "supertrends.rules.yaml"
RULE_TESTS = REPO / "deploy" / "prometheus" / "supertrends.rules.test.yaml"
RUNBOOK = REPO / "docs" / "RUNBOOK.md"


def _alerts() -> list[dict[str, object]]:
    return [r for g in yaml.safe_load(RULES.read_text())["groups"] for r in g["rules"]]


def _slugs() -> set[str]:
    """GitHub heading anchors of the runbook."""
    out = set()
    for line in RUNBOOK.read_text().splitlines():
        m = re.match(r"#{2,6}\s+(.*)", line)
        if m:
            out.add(re.sub(r"[^\w\- ]", "", m.group(1).strip().lower()).replace(" ", "-"))
    return out


def test_unit_docs_runbook_has_a_section_for_every_alert_rule() -> None:
    """TS-DOC-850: each alert name is a heading and the runbook_url anchor resolves to it."""
    slugs = _slugs()
    alerts = _alerts()
    assert alerts
    for rule in alerts:
        name = str(rule["alert"])
        assert name.lower() in slugs, f"{name} has no section in docs/RUNBOOK.md"
        url = rule["annotations"]["runbook_url"]  # type: ignore[index]
        assert url.endswith("docs/RUNBOOK.md#" + name.lower()), name


def test_unit_docs_runbook_sections_name_an_action() -> None:
    """TS-DOC-851: every section says what to check and what to do."""
    text = RUNBOOK.read_text()
    for rule in _alerts():
        name = str(rule["alert"])
        body = text.split(f"## {name}", 1)[1].split("\n## ", 1)[0]
        assert "**Check:**" in body
        assert "**Fix:**" in body, name


def test_unit_ops_narrative_fallback_has_a_template_only_promtool_case() -> None:
    """TS-OPS-851 (GD-030): a zero ratio (template provider) is covered and stays quiet."""
    cases = yaml.safe_load(RULE_TESTS.read_text())["tests"]
    zero = [
        c
        for c in cases
        if any(
            s["series"] == "supertrends_run_narrative_fallback_ratio"
            and s["values"].startswith("0x")
            for s in c["input_series"]
        )
    ]
    assert zero
    for case in zero:
        for t in case["alert_rule_test"]:
            assert t["exp_alerts"] == []
