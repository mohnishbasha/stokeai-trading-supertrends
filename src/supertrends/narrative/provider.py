# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Narrative providers (ARCHITECTURE 7.8; S5-T01; ADR-090).

`NarrativeProvider.generate` turns an evidence document into a draft. Two implementations:

- `TemplateProvider`: the deterministic template (S3-T08), no I/O.
- `OpenAICompatibleProvider`: `POST {base_url}/chat/completions` through httpx, with the versioned
  prompt from `prompt.py`, `max_tokens = 220`, optional bearer key. The base URL comes only from
  settings (never from request input). Every transport, HTTP or shape problem raises
  `NarrativeProviderError`; the writer (S5-T02) turns it into the template fallback.

A draft is untrusted text. Nothing here touches scoring, ranking or selection.
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal, Protocol, runtime_checkable

import httpx

from supertrends.data.providers.base import ProviderStatus
from supertrends.narrative.prompt import (
    COMPLETION_TOKEN_CAP,
    NO_THINKING,
    PROMPT_VERSION,
    PromptError,
    build_messages,
)
from supertrends.narrative.template import narrate
from supertrends.settings import Settings

__all__ = [
    "TEMPLATE_PROMPT_VERSION",
    "NarrativeDraft",
    "NarrativeProvider",
    "NarrativeProviderError",
    "OpenAICompatibleProvider",
    "TemplateProvider",
    "narrative_provider",
]

TEMPLATE_PROMPT_VERSION = "template-v1"


class NarrativeProviderError(RuntimeError):
    """A provider could not produce a draft. `kind` is `timeout`, `error` or `prompt`."""

    def __init__(self, kind: Literal["timeout", "error", "prompt"], detail: str) -> None:
        super().__init__(f"{kind}: {detail}")
        self.kind = kind
        self.detail = detail


@dataclass(frozen=True)
class NarrativeDraft:
    """Untrusted generated text plus what produced it."""

    text: str
    model: str | None
    tokens_in: int | None
    tokens_out: int | None
    prompt_version: str
    latency_ms: float = 0.0


@runtime_checkable
class NarrativeProvider(Protocol):
    """Produces a narrative draft from one evidence document."""

    name: Literal["template", "openai_compatible"]

    def generate(
        self, evidence: Mapping[str, Any], *, temperature: float, timeout_s: float
    ) -> NarrativeDraft: ...

    def status(self) -> ProviderStatus: ...


class TemplateProvider:
    """The deterministic template narrative as a provider."""

    name: Literal["template", "openai_compatible"] = "template"

    def generate(
        self, evidence: Mapping[str, Any], *, temperature: float, timeout_s: float
    ) -> NarrativeDraft:
        result = narrate(evidence)
        return NarrativeDraft(
            text=result.text,
            model=None,
            tokens_in=None,
            tokens_out=None,
            prompt_version=TEMPLATE_PROMPT_VERSION,
        )

    def status(self) -> ProviderStatus:
        return ProviderStatus(name="template", health="ok", detail=None)


class OpenAICompatibleProvider:
    """Chat completions against an OpenAI-compatible endpoint (vLLM behind the Stoke gateway)."""

    name: Literal["template", "openai_compatible"] = "openai_compatible"

    def __init__(  # noqa: PLR0913 (keyword-only gateway options)
        self,
        *,
        base_url: str,
        model: str,
        api_key: str = "",
        prompt_version: str = PROMPT_VERSION,
        disable_thinking: bool = False,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._url = f"{base_url.rstrip('/')}/chat/completions"
        self._model = model
        self._disable_thinking = disable_thinking
        self._api_key = api_key
        self._prompt_version = prompt_version
        self._transport = transport

    def __repr__(self) -> str:
        return f"OpenAICompatibleProvider(url={self._url!r}, model={self._model!r})"

    def request_body(self, evidence: Mapping[str, Any], temperature: float) -> dict[str, Any]:
        """The JSON body of the request (prompt over budget raises `NarrativeProviderError`)."""
        try:
            messages = build_messages(evidence, self._prompt_version)
        except PromptError as exc:
            raise NarrativeProviderError("prompt", str(exc)) from exc
        body: dict[str, Any] = {
            "model": self._model,
            "messages": messages.as_chat(),
            "max_tokens": COMPLETION_TOKEN_CAP,
            "temperature": temperature,
        }
        if self._disable_thinking:
            body["chat_template_kwargs"] = dict(NO_THINKING)
        return body

    def generate(
        self, evidence: Mapping[str, Any], *, temperature: float, timeout_s: float
    ) -> NarrativeDraft:
        body = self.request_body(evidence, temperature)
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        started = time.perf_counter()
        try:
            with httpx.Client(transport=self._transport, timeout=timeout_s) as client:
                response = client.post(self._url, json=body, headers=headers)
        except httpx.TimeoutException as exc:
            raise NarrativeProviderError("timeout", f"no answer in {timeout_s:g}s") from exc
        except httpx.HTTPError as exc:
            raise NarrativeProviderError("error", type(exc).__name__) from exc
        latency_ms = (time.perf_counter() - started) * 1000.0
        if response.status_code != 200:
            raise NarrativeProviderError("error", f"HTTP {response.status_code}")
        return self._parse(response, latency_ms)

    def _parse(self, response: httpx.Response, latency_ms: float) -> NarrativeDraft:
        try:
            payload = response.json()
            text = payload["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise NarrativeProviderError("error", "unexpected response shape") from exc
        if not isinstance(text, str) or not text.strip():
            raise NarrativeProviderError("error", "empty completion")
        usage = payload.get("usage") if isinstance(payload, dict) else None
        usage = usage if isinstance(usage, dict) else {}
        model = payload.get("model")
        return NarrativeDraft(
            text=text.strip(),
            model=model if isinstance(model, str) and model else self._model,
            tokens_in=_int(usage.get("prompt_tokens")),
            tokens_out=_int(usage.get("completion_tokens")),
            prompt_version=self._prompt_version,
            latency_ms=latency_ms,
        )

    def status(self) -> ProviderStatus:
        return ProviderStatus(name="openai_compatible", health="ok", detail=None)


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def narrative_provider(
    settings: Settings, *, transport: httpx.BaseTransport | None = None
) -> NarrativeProvider:
    """The provider named by `SUPERTRENDS_NARRATIVE_PROVIDER` (base URL from settings only)."""
    if settings.narrative_provider == "openai_compatible":
        return OpenAICompatibleProvider(
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            api_key=settings.llm_api_key.get_secret_value(),
            disable_thinking=settings.llm_disable_thinking,
            transport=transport,
        )
    return TemplateProvider()
