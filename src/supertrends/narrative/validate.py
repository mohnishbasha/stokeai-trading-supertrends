# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""The validation chain for an LLM narrative draft (S5-T02; PRD 7.17; TEST_PLAN section 8).

`validate_narrative(text, evidence)` returns the rejection reasons, empty when the draft is
acceptable. Checks, in order: plain text (no HTML, Markdown, links or lists), 3 to 5 sentences and
at most 1200 characters, banned phrases (word-boundary aware), the numeric guard (every number
matches the evidence within rounding, which also rejects a price target beyond `next_target`),
and number words before a unit noun ("three bars") checked like digits.

Reasons are short stable codes stored in `narratives.rejection_reasons`: `plain:<kind>`,
`length:<n>` or `length:chars`, `banned:<name>`, `number:<value>`, `number_word:<word>`.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from supertrends.narrative.guard import check_numbers, evidence_numbers
from supertrends.narrative.template import count_sentences

__all__ = [
    "BANNED_PHRASES",
    "MAX_CHARS",
    "MAX_SENTENCES",
    "MIN_SENTENCES",
    "guard_problems",
    "validate_narrative",
]

MIN_SENTENCES = 3
MAX_SENTENCES = 5
MAX_CHARS = 1200
_APOS = r"['\u2019\u2018\u02bc`]"
BANNED_PHRASES: Mapping[str, re.Pattern[str]] = {
    "guaranteed": re.compile(r"\bguarantee[ds]?\b", re.IGNORECASE),
    "will": re.compile(r"\bwill\b", re.IGNORECASE),
    "cant_lose": re.compile(rf"\b(?:can{_APOS}?t|cannot|can\s+not)\s+lose\b", re.IGNORECASE),
    "position_size": re.compile(r"\bposition[\s-]+siz(?:e|es|ed|ing)\b", re.IGNORECASE),
    "options": re.compile(r"\boptions?\b", re.IGNORECASE),
    "leverage": re.compile(r"\bleverag(?:e|ed|es|ing)\b", re.IGNORECASE),
    "shorting": re.compile(r"\bshort(?:ing|[\s-]+sell(?:ing)?)\b", re.IGNORECASE),
}
_PLAIN: Mapping[str, re.Pattern[str]] = {
    "html": re.compile(r"<\s*/?\s*[a-zA-Z!][^>]*>"),
    "link": re.compile(r"\[[^\]]*\]\([^)]*\)"),
    "url": re.compile(r"(?:https?://|www\.)", re.IGNORECASE),
    "markdown": re.compile(r"(?:\*\*|__|`|^\s*#{1,6}\s)", re.MULTILINE),
    "list": re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+\S", re.MULTILINE),
}
_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
    "eighty": 80, "ninety": 90, "hundred": 100,
}  # fmt: skip
_NUMBER_WORD = re.compile(
    rf"\b({'|'.join(_WORDS)})\s+(?:bars?|sessions?|days?|weeks?|points?|percent|ATRs?)\b",
    re.IGNORECASE,
)


def guard_problems(text: str, evidence: Mapping[str, Any]) -> list[str]:
    """Plain-text, banned-phrase and numeric checks without the length rules (model reviews)."""
    reasons = [f"plain:{kind}" for kind, pattern in _PLAIN.items() if pattern.search(text)]
    reasons.extend(_content_problems(text, evidence))
    return reasons


def validate_narrative(text: str, evidence: Mapping[str, Any]) -> list[str]:
    """The rejection reasons for `text` against `evidence`; an empty list means accepted."""
    reasons = [f"plain:{kind}" for kind, pattern in _PLAIN.items() if pattern.search(text)]
    sentences = count_sentences(text)
    if not MIN_SENTENCES <= sentences <= MAX_SENTENCES:
        reasons.append(f"length:{sentences}")
    if len(text) > MAX_CHARS:
        reasons.append("length:chars")
    reasons.extend(_content_problems(text, evidence))
    return reasons


def _content_problems(text: str, evidence: Mapping[str, Any]) -> list[str]:
    reasons: list[str] = []
    reasons.extend(
        f"banned:{name}" for name, pattern in BANNED_PHRASES.items() if pattern.search(text)
    )
    result = check_numbers(text, evidence)
    reasons.extend(f"number:{value:g}" for value in result.unmatched)
    pool = evidence_numbers(evidence)
    for match in _NUMBER_WORD.finditer(text):
        word = match.group(1).lower()
        if _WORDS[word] not in pool:
            reasons.append(f"number_word:{word}")
    return reasons
