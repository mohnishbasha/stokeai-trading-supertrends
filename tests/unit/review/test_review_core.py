# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Review client, JSON parsing, prompts and settings gating (ADR-138, TS-REV-001 to TS-REV-006)."""

from __future__ import annotations

import json

import httpx
import pytest
from pydantic import SecretStr

from supertrends.review.core import (
    COMPLETION_TOKEN_CAP,
    ReviewError,
    load_prompt,
    parse_object,
    review_client,
)
from supertrends.settings import Settings
from tests.unit.review.support import gateway


def test_unit_review_client_posts_chat_completion_with_cap_and_bearer() -> None:
    """TS-REV-001: one chat completion, capped tokens, key sent only as a bearer header."""
    gw = gateway("{}")
    done = gw.client(api_key="k-test").complete("sys", "user", temperature=0.2)
    req = gw.requests[0]
    assert req["max_tokens"] == COMPLETION_TOKEN_CAP
    assert req["temperature"] == 0.2
    assert [m["role"] for m in req["messages"]] == ["system", "user"]
    assert gw.headers[0]["authorization"] == "Bearer k-test"
    assert (done.model, done.tokens_in, done.tokens_out) == ("qwen-test", 300, 60)
    assert "k-test" not in repr(gw.client(api_key="k-test"))


def test_unit_review_client_maps_http_errors_and_timeouts() -> None:
    """TS-REV-002: non-200, transport errors and timeouts become ReviewError."""
    with pytest.raises(ReviewError) as e1:
        gateway(500).client().complete("s", "u", temperature=0)
    assert e1.value.kind == "error"
    with pytest.raises(ReviewError) as e2:
        gateway(httpx.ReadTimeout("slow")).client().complete("s", "u", temperature=0)
    assert e2.value.kind == "timeout"
    with pytest.raises(ReviewError) as e3:
        gateway(httpx.ConnectError("down")).client().complete("s", "u", temperature=0)
    assert e3.value.kind == "error"
    with pytest.raises(ReviewError):
        gateway("   ").client().complete("s", "u", temperature=0)


@pytest.mark.parametrize(
    ("text", "ok"),
    [
        ('{"a": 1}', True),
        ('```json\n{"a": 1}\n```', True),
        ('Sure: {"a": 1} done', True),
        ("[1, 2]", False),
        ("no json here", False),
        ('{"a": ', False),
    ],
)
def test_unit_review_parse_object_accepts_one_object_only(text: str, ok: bool) -> None:
    """TS-REV-003: fenced or wrapped objects parse; arrays, prose and broken JSON do not."""
    if ok:
        assert parse_object(text) == {"a": 1}
    else:
        with pytest.raises(ReviewError) as exc:
            parse_object(text)
        assert exc.value.kind == "shape"


def test_unit_review_prompts_ask_for_json_and_forbid_advice() -> None:
    """TS-REV-004: each prompt asks for one JSON object, says it cannot change anything."""
    for kind in ("pick", "run", "scoring"):
        text = load_prompt(kind).lower()
        assert "one json object" in text
        assert "cannot change" in text
        assert "guaranteed" in text


def test_unit_review_client_off_unless_enabled_and_gateway() -> None:
    """TS-REV-005: reviews are off by default and need the OpenAI-compatible provider."""
    assert review_client(Settings()) is None
    assert review_client(Settings(model_review=True)) is None
    assert review_client(Settings(narrative_provider="openai_compatible")) is None
    client = review_client(
        Settings(
            model_review=True,
            narrative_provider="openai_compatible",
            llm_model="qwen38-flash-next",
            llm_api_key=SecretStr("x"),
        )
    )
    assert client is not None
    assert client.model == "qwen38-flash-next"


def test_unit_review_client_disable_thinking_from_settings() -> None:
    """TS-REV-006: the thinking switch adds chat_template_kwargs; off by default."""
    seen: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    base = {
        "model_review": True,
        "narrative_provider": "openai_compatible",
        "llm_base_url": "http://llm.test/v1",
        "llm_model": "qwen",
    }
    for off in (False, True):
        client = review_client(
            Settings(**base, llm_disable_thinking=off),  # type: ignore[arg-type]
            transport=httpx.MockTransport(handler),
        )
        assert client is not None
        client.complete("sys", "user", temperature=0.2)
    assert "chat_template_kwargs" not in seen[0]
    assert seen[1]["chat_template_kwargs"] == {"enable_thinking": False}
