# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""The local LLM mock for demo mode (TS-NAR-651; S9, GATE_DEBT GD-020, GD-026)."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from typing import Any

import httpx
import pytest

from supertrends.narrative.evidence import build_evidence
from supertrends.narrative.mock_server import MOCK_MODEL, answer, make_server, ticker_of
from supertrends.narrative.prompt import build_messages
from supertrends.narrative.validate import validate_narrative
from tests.unit.narrative.nar_support import cfg, many


def _docs() -> list[dict[str, Any]]:
    return [
        build_evidence(
            s.pick, snapshot=s.snapshot, results=s.results, config=cfg(), trade_date=s.as_of
        )
        for s in many()
    ]


def test_unit_llm_mock_answer_every_evidence_passes_validation_accepted() -> None:
    docs = _docs()
    assert docs
    for doc in docs:
        prompt = build_messages(doc).user
        assert ticker_of(prompt) == doc["ticker"]
        text = answer(prompt)
        assert text is not None
        assert validate_narrative(text, doc) == [], text


def test_unit_llm_mock_answer_prompt_without_evidence_returns_none() -> None:
    assert answer("write a poem") is None
    assert ticker_of("write a poem") is None


@pytest.fixture
def base() -> Iterator[str]:
    server = make_server("127.0.0.1", 0, [_docs()[0]["ticker"].lower()])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def _post(url: str, prompt: str) -> tuple[int, dict[str, Any]]:
    body = {"model": MOCK_MODEL, "messages": [{"role": "user", "content": prompt}]}
    resp = httpx.post(url, json=body, timeout=5)
    return resp.status_code, resp.json()


def test_unit_llm_mock_server_completion_and_forced_failure_http_500(base: str) -> None:
    ordered = _docs()
    failing, ok = ordered[0]["ticker"], ordered[-1]["ticker"]
    assert failing != ok
    docs = {d["ticker"]: d for d in ordered}
    status, body = _post(f"{base}/v1/chat/completions", build_messages(docs[ok]).user)
    assert status == 200
    assert body["model"] == MOCK_MODEL
    text = body["choices"][0]["message"]["content"]
    assert validate_narrative(text, docs[ok]) == []
    status, _ = _post(f"{base}/v1/chat/completions", build_messages(docs[failing]).user)
    assert status == 500
    status, _ = _post(f"{base}/v1/chat/completions", "no evidence here")
    assert status == 400


def test_unit_llm_mock_server_readyz_ok_unknown_path_404(base: str) -> None:
    assert httpx.get(f"{base}/readyz", timeout=5).status_code == 200
    assert httpx.get(f"{base}/v1/models", timeout=5).json()["data"][0]["id"] == MOCK_MODEL
    assert httpx.get(f"{base}/nope", timeout=5).status_code == 404
