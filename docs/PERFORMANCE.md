# Performance

Status: measured 2026-12-01 (S9-T03, issue #78). Decision record: ADR-119 in `docs/ARCHITECTURE.md`.

This file records how NFR-001, NFR-003, NFR-004 and NFR-010 (`docs/PRD.md`) are measured, on what, and
what the numbers were. The in-repo numbers come from tests that CI runs. The Stoke staging numbers
are owner-blocked (owner checklist items 4, 5, 7, 38) and are marked `pending owner` until the owner
runs `make stokeai-perf-verify`.

## Environment

| Item | Local run | CI | Stoke staging |
|---|---|---|---|
| Hardware | Apple M4, 10 cores, 24 GiB, arm64 | GitHub-hosted `ubuntu-24.04` amd64 runner | 2 ARM64 cores per the NFR |
| Postgres | 16 in Docker, 127.0.0.1 | service container | chart Postgres |
| Data | Fixture provider, seed 20261114, `permissive=True` | same | real provider after backfill |
| Load | shared with other agent sessions (load average 25 to 53 on 10 cores during the runs) | shared runner | not measured |

The local machine was heavily loaded, so wall times here are upper bounds. No budget was loosened
because of load. CPU time (`time.process_time`) is quoted where a profile needed a stable number.

## Method and results

| NFR | Budget | Test or tool | Result (2026-12-01) | Status |
|---|---|---|---|---|
| NFR-001 compute | 200 tickers x 3 years under 60 s on 2 cores | TS-OPS-021 `tests/unit/scoring/test_perf_scoring.py`: snapshot, 12 factors, composite and candidate rules for 200 tickers x 756 bars, one process, one core. TS-IND-094 times the indicators alone | about 3 s total | Met, CI and local |
| NFR-001 daily run | 200 symbols under 10 min on Stoke, no vendor waits | TS-OPS-028 local half, `tests/integration/test_perf_nfr.py`: `execute_run` for 200 symbols on the fixture provider against real Postgres, in a subprocess | 119 s wall under load 53 (published, 200 scored) | Met locally; Stoke pending owner |
| NFR-003 | Today first meaningful paint under 1.5 s | TS-UI-039 `ui/tests/e2e/stack/perf.spec.ts`, run by `make e2e E2E_ARGS=perf.spec.ts` in the CI e2e job against the Compose stack, and against kind | Asserted in CI on every PR (the measured value is a Playwright annotation, `first-meaningful-paint-ms`). Not re-measured locally because a 10 core machine at load 53 gives no usable paint time | Met in CI; tailnet value pending owner |
| NFR-004 | p95 under 200 ms, 200 tickers, 1 year of runs | TS-API-029 `tests/integration/test_perf_nfr.py`: 200 tickers x 252 published runs seeded with SQL, 11 read endpoints, 100 requests each after warm-up, ASGI in process (no network), p95 | Worst endpoint 144 ms (`/rankings?limit=50&offset=50` and `/track-record`) in a quiet run; 218 ms once under load 53. All others under 115 ms | Met, one load-sensitive margin (see risks) |
| NFR-010 API | under 512 MiB | TS-OPS-027 API half, same probe: peak RSS (`ru_maxrss`) of the API process after serving every endpoint | 177 MiB | Met |
| NFR-010 run job | under 1.5 GiB | TS-OPS-027 run half, the 200 symbol run above: peak RSS of the run process | 404 MiB | Met |

## Regressions found and fixed

- NFR-004: `/api/v1/track-record` took 517 ms p95 with a year of runs. The query loaded every outcome
  through a large `IN` list and then the picks again. It now filters picks and outcomes with the same
  conditions in two column-only selects (`trackrecord/queries.py`), 83 ms in a quiet run, 144 ms under load.
- TS-BKT-010 (504 sessions x 20 tickers, budget 180 s, never raised): profiled with cProfile on a
  40 session slice. The replay recomputes every indicator over the full history for each symbol and
  session. Changes, all output-identical (backtest, golden, run and snapshot tests unchanged):
  `macd_weekly` vectorised, the supertrend loop collects rows and builds the array once with a
  `NamedTuple` state, the weekly direction needs only the last value (`supertrend_weekly_direction_last`,
  `ripster_weekly_direction_last`), `direction_from_bundle` computes the supertrend only, and the
  valuation multiples are cached per known-row count. CPU time fell from about 90.5 s to about 58.3 s
  (-36 percent). One run under load 53 took 164 s wall for the same CPU, inside the budget.
  Remaining cost is the per-snapshot full-history recomputation (6 to 8 ms per snapshot), the
  per-day fundamentals load (about 8 s) and the market regime. An incremental indicator state would
  remove most of it and is a follow-up.

## Stoke staging (owner-blocked)

The agent has no route to the Stoke cluster. `scripts/stoke-perf-verify.sh`
(`make stokeai-perf-verify KUBE_CONTEXT=<ctx> STAGE_URL=<url>`) is run by the owner after
`make stokeai-stage-verify` passes and the 200 symbol universe is loaded (owner checklist items 4, 5, 7).

| Check | Command output | Threshold | Result |
|---|---|---|---|
| Read endpoint p95 over the stage URL (network included) | `PASS p95 ... ms` per endpoint | 200 ms each | pending owner (owner checklist #38) |
| Daily run wall time, remote `run daily` | `run (NFR-001, N s)` | 600 s | pending owner (owner checklist #38) |
| API pod memory, highest `kubectl top` sample | `api memory` | 512 Mi | pending owner (owner checklist #38) |
| Run job memory, highest sample of non-API, non-Postgres pods | `run job memory` | 1536 Mi | pending owner (owner checklist #38) |

The script appends PASS or FAIL lines to the git-ignored `private/stoke-perf-record.md`. The owner
copies the numbers into the table above. `kubectl top` samples every 5 s, so a short peak can be missed;
for a firm NFR-010 figure also read `container_memory_working_set_bytes` for the run window.
Cluster names, hosts and secrets never go into this file.

## Reproducing locally

```bash
export SUPERTRENDS_IT_DATABASE_URL=postgresql+psycopg://<user>:<password>@127.0.0.1:<port>/<db>
uv run pytest tests/integration/test_perf_nfr.py -q -s      # NFR-004, NFR-010, NFR-001 run; prints the probes
uv run pytest tests/unit/scoring/test_perf_scoring.py -q -s # NFR-001 compute
uv run pytest tests/integration/test_backtest.py -k perf    # TS-BKT-010
```

The integration perf tests skip under coverage tracing (they measure untraced time) and when the
database URL is unset.
