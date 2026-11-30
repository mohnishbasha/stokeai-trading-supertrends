# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Write one narrative: attempt, validate, retry once, fall back to the template (S5-T02).

Attempt 1 runs at temperature 0.3 and attempt 2 at 0.0. A draft that fails `validate_narrative`,
a timeout, an endpoint error or a prompt that cannot be built counts as a failed attempt; a
prompt error is deterministic, so it skips the retry. After two failed attempts the deterministic
template narrative is stored (`source: template`, the attempted model name kept). Nothing in the
LLM path raises into the run (ARCHITECTURE 4.1, 7.8), and nothing here touches scoring, ranking
or selection.

`outcomes` lists the `(source, result)` pairs that feed `supertrends_narrative_total`:
`llm` with accepted, rejected, timeout or error per attempt, and `template` with `accepted`
(template provider) or `fallback`.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from supertrends.narrative.provider import (
    TEMPLATE_PROMPT_VERSION,
    NarrativeDraft,
    NarrativeProvider,
    NarrativeProviderError,
)
from supertrends.narrative.template import narrate
from supertrends.narrative.validate import validate_narrative

__all__ = ["ATTEMPT_TEMPERATURES", "WrittenNarrative", "write_narrative"]

log = logging.getLogger(__name__)
ATTEMPT_TEMPERATURES = (0.3, 0.0)
DEFAULT_TIMEOUT_S = 8.0


@dataclass(frozen=True)
class WrittenNarrative:
    """The narrative to store and what it took to get it."""

    text: str
    source: str
    model: str | None
    prompt_version: str
    tokens_in: int | None
    tokens_out: int | None
    attempts: int
    rejection_reasons: tuple[str, ...]
    outcomes: tuple[tuple[str, str], ...]
    latency_ms: float = 0.0


def _template(  # noqa: PLR0913
    evidence: Mapping[str, Any],
    *,
    attempts: int,
    reasons: list[str],
    outcomes: list[tuple[str, str]],
    last: NarrativeDraft | None,
    latency_ms: float,
    result: str,
) -> WrittenNarrative:
    text = narrate(evidence).text
    return WrittenNarrative(
        text=text,
        source="template",
        model=last.model if last else None,
        prompt_version=TEMPLATE_PROMPT_VERSION,
        tokens_in=last.tokens_in if last else None,
        tokens_out=last.tokens_out if last else None,
        attempts=attempts,
        rejection_reasons=tuple(reasons),
        outcomes=(*outcomes, ("template", result)),
        latency_ms=latency_ms,
    )


def write_narrative(
    evidence: Mapping[str, Any],
    provider: NarrativeProvider,
    *,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> WrittenNarrative:
    """Produce the narrative of one evidence document. Never raises for LLM problems."""
    reasons: list[str] = []
    outcomes: list[tuple[str, str]] = []
    last: NarrativeDraft | None = None
    latency = 0.0
    attempts = 0
    if provider.name == "template":
        return _template(
            evidence, attempts=1, reasons=[], outcomes=[], last=None, latency_ms=0.0,
            result="accepted",
        )  # fmt: skip
    for temperature in ATTEMPT_TEMPERATURES:
        attempts += 1
        try:
            draft = provider.generate(evidence, temperature=temperature, timeout_s=timeout_s)
        except NarrativeProviderError as exc:
            result = "timeout" if exc.kind == "timeout" else "error"
            outcomes.append(("llm", result))
            reasons.append(f"{result}:{exc.detail}"[:120])
            log.warning("narrative_attempt_failed", extra={"attempt": attempts, "kind": exc.kind})
            if exc.kind == "prompt":
                break
            continue
        except Exception as exc:
            outcomes.append(("llm", "error"))
            reasons.append(f"error:{type(exc).__name__}")
            log.warning(
                "narrative_attempt_failed", extra={"attempt": attempts, "kind": "unexpected"}
            )
            continue
        last = draft
        latency += draft.latency_ms
        text = " ".join(draft.text.split())
        problems = validate_narrative(text, evidence)
        if not problems:
            outcomes.append(("llm", "accepted"))
            return WrittenNarrative(
                text=text,
                source="llm",
                model=draft.model,
                prompt_version=draft.prompt_version,
                tokens_in=draft.tokens_in,
                tokens_out=draft.tokens_out,
                attempts=attempts,
                rejection_reasons=tuple(reasons),
                outcomes=tuple(outcomes),
                latency_ms=latency,
            )
        outcomes.append(("llm", "rejected"))
        reasons.extend(problems)
        log.warning(
            "narrative_rejected", extra={"attempt": attempts, "rejection_reason": problems[0]}
        )
    return _template(
        evidence, attempts=attempts, reasons=reasons, outcomes=outcomes, last=last,
        latency_ms=latency, result="fallback",
    )  # fmt: skip
