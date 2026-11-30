# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Narrative evaluation set (TS-NAR-015, TS-NAR-201 to 208; S5-T03).

The 30 evidence documents in `evidence/` come from `build_set.py`. `recorded/` holds the raw
responses of a live run against `llama3.2` and `recorded_weak/` those of `qwen3:0.6b` (a model
too small for the task), both through `make narrative-eval --record`. Replaying them through the
real writer checks the validate, retry and fallback path on real model output in CI.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

import jsonschema
import pytest

from supertrends.narrative.evaluation import (
    ACCEPTANCE_TARGET,
    ReplayTransport,
    evaluate,
    load_documents,
    main,
)
from supertrends.narrative.prompt import PROMPT_TOKEN_BUDGET, build_messages
from supertrends.narrative.provider import OpenAICompatibleProvider
from supertrends.scoring.composite import Band
from tests.unit.narrative.nar_support import schema

HERE = Path(__file__).resolve().parent
EVIDENCE = HERE / "evidence"
FLAGS = {"event_risk", "degraded_data", "estimated_order_flow", "data_degraded"}


def _recorded(directory: Path) -> dict[str, list[dict[str, Any]]]:
    paths = sorted(directory.glob("*.json"))
    return {p.stem: json.loads(p.read_text())["responses"] for p in paths}


def _replay(directory: Path, model: str) -> Any:
    transport = ReplayTransport(_recorded(directory))
    provider = OpenAICompatibleProvider(
        base_url="http://recorded.invalid/v1", model=model, transport=transport
    )

    def file_case(name: str) -> None:
        transport.current = name

    return evaluate(load_documents(EVIDENCE), provider, model=model, on_case=file_case)


def test_eval_set_has_30_schema_valid_documents_covering_bands_sides_flags() -> None:
    """TS-NAR-201: every band, both sides, every flag, every market regime."""
    docs = [d for _, d in load_documents(EVIDENCE)]
    validator = jsonschema.Draft202012Validator(schema())
    for doc in docs:
        validator.validate(doc)
    assert len(docs) == 30
    assert {d["band"] for d in docs} == {b.value for b in Band}
    assert {d["side"] for d in docs} == {"buy", "sell"}
    assert {f for d in docs for f in d["flags"]} == FLAGS
    assert {d["market_regime"] for d in docs} == {"risk_on", "neutral", "risk_off"}


def test_eval_every_document_has_a_recording_per_model() -> None:
    names = {n for n, _ in load_documents(EVIDENCE)}
    assert set(_recorded(HERE / "recorded")) == names
    assert set(_recorded(HERE / "recorded_weak")) == names


def test_eval_recorded_llama_meets_acceptance_target_with_no_unmatched_numbers() -> None:
    """TS-NAR-202: CI test on recorded responses."""
    report = _replay(HERE / "recorded", "llama3.2:latest")
    assert report.cases == 30
    assert report.acceptance_rate >= ACCEPTANCE_TARGET
    assert report.meets_target
    assert report.unmatched_numbers == 0
    assert report.mean_tokens_in is not None
    assert report.mean_tokens_out is not None
    assert all(r.source in {"llm", "template"} for r in report.results)


def test_eval_recorded_weak_model_falls_back_to_template_and_never_raises() -> None:
    """TS-NAR-203: a model that fails every attempt still publishes template narratives."""
    report = _replay(HERE / "recorded_weak", "qwen3:0.6b")
    assert report.cases == 30
    assert report.template_fallback == 30
    assert not report.meets_target
    assert report.unmatched_numbers == 0
    assert report.rejection_reasons  # the reasons are reported
    assert all(r.attempts == 2 for r in report.results)


def test_eval_no_stored_narrative_in_either_set_has_an_unmatched_number() -> None:
    """TS-NAR-204: the numeric guard holds over every narrative the set would publish."""
    for directory, model in ((HERE / "recorded", "llama3.2:latest"),
                             (HERE / "recorded_weak", "qwen3:0.6b")):  # fmt: skip
        report = _replay(directory, model)
        assert [r.name for r in report.results if r.unmatched_numbers] == []


def test_eval_unrecorded_attempt_is_a_connect_error_and_falls_back() -> None:
    """TS-NAR-205: an endpoint that is down publishes `source: template`."""
    provider = OpenAICompatibleProvider(
        base_url="http://recorded.invalid/v1", model="m", transport=ReplayTransport({})
    )
    report = evaluate(load_documents(EVIDENCE)[:2], provider, model="m")
    assert [r.source for r in report.results] == ["template", "template"]
    assert report.rejection_reasons == {"error": 4}


class _MockLLM(BaseHTTPRequestHandler):
    """A local OpenAI-compatible endpoint that answers from the llama recordings."""

    answers: ClassVar[list[dict[str, Any]]] = []

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        request = json.loads(self.rfile.read(length))
        assert request["messages"][0]["role"] == "system"
        body = json.dumps(self.answers[self.server.count % len(self.answers)]).encode()  # type: ignore[attr-defined]
        self.server.count += 1  # type: ignore[attr-defined]
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: Any) -> None:
        return


@pytest.fixture
def mock_llm() -> Iterator[str]:
    _MockLLM.answers = [r[0]["body"] for r in _recorded(HERE / "recorded").values()]
    server = ThreadingHTTPServer(("127.0.0.1", 0), _MockLLM)
    server.count = 0  # type: ignore[attr-defined]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/v1"
    finally:
        server.shutdown()


def test_eval_live_command_against_local_openai_compatible_mock(
    mock_llm: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """TS-NAR-206: `make narrative-eval` reports acceptance, tokens and latency, and records."""
    one = tmp_path / "set"
    one.mkdir()
    for path in sorted(EVIDENCE.glob("*.json"))[:3]:
        (one / path.name).write_text(path.read_text())
    record = tmp_path / "rec"
    code = main(
        ["--set", str(one), "--base-url", mock_llm, "--model", "mock", "--record", str(record)]
    )
    out = json.loads(capsys.readouterr().out)
    assert code == 0
    assert out["cases"] == 3
    assert {"acceptance_rate", "mean_tokens_in", "mean_tokens_out", "latency_ms_p50"} <= set(out)
    assert out["latency_ms_p50"] is not None
    assert len(list(record.glob("*.json"))) == 3


def test_eval_live_command_without_endpoint_exits_2(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """TS-NAR-207."""
    monkeypatch.delenv("SUPERTRENDS_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("SUPERTRENDS_LLM_MODEL", raising=False)
    assert main(["--base-url", "", "--model", ""]) == 2
    assert "SUPERTRENDS_LLM_BASE_URL" in capsys.readouterr().err


def test_eval_set_prompts_fit_the_token_budget() -> None:
    """TS-NAR-208: NFR-012 on the 30 evaluation documents."""
    for name, doc in load_documents(EVIDENCE):
        messages = build_messages(doc)
        assert messages.tokens <= PROMPT_TOKEN_BUDGET, name
