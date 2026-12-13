# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""The chat call, JSON parsing and text guard shared by the three reviews (ADR-138).

`ReviewClient.complete` posts to `{base_url}/chat/completions` (the same OpenAI-compatible
gateway as narratives, base URL from settings only) and returns the raw completion. Every
transport, HTTP or shape problem raises `ReviewError`. `parse_object` reads one JSON object out
of a completion (code fences tolerated). `check_text` runs the narrative guard on each string a
review shows: plain text, banned phrases, and the numeric guard against the input digest.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass
from importlib import resources
from typing import Any, Literal

import httpx

from supertrends.narrative.prompt import NO_THINKING
from supertrends.narrative.template import count_sentences
from supertrends.narrative.validate import guard_problems
from supertrends.settings import Settings

__all__ = [
    "PROMPT_VERSION",
    "Completion",
    "ReviewClient",
    "ReviewError",
    "check_text",
    "load_prompt",
    "parse_object",
    "review_client",
]

PROMPT_VERSION = "review-v1"
COMPLETION_TOKEN_CAP = 400
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$")


class ReviewError(RuntimeError):
    """The model could not produce a usable review. `kind` is `timeout`, `error` or `shape`."""

    def __init__(self, kind: Literal["timeout", "error", "shape"], detail: str) -> None:
        super().__init__(f"{kind}: {detail}")
        self.kind = kind
        self.detail = detail


@dataclass(frozen=True)
class Completion:
    """Untrusted model text plus what produced it."""

    text: str
    model: str
    tokens_in: int | None
    tokens_out: int | None
    latency_ms: float


def load_prompt(kind: Literal["pick", "run", "scoring"]) -> str:
    """The system prompt of one review kind (`prompts/v1.<kind>.txt`)."""
    path = resources.files("supertrends.review").joinpath("prompts", f"v1.{kind}.txt")
    return path.read_text(encoding="utf-8").strip()


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


class ReviewClient:
    """Chat completions against the OpenAI-compatible gateway used for narratives."""

    def __init__(  # noqa: PLR0913 (keyword-only gateway options)
        self,
        *,
        base_url: str,
        model: str,
        api_key: str = "",
        timeout_s: float = 8.0,
        disable_thinking: bool = False,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._url = f"{base_url.rstrip('/')}/chat/completions"
        self.model = model
        self._disable_thinking = disable_thinking
        self._api_key = api_key
        self._timeout_s = timeout_s
        self._transport = transport

    def __repr__(self) -> str:
        return f"ReviewClient(url={self._url!r}, model={self.model!r})"

    def complete(self, system: str, user: str, *, temperature: float) -> Completion:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_tokens": COMPLETION_TOKEN_CAP,
            "temperature": temperature,
        }
        if self._disable_thinking:
            body["chat_template_kwargs"] = dict(NO_THINKING)
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        started = time.perf_counter()
        try:
            with httpx.Client(transport=self._transport, timeout=self._timeout_s) as client:
                response = client.post(self._url, json=body, headers=headers)
        except httpx.TimeoutException as exc:
            raise ReviewError("timeout", f"no answer in {self._timeout_s:g}s") from exc
        except httpx.HTTPError as exc:
            raise ReviewError("error", type(exc).__name__) from exc
        latency_ms = (time.perf_counter() - started) * 1000.0
        if response.status_code != 200:
            raise ReviewError("error", f"HTTP {response.status_code}")
        try:
            payload = response.json()
            text = payload["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ReviewError("error", "unexpected response shape") from exc
        if not isinstance(text, str) or not text.strip():
            raise ReviewError("error", "empty completion")
        usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
        model = payload.get("model")
        return Completion(
            text=text.strip(),
            model=model if isinstance(model, str) and model else self.model,
            tokens_in=_int(usage.get("prompt_tokens")),
            tokens_out=_int(usage.get("completion_tokens")),
            latency_ms=latency_ms,
        )


def parse_object(text: str) -> dict[str, Any]:
    """The one JSON object in a completion. Raises `ReviewError("shape")` otherwise."""
    cleaned = _FENCE.sub("", text.strip())
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        raise ReviewError("shape", "no JSON object")
    try:
        value = json.loads(cleaned[start : end + 1])
    except ValueError as exc:
        raise ReviewError("shape", "invalid JSON") from exc
    if not isinstance(value, dict):
        raise ReviewError("shape", "not an object")
    return value


def check_text(
    value: Any,
    digest: Mapping[str, Any],
    *,
    field: str,
    max_chars: int,
    max_sentences: int,
) -> list[str]:
    """Problems with one shown string: type, length, sentences, and the narrative guard."""
    if not isinstance(value, str) or not value.strip():
        return [f"{field}:missing"]
    text = " ".join(value.split())
    problems = [f"{field}:{p}" for p in guard_problems(text, digest)]
    if len(text) > max_chars:
        problems.append(f"{field}:length:chars")
    if count_sentences(text) > max_sentences:
        problems.append(f"{field}:length:sentences")
    return problems


def review_client(
    settings: Settings, *, transport: httpx.BaseTransport | None = None
) -> ReviewClient | None:
    """The review client, or None when reviews are off or narratives use templates."""
    if not settings.model_review or settings.narrative_provider != "openai_compatible":
        return None
    return ReviewClient(
        base_url=settings.llm_base_url,
        model=settings.llm_model,
        api_key=settings.llm_api_key.get_secret_value(),
        timeout_s=settings.llm_timeout_seconds,
        disable_thinking=settings.llm_disable_thinking,
        transport=transport,
    )
