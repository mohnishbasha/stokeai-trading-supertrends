# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""A local OpenAI-compatible LLM mock for demo mode and development (S9; GD-020, GD-026).

`supertrends llm-mock` serves `POST /v1/chat/completions` (and `GET /readyz` for the container
health check) with the standard library HTTP server. It never calls out. The answer is built only
from the compact evidence rendering in the user prompt (`prompt.render_evidence`): the ticker,
side, display score, daily Supertrend state and line, and the cloud position, so every number it
writes is a number the evidence holds and the draft passes `validate_narrative`.

A ticker listed in `fail` gets HTTP 500 on every attempt, so the writer falls back to the
template narrative with no model named: the demo matrix needs one LLM narrative and one forced
fallback in the latest run (ARCHITECTURE section 10, Demo mode).

Nothing here touches scoring, ranking or selection; the text is untrusted like any LLM draft.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, ClassVar

__all__ = ["MOCK_MODEL", "answer", "make_server", "ticker_of"]

MOCK_MODEL = "supertrends-llm-mock"
_HEAD = re.compile(
    r"^(?P<ticker>[A-Z0-9][A-Z0-9.\-]{0,11}) \d{4}-\d{2}-\d{2} side (?P<side>buy|sell)"
)
_SCORE = re.compile(r"display score (?P<score>-?\d+(?:\.\d+)?)")
_TREND = re.compile(r"daily Supertrend (?P<dir>up|down|flat|n/a)")
_LINE = re.compile(r", line (?P<line>-?\d+(?:\.\d+)?)")
_CLOUD = re.compile(r"close (?P<cloud>above|inside|below|n/a) the ")
_MAX_BODY = 64 * 1024


def _user_prompt(request: dict[str, Any]) -> str:
    messages = request.get("messages")
    if not isinstance(messages, list):
        return ""
    users = [m.get("content") for m in messages if isinstance(m, dict) and m.get("role") == "user"]
    return users[-1] if users and isinstance(users[-1], str) else ""


def ticker_of(prompt: str) -> str | None:
    """The ticker named on the evidence head line of a user prompt, or None."""
    for line in prompt.splitlines():
        match = _HEAD.match(line.strip())
        if match:
            return match.group("ticker")
    return None


def answer(prompt: str) -> str | None:
    """A 3-sentence narrative from the rendered evidence, or None when the prompt is not one."""
    head = next((m for m in map(_HEAD.match, prompt.splitlines()) if m), None)
    score = _SCORE.search(prompt)
    if head is None or score is None:
        return None
    ticker, side = head.group("ticker"), head.group("side")
    label = "bullish" if side == "buy" else "bearish"
    trend = _TREND.search(prompt)
    cloud = _CLOUD.search(prompt)
    line = _LINE.search(prompt)
    state = trend.group("dir") if trend and trend.group("dir") != "n/a" else "unclear"
    where = cloud.group("cloud") if cloud and cloud.group("cloud") != "n/a" else "near"
    sentences = [
        f"{ticker} carries a {label} label with a display score of {score.group('score')}.",
        f"The daily Supertrend reads {state} and the close sits {where} the EMA cloud.",
        f"The setup is invalidated by a daily close through the Supertrend line at "
        f"{line.group('line')}."
        if line
        else "The setup is invalidated by a daily close through the Supertrend line.",
    ]
    return " ".join(sentences)


class _Handler(BaseHTTPRequestHandler):
    fail: ClassVar[frozenset[str]] = frozenset()
    server_version = "supertrends-llm-mock"

    def _send(self, status: int, body: dict[str, Any]) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if self.path in ("/readyz", "/healthz"):
            self._send(200, {"status": "ok"})
        elif self.path.rstrip("/").endswith("/models"):
            self._send(200, {"object": "list", "data": [{"id": MOCK_MODEL, "object": "model"}]})
        else:
            self._send(404, {"error": {"message": "not found"}})

    def do_POST(self) -> None:
        if not self.path.rstrip("/").endswith("/chat/completions"):
            self._send(404, {"error": {"message": "not found"}})
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > _MAX_BODY:
            self._send(400, {"error": {"message": "bad request body"}})
            return
        try:
            request = json.loads(self.rfile.read(length))
        except ValueError:
            self._send(400, {"error": {"message": "invalid JSON"}})
            return
        prompt = _user_prompt(request) if isinstance(request, dict) else ""
        if ticker_of(prompt) in self.fail:
            self._send(500, {"error": {"message": "forced failure (demo template fallback)"}})
            return
        text = answer(prompt)
        if text is None:
            self._send(400, {"error": {"message": "no evidence in the prompt"}})
            return
        self._send(
            200,
            {
                "id": "chatcmpl-mock",
                "object": "chat.completion",
                "model": MOCK_MODEL,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": text},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": len(prompt) // 3, "completion_tokens": len(text) // 3},
            },
        )

    def log_message(self, format: str, *args: Any) -> None:
        return


def make_server(host: str, port: int, fail: Iterable[str] = ()) -> ThreadingHTTPServer:
    """The mock HTTP server, not yet serving (call `serve_forever`)."""
    handler = type("MockHandler", (_Handler,), {"fail": frozenset(s.upper() for s in fail if s)})
    return ThreadingHTTPServer((host, port), handler)
