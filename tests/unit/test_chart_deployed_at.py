# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Chart `deployedAt`: the deploy time the UI header shows (TS-DEP-997)."""

from __future__ import annotations

from pathlib import Path

from tests.unit.test_chart import Doc, pod_specs
from tests.unit.test_chart_full import helm, render


def _deployed_at(docs: list[Doc]) -> set[str | None]:
    values: set[str | None] = set()
    for name, spec in pod_specs(docs):
        if not name.startswith("Deployment/"):
            continue
        for c in spec["containers"]:
            env = {e["name"]: e.get("value") for e in c.get("env", [])}
            values.add(env.get("SUPERTRENDS_DEPLOYED_AT"))
    return values


def test_unset_by_default() -> None:
    assert _deployed_at(render("stoke")) == {None}


def test_set_reaches_api_and_worker(tmp_path: Path) -> None:
    docs = render("stoke", values={"deployedAt": "2026-12-13T15:04:09Z"}, tmp=tmp_path)
    assert _deployed_at(docs) == {"2026-12-13T15:04:09Z"}


def test_rejects_a_value_that_is_not_utc_iso(tmp_path: Path) -> None:
    out = helm("stoke", values={"deployedAt": "13 Dec 2026"}, tmp=tmp_path)
    assert out.returncode != 0
    assert "deployedAt" in out.stderr
