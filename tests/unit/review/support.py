# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Stub gateway and fixture evidence for the advisory review tests (ADR-138)."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from typing import Any

import httpx

from supertrends.review.core import ReviewClient
from tests.unit.narrative.test_prompt_provider import _docs


def evidence(i: int = 0) -> dict[str, Any]:
    """A real evidence document built from the narrative fixtures."""
    return _docs()[i]


class Gateway:
    """An OpenAI-compatible stub that answers with the queued texts, then repeats the last."""

    def __init__(self, answers: Iterable[str | dict[str, Any] | int | Exception]) -> None:
        self.answers = list(answers)
        self.requests: list[dict[str, Any]] = []
        self.headers: list[httpx.Headers] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(json.loads(request.content))
        self.headers.append(request.headers)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, int):
            return httpx.Response(answer, json={})
        text = answer if isinstance(answer, str) else json.dumps(answer)
        return httpx.Response(
            200,
            json={
                "model": "qwen-test",
                "choices": [{"message": {"role": "assistant", "content": text}}],
                "usage": {"prompt_tokens": 300, "completion_tokens": 60},
            },
        )

    def client(self, api_key: str = "") -> ReviewClient:
        return ReviewClient(
            base_url="http://llm.test/v1/",
            model="qwen-test",
            api_key=api_key,
            transport=httpx.MockTransport(self.handler),
        )


def gateway(*answers: str | dict[str, Any] | int | Exception) -> Gateway:
    return Gateway(answers)


PICK_OK: dict[str, Any] = {
    "stance": "mixed",
    "summary": "The trend reading supports the label while order flow is only estimated.",
    "concerns": ["Order flow is estimated, not measured."],
}
RUN_OK: dict[str, Any] = {
    "summary": "The run has one bullish label in a ranging market.",
    "concerns": [],
}

Answer = Callable[[], dict[str, Any]]
