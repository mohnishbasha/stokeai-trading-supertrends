# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Narrative validation chain, retry and template fallback (S5-T02; TS-NAR-016 to 029, 031)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

import pytest

from supertrends.narrative.evidence import build_evidence
from supertrends.narrative.provider import (
    NarrativeDraft,
    NarrativeProviderError,
    TemplateProvider,
)
from supertrends.narrative.template import narrate
from supertrends.narrative.validate import validate_narrative
from supertrends.narrative.writer import write_narrative
from tests.unit.narrative.nar_support import Scored, cfg, many


def _doc(s: Scored) -> dict[str, Any]:
    return build_evidence(
        s.pick, snapshot=s.snapshot, results=s.results, config=cfg(), trade_date=s.as_of
    )


@pytest.fixture(scope="module")
def doc() -> dict[str, Any]:
    return _doc(many()[0])


def _good(doc: Mapping[str, Any]) -> str:
    """The first three sentences of the template: valid, with room for one more sentence."""
    parts = [p for p in re.split(r"(?<=[.!?])\s+", narrate(doc).text.strip()) if p]
    return " ".join(parts[:3])


def test_unit_numeric_guard_number_not_in_evidence_rejects(doc: dict[str, Any]) -> None:
    """TS-NAR-016."""
    text = _good(doc) + " It could reach 4321.5 soon."
    reasons = validate_narrative(text, doc)
    assert any(r.startswith("number:4321.5") for r in reasons)


def test_unit_numeric_guard_price_target_beyond_next_target_rejected(doc: dict[str, Any]) -> None:
    """TS-NAR-020."""
    target = doc["levels"]["next_target"]
    text = narrate(doc).text.replace(f"{target:.2f}", f"{target * 1.5:.2f}")
    assert any(r.startswith("number:") for r in validate_narrative(text, doc))


def test_unit_numeric_guard_number_words_and_digits_both_checked(doc: dict[str, Any]) -> None:
    """TS-NAR-019: a number word before a unit noun is checked like a digit."""
    base = "The Supertrend is up. The close is above the cloud. It is a pick."
    flip = doc["supertrend"]["bars_since_flip"]
    words = {3: "three", 7: "seven", 15: "fifteen", 5: "five"}
    ok = f"{base} It flipped {words.get(flip, 'twelve')} bars ago."
    bad = f"{base} It flipped nineteen bars ago."
    assert any(r == "number_word:nineteen" for r in validate_narrative(bad, doc))
    if flip in words:
        assert not any(r.startswith("number_word") for r in validate_narrative(ok, doc))


@pytest.mark.parametrize("phrase", ["guaranteed", "Guaranteed", "guarantees"])
def test_unit_banned_phrases_guaranteed_rejected(doc: dict[str, Any], phrase: str) -> None:
    """TS-NAR-021."""
    assert "banned:guaranteed" in validate_narrative(_good(doc) + f" {phrase}.", doc)


@pytest.mark.parametrize("phrase", ["It will rise", "WILL"])
def test_unit_banned_phrases_will_rejected(doc: dict[str, Any], phrase: str) -> None:
    assert "banned:will" in validate_narrative(_good(doc) + f" {phrase}.", doc)


def test_unit_banned_phrases_will_rejected_word_boundary_aware(doc: dict[str, Any]) -> None:
    """TS-NAR-022: will is rejected; willing and Williams are not false positives."""
    text = _good(doc) + " Williams is willing to wait."
    assert not any(r.startswith("banned:") for r in validate_narrative(text, doc))


@pytest.mark.parametrize(
    "phrase", ["can't lose", "can" + chr(0x2019) + "t lose", "cannot lose", "CAN'T LOSE"]
)
def test_unit_banned_phrases_cant_lose_variants_rejected(doc: dict[str, Any], phrase: str) -> None:
    """TS-NAR-023."""
    reasons = validate_narrative(_good(doc) + f" You {phrase}.", doc)
    assert "banned:cant_lose" in reasons


@pytest.mark.parametrize(
    "phrase",
    [
        "Size the position size at 2 percent.",
        "Buy call options.",
        "Use leverage.",
        "Try shorting it.",
    ],
)
def test_unit_banned_phrases_position_size_options_leverage_advice_rejected(
    doc: dict[str, Any], phrase: str
) -> None:
    """TS-NAR-024."""
    reasons = validate_narrative(_good(doc) + f" {phrase}", doc)
    assert any(r.startswith("banned:") for r in reasons)


def test_unit_narrative_length_check_two_sentences_rejected_six_rejected(
    doc: dict[str, Any],
) -> None:
    """TS-NAR-025."""
    two = " ".join(re.split(r"(?<=[.!?])\s+", _good(doc))[:2])
    assert "length:2" in validate_narrative(two, doc)
    six = " ".join(["The Supertrend is up."] * 6)
    assert "length:6" in validate_narrative(six, doc)
    three = " ".join(["The Supertrend is up."] * 3)
    assert not any(r.startswith("length") for r in validate_narrative(three, doc))
    long = " ".join(["The Supertrend is up and " + "x" * 400 + "."] * 3)
    assert "length:chars" in validate_narrative(long, doc)


def test_unit_narrative_output_rendered_as_plain_text_html_and_markdown_links_escaped(
    doc: dict[str, Any],
) -> None:
    """TS-NAR-034 (validation side): HTML, Markdown links, URLs and lists are rejected."""
    base = _good(doc)
    for bad in (
        "<script>alert(1)</script>",
        "[click](http://x.test)",
        "See http://evil.test now.",
        "**bold** text.",
    ):
        reasons = validate_narrative(base + " " + bad, doc)
        assert any(r.startswith("plain:") for r in reasons), bad
    assert any(r.startswith("plain:") for r in validate_narrative("- one\n- two\n- three", doc))


def test_unit_narrative_template_output_passes_whole_validation_chain() -> None:
    for s in many():
        d = _doc(s)
        assert validate_narrative(narrate(d).text, d) == [], d["ticker"]


class Scripted:
    """A provider that returns or raises its scripted steps in order."""

    name = "openai_compatible"

    def __init__(self, *steps: str | Exception) -> None:
        self.steps = list(steps)
        self.temperatures: list[float] = []

    def generate(
        self, evidence: Mapping[str, Any], *, temperature: float, timeout_s: float
    ) -> NarrativeDraft:
        self.temperatures.append(temperature)
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return NarrativeDraft(step, "stoke-1", 400, 80, "v1", 12.0)

    def status(self) -> Any:
        raise NotImplementedError


def test_it_narrative_llm_rejected_first_accepted_on_retry_source_llm(doc: dict[str, Any]) -> None:
    """TS-NAR-028."""
    p = Scripted(_good(doc) + " It will go up.", _good(doc))
    out = write_narrative(doc, p)  # type: ignore[arg-type]
    assert (out.source, out.attempts, out.model, out.prompt_version) == ("llm", 2, "stoke-1", "v1")
    assert p.temperatures == [0.3, 0.0]
    assert out.rejection_reasons == ("banned:will",)
    assert out.outcomes == (("llm", "rejected"), ("llm", "accepted"))


def test_it_narrative_llm_rejected_twice_source_template_model_recorded(
    doc: dict[str, Any],
) -> None:
    """TS-NAR-029."""
    bad = _good(doc) + " Guaranteed."
    out = write_narrative(doc, Scripted(bad, bad))  # type: ignore[arg-type]
    assert out.source == "template"
    assert out.text == narrate(doc).text
    assert out.model == "stoke-1"
    assert out.attempts == 2
    assert out.prompt_version == "template-v1"
    assert out.outcomes == (("llm", "rejected"), ("llm", "rejected"), ("template", "fallback"))


def test_it_narrative_llm_timeout_8s_retry_once_temperature_0_then_template(
    doc: dict[str, Any],
) -> None:
    """TS-NAR-026."""
    err = NarrativeProviderError("timeout", "no answer in 8s")
    p = Scripted(err, err)
    out = write_narrative(doc, p)  # type: ignore[arg-type]
    assert p.temperatures == [0.3, 0.0]
    assert out.source == "template"
    assert out.outcomes == (("llm", "timeout"), ("llm", "timeout"), ("template", "fallback"))


def test_it_narrative_llm_endpoint_error_500_falls_back_to_template_run_publishes(
    doc: dict[str, Any],
) -> None:
    """TS-NAR-027 (writer side): errors, including unexpected exceptions, never propagate."""
    for first in (NarrativeProviderError("error", "HTTP 500"), RuntimeError("boom")):
        out = write_narrative(doc, Scripted(first, NarrativeProviderError("error", "x")))  # type: ignore[arg-type]
        assert out.source == "template"
        assert out.text == narrate(doc).text
        assert out.outcomes[-1] == ("template", "fallback")
        assert out.outcomes[0] == ("llm", "error")


def test_unit_narrative_prompt_error_skips_retry_and_falls_back(doc: dict[str, Any]) -> None:
    p = Scripted(NarrativeProviderError("prompt", "over budget"))
    out = write_narrative(doc, p)  # type: ignore[arg-type]
    assert len(p.temperatures) == 1
    assert out.source == "template"


def test_it_narrative_metrics_count_accepted_rejected_fallback(doc: dict[str, Any]) -> None:
    """TS-NAR-031 (writer side): outcomes are the (source, result) metric increments."""
    ok = write_narrative(doc, Scripted(_good(doc)))  # type: ignore[arg-type]
    assert ok.outcomes == (("llm", "accepted"),)
    tpl = write_narrative(doc, TemplateProvider())
    assert (tpl.source, tpl.outcomes) == ("template", (("template", "accepted"),))


def test_unit_narrative_llm_text_whitespace_is_normalised(doc: dict[str, Any]) -> None:
    text = _good(doc).replace(". ", ".\n\n  ")
    out = write_narrative(doc, Scripted(text))  # type: ignore[arg-type]
    assert out.source == "llm"
    assert "\n" not in out.text
