# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Narrative evaluation: run the evidence set through the writer and report (S5-T03).

`evaluate(documents, provider)` runs every evidence document through `write_narrative` (the same
validate, retry, template-fallback path the daily run uses) and returns an `EvalReport` with the
acceptance rate, mean tokens, latency and the rejection reasons. It also re-checks every stored
narrative with the numeric guard: `unmatched_numbers` must be zero, whatever the model wrote.

`RecordingTransport` wraps an httpx transport and keeps each raw response, so a live run can be
saved as recordings (`--record DIR`); `ReplayTransport` serves them back for the CI test.

Command line (`make narrative-eval`): `python -m supertrends.narrative.evaluation` reads
`SUPERTRENDS_LLM_BASE_URL`, `SUPERTRENDS_LLM_MODEL` and `SUPERTRENDS_LLM_API_KEY` and prints the
report as JSON. Nothing here touches scoring, ranking or selection.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import httpx

from supertrends.narrative.guard import check_numbers
from supertrends.narrative.provider import NarrativeProvider, OpenAICompatibleProvider
from supertrends.narrative.writer import DEFAULT_TIMEOUT_S, WrittenNarrative, write_narrative

__all__ = [
    "ACCEPTANCE_TARGET",
    "DEFAULT_SET",
    "CaseResult",
    "EvalReport",
    "RecordingTransport",
    "ReplayTransport",
    "evaluate",
    "load_documents",
    "main",
]

ACCEPTANCE_TARGET = 0.90
DEFAULT_SET = Path("tests/narrative_eval/evidence")


@dataclass(frozen=True)
class CaseResult:
    """One evidence document's outcome."""

    name: str
    source: str
    attempts: int
    accepted_first: bool
    tokens_in: int | None
    tokens_out: int | None
    latency_ms: float
    rejection_reasons: tuple[str, ...]
    unmatched_numbers: tuple[float, ...]
    text: str


@dataclass(frozen=True)
class EvalReport:
    """Aggregate over the set. `acceptance_rate` is the share published with `source: llm`."""

    model: str | None
    cases: int
    llm_accepted: int
    accepted_first_attempt: int
    template_fallback: int
    acceptance_rate: float
    meets_target: bool
    mean_tokens_in: float | None
    mean_tokens_out: float | None
    latency_ms_p50: float | None
    latency_ms_p95: float | None
    rejection_reasons: dict[str, int]
    unmatched_numbers: int
    results: list[CaseResult] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        """The report without the per-case texts."""
        out = asdict(self)
        out["results"] = [{k: v for k, v in asdict(r).items() if k != "text"} for r in self.results]
        return out


def load_documents(directory: Path) -> list[tuple[str, dict[str, Any]]]:
    """`(name, evidence)` for every `*.json` in `directory`, sorted by name."""
    docs = []
    for path in sorted(directory.glob("*.json")):
        loaded: dict[str, Any] = json.loads(path.read_text())
        docs.append((path.stem, loaded))
    if not docs:
        msg = f"no evidence documents in {directory}"
        raise FileNotFoundError(msg)
    return docs


def _mean(values: Iterable[int | None]) -> float | None:
    present = [v for v in values if v is not None]
    return round(statistics.fmean(present), 1) if present else None


def _percentile(values: Sequence[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))
    return round(ordered[index], 1)


def _case(name: str, written: WrittenNarrative, evidence: Mapping[str, Any]) -> CaseResult:
    return CaseResult(
        name=name,
        source=written.source,
        attempts=written.attempts,
        accepted_first=written.source == "llm" and written.attempts == 1,
        tokens_in=written.tokens_in,
        tokens_out=written.tokens_out,
        latency_ms=round(written.latency_ms, 1),
        rejection_reasons=written.rejection_reasons,
        unmatched_numbers=check_numbers(written.text, evidence).unmatched,
        text=written.text,
    )


def evaluate(
    documents: Sequence[tuple[str, Mapping[str, Any]]],
    provider: NarrativeProvider,
    *,
    model: str | None = None,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    on_case: Any = None,
) -> EvalReport:
    """Run every document through `write_narrative` and aggregate.

    `on_case(name)` is called before each document (the recorder uses it to file responses).
    """
    results: list[CaseResult] = []
    for name, evidence in documents:
        if on_case is not None:
            on_case(name)
        written = write_narrative(evidence, provider, timeout_s=timeout_s)
        results.append(_case(name, written, evidence))
    llm = [r for r in results if r.source == "llm"]
    reasons = Counter(reason.split(":", 1)[0] for r in results for reason in r.rejection_reasons)
    rate = len(llm) / len(results) if results else 0.0
    return EvalReport(
        model=model,
        cases=len(results),
        llm_accepted=len(llm),
        accepted_first_attempt=sum(r.accepted_first for r in results),
        template_fallback=sum(r.source == "template" for r in results),
        acceptance_rate=round(rate, 4),
        meets_target=rate >= ACCEPTANCE_TARGET,
        mean_tokens_in=_mean(r.tokens_in for r in results),
        mean_tokens_out=_mean(r.tokens_out for r in results),
        latency_ms_p50=_percentile([r.latency_ms for r in llm], 0.50),
        latency_ms_p95=_percentile([r.latency_ms for r in llm], 0.95),
        rejection_reasons=dict(sorted(reasons.items())),
        unmatched_numbers=sum(len(r.unmatched_numbers) for r in results),
        results=results,
    )


class RecordingTransport(httpx.BaseTransport):
    """Pass requests through and keep each response body, filed under the current case."""

    def __init__(self, inner: httpx.BaseTransport | None = None) -> None:
        self._inner = inner or httpx.HTTPTransport()
        self.current = ""
        self.recorded: dict[str, list[dict[str, Any]]] = {}

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        response = self._inner.handle_request(request)
        body = response.read()
        self.recorded.setdefault(self.current, []).append(
            {"status": response.status_code, "body": json.loads(body) if body else None}
        )
        return httpx.Response(response.status_code, content=body, headers=response.headers)


class ReplayTransport(httpx.BaseTransport):
    """Serve recorded responses in order, per case. An unrecorded attempt is a connect error."""

    def __init__(self, recorded: Mapping[str, Sequence[Mapping[str, Any]]]) -> None:
        self._recorded = recorded
        self.current = ""
        self._served: Counter[str] = Counter()

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        queue = self._recorded.get(self.current, ())
        n = self._served[self.current]
        self._served[self.current] += 1
        if n >= len(queue):
            msg = f"no recorded response {n + 1} for {self.current}"
            raise httpx.ConnectError(msg, request=request)
        entry = queue[n]
        return httpx.Response(int(entry["status"]), json=entry["body"])


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="narrative-eval", description=__doc__.split("\n")[0])
    p.add_argument("--set", type=Path, default=DEFAULT_SET, help="evidence document directory")
    p.add_argument("--base-url", default=os.environ.get("SUPERTRENDS_LLM_BASE_URL", ""))
    p.add_argument("--model", default=os.environ.get("SUPERTRENDS_LLM_MODEL", ""))
    p.add_argument("--timeout", type=float, default=30.0, help="seconds per attempt")
    p.add_argument("--record", type=Path, help="write the raw responses here, one file per case")
    p.add_argument("--texts", action="store_true", help="include each narrative in the output")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    """Live evaluation. Exit 0 when the run completes (the target is reported, not enforced)."""
    args = _parser().parse_args(argv)
    if not args.base_url or not args.model:
        print("set SUPERTRENDS_LLM_BASE_URL and SUPERTRENDS_LLM_MODEL", file=sys.stderr)  # noqa: T201
        return 2
    recorder = RecordingTransport()
    provider = OpenAICompatibleProvider(
        base_url=args.base_url,
        model=args.model,
        api_key=os.environ.get("SUPERTRENDS_LLM_API_KEY", ""),
        disable_thinking=os.environ.get("SUPERTRENDS_LLM_DISABLE_THINKING", "").lower()
        in {"1", "true", "yes"},
        transport=recorder,
    )

    def file_case(name: str) -> None:
        recorder.current = name

    report = evaluate(
        load_documents(args.set),
        provider,
        model=args.model,
        timeout_s=args.timeout,
        on_case=file_case,
    )
    if args.record is not None:
        args.record.mkdir(parents=True, exist_ok=True)
        for name, responses in recorder.recorded.items():
            payload = {"model": args.model, "responses": responses}
            (args.record / f"{name}.json").write_text(json.dumps(payload, indent=2) + "\n")
    out = asdict(report) if args.texts else report.summary()
    print(json.dumps(out, indent=2, default=list))  # noqa: T201
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
