# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Versioned narrative prompts and the compact evidence rendering (S5-T01; NFR-012; ADR-090).

The system prompt and the user-prompt template live in `prompts/<version>.system.txt` and
`prompts/<version>.user.txt`; `PROMPT_VERSION` names the pair and is stored with every narrative.
The user prompt is a compact rendering of the evidence document only: numbers, enumerated labels
and the deterministic reason strings the engine wrote. Nothing a data provider supplied other than
the ticker symbol reaches the model (prompt injection control, TEST_PLAN section 8), and the
ticker is checked against a strict pattern first.

Budget (NFR-012): at most `PROMPT_TOKEN_BUDGET` prompt tokens, counted conservatively as
`ceil(characters / CHARS_PER_TOKEN)` plus a per-message overhead, with no tokenizer dependency.
When the rendering is over budget, lower-ranked factor reasons are dropped until it fits; if it
still does not fit, `PromptOverBudget` is raised and the caller falls back to the template.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from importlib import resources
from typing import Any

from supertrends.narrative.template import FACTOR_LABELS

__all__ = [
    "COMPLETION_TOKEN_CAP",
    "NO_THINKING",
    "PROMPT_TOKEN_BUDGET",
    "PROMPT_VERSION",
    "PromptError",
    "PromptMessages",
    "PromptOverBudget",
    "build_messages",
    "estimate_tokens",
    "load_prompt",
    "render_evidence",
]

PROMPT_VERSION = "v1"
PROMPT_TOKEN_BUDGET = 900
COMPLETION_TOKEN_CAP = 220
# Request field that turns hidden reasoning off on Qwen3-style chat templates (vLLM, via LiteLLM).
# Without it a reasoning model can spend the whole completion cap thinking and return no text.
NO_THINKING: dict[str, Any] = {"enable_thinking": False}
CHARS_PER_TOKEN = 3.0
MESSAGE_OVERHEAD_TOKENS = 4
REASON_STEPS = (3, 2, 1, 0)
_TICKER = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,11}$")
_LABEL = re.compile(r"^[A-Za-z0-9_/, ]{1,32}$")
_FLAG = re.compile(r"^[a-z_]{1,40}$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_STATE = {1: "up", -1: "down", 0: "flat"}
_CLOUD = {1: "above", 0: "inside", -1: "below"}
_STACK = {1: "bullish", 0: "neutral", -1: "bearish"}


class PromptError(ValueError):
    """The evidence cannot be rendered safely."""


class PromptOverBudget(PromptError):  # noqa: N818 (reads as a condition, like CapabilityNotSupported)
    """The rendered prompt exceeds the token budget even with every reason dropped."""


@dataclass(frozen=True)
class PromptMessages:
    """The chat messages for one narrative and their estimated token count."""

    system: str
    user: str
    version: str
    tokens: int

    def as_chat(self) -> list[dict[str, str]]:
        return [{"role": "system", "content": self.system}, {"role": "user", "content": self.user}]


def load_prompt(kind: str, version: str = PROMPT_VERSION) -> str:
    """Read `prompts/<version>.<kind>.txt` (kind is `system` or `user`)."""
    if kind not in ("system", "user") or not re.fullmatch(r"v\d+", version):
        msg = f"unknown prompt {version}.{kind}"
        raise PromptError(msg)
    path = resources.files("supertrends.narrative").joinpath("prompts", f"{version}.{kind}.txt")
    return path.read_text(encoding="utf-8").strip()


def estimate_tokens(*texts: str) -> int:
    """A conservative token estimate: characters / 3 per message plus a fixed overhead."""
    return sum(math.ceil(len(t) / CHARS_PER_TOKEN) + MESSAGE_OVERHEAD_TOKENS for t in texts)


def _label(value: Any, field: str) -> str:
    if not isinstance(value, str) or not _LABEL.fullmatch(value):
        msg = f"evidence {field} is not a plain label"
        raise PromptError(msg)
    return value


def _num(value: Any, fmt: str) -> str:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return "n/a"
    return format(float(value), fmt)


def _factor_line(factor: Mapping[str, Any], reasons: int) -> str:
    label = FACTOR_LABELS[factor["id"]]
    head = f"{label} ({_num(factor['contribution'], '+.1f')} points)"
    kept = [r for r in factor.get("reasons", [])[:reasons] if isinstance(r, str)]
    return f"{head}: {'; '.join(kept)}" if kept else head


def render_evidence(evidence: Mapping[str, Any], *, reasons: int = REASON_STEPS[0]) -> str:
    """The compact rendering of one evidence document, keeping `reasons` reasons per factor."""
    ticker = evidence.get("ticker")
    day = evidence.get("date")
    if not isinstance(ticker, str) or not _TICKER.fullmatch(ticker):
        msg = "evidence ticker is not a plain symbol"
        raise PromptError(msg)
    if not isinstance(day, str) or not _DATE.fullmatch(day):
        msg = "evidence date is not an ISO date"
        raise PromptError(msg)
    side = evidence.get("side")
    if side not in ("buy", "sell"):
        msg = "evidence side is not buy or sell"
        raise PromptError(msg)
    direction = 1 if side == "buy" else -1
    st = evidence["supertrend"]
    rip = evidence["ripster"]
    inv = evidence["invalidation"]
    levels = evidence["levels"]
    flipped = st.get("bars_since_flip")
    flags = [f for f in evidence.get("flags", []) if isinstance(f, str) and _FLAG.fullmatch(f)]
    scored = sorted(
        (f for f in evidence["factors"] if f["weight"] > 0 and f["id"] in FACTOR_LABELS),
        key=lambda f: -direction * f["contribution"],
    )
    supporting = [f for f in scored if direction * f["contribution"] > 0][:2]
    opposing = scored[-1] if scored and direction * scored[-1]["contribution"] < 0 else None
    lines = [
        f"{ticker} {day} side {side} ({'bullish' if side == 'buy' else 'bearish'} label)",
        f"display score {_num(evidence['display_score'], '.1f')}, band "
        f"{_label(evidence['band'], 'band')}, confidence {_num(evidence['confidence'], '.1f')}, "
        f"regime {_label(evidence.get('regime') or 'unknown', 'regime')}",
        f"daily Supertrend {_STATE.get(st.get('dir_d'), 'n/a')}"
        + ("" if flipped is None else f", flipped {int(flipped)} bars ago")
        + f", weekly {_STATE.get(st.get('dir_w'), 'n/a')}, line {_num(st.get('line'), '.2f')}",
        f"close {_CLOUD.get(rip.get('bias'), 'n/a')} the {_label(evidence['cloud_label'], 'cloud')}"
        f" EMA cloud, cloud stack {_STACK.get(rip.get('stack'), 'n/a')}",
        f"invalidation: {_num(inv.get('level'), '.2f')} on a {inv['rule']}"
        if inv.get("level") is not None
        else "invalidation: not available",
        f"next level (next_target): {_num(levels.get('next_target'), '.2f')}"
        if levels.get("next_target") is not None
        else "next level: none",
        f"flags: {', '.join(flags) if flags else 'none'}",
        "contributions: "
        + ", ".join(f"{f['id']} {_num(f['contribution'], '+.1f')}" for f in scored),
    ]
    if supporting:
        lines.append("largest in direction:")
        lines.extend(f"- {_factor_line(f, reasons)}" for f in supporting)
    if opposing is not None:
        lines.append(f"argues against: {_factor_line(opposing, reasons)}")
    return "\n".join(lines)


def build_messages(evidence: Mapping[str, Any], version: str = PROMPT_VERSION) -> PromptMessages:
    """The chat messages for one narrative, within the prompt token budget (NFR-012)."""
    system = load_prompt("system", version)
    template = load_prompt("user", version)
    for reasons in REASON_STEPS:
        user = template.replace("{evidence}", render_evidence(evidence, reasons=reasons))
        tokens = estimate_tokens(system, user)
        if tokens <= PROMPT_TOKEN_BUDGET:
            return PromptMessages(system=system, user=user, version=version, tokens=tokens)
    msg = f"prompt is {tokens} tokens, over the {PROMPT_TOKEN_BUDGET} budget"
    raise PromptOverBudget(msg)
