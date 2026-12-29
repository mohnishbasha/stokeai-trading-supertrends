# Super Trends Test Plan

Version: 1.0.0
Date: 2026-11-14
Status: Specification, living document. Scenarios start as `Deferred` and flip to `Automated` in the PR that adds the test (Sprint 0 rows are automated; see section 10).

Companion documents: `docs/PRD.md` (FR and NFR ids), `docs/ARCHITECTURE.md` (section numbers), `docs/SPRINT_PLAN.md` (task ids), `docs/DESIGN.md`.

Spec reference convention used in the tables below: `FR-2xx` means a PRD functional requirement group (FR-0xx Watchlist, FR-1xx Ingestion, FR-2xx Indicators, FR-3xx Scoring, FR-4xx Selection, FR-5xx Justification, FR-6xx Track record and backtest, FR-7xx UI, FR-8xx API / CLI / MCP, FR-9xx Operations). `NFR-nnn` is a PRD non-functional requirement. `A§n` is an ARCHITECTURE section: 1 System Overview, 2 Component Responsibilities, 3 Decision Log, 4 Data Flows, 5 Database Schema, 6 API Contract (6.1 HTTP, 6.2 CLI, 6.3 MCP), 7 Provider Interfaces, 8 Run State Machine and Atomic Publication, 9 Security Model, 10 Build and Deployment, 11 Observability, 12 Repository Structure, 13 Configuration. Where the PRD has not yet fixed an exact FR number, the group (for example `FR-3xx`) is used and the sprint task is the tie-breaker.

Super Trends output is general market analysis, not investment advice. This plan tests that the disclaimer travels with every pick; it makes no claim about market outcomes.

## Contents

1. Test strategy
2. Test pyramid
3. Coverage targets
4. Naming convention
5. Golden-fixture policy for indicators
6. No-look-ahead property test
7. Determinism test
8. Narrative tests
9. Smoke checklist used after every deploy
10. Test scenarios by feature area
11. Test infrastructure and maintenance
12. Manual QA checklist for release

---

## 1. Test strategy

### 1.1 Principles

1. **TDD is mandatory.** For every task: add the scenarios to this file first (status `Deferred`), write the failing test, confirm it fails for the right reason, implement, then flip the status to `Automated` in the same PR. The PR template carries the checkbox "Failing test written first".
2. **No test touches the network.** Providers and the LLM are mocked, faked, or replayed from recorded responses. CI runs the test step with outbound network blocked (container network `none` or an egress deny rule), so an accidental call fails loudly. A test that needs a real vendor is not a test in this plan.
3. **Synthetic fixture provider first.** The deterministic fixture provider (S1-T03: seeded geometric Brownian motion with regime switches, gaps, a split, and volume patterns; 12 synthetic tickers plus `SPY` and `QQQ` stand-ins; 3 years daily, 30 days of 5-minute bars) is the default data source for unit, integration, smoke, e2e, kind, and demo runs.
4. **Recorded responses are scrubbed and minimal.** Vendor response fixtures contain only the shape the adapter parses, with synthetic or scrubbed numbers, no API keys, no account data, and no real prices from a licensed feed.
5. **Vendor market data is never committed.** The one deliberate exception is the owner-provided TradingView parity export in `tests/golden/tradingview/` (see section 5), which the owner places locally and which is covered by an explicit repository decision recorded in `docs/OWNER_CHECKLIST.md`. If the owner decides it must not be public, the folder is git-ignored and the parity test stays `Skipped` in public CI and runs locally and in the private release pipeline.
6. **Math is tested harder than plumbing.** Silent math errors produce confident wrong picks, so indicators and scoring have the highest coverage thresholds, table-driven tests with one row per rule line, and golden and property tests on top.
7. **Specification rules are never weakened to pass a test.** If a test and the Signal Engine Specification disagree, the test is wrong or an ADR and owner checklist entry is written.
8. **Every fixed bug gets a regression test** in `tests/regression/`, written to fail first, committed with the fix, and never deleted.
9. **Honesty is testable.** Disclaimer presence, "hypothetical" labels on backtests, "small sample" labels, "estimated order flow" quality tags, and the "DEMO DATA" banner each have scenarios.

### 1.2 What is tested where

| Concern | Primary test type | Why |
|---|---|---|
| Indicator formulas | Golden plus property | Exact expected values and invariants |
| Factor scoring rules | Unit (table-driven) plus property | One row per rule line, both signs, boundaries |
| Weights, composite, confidence, selection | Unit plus determinism | Deterministic, pure functions |
| Atomic publication, append-only tables, advisory lock | Integration with Postgres | Needs real transactions and triggers |
| Provider adapters | Contract plus recorded fixtures | Same suite for fixture, Massive, and the alternate provider |
| HTTP API shapes and errors | Contract (schema based) plus integration | `docs/openapi.json` is the contract |
| UI behavior | vitest component tests plus Playwright e2e | Every state, every user story |
| Deployed system | Smoke (one suite for Compose, kind, Stoke) | Cheap, run after every deploy |
| Narrative safety | Unit, narrative eval, recorded responses | LLM output is untrusted text |

### 1.3 Environments

| Environment | Data | Provider | LLM | Used for |
|---|---|---|---|---|
| Unit and property | In-memory arrays and DataFrames | none | none | `make test` |
| Integration | Postgres via testcontainers | fixture or mocked HTTP | mock server | `make coverage`, CI `integration-tests` |
| Compose (`make up`) | Fixture dataset | fixture | `llm-mock` | smoke, e2e |
| Demo (`make demo`) | Synthetic, 60 replayed days | fixture | `llm-mock` | `make demo-verify` |
| kind | Fixture dataset | fixture | `llm-mock` | `kind-e2e`, Helm tests, smoke |
| Stoke staging | Fixture first, then real provider after the owner creates the key secret | fixture then configured | in-cluster gateway | smoke, owner review |

---

## 2. Test pyramid

```
                      /\
                     /  \      Manual QA (section 12): release only
                    /----\
                   / Smoke \    7 checks, any deployment, after every deploy
                  /--------\
                 /   E2E    \   Playwright, one flow per user story
                /------------\
               / Contract     \ OpenAPI schema, MCP schemas, provider contract suite
              /----------------\
             /   Integration    \ Real Postgres, mocked providers and LLM
            /--------------------\
           / Golden and Property  \ Indicator and factor math, invariants, no look-ahead
          /------------------------\
         /          Unit            \ Pure logic, table-driven rules, components
        /----------------------------\
```

The base is wide on purpose: the product's risk sits in pure computation. Roughly: 60 percent unit, 15 percent golden and property, 12 percent integration, 6 percent contract, 5 percent e2e, 2 percent smoke by test count.

| Layer | Tool | Location | Runs in | Typical runtime |
|---|---|---|---|---|
| Unit (Python) | pytest | `tests/unit/` | `make test`, CI `unit-tests` | under 60 s |
| Unit (UI) | vitest, Testing Library | `ui/src/**/*.test.tsx` | `make test`, CI `unit-tests` | under 60 s |
| Property | pytest with hypothesis | `tests/unit/` (files named `*_property.py`) | `make test` | under 120 s (bounded examples) |
| Golden | pytest | `tests/golden/` | `make test` | under 30 s |
| Integration | pytest with testcontainers (Postgres) | `tests/integration/` | `make coverage`, CI `integration-tests` | under 5 min |
| Contract | pytest, schemathesis or jsonschema against `docs/openapi.json`; provider contract suite | `tests/integration/contract/` | CI `integration-tests` | under 2 min |
| E2E | Playwright | `ui/tests/e2e/stack/` against the stack (`make e2e`), `ui/tests/e2e/mocked/` with every API call mocked (`npm run e2e:mocked`) | CI `e2e-tests` against `make up` (stack, screenshots and traces of failures in the `e2e-results` artifact) after the mocked suite | under 10 min |
| Smoke | pytest | `tests/smoke/` | `make smoke` against `SMOKE_BASE_URL` | under 3 min |
| Narrative eval | pytest, `make narrative-eval` | `tests/narrative_eval/` | CI (recorded), manual (live) | under 30 s recorded |
| Regression | pytest, vitest | `tests/regression/` | every CI run | grows over time |
| Coverage | pytest-cov, vitest coverage, `scripts/check_coverage.py` | n/a | `make coverage` | n/a |
| Accessibility | axe via Playwright (axe-core injected, every route, dark and light, zero serious or critical) | `ui/tests/e2e/mocked/a11y.spec.ts` (mocked project, runs in the `e2e-tests` job); component axe checks in vitest | CI `e2e-tests` | under 3 min |
| Performance | pytest benchmark tests | `tests/unit/scoring/test_perf_scoring.py`, `tests/integration/test_perf_nfr.py`; `ui/tests/e2e/stack/perf.spec.ts` for NFR-003 | CI, 2 cores | under 90 s |

---

## 3. Coverage targets

Values are copied verbatim from `.coverage-thresholds.toml`. `make coverage` fails if any package is below its threshold; the Definition of Done forbids dropping below them.

```toml
# .coverage-thresholds.toml
[python]
"src/supertrends/indicators" = 95
"src/supertrends/scoring" = 92
"src/supertrends/selection" = 92
"src/supertrends/data" = 85
"src/supertrends/narrative" = 85
"src/supertrends/api" = 85
"src/supertrends/mcp" = 80
"src/supertrends/cli" = 80

[typescript]
"ui/src/components" = 75
"ui/src/store" = 85
"ui/src/lib" = 85
"integrations/pi/src" = 70
```

Indicator and scoring thresholds are high on purpose: a silent math error here produces confident wrong picks.

Additional rules beyond line coverage:

- **Rule coverage:** every rule line in the Signal Engine Specification has at least one test row (sprint 3 checklist). Section 10 tracks this by scenario id.
- **Branch coverage:** `indicators`, `scoring`, and `selection` are measured with branch coverage on (`--cov-branch`).
- **Registry coverage:** a test fails if a public indicator function is missing from the no-look-ahead registry, and another fails if a factor id in `config/scoring.yaml` is not registered (and the reverse).
- **No threshold lowering.** Thresholds only go up. A change that lowers one needs an ADR and owner approval.

---

## 4. Naming convention

Scenario and test names follow `{type}_{module}_{operation}_{scenario}_{outcome}`, lower snake case, ASCII only.

| Part | Meaning | Values |
|---|---|---|
| type | Test layer | `unit`, `prop`, `golden`, `it`, `contract`, `e2e`, `smoke`, `eval`, `reg` |
| module | Package or area | `supertrend`, `sma`, `macd`, `ingest`, `selection`, `api`, `ui_today`, and so on |
| operation | Function or action under test | `compute`, `score`, `rank`, `publish`, `render` |
| scenario | The input condition | `weekly_conflict`, `flip_5_bars_ago`, `empty_side` |
| outcome | Expected result | `score_minus_15`, `rejected`, `returns_422` |

Examples:

```
unit_supertrend_score_fresh_flip_5_bars_adds_15
unit_supertrend_score_fresh_flip_6_bars_adds_0
prop_indicators_all_truncation_does_not_change_past_values
golden_supertrend_tradingview_parity_within_0_01
it_runs_publish_midrun_kill_previous_run_stays_latest
contract_api_post_runs_without_token_returns_401
e2e_us001_today_shows_three_buys_two_sells
smoke_recommendations_latest_at_most_3_buys_2_sells
eval_narrative_numeric_guard_unmatched_number_rejected
reg_142_split_on_run_day_refetches_history
```

Mapping to the Appendix G forms: unit tests are `test_{module}_{function}_{scenario}_{expected_outcome}` (file functions carry the `test_` prefix required by pytest, scenario ids here omit it), integration is `it_{component}_{operation}_{scenario}`, smoke is `smoke_{feature}_{minimal_assertion}`, e2e is `e2e_{user_story_id}_{scenario}`, regression is `regression_{gh_issue_number}_{what_was_broken}`. The scenario names in section 10 use the five-part form for unit, property, golden, and integration tests so a reader can see the outcome without opening the test. Smoke, e2e, and regression names keep their Appendix G forms.

Rules:

- A scenario id (for example `TS-IND-001`) maps to exactly one test function or one parametrized test with a documented id per row; the test docstring starts with the scenario id.
- Table-driven tests name each row after the rule line: `unit_supertrend_score[base_up]`.
- Python file layout: `tests/unit/indicators/test_supertrend.py`, and so on, mirroring `src/supertrends/`.

---

## 5. Golden-fixture policy for indicators

### 5.1 Fixture kinds

| Kind | Source | Location | Committed |
|---|---|---|---|
| Hand-computed | Written by hand from the formulas (for example the 40-bar Supertrend case with both flip directions and band ratcheting, and the Ripster EMA Clouds case with a stack flip in each direction) | `tests/golden/handcomputed/` | Yes |
| Synthetic dataset | Output of the fixture provider with a fixed seed | generated at test time; hash in `tests/golden/synthetic_dataset.sha256` | Hash only |
| Expected-output files | Indicator and factor outputs for the synthetic dataset | `tests/golden/expected/` | Yes |
| TradingView parity | CSV exports provided by the owner: OHLCV plus the built-in Supertrend (10, 3) columns, two tickers, daily chart | `tests/golden/tradingview/` | Owner decision (see 1.1 item 5) |
| Recorded provider responses | Scrubbed, minimal | `tests/fixtures/providers/` | Yes |

### 5.2 Tolerances

| Indicator group | Tolerance | Source |
|---|---|---|
| Primitives (sma, ema, rma, stdev, true_range, atr, rsi, obv, percentile_rank, linreg_slope) | 1e-9 | S2-T01 |
| SMA, MACD, ADX | 1e-6 | S2-T03 |
| Fibonacci levels on constructed fixtures | 1e-6 | S2-T06 |
| Supertrend line versus TradingView export | 0.01 per bar after a 100-bar warm-up | S2-T02 |
| Supertrend direction versus TradingView export | exact on every bar after warm-up | S2-T02 |
| Composite contributions sum | 1e-9 | S3-T05 |
| Weights sum after adjustment | exactly 100 within 1e-9 | S5-T05 |

### 5.3 Warm-up

Indicator arrays return NaN during warm-up. Golden comparisons skip NaN positions on both sides and assert that the NaN positions match (a value where the reference has NaN, or the reverse, fails). The TradingView parity comparison ignores the first 100 bars. The hand-computed Supertrend case compares from the first defined bar, including the "atr[t-1] undefined gives direction -1" warm-up rule.

### 5.4 Sign convention at the boundary

TradingView's `ta.supertrend` returns direction with the opposite sign (negative means up). The parity test converts at the import boundary only (one function, `tv_direction_to_internal`, unit tested). Nothing inside `src/supertrends/` knows the TradingView convention. A test asserts that internal direction is always +1 (up) or -1 (down) after warm-up.

### 5.5 Regeneration rules

1. Golden files change only in a PR that also changes `scoring.version` or fixes a proven math bug.
2. The PR description shows the before and after values and the reason.
3. Regeneration uses a named script (`scripts/regen-golden.sh`) that refuses to run without `--reason "..."` and writes the reason into the PR body template; it never overwrites TradingView exports or hand-computed files.
4. `scripts/validate-fixtures.sh` runs in CI: recorded provider responses still parse with the current provider models, and the synthetic dataset hash matches the committed hash.
5. The determinism hash (section 7) is regenerated only together with the golden files and under the same rules.
6. Hand-computed fixtures are never regenerated from code. If one fails, either the code or the hand computation is wrong and the discrepancy is explained in the PR.

### 5.6 TradingView parity file status

Until the owner supplies the CSV files, the parity test is `Skipped` with the visible reason "TradingView export not yet provided (owner checklist item open)". It is a release blocker at S9-T04: it must be passing, not skipped, for v1.0.0. The same applies to the Ripster EMA Clouds parity test (TS-IND-141, TS-IND-142), which uses the same owner export (the export also carries the Ripster EMA Clouds plots at default settings).

---

## 6. No-look-ahead property test

Requirement: NFR-007. An indicator value for bar t uses only data up to and including bar t. Pivots confirm 5 bars late, fundamentals are point-in-time, and backtest entries use the next session's open.

### 6.1 Design

For every public indicator and every factor, using hypothesis-generated OHLCV series (valid bars only: low <= open, close <= high; positive volume; lengths from 300 to 700 bars; gaps and zero-range bars included by strategy):

```
full  = f(bars)                       # computed on the full series, length N
for each cut t in a sampled set (t drawn by hypothesis, plus fixed cuts 250, N-1, N-6):
    trunc = f(bars[:t])               # computed with all future bars removed
    lag   = confirm_lag(f)            # 0 for ordinary indicators, 5 for pivots, 5 for divergence and S/R pivot inputs
    assert trunc[: t - lag] == full[: t - lag]     # NaN positions equal, values equal to 1e-12
```

Properties that must hold for all registered functions:

1. **Truncation invariance.** Values at indexes below `t - confirm_lag` are identical whether or not future bars exist.
2. **Perturbation invariance.** Replacing every bar after t with arbitrary random bars does not change values at index <= t - confirm_lag.
3. **Output length.** Output length equals input length; warm-up is NaN.
4. **Pivot confirmation.** `pivots(width=w)` never marks a pivot fewer than `w` bars from the end of the array it was given; a pivot at p is absent from `f(bars[:p + w])` and present in `f(bars[:p + w + 1])` when it is a real extreme.
5. **Rolling windows are trailing.** `percentile_rank`, `bbw_rank`, `atr_pct_rank` use only trailing windows.
6. **Weekly resampling.** The in-progress week is never treated as complete: weekly values for a week ending Friday use only bars up to that Friday, and the partial current week uses only bars up to t.

### 6.2 Factor level

For each of the 12 factors, `factor.compute(snapshot_at(t), ctx_at(t))` must equal the same call made on data truncated to bars up to t. The test builds the snapshot from `bars[:t]` and from `bars` followed by slicing at t, and compares score, evidence, and quality byte for byte.

### 6.3 Registry rule

All public indicator functions are registered in `src/supertrends/indicators/registry.py` with their `confirm_lag` (public non-indicator names are listed in `EXEMPT` with a reason). A test enumerates `supertrends.indicators.__all__` and fails if any public function is not registered. Adding an indicator without registering it fails CI.

### 6.4 Negative control (the judge must be able to fail)

A deliberately leaky indicator (for example one that centers a moving average, or uses `x[t+1]`) is injected in a test and the harness must flag it. The same leaky indicator wired into the backtest engine must be caught by the backtest no-look-ahead check (S6-T03 AC).

### 6.5 Point-in-time rules

| Rule | Test |
|---|---|
| Fundamentals rows carry `known_at`; a query as of date d never returns a row with `known_at > d` | integration plus unit |
| Earnings dates as of d are those known at d | unit |
| Backtest entry price at day t is the open of session t+1 | unit plus integration |
| Backtest day t uses bars up to t only | property |
| Outcome horizons are computed only after the horizon session has closed | unit |

### 6.6 Settings

`hypothesis` profile `ci`: 100 examples per property, deadline disabled for the benchmark-sensitive ones, `derandomize=True` in CI so failures reproduce; profile `nightly`: 1000 examples, run by `nightly.yml`. Failing examples are stored in the hypothesis database directory which is git-ignored, and each failure produces a regression test with the shrunk example inlined.

---

## 7. Determinism test

Requirement: NFR-002. Same bars plus the same config hash produce byte-identical factor scores and ranking. The LLM never influences a score.

### 7.1 Design

1. **Hash test (committed).** Compute all indicator outputs, all factor results, composites, display scores, confidence, bands, and the selection for the synthetic dataset on a fixed as-of date. Serialize with canonical JSON (sorted keys, NaN as null, floats rounded to 10 significant digits and then formatted by `repr`, no locale; ADR-056), hash with sha256, and compare to `tests/golden/determinism.sha256`. Regeneration follows the golden policy (5.5).
2. **Double-run test.** Run the full scoring pipeline twice in one process and twice in separate processes (`subprocess`, different `PYTHONHASHSEED`, different `TZ`, different `LC_ALL`); the serialized outputs must be byte-identical.
3. **Order independence.** Shuffle the ticker processing order and the input row order of a ticker's bars (sorted before use); the ranking and scores are unchanged.
4. **Live path.** `supertrends run daily` on the fixture dataset twice from clean databases publishes identical recommendations (ticker, side, scores, contributions, rank), compared after removing run ids and timestamps.
5. **LLM isolation.** Run the pipeline with the narrative provider set to `template`, to a mock that returns valid text, to a mock that returns invalid text, and to an endpoint that times out. Scores, ranks, and selections are byte-identical across all four. A static test (AST scan) asserts that no module under `scoring/` or `selection/` imports from `narrative/`.
6. **Config hash.** The hash is sha256 of the canonical JSON and is stable across key order; changing one weight changes the hash.
7. **Cross-architecture.** The hash test runs on `linux/amd64` (CI) and `linux/arm64` (CI image job or kind on ARM runner). Floating point differences are avoided by avoiding fused operations in the pure Python reference path and by rounding stored scores to a fixed number of decimals at the persistence boundary; if arm64 and amd64 hashes differ, that is a bug to fix, not a tolerance to add. The indicator hash rounds floats to 10 significant digits (ADR-056): full-precision `repr` differed between macOS arm64 and Linux amd64 in the last bits of a few recursive indicators. That rounding is a fixed canonical form shared with the snapshot document (ADR-057), not a comparison tolerance, and it is never widened to make a hash pass.

---

## 8. Narrative tests

Requirement: NFR-012, Justification section of the Signal Engine Specification, Security Guidelines (LLM output is untrusted text).

| Area | What is tested |
|---|---|
| Token budget | The rendered prompt for each of the 30 evidence documents in `tests/narrative_eval/` is at most 900 prompt tokens (counted with the tokenizer configured for the budget check, with a conservative character-based fallback); completion is capped at 220 tokens in the request; a CI test fails if any fixture exceeds the budget; a metric `supertrends_narrative_tokens{kind}` is asserted to be emitted |
| Prompt content | The prompt contains only numbers and enumerated labels from the evidence document; a provider-supplied string such as a company name never appears (prompt injection control) |
| Numeric guard | Every number extracted from the narrative (integers, decimals, percentages, ordinals excluded by rule, dates handled by rule) must match a value in the evidence document within rounding; any unmatched number rejects the narrative |
| Forbidden words | "guaranteed", "will", "can't lose" (and the apostrophe variant), plus advice on position size, options, leverage; price targets beyond `next_target` |
| Length | 3 to 5 sentences |
| Order | Supertrend state first, then the two largest positive contributions, then the largest opposing factor, then the invalidation level (template path asserts exact order; LLM path asserts by recorded responses) |
| Retry and fallback | On rejection, timeout (8 seconds), or endpoint error: one retry at temperature 0, then the deterministic template narrative; the stored record has `source: llm` or `template`, the model name, and the prompt version |
| Run safety | A narrative failure never fails the run and never changes a score, rank, or selection |
| Rendering | LLM text is rendered as plain text, never HTML or Markdown with links |
| Eval set | 30 evidence documents cover every band, both sides, every flag; recorded-response test in CI; live `make narrative-eval` reports acceptance rate, mean tokens, and latency, with a target of at least 90 percent acceptance on the Stoke model (live run is manual, see TS-NAR-014) |

Detailed scenarios are in section 10.8.

---

## 9. Smoke checklist used after every deploy

The smoke suite lives in `tests/smoke/`, is driven by `SMOKE_BASE_URL`, and is the same suite for Compose, kind, and Stoke. Write endpoints use the token from `SUPERTRENDS_API_TOKEN` (smoke reads it from the environment, never prints it).

### 9.1 Checklist

| # | Check | Pass condition | Endpoint or command |
|---|---|---|---|
| 1 | Health and readiness | `/healthz` and `/readyz` return 200; reported version equals the deployed version | `curl -fsS $BASE/healthz`, `curl -fsS $BASE/readyz`, `curl -fsS $BASE/api/v1/status \| jq .version` |
| 2 | Latest recommendations | At most 3 buys and at most 2 sells; each pick has evidence, narrative, invalidation, and the disclaimer | `curl -fsS $BASE/api/v1/recommendations/latest \| jq '(.buys\|length), (.sells\|length)'` |
| 3 | One ticker analysis | 12 factors (or fewer with a stated reason); contributions sum to the composite within 1e-6 | `curl -fsS $BASE/api/v1/tickers/AAA/analysis` (fixture ticker; use a real watchlist ticker on a real provider) |
| 4 | Watchlist round trip | Add then remove with the token succeeds; the same calls without the token are rejected (401) | `curl -X POST -H "Authorization: Bearer $T" $BASE/api/v1/watchlist/items`, then `curl -X DELETE -H "Authorization: Bearer $T" $BASE/api/v1/watchlist/items/{symbol}` |
| 5 | Triggered run | `POST /api/v1/runs` reaches `published`, or reports "market closed" on a non-trading day | `curl -X POST -H "Authorization: Bearer $T" $BASE/api/v1/runs`, then poll `GET /api/v1/runs/{id}` |
| 6 | Track record | `GET /api/v1/track-record` responds with sample sizes | `curl -fsS $BASE/api/v1/track-record \| jq .` |
| 7 | UI root | `/` loads, shows the as-of date and the disclaimer | `curl -fsS $BASE/ \| grep -i disclaimer` plus the Playwright smoke page check |

Additional post-deploy checks (manual or scripted, not in the seven-item suite):

- A. License notice: `/api/v1/status` and the UI footer show "Copyright Serverless Ventures LLC. Noncommercial use only."
- B. Response headers on `/`: CSP, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`.
- C. `/metrics` responds and contains `supertrends_run_state_total`.
- D. No secret appears in `kubectl logs` output (grep for the token prefix; output of the grep is not printed).

### 9.2 Local Compose (`make up && make smoke`)

```bash
make image
make up                      # app + Postgres, waits for healthy
make smoke                   # SMOKE_BASE_URL defaults to http://localhost:8080
make down
```

Pass: `pytest tests/smoke` exits 0 (the two Sprint 4 and 6 checks are skipped with a stated reason). The Compose `worker` executes the triggered run. Run after every sprint and before every merge to `staging`.

### 9.3 kind

```bash
make kind-up image kind-load helm-install helm-test
SUPERTRENDS_HOST_PORT=18080 make smoke    # kind maps NodePort 30080 to host port 18080; token read from the chart Secret
make helm-uninstall kind-down
```

Pass: `helm test` reports all test pods succeeded; `make smoke` exits 0; `kubectl -n supertrends get pods` shows API and Postgres Ready, and the migration Job completed. CI job `kind-e2e` automates this from Sprint 3.

### 9.4 Stoke staging (owner or runner with access; cluster only)

```bash
flux get helmrelease -n supertrends-stage            # Ready=True, expected chart version
kubectl -n supertrends-stage get pods                # all Ready, arm64 nodes
helm test supertrends -n supertrends-stage --logs
make smoke SMOKE_BASE_URL=https://<staging-host>      # host from the private values patch, never committed
```

Then: trigger a run on the fixture provider, confirm `published`; after the owner creates the provider key secret, trigger a run on the real provider and confirm `published`, picks, and dashboard panels populated. Record the image digest tested. Rollback is verified once per release (`flux suspend`, `helm rollback`, resume, smoke again). Hostnames and cluster identifiers are never pasted into public files.

### 9.5 Failure handling

A failed smoke item blocks promotion. The deploy is rolled back (`helm rollback` or Flux revert), a `type:bug` issue is filed with the failing check number, and a regression test is added if the cause was a code defect.

---

## 10. Test scenarios by feature area

Status values: `Deferred` (test not yet written), `Automated` (test exists and passes in CI), `Skipped: <reason>; manual: <step>` (cannot be automated yet). Every row started as `Deferred` before its code existed. A scenario row is flipped to `Automated` in the PR that adds its test. At S9-T04 no `Deferred` rows may remain.

Id prefixes: WL watchlist, ING ingestion and data, IND indicators, SCR scoring, REG regime and weights, CMP composite and confidence, SEL selection, NAR narrative, TRK track record, BKT backtest, API, UI, CLI, MCP, OPS operations, DEP deployment, SEC security, A11Y accessibility.

### 10.1 Watchlist (TS-WL)

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-WL-001 | `unit_watchlist_seed_load_14_groups_200_symbols_succeeds` | Loading `config/watchlist.seed.yaml` yields 14 groups and 200 unique symbols. Superseded by TS-WL-950 with seed version 2 (S10-T02) | FR-0xx, S1-T07 | Superseded |
| TS-WL-002 | `unit_watchlist_seed_multi_group_symbol_stored_once_three_memberships` | A symbol listed in three groups is one ticker row with three memberships | FR-0xx, A§5 | Automated |
| TS-WL-003 | `it_watchlist_seed_unresolvable_symbol_marked_unresolved_with_reason` | An unresolvable seed symbol is recorded `unresolved` with a reason, excluded, never substituted | FR-0xx, S1-T07 | Automated |
| TS-WL-004 | `unit_watchlist_seed_needs_review_symbol_flagged_not_scored` | A `needs_review` symbol is listed but not scored (a test seed since seed version 2 has no needs_review block) | FR-0xx | Automated |
| TS-WL-005 | `unit_watchlist_seed_vix_not_scored_crypto_not_ingested` | VIX is kept but not scored; the crypto file is kept but not ingested | FR-0xx | Automated |
| TS-WL-006 | `contract_api_watchlist_add_ticker_301_returns_422` | The 300-ticker hard cap rejects the 301st ticker | FR-0xx, A§6.1 | Automated |
| TS-WL-007 | `unit_watchlist_symbol_regex_rejects_lowercase_and_overlong_returns_422` | Symbols must match `^[A-Z][A-Z0-9.\-]{0,9}$` | FR-0xx, A§9 | Automated |
| TS-WL-008 | `it_watchlist_benchmarks_spy_qqq_ingested_even_if_removed` | Removing SPY or QQQ from the watchlist still ingests them as benchmarks | FR-0xx, FR-1xx | Automated |
| TS-WL-009 | `contract_api_watchlist_write_without_token_returns_401` | POST, PUT, DELETE on the watchlist need the bearer token | FR-0xx, A§9 | Automated |
| TS-WL-010 | `contract_api_watchlist_read_without_token_returns_200` | GET watchlist endpoints need no token | FR-0xx | Automated |
| TS-WL-011 | `it_watchlist_add_unknown_symbol_provider_validation_returns_422_with_message` | A symbol the provider does not know is rejected with an inline message | FR-0xx, US-004 | Automated |
| TS-WL-012 | `unit_watchlist_group_crud_create_rename_delete_group_keeps_tickers` | Deleting a named group removes memberships, not tickers | FR-0xx | Automated |
| TS-WL-013 | `unit_watchlist_add_duplicate_symbol_returns_409_no_second_row` | Adding an existing symbol returns 409 `already-exists` (A§6.1) and writes no second row | FR-0xx | Automated |
| TS-WL-014 | `unit_watchlist_validation_fixture_provider_permissive_regex_accepts_synthetic` | The fixture provider uses the permissive regex path | FR-0xx, S1-T07 | Automated |
| TS-WL-015 | `it_watchlist_seed_second_start_does_not_reseed_or_duplicate` | Seeding runs on first start only and is idempotent | FR-0xx | Automated |
| TS-WL-016 | `unit_watchlist_fixture_seed_lists_the_synthetic_universe` | `config/watchlist.fixture.yaml` holds FXA to FXL with the SPY and QQQ stand-ins, exactly the fixture universe | ADR-075, S3-T12 | Automated |
| TS-WL-017 | `unit_watchlist_seed_path_follows_the_setting` | `SUPERTRENDS_WATCHLIST_SEED` picks the seed file; unset keeps `config/watchlist.seed.yaml`; a missing file names the path | ADR-075, S3-T12 | Automated |
| TS-WL-650 | `contract_api_watchlist_seed_fills_an_empty_list_and_refuses_a_non_empty_one`, `contract_api_watchlist_seed_creates_the_default_watchlist_when_missing` | `POST /api/v1/watchlist/seed` (token) fills an empty watchlist from the seed with its groups, creates it when missing, and returns 409 when a ticker remains; UI "Seed default list" in `ui/src/routes/Watchlist.test.tsx` | DESIGN Watchlist, GD-023, S9 | Automated |
| TS-WL-651 | `unit_watchlist_permissive_resolver_names_from_reference_keeps_permissive_type`, `it_demo_read_store_gives_names_earnings_relative_volume_and_data_quality` | `supertrends demo seed` names the seeded tickers from the fixture reference data (so picks and rankings carry a company name) while the type stays the permissive one, so scoring inputs do not change | ARCHITECTURE Demo mode, GD-024, S9 | Automated |
| TS-WL-600 | `unit_watchlist_seed_invalid_symbol_format_recorded_unresolved_never_substituted` | A seed symbol failing the symbol CHECK (000660, in a test seed with a needs_review block; the v2 seed no longer lists it) is recorded `unresolved` with reason `invalid_symbol_format` in `watchlist_seed_unresolved`, excluded, never substituted | FR-0xx, GD-005 | Automated: tests/unit/test_watchlist_service.py, tests/integration/test_watchlist.py |
| TS-WL-601 | `unit_watchlist_default_symbols_delegates_to_symbols_to_ingest_keeping_index` | `ingest.default_symbols` equals `watchlist.symbols_to_ingest`; VIX is ingested but never scored | FR-009, GD-013 | Automated: tests/unit/test_watchlist_service.py |
| TS-WL-950 | `unit_watchlist_seed_load_seven_themed_groups_189_symbols_succeeds` | `config/watchlist.seed.yaml` is version 2: seven themed lists in order (mega-cap-ai, semis-datacenters, healthcare, financials-fintech, industrials-defense, speculative-crypto, etfs), 189 unique symbols, benchmarks SPY and QQQ, no needs_review block | FR-006, FR-725, S10-T02 | Automated: tests/unit/test_watchlist_service.py |
| TS-WL-951 | `unit_watchlist_seed_speculative_and_dual_memberships_are_deliberate` | The only symbols in two lists are NVDA and AVGO (mega-cap-ai and semis-datacenters) and IREN and APLD (semis-datacenters and speculative-crypto); bitcoin miners sit in speculative-crypto | FR-725 | Automated: tests/unit/test_watchlist_service.py |
| TS-WL-952 | `unit_watchlist_reseed_dry_run_reports_plan_and_writes_nothing` | `reconcile_to_seed(apply=False)` returns the groups to create, rename and delete, the symbols to add and remove (owner-added ones included), and changes no row | FR-726 | Automated: tests/unit/test_watchlist_service.py |
| TS-WL-953 | `unit_watchlist_reseed_replace_resets_groups_memberships_and_items` | `apply=True` leaves exactly the seed: seven groups with seed names, seed memberships, 189 items | FR-726 | Automated: tests/unit/test_watchlist_service.py |
| TS-WL-954 | `unit_watchlist_reseed_keeps_ticker_rows_and_only_writes_watchlist_tables` | Removed symbols keep their `tickers` row, so bars, picks and outcomes still resolve; only watchlist tables change | FR-726 | Automated: tests/unit/test_watchlist_service.py |
| TS-WL-955 | `unit_cli_watchlist_reseed_dry_run_writes_nothing_and_replace_applies`, `unit_cli_watchlist_reseed_before_any_seed_creates_the_list` | `supertrends watchlist reseed` prints the plan, including "tickers not in the seed that --replace will remove (N)" and the warning that owner-added tickers go too, and writes nothing; `--replace` applies it; on an empty database `--replace` creates the seeded list | FR-726 | Automated: tests/unit/test_cli_watchlist.py |
| TS-WL-956 | `unit_watchlist_reseed_twice_is_a_no_op_and_never_runs_on_start` | A second reseed changes nothing; first-start seeding never reconciles an existing list | FR-726, FR-006 | Automated: tests/unit/test_watchlist_service.py |
| TS-WL-957 | `it_watchlist_reseed_replace_against_postgres_keeps_tickers` | On Postgres, reconciling a list built from an older seed leaves the seven themed lists and keeps every ticker row | FR-726 | Automated: tests/integration/test_watchlist.py |

### 10.2 Ingestion and data (TS-ING)

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-ING-001 | `unit_fixture_provider_generate_same_seed_identical_bars` | Same seed gives byte-identical bars | FR-1xx, S1-T03 | Automated |
| TS-ING-002 | `unit_fixture_provider_dataset_has_trending_ranging_reversing_tickers` | By construction the dataset includes one trending, one ranging, one reversing ticker (asserted via ADX and flips) | FR-1xx, S1-T03 | Automated |
| TS-ING-003 | `golden_fixture_provider_dataset_hash_matches_committed_hash` | Synthetic dataset hash equals `tests/golden/synthetic_dataset.sha256` | FR-1xx, A§12 | Automated |
| TS-ING-004 | `contract_provider_fixture_passes_shared_contract_suite` | Fixture provider passes the provider contract suite | FR-1xx, A§7 | Automated |
| TS-ING-005 | `contract_provider_massive_recorded_passes_shared_contract_suite` | Massive adapter passes the contract suite on recorded scrubbed responses | FR-1xx, A§7 | Automated |
| TS-ING-006 | `contract_provider_alternate_recorded_passes_shared_contract_suite` | Alternate provider adapter passes the contract suite | FR-1xx, S1-T05 | Automated |
| TS-ING-007 | `unit_provider_registry_unknown_name_fails_startup_with_clear_message` | An unknown provider name fails at startup | FR-1xx, A§7 | Automated |
| TS-ING-008 | `unit_provider_registry_env_switch_changes_active_provider_without_code_change` | `SUPERTRENDS_MARKET_PROVIDER` selects the provider | FR-1xx, S1-T05 | Automated |
| TS-ING-009 | `it_provider_massive_429_sequence_retried_then_succeeds` | A 429 sequence backs off with jitter and succeeds | FR-1xx, S1-T04 | Automated |
| TS-ING-010 | `unit_provider_rate_limiter_token_bucket_respects_calls_per_minute` | The token bucket never exceeds the configured calls per minute (fake clock) | FR-1xx, S1-T04 | Automated |
| TS-ING-011 | `it_provider_massive_5xx_exponential_backoff_with_jitter_bounded` | 5xx retries are bounded in count and backoff | FR-1xx | Automated |
| TS-ING-012 | `it_provider_massive_response_cache_same_endpoint_params_one_call` | Responses are cached by (endpoint, params) | FR-1xx | Automated |
| TS-ING-013 | `it_provider_calls_recorded_without_api_key_in_path_or_params` | Every call is stored in `provider_calls` with no secret | FR-1xx, NFR-009 | Automated |
| TS-ING-014 | `unit_provider_massive_no_key_reports_unconfigured_app_starts_on_fixture` | No key means `unconfigured` and fixture fallback | FR-1xx, S1-T04 | Automated |
| TS-ING-015 | `unit_provider_massive_base_url_configurable_legacy_host_accepted` | Base URL setting accepts `api.massive.com` and `api.polygon.io` | FR-1xx | Automated |
| TS-ING-016 | `it_ingest_second_run_is_idempotent_no_row_changes` | Re-running ingestion changes nothing | FR-1xx, S1-T06 | Automated |
| TS-ING-017 | `it_ingest_incremental_fetch_starts_from_last_stored_bar` | Only bars after the last stored bar are requested | FR-1xx | Automated |
| TS-ING-018 | `it_ingest_split_detected_triggers_full_adjusted_history_refetch` | A new split refetches the full history for that ticker | FR-1xx, S1-T06 | Automated |
| TS-ING-019 | `unit_ingest_holiday_does_not_mark_tickers_stale` | A market holiday never produces `stale` | FR-1xx | Automated |
| TS-ING-020 | `unit_ingest_half_day_session_treated_as_complete_session` | Half days (for example the day after Thanksgiving) are valid sessions | FR-1xx, S9-T02 | Automated |
| TS-ING-021 | `unit_quality_gap_more_than_3_sessions_marks_degraded` | A gap above 3 sessions is `degraded` | FR-1xx | Automated |
| TS-ING-022 | `unit_quality_latest_bar_older_than_last_session_marks_stale` | Latest daily bar older than the last completed session is `stale` | FR-1xx, US-020 | Automated |
| TS-ING-023 | `unit_quality_fewer_than_250_bars_marks_insufficient_history` | Below 250 daily bars the ticker is excluded | FR-1xx | Automated |
| TS-ING-024 | `unit_quality_exactly_250_bars_is_scoreable` | Boundary: 250 bars scores | FR-1xx | Automated |
| TS-ING-025 | `unit_resample_weekly_week_ending_friday_ohlcv_correct` | Weekly bars: open first, high max, low min, close last, volume sum | FR-1xx, FR-2xx | Automated |
| TS-ING-026 | `unit_resample_weekly_holiday_friday_uses_last_session_of_week` | A holiday Friday closes the week on Thursday | FR-1xx | Automated |
| TS-ING-027 | `unit_calendar_xnys_session_times_dst_boundaries_correct` | Exchange time handling across DST in America/New_York | FR-1xx | Automated: `tests/unit/test_calendar.py` |
| TS-ING-028 | `it_ingest_grouped_daily_one_call_per_date_for_whole_watchlist` | Daily updates use the grouped endpoint, per-ticker calls only for backfill | FR-1xx, S1-T04 | Automated |
| TS-ING-029 | `it_schema_migrations_upgrade_head_and_downgrade_base_succeed` | Alembic up and down on an empty database | A§5, S1-T01 | Automated |
| TS-ING-030 | `it_schema_recommendations_update_rejected_by_append_only_trigger` | UPDATE on `recommendations` is rejected | A§5, NFR-006 | Automated |
| TS-ING-031 | `it_schema_factor_scores_delete_rejected_by_append_only_trigger` | DELETE on `factor_scores` is rejected | A§5 | Automated |
| TS-ING-032 | `it_schema_bars_composite_primary_key_rejects_duplicate_ticker_ts` | Bars have a (ticker, ts) primary key | A§5 | Automated |
| TS-ING-033 | `it_retention_intraday_older_than_90_days_deleted_daily_kept` | Retention deletes old intraday, never daily bars | FR-910, S6-T06 | Automated |
| TS-ING-034 | `it_retention_never_deletes_rows_in_a_recommendation_evidence_window` | Evidence-window rows are protected | FR-910, S6-T06 | Automated |
| TS-ING-035 | `it_backup_pg_dump_restore_roundtrip_preserves_recommendations` | `supertrends db backup` then restore round-trips | FR-910, S6-T06 | Automated |
| TS-ING-077 | `it_retention_protects_windows_of_recommendations_older_than_ten_sessions` | Evidence windows of old picks stay protected | FR-910, ADR-105 | Automated |
| TS-ING-078 | `it_runs_published_run_applies_retention_and_a_retention_failure_does_not_fail_it` | Daily run calls retention after publication; failure is counted, run stays published | FR-910, ADR-031 | Automated |
| TS-ING-079 | `unit_backup_runs_pg_dump_without_password_in_argv` (with `unit_backup_libpq_env_carries_password_not_argv`, `unit_backup_missing_pg_dump_is_a_clear_error`, `unit_backup_failure_removes_file_and_hides_password`, `unit_cli_db_backup_invokes_backup_and_prints_size`, `unit_cli_db_backup_failure_exits_1`, `unit_cli_db_prune_prints_counts_and_honors_dry_run`, `unit_retention_evidence_window_is_the_ten_sessions_ending_at_the_trade_date`) | Backup wrapper: libpq env, no secret in argv or output, 0600, clear errors; prune CLI; window definition | FR-910, FR-911, ADR-105 | Automated |
| TS-ING-036 | `unit_ingest_delisted_ticker_mid_history_marked_stale_not_scored` | A ticker whose bars stop is excluded and flagged | FR-1xx, S9-T02 | Automated: `tests/unit/test_data_quality.py`; end to end by TS-OPS-019 |
| TS-ING-037 | `unit_ingest_adjusted_prices_used_for_returns_across_split` | Adjusted series gives continuous returns across a split | FR-1xx | Automated: `tests/unit/test_data_quality.py`; end to end by TS-OPS-020 |
| TS-ING-038 | `contract_provider_fundamentals_recorded_passes_shared_contract_suite` | `FundamentalsProvider` contract on recorded fixtures | FR-1xx, A§7 | Automated: `tests/unit/test_provider_massive_contract.py::TestMassiveFundamentalsContract` (recorded Massive fixtures; earnings calendar is a documented capability gap) |
| TS-ING-039 | `it_provider_capability_flags_intraday_trades_adjusted_reported_correctly` | Capability flags are exposed and respected | FR-1xx, A§7 | Automated: `tests/integration/test_ingest.py` |
| TS-ING-040 | `unit_fixtures_validate_script_recorded_responses_match_provider_models` | `scripts/validate-fixtures.sh` fails on a stale recorded response | A§12, Appendix G | Automated: `tests/unit/test_fixtures_validate.py`; `scripts/validate-fixtures.sh` runs `python -m tests.contract.validate_recorded` |
| TS-ING-700 | `unit_fixtures_validate_emptied_or_reshaped_response_reported` | An emptied recorded response for intraday, splits, dividends, financials or reference data is reported by the validator | A§12, S9-T02 | Automated: `tests/unit/test_fixtures_validate.py` |
| TS-ING-041 | `contract_provider_fake_passes_shared_contract_suite` | A fake provider (full and reduced capabilities) passes the shared market and fundamentals contract suite in `tests/contract/provider_contract.py` | FR-1xx, A§7, S1-T02 | Automated |
| TS-ING-042 | `unit_provider_contract_suite_violating_provider_detected_assertion_fails` | The suite fails a provider with unsorted bars, out-of-range bars, or a missing `CapabilityNotSupported` | A§7, S1-T02 | Automated |
| TS-ING-043 | `unit_provider_registry_mixed_vendors_market_and_fundamentals_selected_independently` | Market and fundamentals providers from different vendors can be combined; a registered name with no implementation fails with a clear `ConfigError` | A§7.4, S1-T02 | Automated |
| TS-ING-044 | `unit_provider_errors_derive_from_provider_error_and_validate_bar_rejects_invalid_rows` | Error hierarchy (A§7.3) and OHLC validation raising `ProviderDataError` | A§7.2, A§7.3, S1-T02 | Automated |
| TS-ING-045 | `it_schema_recommendations_delete_rejected_by_append_only_trigger` | DELETE on `recommendations` is rejected; `entry_price` may be set once from NULL | A§5.3, S1-T01 | Automated |
| TS-ING-046 | `it_schema_factor_scores_update_rejected_by_append_only_trigger` | UPDATE on `factor_scores` is rejected with SQLSTATE `P0001` naming the table | A§5.3, S1-T01 | Automated |
| TS-ING-047 | `it_schema_every_append_only_table_has_the_reject_trigger` | The seven append-only tables, `recommendations`, and `runs` carry their triggers | A§5.3, S1-T01 | Automated |
| TS-ING-048 | `it_schema_runs_forward_transition_allowed_and_backward_rejected` | The `runs` trigger allows only section 8 edges; terminal runs are immutable except `superseded_by` once; DELETE rejected; one active run | A§5.1, A§8, S1-T01 | Automated |
| TS-ING-049 | `it_schema_watchlist_cap_rejects_301st_item_at_commit` | The 300-item cap trigger; a symbol in three groups is stored once | A§5.1, ADR-019, S1-T01 | Automated |
| TS-ING-050 | `it_schema_models_match_migrated_database` | Model metadata equals the migrated schema (no drift), including the `backtests` schema | A§5.4, S1-T01 | Automated |
| TS-ING-051 | `it_schema_migrations_at_head_false_when_behind_and_true_after_migrate` | `migrations_at_head` is false behind head and true after `migrate`; `migrate` is idempotent (`/readyz` uses `classify_revision`, TS-ING-900) | A§5.4, S1-T01 | Automated |
| TS-ING-052 | `unit_models_define_every_live_and_backtest_table` | Table set, primary keys, partial unique indexes, ULID checks, named constraints | A§5.1, A§5.2, S1-T01 | Automated |
| TS-ING-053 | `unit_db_session_scope_rolls_back_on_error` | Engine from settings, URL normalization, session commit and rollback, advisory-locked `migrate` | A§5.4, S1-T01 | Automated |
| TS-ING-100 | `unit_alternate_capabilities_intraday_on_grouped_and_trades_off` | Capability flags are correct and unsupported methods raise `CapabilityNotSupported` with no request | A§7.2, A§7.7, S1-T05 | Automated |
| TS-ING-101 | `unit_alternate_daily_request_is_adjusted_header_authed_and_paginated` | Adjusted daily bars, header auth only, `page_token` pagination, intraday regular-session filter, corporate-action ratios and merged dividends | A§7.7, S1-T05 | Automated |
| TS-ING-102 | `unit_alternate_retries_429_then_succeeds_honoring_retry_after` | Retry with injectable sleep on 429, 5xx, and transport errors; exhausted budget maps to `ProviderRateLimited` or `ProviderUnavailable`; 401/403 map to `ProviderUnconfigured`; malformed or invalid payloads map to `ProviderDataError` | A§7.3, S1-T05 | Automated |
| TS-ING-103 | `unit_alternate_key_never_leaks_into_repr_status_errors_or_logs` | The API key appears in no URL, repr, status, error message, or log record; a missing or malformed key reports `unconfigured` without network | A§7.3, S1-T05 | Automated |
| TS-ING-104 | `unit_alternate_registry_env_switch_selects_adapter_with_no_code_change` | `SUPERTRENDS_MARKET_PROVIDER=alternate` (env plus `load_settings`) returns the alternate adapter and `fixture` returns the fixture path; alternate bars mix with another fundamentals vendor | A§7.4, S1-T05 | Automated |
| TS-ING-105 | `unit_fixture_provider_different_seed_different_bars` | A different seed gives different bars; values depend on the seed and session index only, not the end date | FR-1xx, ADR-028, S1-T03 | Automated |
| TS-ING-106 | `unit_fixture_provider_split_reported_as_corporate_action` | Exactly one 4:1 split exists, is reported by `corporate_actions`, and bars are split adjusted | FR-1xx, A§7.5, S1-T03 | Automated |
| TS-ING-107 | `unit_fixture_provider_history_sizes` | About 3 years of daily bars and 30 sessions of 5-minute bars (aggregating exactly to the daily bars) for 12 tickers plus `SPY` and `QQQ` | FR-1xx, A§7.5, S1-T03 | Automated |
| TS-ING-108 | `unit_fixture_provider_unknown_symbol_none_unless_permissive` | Unknown symbols resolve to `None`; permissive mode generates bars from a hash of the symbol | FR-1xx, A§7.5, S1-T03 | Automated |
| TS-ING-109 | `unit_fixture_provider_etf_has_no_financials_and_stocks_do` | Stocks have quarterly financials with `known_at` 30 days after period end; ETFs have none; earnings dates include one 3 sessions out | FR-1xx, A§7.5, S1-T03 | Automated |
| TS-ING-110 | `unit_calendar_half_day_closes_early` | XNYS sessions skip holidays, half days close early, last completed session is computed from the clock | ADR-028, S1-T03 | Automated |
| TS-ING-111 | `unit_provider_database_call_recorder_returns_db_call_recorder` | `database_call_recorder()` writes sanitized `provider_calls` rows through `DbCallRecorder`, and the shared Massive client uses it | FR-112, NFR-009, S1-T04, S1-T06 | Automated |
| TS-ING-060 | `unit_ingest_daily_window_backfill_when_no_bars_or_full` | Empty store or `--full` requests the 1130-day backfill window | FR-1xx, S1-T06 | Automated |
| TS-ING-061 | `unit_ingest_window_skipped_when_only_weekend_or_holiday_follows` | No fetch when no session lies after the last stored bar | FR-1xx, S1-T06 | Automated |
| TS-ING-062 | `unit_ingest_regular_session_only_drops_pre_and_after_hours` | Intraday bars outside 09:30 to the close (early close aware) are dropped | FR-1xx, S1-T06 | Automated |
| TS-ING-063 | `unit_ingest_new_splits_ignores_known_and_dividends` | Only unseen split actions trigger a refetch | FR-1xx, S1-T06 | Automated |
| TS-ING-064 | `unit_ingest_fundamentals_due_policy` | Refresh when empty, first session of ISO week, after earnings, or `--full` | FR-1xx, S1-T06 | Automated |
| TS-ING-065 | `unit_ingest_resolve_as_of` | A date resolves to the latest session not after it and never past the last completed session | FR-1xx, S1-T06 | Automated |
| TS-ING-066 | `unit_provider_calls_sanitize_strips_query_string_and_credential_params` | Endpoint query string and credential params never reach a row | FR-1xx, S1-T06 | Automated |
| TS-ING-067 | `unit_cli_ingest_prints_per_ticker_summary_and_quality_counts` | `supertrends ingest` summary output and argument passing | FR-1xx, S1-T06 | Automated |
| TS-ING-068 | `unit_cli_ingest_provider_outage_exits_1` | `IngestError` exits 1 | FR-1xx, S1-T06 | Automated |
| TS-ING-069 | `unit_cli_ingest_unreachable_database_exits_3` | Database error exits 3 without leaking the password | FR-1xx, S1-T06 | Automated |
| TS-ING-070 | `unit_cli_ingest_invalid_date_exits_2` | Invalid `--date` or `--symbols` exits 2 | FR-1xx, S1-T06 | Automated |
| TS-ING-071 | `it_ingest_provider_error_isolated_per_ticker_and_marks_stale` | One ticker failing does not abort the others | FR-1xx, S1-T06 | Automated |
| TS-ING-072 | `it_ingest_all_tickers_failing_raises_provider_unavailable` | Every ticker failing raises `IngestError(provider_unavailable)` | FR-1xx, S1-T06 | Automated |
| TS-ING-073 | `it_ingest_unresolved_symbol_is_reported_not_stored` | Unknown symbol is reported `unresolved` and writes nothing | FR-1xx, S1-T06 | Automated |
| TS-ING-074 | `it_ingest_intraday_keeps_regular_session_bars_only` | Stored 5-minute bars are regular session only | FR-1xx, S1-T06 | Automated |
| TS-ING-075 | `it_ingest_default_symbols_keep_index_and_add_benchmarks` | Default universe is `watchlist.symbols_to_ingest`: resolved active non-crypto items (index symbols such as VIX included) plus SPY and QQQ (GD-013, ADR-130) | FR-1xx, S1-T06 | Automated |
| TS-ING-076 | `it_cli_ingest_fills_database_and_second_run_changes_nothing` | CLI end to end on the fixture provider: fill, idempotent rerun, `--full` | FR-1xx, S1-T06 | Automated |
| TS-ING-600 | `unit_adapter_runtime_alternate_rate_limit_blocks_call_over_the_rate` | The alternate provider shares the token bucket: the call over the per-minute budget waits | FR-1xx, GD-008 | Automated: tests/unit/test_adapter_runtime.py |
| TS-ING-601 | `unit_adapter_runtime_alternate_cache_hit_makes_no_second_http_call` | Same endpoint and params are served from the shared cache and recorded as `cache_hit` | FR-1xx, GD-008 | Automated: tests/unit/test_adapter_runtime.py |
| TS-ING-602 | `unit_adapter_runtime_alternate_records_calls_without_secrets` | Alternate provider calls reach the recorder; no key id or secret in a record or cache key | FR-1xx, GD-008 | Automated: tests/unit/test_adapter_runtime.py |
| TS-ING-603 | `unit_adapter_runtime_alternate_retry_attempts_each_take_a_token` | A retried call spends a token and a record per attempt | FR-1xx, GD-008 | Automated: tests/unit/test_adapter_runtime.py |
| TS-ING-604 | `unit_adapter_runtime_base_is_shared_by_both_vendor_adapters` | Massive and the alternate provider both use `AdapterRuntime` | FR-1xx, GD-008 | Automated: tests/unit/test_adapter_runtime.py |
| TS-ING-610 | `it_ingest_fundamentals_kept_when_provider_has_no_earnings_dates` | A fundamentals provider without an earnings feed (Massive) keeps stored quarters and leaves `days_to_earnings` null (ADR-131) | FR-1xx, GD-012 | Automated: tests/integration/test_ingest.py |
| TS-ING-900 | `unit_db_classify_revision_head_ahead_behind` (with `unit_db_schema_status_reads_the_database_revision`) | Database revision classified against this build: head, ahead (exact id unknown to the bundled graph), behind (none or a known lower revision) | A§5.4, ADR-133 | Automated: tests/unit/test_data_db.py |
| TS-ING-901 | `unit_db_migrate_to_head_on_schema_ahead_is_a_no_op` | `migrate` to head on a newer schema calls no alembic upgrade, returns the stored revision, logs `schema_ahead` | A§5.4, ADR-133 | Automated: tests/unit/test_data_db.py |
| TS-ING-902 | `it_api_readyz_schema_ahead_returns_200_and_migrate_is_a_no_op` | Real Postgres: `migrate` leaves an unknown newer revision untouched | A§5.4, ADR-133 | Automated: tests/integration/test_api_readyz.py |
| TS-ING-903 | `test_unit_exchange_label_maps_vendor_codes` | Alpaca exchange codes and ISO MICs map to one display label; blank is null; unknown codes pass through | FR-1527 | Automated: tests/unit/test_ticker_identity.py |
| TS-ING-904 | `test_unit_fill_identity_fills_only_empty_fields_and_never_overwrites` | Empty name and exchange are filled; a stored value is kept; complete rows are not looked up | FR-1527 | Automated: tests/unit/test_ticker_identity.py |
| TS-ING-905 | `test_unit_fill_identity_skips_failures_and_unknowns_and_caps_lookups` | A failed or unknown lookup leaves the row empty; `max_lookups` caps the calls | FR-1527 | Automated: tests/unit/test_ticker_identity.py |
| TS-ING-906 | `test_unit_run_identity_step_never_fails_the_run` | An identity error is logged and the run continues; no source means no step | FR-1527 | Automated: tests/unit/test_ticker_identity.py |
| TS-ING-907 | `test_unit_alpaca_identity_reads_the_paper_asset_catalog` | `GET /v2/assets/{symbol}` on the paper host only; 404 is unknown; no key means no source | FR-1527, ADR-136 | Automated: tests/unit/test_ticker_identity.py |
| TS-ING-908 | `test_unit_massive_resolve_symbol_maps_primary_exchange` | Massive `primary_exchange` becomes the exchange label | FR-1527 | Automated: tests/unit/test_ticker_identity.py |
| TS-ING-909 | `test_unit_quality_mixed_providers_in_window_is_inconsistent` | Bars from two providers inside the 60-bar window are `inconsistent`; a mix only before the window is ignored | FR-107, ADR-140 | Automated: tests/unit/test_data_quality.py |
| TS-ING-910 | `test_unit_quality_unexplained_overnight_jump_is_inconsistent` | An open more than 50 percent from the prior close in the last 20 sessions with no split is `inconsistent`; a recorded split, a smaller move or an older jump is not; `stale` takes precedence | FR-107, ADR-140 | Automated: tests/unit/test_data_quality.py |
| TS-ING-911 | `test_unit_classify_universe_excludes_inconsistent_history` | `classify_universe` excludes an `inconsistent` ticker with that reason | FR-109, ADR-140 | Automated: tests/unit/test_data_quality.py |
| TS-ING-912 | `test_it_ingest_provider_switch_replaces_the_whole_stored_history` | Real Postgres: when the provider changes, ingest deletes and refetches the full daily history and drops the old provider's intraday bars; the next ingest is incremental again | FR-107, ADR-140 | Automated: tests/integration/test_ingest.py |
| TS-ING-913 | `test_it_runs_inconsistent_history_is_excluded_and_never_picked`, `test_it_runs_inconsistent_benchmark_history_fails_the_run` | Real Postgres: a watchlist ticker with an unexplained jump is excluded with reason `inconsistent` and never picked; the same jump in SPY fails the run with `benchmark_unavailable` | FR-107, FR-109, ADR-140 | Automated: tests/integration/test_runs.py |

### 10.3 Indicators (TS-IND)

Golden and property tests apply to every indicator. Tolerances are in section 5.2. Every indicator below is also registered in the no-look-ahead harness (section 6), tracked as TS-IND-090 to TS-IND-092.

#### 10.3.1 Primitives

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-IND-001 | `golden_sma_compute_handcomputed_series_matches_1e9` | SMA(5) on a hand series | FR-2xx, S2-T01 | Automated |
| TS-IND-002 | `golden_ema_compute_seeded_with_sma_of_first_n_matches_1e9` | EMA alpha 2/(n+1) seeded with the SMA of the first n values | FR-2xx, Conventions | Automated |
| TS-IND-003 | `golden_rma_compute_wilder_seed_and_recursion_matches_1e9` | RMA seeded with SMA, then `(prev*(n-1)+x)/n` | FR-2xx, Conventions | Automated |
| TS-IND-004 | `golden_true_range_compute_gap_up_gap_down_inside_bar_matches_1e9` | TR uses prior close for gaps | FR-2xx | Automated |
| TS-IND-005 | `unit_true_range_compute_first_bar_is_high_minus_low` | First bar has no prior close | FR-2xx | Automated |
| TS-IND-006 | `golden_atr_compute_rma10_and_rma14_match_1e9` | ATR is RMA of TR | FR-2xx | Automated |
| TS-IND-007 | `golden_rsi_compute_wilder_14_matches_1e9` | RSI(14) Wilder on a hand series | FR-2xx | Automated |
| TS-IND-008 | `unit_rsi_compute_all_gains_returns_100_all_losses_returns_0` | Degenerate series bounds | FR-2xx | Automated |
| TS-IND-009 | `golden_obv_compute_up_down_flat_closes_matches_1e9` | OBV adds, subtracts, or holds | FR-2xx | Automated |
| TS-IND-010 | `golden_stdev_compute_population_20_matches_1e9` | Population stdev, not sample | FR-2xx | Automated |
| TS-IND-011 | `unit_percentile_rank_compute_trailing_window_only_matches_1e9` | Percentile rank over trailing window | FR-2xx | Automated |
| TS-IND-012 | `golden_linreg_slope_compute_known_line_returns_exact_slope` | Least-squares slope on a linear series | FR-2xx | Automated |
| TS-IND-013 | `unit_pivots_compute_width_5_never_marks_within_5_bars_of_end` | Confirmed pivot rule | FR-2xx, S2-T01 | Automated |
| TS-IND-014 | `unit_zigzag_compute_threshold_8pct_vs_3_atr_pct_uses_max` | Threshold is `max(8%, 3*ATR%)` | FR-2xx, S2-T01 | Automated |
| TS-IND-015 | `unit_resample_weekly_compute_friday_close_matches_manual` | Weekly resample helper | FR-1xx, FR-2xx | Automated |
| TS-IND-016 | `prop_primitives_compute_output_length_equals_input_nan_warmup` | All primitives return same-length arrays with NaN warm-up | FR-2xx | Automated |
| TS-IND-017 | `unit_indicators_all_aggregation_exposes_primitives` | `supertrends.indicators.__all__` aggregates every module's `__all__` | FR-2xx, S2-T01 | Automated |
| TS-IND-018 | `unit_indicators_import_boundary_no_api_cli_mcp_data_runs` | No indicator module imports api, cli, mcp, data, or runs | ARCHITECTURE 2 | Automated |

#### 10.3.2 Supertrend

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-IND-020 | `golden_supertrend_compute_handcomputed_40_bar_both_flips_and_ratcheting_matches` | Hand-computed 40-bar case: up flip, down flip, band ratcheting | FR-2xx, S2-T02 | Automated |
| TS-IND-021 | `golden_supertrend_tradingview_parity_line_within_0_01_after_100_bar_warmup` | Line within 0.01 per bar versus TradingView export, two tickers | FR-2xx, S2-T02 | Skipped: TradingView CSV exports not yet provided by the owner (owner checklist item); manual: export built-in Supertrend (10, 3) with OHLCV for two tickers on the daily chart to `tests/golden/tradingview/` and run `pytest tests/golden -k tradingview`. Release blocker at S9-T04 |
| TS-IND-022 | `golden_supertrend_tradingview_parity_direction_matches_every_bar_after_warmup` | Direction identical on every bar after the first 100 | FR-2xx, S2-T02 | Skipped: same owner files as TS-IND-021; manual: same step |
| TS-IND-023 | `unit_supertrend_tv_boundary_conversion_negative_tv_direction_maps_to_plus_1_up` | TradingView -1 (up) converts to internal +1 only at the import boundary | FR-2xx, Conventions | Automated |
| TS-IND-024 | `unit_supertrend_tv_boundary_conversion_positive_tv_direction_maps_to_minus_1_down` | TradingView +1 (down) converts to internal -1 | FR-2xx, Conventions | Automated |
| TS-IND-025 | `unit_supertrend_compute_atr_undefined_prior_bar_direction_minus_1` | Warm-up rule: `atr[t-1]` undefined gives direction -1 | FR-2xx | Automated |
| TS-IND-026 | `unit_supertrend_compute_final_up_ratchets_down_only_while_close_stays_below` | `final_up` lowers or resets after a close above it | FR-2xx | Automated |
| TS-IND-027 | `unit_supertrend_compute_final_lo_ratchets_up_only_while_close_stays_above` | `final_lo` rises or resets after a close below it | FR-2xx | Automated |
| TS-IND-028 | `unit_supertrend_compute_flip_up_when_close_exceeds_final_up` | Direction flips to +1 | FR-2xx | Automated |
| TS-IND-029 | `unit_supertrend_compute_flip_down_when_close_below_final_lo` | Direction flips to -1 | FR-2xx | Automated |
| TS-IND-030 | `prop_supertrend_compute_direction_always_plus_or_minus_1_after_warmup` | Direction domain | FR-2xx, S2-T02 | Automated |
| TS-IND-031 | `prop_supertrend_compute_line_below_close_when_up_above_close_when_down` | Line side invariant | FR-2xx, S2-T02 | Automated |
| TS-IND-032 | `unit_supertrend_derived_bars_since_flip_counts_from_last_flip` | `bars_since_flip` is 0 on the flip bar | FR-2xx | Automated |
| TS-IND-033 | `unit_supertrend_derived_distance_atr_signed_close_minus_st_over_atr` | `st_distance_atr` sign and value | FR-2xx | Automated |
| TS-IND-034 | `unit_supertrend_derived_weekly_direction_uses_resampled_weekly_bars` | `st_dir_w` computed on weekly bars | FR-2xx | Automated |
| TS-IND-035 | `unit_supertrend_derived_st_line_equals_invalidation_level` | `st_line` is exposed as the invalidation level | FR-2xx, FR-5xx | Automated |
| TS-IND-036 | `unit_supertrend_params_non_default_length_and_factor_from_config` | Length and factor come from `config/scoring.yaml` | FR-2xx, A§13 | Automated |

#### 10.3.3 SMA 20 / 50 / 200 with slope and cross

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-IND-040 | `golden_sma_stack_compute_20_50_200_matches_1e6` | Three SMAs on the synthetic dataset | FR-2xx, S2-T03 | Automated |
| TS-IND-041 | `unit_sma_slope_compute_5_bar_slope_sign_positive_negative_flat` | SMA20 slope over 5 bars | FR-2xx | Automated |
| TS-IND-042 | `unit_sma_cross_detect_golden_cross_reports_bar_index` | Golden cross bar index | FR-2xx, S2-T03 | Automated |
| TS-IND-043 | `unit_sma_cross_detect_death_cross_reports_bar_index` | Death cross bar index | FR-2xx, S2-T03 | Automated |
| TS-IND-044 | `unit_sma_cross_detect_no_cross_in_series_returns_none` | No cross reports none | FR-2xx | Automated |

#### 10.3.4 MACD

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-IND-050 | `golden_macd_compute_12_26_9_daily_matches_1e6` | line, signal, hist | FR-2xx, S2-T03 | Automated |
| TS-IND-051 | `golden_macd_compute_weekly_matches_1e6` | Weekly MACD on resampled bars | FR-2xx, S2-T03 | Automated |
| TS-IND-052 | `unit_macd_signal_cross_detect_bullish_and_bearish_within_3_bars` | Cross detection with bar index | FR-2xx | Automated |
| TS-IND-053 | `unit_macd_hist_run_detect_three_rising_and_three_falling_bars` | Histogram run helper used by the factor | FR-2xx | Automated |

#### 10.3.5 ADX(14), +DI, -DI

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-IND-060 | `golden_adx_compute_14_matches_1e6` | ADX with Wilder smoothing on a hand series | FR-2xx, S2-T03 | Automated |
| TS-IND-061 | `unit_adx_compute_plus_di_minus_di_nonnegative_and_bounded_0_100` | DI and ADX range | FR-2xx | Automated |
| TS-IND-062 | `unit_adx_compute_flat_series_returns_zero_without_division_error` | Zero-range input does not divide by zero | FR-2xx | Automated |

#### 10.3.6 Divergences

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-IND-070 | `unit_divergence_detect_regular_bullish_price_lower_low_osc_higher_low_found` | Constructed fixture | FR-2xx, S2-T04 | Automated |
| TS-IND-071 | `unit_divergence_detect_regular_bearish_price_higher_high_osc_lower_high_found` | Constructed fixture | FR-2xx, S2-T04 | Automated |
| TS-IND-072 | `unit_divergence_detect_hidden_bullish_price_higher_low_osc_lower_low_found` | Constructed fixture | FR-2xx, S2-T04 | Automated |
| TS-IND-073 | `unit_divergence_detect_hidden_bearish_price_lower_high_osc_higher_high_found` | Constructed fixture | FR-2xx, S2-T04 | Automated |
| TS-IND-074 | `unit_divergence_detect_second_pivot_unconfirmed_not_reported` | A pivot fewer than 5 bars old is ignored | FR-2xx, NFR-007 | Automated |
| TS-IND-075 | `unit_divergence_detect_monotonic_series_no_false_detection` | No pivots, no divergence | FR-2xx, S2-T04 | Automated |
| TS-IND-076 | `unit_divergence_detect_second_pivot_older_than_15_bars_excluded` | Recency window | FR-2xx | Automated |
| TS-IND-077 | `unit_divergence_detect_pivots_outside_60_bar_lookback_excluded` | Lookback window | FR-2xx | Automated |
| TS-IND-078 | `unit_divergence_detect_rsi_macd_hist_obv_each_reported_separately` | Three oscillators produce separate records | FR-2xx | Automated |
| TS-IND-079 | `unit_divergence_detect_weekly_uses_pivot_width_3` | Weekly pivot width is 3 | FR-2xx | Automated |
| TS-IND-080 | `unit_divergence_record_contains_both_pivot_bars_prices_and_oscillator_values` | Typed record shape | FR-2xx, S2-T04 | Automated |
| TS-IND-200 | `unit_divergence_detect_newer_pivot_supersedes_second_pivot` | Only the two most recent pivots compare | FR-2xx, S2-T04 | Automated |
| TS-IND-201 | `unit_divergence_macd_hist_helper_matches_independent_loop` | Local MACD histogram mirrors `momentum.macd` (cross-checked by S2-T08) | FR-2xx, S2-T04 | Automated |
| TS-IND-202 | `unit_divergence_detect_nan_osc_or_equal_values_not_divergence` | NaN oscillator or equal values give none | FR-2xx, S2-T04 | Automated |
| TS-IND-203 | `unit_divergence_detect_lows_and_highs_compared_separately` | Bullish and bearish pairs reported together | FR-2xx, S2-T04 | Automated |
| TS-IND-204 | `unit_divergence_detect_invalid_inputs_and_empty` | Length mismatch, width < 1, empty, bad as_of | FR-2xx, S2-T04 | Automated |
| TS-IND-205 | `unit_divergence_series_matches_detect_each_bar` | Per-bar flag array equals as-of detection | FR-2xx, S2-T04 | Automated |
| TS-IND-206 | `unit_divergence_records_sorted_by_confirmed_at` | Record list ordering and confirmed_at | FR-2xx, S2-T04 | Automated |
| TS-IND-207 | `unit_divergence_aggregation_exports` | Names re-exported by `supertrends.indicators` | FR-2xx, S2-T04 | Automated |
| TS-IND-208 | `property_divergence_no_look_ahead_p2_plus_width_le_last_index` | Hypothesis: no record with p2 + width > last index; truncation invariance | FR-2xx, S2-T04 | Automated |
| TS-IND-209 | `unit_divergence_detect_pivots_too_far_apart_never_active` | p1 and p2 more than 54 bars apart never form an active divergence | FR-2xx, S2-T04 | Automated |

#### 10.3.7 Mean reversion and volatility indicators

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-IND-081 | `golden_bollinger_compute_20_2_bands_pct_b_bandwidth_match_1e6` | Bands, %B, bandwidth | FR-2xx, S2-T05 | Automated |
| TS-IND-082 | `unit_zscore_compute_uses_population_stdev20_and_sma20` | `z = (close - SMA20) / stdev20` | FR-2xx | Automated |
| TS-IND-083 | `unit_atr_pct_rank_compute_252_bar_trailing_window` | ATR% rank window | FR-2xx, S2-T05 | Automated |
| TS-IND-084 | `unit_bbw_rank_compute_126_bar_trailing_window` | Bandwidth rank window | FR-2xx, S2-T05 | Automated |
| TS-IND-085 | `golden_hv20_compute_log_returns_annualized_sqrt_252_matches_1e6` | Historical volatility | FR-2xx | Automated |
| TS-IND-086 | `unit_volatility_flags_squeeze_true_when_bbw_rank_below_15` | Squeeze boundary at 15 | FR-2xx | Automated |
| TS-IND-087 | `unit_volatility_flags_expansion_requires_rank_above_85_and_bbw_rising_3_bars` | Expansion needs both conditions | FR-2xx | Automated |
| TS-IND-210 | `unit_bollinger_flat_window_pct_b_and_zscore_nan` | Zero-width bands give NaN, no inf | S2-T05 | Automated |
| TS-IND-211 | `unit_meanrev_short_input_all_nan_same_length` | Input shorter than window | S2-T05 | Automated |
| TS-IND-212 | `unit_meanrev_exports_in_all_and_package_aggregate` | `__all__` aggregation | S2-T05 | Automated |
| TS-IND-213 | `unit_ranks_and_hv20_unchanged_when_future_bars_appended` | No look-ahead for trailing ranks | S2-T05 | Automated |
| TS-IND-214 | `unit_hv20_constant_series_zero_and_nonpositive_close_nan` | HV20 edge cases | S2-T05 | Automated |
| TS-IND-215 | `unit_expansion_nan_propagation_and_length_mismatch_raises` | NaN warm-up and validation | S2-T05 | Automated |
| TS-IND-216 | `unit_bandwidth_flat_zero_and_atr_pct_zero_close_nan` | Flat prices and zero close | S2-T05 | Automated |
| TS-IND-217 | `unit_volatility_exports_in_all_and_package_aggregate` | `__all__` aggregation | S2-T05 | Automated |

#### 10.3.8 Fibonacci

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-IND-100 | `unit_zigzag_leg_select_most_recent_completed_leg_over_120_bars` | Latest completed leg A to B | FR-2xx, S2-T06 | Automated |
| TS-IND-101 | `unit_fib_levels_up_leg_pullback_61_8_within_1e6_of_expected` | Constructed up-leg-then-pullback fixture | FR-2xx, S2-T06 | Automated |
| TS-IND-102 | `unit_fib_levels_all_five_retracements_measured_from_b_toward_a` | 23.6, 38.2, 50.0, 61.8, 78.6 | FR-2xx | Automated |
| TS-IND-103 | `unit_fib_extensions_127_2_and_161_8_computed_for_evidence` | Extensions present | FR-2xx | Automated |
| TS-IND-104 | `unit_fib_levels_down_leg_mirrored_levels_correct` | Mirror for a down leg | FR-2xx | Automated |
| TS-IND-105 | `unit_fib_no_qualifying_leg_returns_none_quality_degraded` | No leg gives none | FR-2xx | Automated |
| TS-IND-106 | `unit_fib_near_and_holding_helpers_follow_factor_6_formula` | `near` and `holding`, up and down | FR-2xx, S2-T06 | Automated |
| TS-IND-107 | `unit_fib_threshold_uses_3_atr_pct_when_above_8_percent` | Wide ranges lift the threshold, no leg | FR-2xx, S2-T06 | Automated |

#### 10.3.9 Support and resistance

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-IND-110 | `unit_levels_cluster_merges_pivots_within_half_atr` | Clustering tolerance | FR-2xx, S2-T06 | Automated |
| TS-IND-111 | `unit_levels_strength_touches_times_recency_weight_decays_1_0_to_0_3` | Strength formula | FR-2xx | Automated |
| TS-IND-112 | `unit_levels_keep_4_strongest_above_and_4_below_price` | Level count | FR-2xx | Automated |
| TS-IND-113 | `unit_levels_52_week_high_and_low_added_as_levels` | 52-week levels | FR-2xx, S2-T06 | Automated |
| TS-IND-114 | `unit_levels_breakout_flagged_only_on_the_bar_it_happens` | One-bar breakout flag | FR-2xx, S2-T06 | Automated |
| TS-IND-115 | `unit_levels_breakdown_requires_support_intact_prior_day` | Breakdown flag precondition | FR-2xx | Automated |
| TS-IND-116 | `unit_levels_nearest_support_resistance_distance_in_atr_units` | `d_s` and `d_r` | FR-2xx | Automated |
| TS-IND-117 | `unit_levels_insufficient_history_returns_none` | ATR warm-up gives none | FR-2xx, S2-T06 | Automated |
| TS-IND-118 | `unit_levels_breakdown_flagged_only_on_the_bar_it_happens` | Mirror of TS-IND-114 | FR-2xx, S2-T06 | Automated |
| TS-IND-119 | `unit_levels_breakout_requires_relative_volume_1_5` | Volume gate | FR-2xx, S2-T06 | Automated |
| TS-IND-220 | `unit_levels_cluster_is_anchored_not_chained` | Anchor clustering, no chaining (ADR-055) | FR-2xx, S2-T06 | Automated |
| TS-IND-221 | `unit_levels_unconfirmed_pivots_are_not_used` | Pivot within 5 bars of the end ignored | FR-2xx, S2-T06 | Automated |

#### 10.3.10 Volume indicators and estimated order flow

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-IND-120 | `golden_volume_oscillator_compute_5_10_matches_1e6` | `vo = 100 * (EMA5 - EMA10) / EMA10` | FR-2xx, S2-T07 | Automated |
| TS-IND-121 | `unit_relative_volume_compute_volume_over_sma20_volume` | Relative volume | FR-2xx | Automated |
| TS-IND-122 | `golden_cmf_compute_20_matches_1e6` | Chaikin Money Flow | FR-2xx, S2-T07 | Automated |
| TS-IND-123 | `unit_flow_split_buy_plus_sell_equals_volume_for_every_bar` | Conservation of volume | FR-2xx, S2-T07 | Automated |
| TS-IND-124 | `unit_flow_split_zero_range_bar_close_ge_prev_close_all_buy` | Zero-range rule, up or flat | FR-2xx, S2-T07 | Automated |
| TS-IND-125 | `unit_flow_split_zero_range_bar_close_lt_prev_close_all_sell` | Zero-range rule, down | FR-2xx, S2-T07 | Automated |
| TS-IND-126 | `unit_flow_daily_delta_and_delta_pct_computed_from_5m_bars` | Daily delta and delta percent | FR-2xx | Automated |
| TS-IND-127 | `unit_flow_delta_pct_10_mean_of_last_10_sessions` | 10-session mean | FR-2xx | Automated |
| TS-IND-128 | `unit_flow_quality_intraday_when_5m_bars_for_8_of_10_sessions` | `intraday` threshold boundary (8 of 10, 7 of 10) | FR-2xx | Automated |
| TS-IND-129 | `unit_flow_quality_daily_estimate_when_intraday_missing_and_flagged` | Fallback to daily bars with flag | FR-2xx, S2-T07 | Automated |
| TS-IND-130 | `unit_flow_accumulation_distribution_days_counted_over_last_20_sessions` | Up or down close with relative volume at or above 1.5 | FR-2xx | Automated |
| TS-IND-131 | `unit_flow_provider_trades_capability_interface_allows_tick_rule_quality` | `trades` quality path is accepted by the interface | FR-2xx, A§7 | Automated |
| TS-IND-132 | `unit_flow_regular_session_only_excludes_pre_and_post_market_bars` | 5-minute bars outside 09:30 to 16:00 ET are ignored | FR-2xx | Automated |
| TS-IND-230 | `unit_volume_oscillator_zero_ema_is_nan_and_bad_windows_raise` | Zero EMA gives NaN, invalid window raises | S2-T07 | Automated |
| TS-IND-231 | `unit_volume_obv_slope_sign_up_down_flat` | OBV slope sign over 20 bars | S2-T07 | Automated |
| TS-IND-232 | `unit_volume_cmf_zero_range_bar_and_zero_volume` | Zero-range multiplier 0, zero volume sum NaN | S2-T07 | Automated |
| TS-IND-233 | `unit_volume_relative_volume_zero_average_is_nan` | Zero SMA gives NaN | S2-T07 | Automated |
| TS-IND-234 | `unit_volume_length_mismatch_raises` | Length mismatch raises | S2-T07 | Automated |
| TS-IND-235 | `unit_flow_daily_path_uses_prior_daily_close_first_bar_buy` | PRD A-07 and A-23 on daily bars | S2-T07 | Automated |
| TS-IND-236 | `unit_flow_zero_volume_session_nan_excluded_from_mean` | Zero-volume session | S2-T07 | Automated |
| TS-IND-237 | `unit_flow_missing_sessions_older_than_window_ignored` | 8-of-10 counts only the last 10 sessions | S2-T07 | Automated |
| TS-IND-238 | `unit_flow_unsorted_or_mismatched_inputs_raise` | Input validation | S2-T07 | Automated |

#### 10.3.11 Harness, snapshots, performance

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-IND-090 | `prop_indicators_all_truncation_does_not_change_past_values` | The section 6 property for every registered indicator | NFR-007, S2-T08 | Automated |
| TS-IND-091 | `unit_indicators_registry_missing_public_function_fails_test` | A public indicator not in the registry fails CI | NFR-007, S2-T08 | Automated |
| TS-IND-092 | `prop_indicators_leaky_negative_control_is_detected` | An injected leaky indicator is flagged | NFR-007, S2-T08 | Automated |
| TS-IND-093 | `golden_indicators_determinism_hash_matches_committed_hash` | Hash of all outputs on the synthetic dataset | NFR-002, S2-T08 | Automated |
| TS-IND-094 | `unit_perf_budget_200_tickers_3y_daily_compute_under_60s_on_2_cores` | Benchmark for NFR-001 compute budget | NFR-001, S2-T08 | Automated |
| TS-IND-095 | `it_snapshots_persist_roundtrip_identical_json_for_same_inputs` | `indicator_snapshots` round trip and stable recompute | FR-2xx, S2-T09 | Automated |
| TS-IND-096 | `unit_indicators_nan_warmup_never_leaks_as_zero_into_snapshot` | NaN is stored as null, not zero | FR-2xx | Automated |
| TS-IND-097 | `unit_indicators_series_outputs_match_input_length_and_warm_up_is_nan` | Series outputs have the input length, float64, NaN warm-up | NFR-007, S2-T08 | Automated |
| TS-IND-098 | `prop_pivots_confirm_width_bars_late` | A pivot is absent before `p + w` bars exist and present one bar later | NFR-007, S2-T08 | Automated |
| TS-IND-099 | `prop_weekly_values_use_only_bars_up_to_t` | Weekly resample and weekly divergences use bars up to t; a partial week revised on completion is not look-ahead (6.1 item 6, ADR-033) | NFR-007, S2-T08 | Automated |
| TS-IND-240 | `unit_indicators_function_may_share_its_module_name` | `supertrend` the function is exported next to the module of the same name | S2-T08 | Automated |
| TS-IND-241 | `unit_divergence_private_macd_hist_equals_momentum_macd_hist` | `divergence._macd_hist` equals `momentum.macd().hist` to 1e-12 | S2-T08 | Automated |
| TS-IND-242 | `golden_indicators_double_run_in_subprocess_with_other_environment` | Same hashes in one process twice and in subprocesses with other PYTHONHASHSEED, TZ, LC_ALL | NFR-002, S2-T08 | Automated |
| TS-IND-243 | `unit_regen_golden_refuses_without_reason` | `scripts/regen-golden.sh` needs `--reason`, `--check` writes nothing and spares TradingView and hand-computed files | S2-T08 | Automated |
| TS-IND-244 | `unit_spec_test_plan_scenario_ids_are_unique` | No scenario ID repeats in TEST_PLAN | GD-009, S2-T08 | Automated |
| TS-IND-245 | `unit_spec_prd_ambiguity_ids_are_unique` | PRD section 17 A-ids are unique | GD-009, S2-T08 | Automated |
| TS-IND-246 | `unit_spec_architecture_adr_headings_are_unique` | ADR heading numbers are unique | GD-009, S2-T08 | Automated |
| TS-IND-247 | `unit_indicators_registry_exemptions_are_not_plain_functions` | Exempt names exist in `__all__`, have a reason, and are not functions | S2-T08 | Automated |
| TS-IND-248 | `unit_validate_fixtures_checks_the_synthetic_dataset_hash` | `scripts/validate-fixtures.sh` passes on the committed hash | S2-T08 | Automated |
| TS-IND-250 | `unit_snapshot_has_daily_weekly_levels_fib_divergence_flow_sections` | The document carries daily and weekly values, levels (52-week extremes, Supertrend invalidation), Fibonacci, divergences, flow and the config hash | FR-2xx, S2-T09 | Automated |
| TS-IND-251 | `unit_snapshot_as_of_t_is_identical_with_or_without_later_bars` | Snapshot bytes at t equal on truncated, full and future-perturbed bundles | NFR-007, S2-T09 | Automated |
| TS-IND-252 | `unit_snapshot_json_bytes_are_deterministic_sorted_and_rounded` | Same inputs give the same bytes; sorted keys; floats at 10 significant digits (ADR-056) | NFR-002, S2-T09 | Automated |
| TS-IND-253 | `unit_snapshot_covers_every_registered_series_indicator` | Each registered series indicator is in the snapshot or listed as a building block | FR-2xx, S2-T09 | Automated |
| TS-IND-254 | `unit_snapshot_uses_parameters_from_the_config` | A changed config value changes the values and the config hash | FR-2xx, S2-T09 | Automated |
| TS-IND-255 | `unit_snapshot_rejects_dates_without_bars` | No bar on or before the as-of date is an error; a later date uses the last bar | S2-T09 | Automated |
| TS-IND-256 | `it_snapshots_write_same_document_twice_is_skipped` | An identical second write leaves one row and reports `unchanged` | FR-2xx, S2-T09 | Automated |
| TS-IND-257 | `it_snapshots_write_different_document_for_same_key_raises` | A different document for the same run and symbol raises `SnapshotConflictError`; the stored row is untouched | FR-2xx, S2-T09 | Automated |
| TS-IND-258 | `it_snapshots_update_and_delete_rejected_by_append_only_trigger` | UPDATE and DELETE on `indicator_snapshots` fail with `append_only_violation` | FR-2xx, S2-T09 | Automated |
| TS-IND-259 | `it_snapshots_compute_and_store_skips_unknown_symbols_and_checks_config_hash` | Symbols without bars are skipped as `no_data`; a config whose hash differs from the run's is refused | FR-2xx, S2-T09 | Automated |

#### 10.3.12 Ripster EMA Clouds

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-IND-133 | `golden_ripster_clouds_handcomputed_fixture_top_bot_dir_pos_stack_match_every_bar` | Hand-computed case: stack flip in each direction, close inside a cloud, held and failed 8/9 pullback | FR-224, S2-T10 | Automated |
| TS-IND-134 | `unit_ripster_clouds_stack_flip_bars_since_stack_flip_counts_from_last_change_to_nonzero` | `rc_bars_since_stack_flip` is 0 on the flip bar, both directions | FR-224, S2-T10 | Automated |
| TS-IND-135 | `unit_ripster_clouds_ema_computed_on_hl2_for_all_ten_periods` | EMAs 8, 9, 5, 12, 34, 50, 72, 89, 180, 200 on `hl2` | FR-224, S2-T10 | Automated |
| TS-IND-136 | `unit_ripster_clouds_close_inside_cloud_pos_is_zero` | `pos` is 0 when close is inside the cloud, +1 above, -1 below | FR-224 | Automated |
| TS-IND-137 | `unit_ripster_pullback_held_low_tests_c1_within_3_bars_and_close_above_bot_flag_true` | Bullish held test of the 8/9 cloud | FR-224, S2-T10 | Automated |
| TS-IND-138 | `unit_ripster_pullback_failed_close_at_or_below_bot_c1_flag_false` | Bullish failed test | FR-224, S2-T10 | Automated |
| TS-IND-139 | `unit_ripster_pullback_stale_test_4_bars_ago_flag_false` | Boundary: 3 bars counts, 4 bars does not | FR-224 | Automated |
| TS-IND-140 | `unit_ripster_clouds_weekly_34_50_direction_uses_resampled_weekly_bars` | `rc_dir_w` computed on weekly bars, evidence only | FR-224 | Automated |
| TS-IND-141 | `golden_ripster_clouds_tradingview_parity_each_ema_within_0_01_after_200_bar_warmup` | All ten EMAs within 0.01 per bar versus the TradingView export, computed on the export's own bars, two tickers | FR-224, S2-T10 | Skipped: TradingView CSV exports with the Ripster EMA Clouds plots not yet provided by the owner (owner checklist item 3); manual: export the Ripster EMA Clouds indicator at default settings with OHLCV for the same two tickers on the daily chart to `tests/golden/tradingview/` and run `pytest tests/golden -k tradingview`. Release blocker at S9-T04 |
| TS-IND-142 | `golden_ripster_clouds_tradingview_parity_cloud_direction_matches_every_bar_after_warmup` | Every cloud direction identical on every bar after the first 200 | FR-224, S2-T10 | Skipped: same owner files as TS-IND-141; manual: same step |
| TS-IND-143 | `prop_ripster_clouds_top_ge_bot_for_every_cloud_after_warmup` | Property: `top >= bot` | FR-224, S2-T10 | Automated |
| TS-IND-144 | `prop_ripster_clouds_stack_nonzero_only_when_5_12_and_34_50_clouds_do_not_overlap` | Property: `stack` domain | FR-224, S2-T10 | Automated |
| TS-IND-145 | `unit_ripster_clouds_registered_with_no_look_ahead_harness` | The Ripster indicator is in the registry and passes the section 6 property | NFR-007, S2-T08, S2-T10 | Automated |
| TS-IND-146 | `unit_ripster_clouds_warmup_bars_are_nan_never_zero` | Fewer than 200 bars gives NaN for the 180/200 cloud | FR-224 | Automated |

### 10.4 Scoring, per factor (TS-SCR)

Each rule line in the Signal Engine Specification has one table-driven row. Boundary values are listed explicitly. All factor scores are validated to be in -100 to 100.

#### 10.4.0 Framework

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-SCR-001 | `unit_factor_result_score_101_raises_validation_error` | A factor returning 101 raises | FR-3xx, S3-T01 | Automated |
| TS-SCR-002 | `unit_factor_result_score_minus_101_raises_validation_error` | A factor returning -101 raises | FR-3xx, S3-T01 | Automated |
| TS-SCR-003 | `unit_factor_registry_every_config_factor_id_registered_and_reverse` | Config ids and registered factors match both ways | FR-3xx, S3-T01 | Automated |
| TS-SCR-004 | `unit_factor_result_contains_evidence_items_name_value_unit_reason_and_quality` | FactorResult shape | FR-3xx | Automated |
| TS-SCR-005 | `prop_factors_all_scores_within_minus_100_and_100_for_random_snapshots` | Range property for all 12 factors | FR-3xx | Automated: tests/unit/scoring/test_factor_properties.py |
| TS-SCR-006 | `unit_factor_reasons_one_deterministic_template_per_rule_that_fired` | Reasons come from templates, one per fired rule | FR-5xx | Automated: tests/unit/scoring/test_factor_properties.py |
| TS-SCR-007 | `prop_factors_all_truncation_does_not_change_score_at_t` | Factor-level no-look-ahead (section 6.2) | NFR-007 | Automated: tests/unit/scoring/test_factor_properties.py |
| TS-SCR-301 | `unit_config_equals_appendix_e_ignoring_comments_and_the_version_bump` | `config/scoring.yaml` equals BUILD_PROMPT Appendix E line for line (comments ignored, `scoring.version` 2) | spec 1.1.0, S3-T01 | Automated |
| TS-SCR-302 | `unit_config_scoring_version_is_2_for_spec_1_1_0` | The Ripster weights and block are a scoring change, so `scoring.version` is 2 | Spec Change Protocol, S3-T01 | Automated |
| TS-SCR-303 | `unit_config_ripster_block_values_match_appendix_e` | The `ripster` block parses into typed values (pairs, points summing to 100, lookback 3, penalty 10, gate) | FR-333, S3-T01 | Automated |
| TS-SCR-304 | `unit_config_ripster_block_is_strict` | Unknown, missing, or out-of-range `ripster` keys are rejected naming the key | FR-3xx, S3-T01 | Automated |
| TS-SCR-305 | `unit_config_twelve_factor_ids_in_weights_order_and_regime_multipliers_cover_ripster` | Twelve IDs in `weights` order; regime multipliers carry ripster | FR-316, S3-T01 | Automated |
| TS-SCR-306 | `unit_factor_quality_vocabulary_is_ok_degraded_missing_daily_estimate` | Quality vocabulary matches `factor_scores.quality`; registry iterates in config weight order | ADR-059, S3-T01 | Automated |
| TS-SCR-307 | `unit_factor_stub_raises_not_implemented_naming_its_owner_task` | Registry get, duplicate and empty IDs, Protocol, and the owner map; once S3-T02, T03, T04 and T14 landed no stub raising `NotImplementedError` is left (fundamentals stays a `missing` stub until S5-T04) | ADR-059, S3-T01 | Automated |
| TS-SCR-308 | `unit_factor_fundamentals_stub_returns_missing_with_score_zero` | Sprint 3 fundamentals is always `missing`, score 0, weight dropped | FR-315, S3-T01 | Automated |
| TS-SCR-309 | `unit_factor_result_missing_helper_scores_zero_with_missing_quality` | `FactorResult.missing`; a `missing` result with a nonzero score is rejected | FR-315, S3-T01 | Automated |
| TS-SCR-310 | `unit_snapshot_contains_every_input_path_of_the_factor` | Every declared input path of each factor exists in the snapshot and is non-null unless legitimately absent | S3-T01 audit | Automated |
| TS-SCR-311 | `unit_snapshot_new_daily_fields_match_independent_computations` | `prev_close`, `high`, `low`, `close_lag_3`, `ret_5`, `avg_dollar_volume_20d` hand-derived; null in warm-up | S3-T01 audit | Automated |
| TS-SCR-312 | `unit_snapshot_sma_cross_is_sma50_against_sma200_over_the_config_lookback` | Golden and death cross is SMA50 vs SMA200 (Factor 2) | FR-3xx, S3-T01 | Automated |
| TS-SCR-313 | `unit_snapshot_ripster_block_matches_independent_ema_clouds` | Ripster block (clouds, bias, stack, flip count, pullback, weekly direction) vs independent loops; warm-up null; configured lookback; schema 2 | FR-333, S3-T01 | Automated |
| TS-SCR-314 | `unit_factor_result_nan_inf_and_just_out_of_range_scores_raise` | NaN and infinities never become a score; results are frozen and strict; weight multiplier is positive and finite | ADR-059, S3-T01 | Automated |
| TS-SCR-315 | `unit_reason_number_formatting_is_consistent` | One number format in reasons (ints as is, floats 2 decimals); NaN rejected | FR-5xx, S3-T01 | Automated |
| TS-SCR-316 | `unit_factor_context_defaults_and_immutability` | `FactorContext` defaults and immutability; each factor module docstring lists its input paths | ADR-059, S3-T01 | Automated |
| TS-SCR-317 | `unit_config_architecture_13_1_mirrors_the_config_file` | The yaml in ARCHITECTURE 13.1 equals `config/scoring.yaml`, comments ignored | S3-T01 | Automated |
| TS-SCR-318 | `unit_factors_registry_is_complete_in_a_fresh_interpreter_without_other_imports` | One module per factor; the explicit list builds the full registry with no import side effects | ADR-059, S3-T01 | Automated |
| TS-SCR-319 | `unit_snapshot_contains_regime_confidence_and_selection_inputs` | ADX, the confidence deductions, and the selection gate inputs are in the snapshot | FR-3xx, S3-T01 | Automated |

#### 10.4.1 Factor 1: Supertrend

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-SCR-010 | `unit_supertrend_score_daily_up_base_plus_60` | `base = +60` when `st_dir_d == +1` | FR-3xx | Automated |
| TS-SCR-011 | `unit_supertrend_score_daily_down_base_minus_60` | `base = -60` when down | FR-3xx | Automated |
| TS-SCR-012 | `unit_supertrend_score_weekly_agrees_up_adds_25` | Weekly agreement, up | FR-3xx | Automated |
| TS-SCR-013 | `unit_supertrend_score_weekly_agrees_down_adds_minus_25` | Weekly agreement, down (`+25 * st_dir_d`) | FR-3xx | Automated |
| TS-SCR-014 | `unit_supertrend_score_weekly_conflict_up_adds_minus_15` | Weekly conflict, daily up | FR-3xx | Automated |
| TS-SCR-015 | `unit_supertrend_score_weekly_conflict_down_adds_plus_15` | Weekly conflict, daily down (`-15 * -1`) | FR-3xx | Automated |
| TS-SCR-016 | `unit_supertrend_score_flip_5_bars_ago_adds_freshness_15` | Boundary `bars_since_flip == 5` | FR-3xx, S3-T02 | Automated |
| TS-SCR-017 | `unit_supertrend_score_flip_6_bars_ago_adds_freshness_0` | Boundary `bars_since_flip == 6` | FR-3xx, S3-T02 | Automated |
| TS-SCR-018 | `unit_supertrend_score_fresh_flip_down_adds_minus_15` | Freshness sign follows direction | FR-3xx | Automated |
| TS-SCR-019 | `unit_supertrend_score_distance_4_0_atr_no_stretch_penalty` | Boundary: `|distance| == 4` is not over 4 | FR-3xx | Automated |
| TS-SCR-020 | `unit_supertrend_score_distance_4_01_atr_up_subtracts_10` | Stretch penalty, up | FR-3xx | Automated |
| TS-SCR-021 | `unit_supertrend_score_distance_4_01_atr_down_adds_10` | Stretch penalty, down | FR-3xx | Automated |
| TS-SCR-022 | `unit_supertrend_score_max_case_up_fresh_weekly_agree_equals_100` | 60 + 25 + 15 = 100, clipped | FR-3xx | Automated |
| TS-SCR-023 | `unit_supertrend_score_max_case_down_equals_minus_100` | Mirror extreme | FR-3xx | Automated |
| TS-SCR-024 | `unit_supertrend_score_evidence_includes_line_direction_bars_since_flip_distance` | Evidence content | FR-3xx, FR-5xx | Automated |

#### 10.4.2 Factor 2: SMA analysis

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-SCR-030 | `unit_sma_score_close_above_sma200_adds_30` | +30 | FR-3xx | Automated |
| TS-SCR-031 | `unit_sma_score_close_below_sma200_subtracts_30` | -30 | FR-3xx | Automated |
| TS-SCR-032 | `unit_sma_score_sma50_above_sma200_adds_25` | +25 | FR-3xx | Automated |
| TS-SCR-033 | `unit_sma_score_sma50_below_sma200_subtracts_25` | -25 | FR-3xx | Automated |
| TS-SCR-034 | `unit_sma_score_close_above_sma50_adds_20` | +20 | FR-3xx | Automated |
| TS-SCR-035 | `unit_sma_score_close_below_sma50_subtracts_20` | -20 | FR-3xx | Automated |
| TS-SCR-036 | `unit_sma_score_sma20_slope_5_bars_positive_adds_15` | +15 | FR-3xx | Automated |
| TS-SCR-037 | `unit_sma_score_sma20_slope_5_bars_negative_subtracts_15` | -15 | FR-3xx | Automated |
| TS-SCR-038 | `unit_sma_score_golden_cross_10_bars_ago_adds_10` | Boundary: a cross on the 10th bar of the window (as-of bar is bar 1) counts (A-26) | FR-3xx | Automated |
| TS-SCR-039 | `unit_sma_score_golden_cross_11_bars_ago_adds_0` | Boundary: the 11th bar does not count (A-26) | FR-3xx | Automated |
| TS-SCR-040 | `unit_sma_score_death_cross_within_10_bars_subtracts_10` | -10 | FR-3xx | Automated |
| TS-SCR-041 | `unit_sma_score_all_bullish_sum_100_clipped` | 30 + 25 + 20 + 15 + 10 = 100 | FR-3xx | Automated |
| TS-SCR-042 | `unit_sma_score_all_bearish_sum_minus_100_clipped` | Mirror | FR-3xx | Automated |
| TS-SCR-043 | `unit_sma_score_close_equal_to_sma_adds_neither_sign` | Tie handling is defined and tested (equal is neither above nor below) | FR-3xx | Automated |

#### 10.4.3 Factor 3: MACD

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-SCR-050 | `unit_macd_score_line_above_signal_adds_35` | +35 | FR-3xx | Automated |
| TS-SCR-051 | `unit_macd_score_line_below_signal_subtracts_35` | -35 | FR-3xx | Automated |
| TS-SCR-052 | `unit_macd_score_line_above_zero_adds_25` | +25 | FR-3xx | Automated |
| TS-SCR-053 | `unit_macd_score_line_below_zero_subtracts_25` | -25 | FR-3xx | Automated |
| TS-SCR-054 | `unit_macd_score_hist_rising_3_bars_adds_25` | +25 | FR-3xx | Automated |
| TS-SCR-055 | `unit_macd_score_hist_rising_2_bars_adds_0` | Boundary: 2 consecutive is not 3 | FR-3xx | Automated |
| TS-SCR-056 | `unit_macd_score_hist_falling_3_bars_subtracts_25` | -25 | FR-3xx | Automated |
| TS-SCR-057 | `unit_macd_score_bullish_cross_3_bars_ago_adds_15` | Boundary: a cross on the 3rd bar of the window counts (A-26) | FR-3xx | Automated |
| TS-SCR-058 | `unit_macd_score_bullish_cross_4_bars_ago_adds_0` | Boundary: the 4th bar does not count (A-26) | FR-3xx | Automated |
| TS-SCR-059 | `unit_macd_score_bearish_cross_within_3_bars_subtracts_15` | -15 | FR-3xx | Automated |
| TS-SCR-060 | `unit_macd_score_weekly_disagrees_with_daily_multiplies_by_0_75` | Weekly line versus signal disagrees | FR-3xx | Automated |
| TS-SCR-061 | `unit_macd_score_weekly_agrees_with_daily_multiplier_1_0` | No change when weekly agrees | FR-3xx | Automated |
| TS-SCR-062 | `unit_macd_score_weekly_macd_reported_as_evidence` | Weekly MACD values in evidence | FR-3xx | Automated |

#### 10.4.4 Factor 4: Divergences

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-SCR-070 | `unit_divergence_score_regular_bullish_rsi_adds_40` | RSI +40 | FR-3xx | Automated |
| TS-SCR-071 | `unit_divergence_score_regular_bearish_rsi_subtracts_40` | RSI -40 | FR-3xx | Automated |
| TS-SCR-072 | `unit_divergence_score_regular_bullish_macd_hist_adds_35` | MACD hist +35 | FR-3xx | Automated |
| TS-SCR-073 | `unit_divergence_score_regular_bullish_obv_adds_25` | OBV +25 | FR-3xx | Automated |
| TS-SCR-074 | `unit_divergence_score_hidden_bullish_rsi_counts_half_value_20` | Hidden counts at half | FR-3xx | Automated |
| TS-SCR-075 | `unit_divergence_score_hidden_bearish_obv_counts_half_value_minus_12_5` | Hidden bearish OBV | FR-3xx | Automated |
| TS-SCR-076 | `unit_divergence_score_same_type_on_weekly_multiplies_total_by_1_25` | Weekly confirmation multiplier | FR-3xx | Automated |
| TS-SCR-077 | `unit_divergence_score_sum_over_100_clipped_to_100` | Clip | FR-3xx | Automated |
| TS-SCR-078 | `unit_divergence_score_none_present_returns_zero` | No divergence | FR-3xx | Automated |
| TS-SCR-079 | `unit_divergence_score_opposite_signs_net_out` | Bullish RSI and bearish OBV combine | FR-3xx | Automated |
| TS-SCR-080 | `unit_divergence_score_second_pivot_16_bars_ago_not_counted` | Recency boundary: `t - p2` of 15 counts, 16 does not (A-26) | FR-3xx | Automated |
| TS-SCR-320 | `unit_sma_cross_boundary_10_bars_on_real_snapshots` | Real snapshots against an independent SMA50/SMA200 cross finder: counts on the 10th bar of the window, not the 11th | FR-3xx, S3-T02 | Automated |
| TS-SCR-321 | `unit_macd_cross_boundary_3_bars_on_real_snapshots` | Real snapshots against an independent MACD loop: counts on the 3rd bar, not the 4th | FR-3xx, S3-T02 | Automated |
| TS-SCR-322 | `unit_macd_histogram_run_boundary_2_and_3_bars_on_real_snapshots` | Histogram up or down 2 bars gives no run; 3 bars gives +1 or -1 (independent loop) | FR-3xx, S3-T02 | Automated |
| TS-SCR-323 | `unit_factors_1_to_4_on_real_snapshots_are_in_range_with_evidence` | Factors 1 to 4 on real snapshots: `ok`, in range, evidence with reasons, deterministic | FR-3xx, FR-5xx, S3-T02 | Automated |
| TS-SCR-324 | `unit_factors_1_to_4_on_a_short_history_degrade_or_go_missing_not_raise` | 40 bars: SMA missing (score 0), MACD degraded without weekly; no exception | FR-3xx, A-27, S3-T02 | Automated |
| TS-SCR-325 | `unit_factor_missing_and_degraded_inputs_follow_the_policy` | Null warm-up inputs give `missing`; null weekly, slope, ATR or distance give `degraded` with that part 0 (supertrend, sma, macd rows) | A-27, S3-T02 | Automated |
| TS-SCR-326 | `unit_factor_thresholds_and_points_come_from_the_config` | Freshness, stretch, cross windows, weekly multipliers, divergence points, hidden and weekly multipliers and recency are read from the config | FR-3xx, S3-T02 | Automated |

#### 10.4.5 Factor 5: Mean reversion

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-SCR-090 | `unit_mean_reversion_score_z_plus_2_5_z_part_minus_60` | Stretched up is bearish | FR-3xx | Automated |
| TS-SCR-091 | `unit_mean_reversion_score_z_minus_2_5_z_part_plus_60` | Stretched down is bullish | FR-3xx | Automated |
| TS-SCR-092 | `unit_mean_reversion_score_z_beyond_2_5_clipped_at_60` | `clip(z/2.5, -1, 1)` | FR-3xx | Automated |
| TS-SCR-093 | `unit_mean_reversion_score_z_zero_z_part_zero` | Neutral | FR-3xx | Automated |
| TS-SCR-094 | `unit_mean_reversion_score_rsi_30_rsi_part_plus_40` | Boundary at 30 | FR-3xx | Automated |
| TS-SCR-095 | `unit_mean_reversion_score_rsi_70_rsi_part_minus_40` | Boundary at 70 | FR-3xx | Automated |
| TS-SCR-096 | `unit_mean_reversion_score_rsi_50_rsi_part_zero_linear_midpoint` | Linear between | FR-3xx | Automated |
| TS-SCR-097 | `unit_mean_reversion_score_rsi_below_30_stays_plus_40` | No overshoot | FR-3xx | Automated |
| TS-SCR-098 | `unit_mean_reversion_score_pct_b_is_evidence_only_not_in_score` | `pct_b` does not change the score | FR-3xx | Automated |
| TS-SCR-099 | `unit_mean_reversion_score_stdev_zero_flat_series_returns_zero_degraded` | Zero stdev handled without error | FR-3xx | Automated |
| TS-SCR-360 | `unit_mean_reversion_score_parts_sum` | z_part + rsi_part, both signs and opposing parts; FR-307 example -100 | FR-307, S3-T03 | Automated |
| TS-SCR-361 | `unit_mean_reversion_evidence_and_reasons_use_templates` | Evidence names, units and rendered reasons | FR-5xx, S3-T03 | Automated |
| TS-SCR-362 | `unit_mean_reversion_null_inputs_degrade_or_go_missing` | One null input degrades, both null is `missing` | FR-307, S3-T03 | Automated |
| TS-SCR-363 | `unit_mean_reversion_on_real_snapshots_is_in_range_and_declares_inputs` | Computed snapshots score in range and equal the formula | FR-307, S3-T03 | Automated |

#### 10.4.6 Factor 6: Fibonacci

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-SCR-100 | `unit_fib_score_up_leg_near_38_2_and_holding_adds_60` | +60 | FR-3xx | Automated |
| TS-SCR-101 | `unit_fib_score_up_leg_near_50_and_holding_adds_70` | +70 | FR-3xx | Automated |
| TS-SCR-102 | `unit_fib_score_up_leg_near_61_8_and_holding_adds_80` | +80 | FR-3xx | Automated |
| TS-SCR-103 | `unit_fib_score_up_leg_close_below_78_6_subtracts_50` | Swing failed | FR-3xx | Automated |
| TS-SCR-104 | `unit_fib_score_up_leg_close_above_b_adds_20` | Leg resumed | FR-3xx | Automated |
| TS-SCR-105 | `unit_fib_score_up_leg_otherwise_zero` | No rule matches | FR-3xx | Automated |
| TS-SCR-106 | `unit_fib_score_near_boundary_exactly_half_atr_counts_as_near` | `abs(close - level) <= 0.5*atr14` | FR-3xx | Automated |
| TS-SCR-107 | `unit_fib_score_holding_requires_close_above_prior_close_and_low_ge_level_minus_half_atr` | Both `holding` conditions | FR-3xx | Automated |
| TS-SCR-108 | `unit_fib_score_down_leg_near_38_2_and_holding_subtracts_60` | Mirror of +60 | FR-3xx | Automated |
| TS-SCR-109 | `unit_fib_score_down_leg_near_50_and_holding_subtracts_70` | Mirror | FR-3xx | Automated |
| TS-SCR-110 | `unit_fib_score_down_leg_near_61_8_and_holding_subtracts_80` | Mirror | FR-3xx | Automated |
| TS-SCR-111 | `unit_fib_score_down_leg_close_above_78_6_adds_50` | Mirror of failure rule | FR-3xx | Automated |
| TS-SCR-112 | `unit_fib_score_down_leg_close_below_b_subtracts_20` | Mirror | FR-3xx | Automated |
| TS-SCR-113 | `unit_fib_score_no_leg_score_zero_quality_degraded` | No qualifying leg | FR-3xx | Automated |
| TS-SCR-114 | `unit_fib_score_evidence_includes_next_level_127_2_extension` | Next target evidence | FR-3xx, FR-5xx | Automated |
| TS-SCR-364 | `unit_fib_first_listed_rule_wins_when_two_levels_are_near` | Listed order decides when two levels are near (PRD A-28); both signs | FR-308, A-28, S3-T03 | Automated |
| TS-SCR-365 | `unit_fib_missing_price_inputs_make_the_factor_missing` | Null close, prior close, low, high or ATR is `missing` | FR-308, S3-T03 | Automated |
| TS-SCR-366 | `unit_fib_fail_rule_is_ignored_while_a_hold_rule_matches` | Hold rules precede the failure and resume rules; both signs | FR-308, A-28, S3-T03 | Automated |
| TS-SCR-367 | `unit_fib_on_real_snapshots_scores_in_range` | Computed snapshots: in range; no leg means `degraded` | FR-309, S3-T03 | Automated |
| TS-SCR-368 | `unit_fib_absent_extensions_leave_out_the_target_evidence` | No extensions in the snapshot: score unchanged, target items omitted | FR-308, S3-T03 | Automated |

#### 10.4.7 Factor 7: Support and resistance

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-SCR-120 | `unit_levels_score_rr_formula_room_above_vs_below_base_clip_60` | `rr = d_r / max(d_s, 0.25)`, `base = clip((rr-1)*40, -60, 60)` | FR-3xx | Automated |
| TS-SCR-121 | `unit_levels_score_d_s_zero_uses_floor_0_25` | Division floor | FR-3xx | Automated |
| TS-SCR-122 | `unit_levels_score_rr_1_0_base_zero` | Neutral | FR-3xx | Automated |
| TS-SCR-123 | `unit_levels_score_breakout_rel_volume_1_5_adds_40` | Boundary: relative volume exactly 1.5 | FR-3xx | Automated |
| TS-SCR-124 | `unit_levels_score_breakout_rel_volume_1_49_adds_0` | Boundary just below | FR-3xx | Automated |
| TS-SCR-125 | `unit_levels_score_breakout_level_not_intact_yesterday_adds_0` | Intact-yesterday condition | FR-3xx | Automated |
| TS-SCR-126 | `unit_levels_score_breakdown_rel_volume_1_5_subtracts_40` | -40 | FR-3xx | Automated |
| TS-SCR-127 | `unit_levels_score_total_clipped_to_100` | Base 60 plus breakout 40 | FR-3xx | Automated |
| TS-SCR-128 | `unit_levels_score_no_resistance_above_uses_52_week_high_level` | 52-week levels join the set | FR-3xx | Automated |
| TS-SCR-370 | `unit_levels_close_beyond_the_52_week_extreme_floors_distance_at_zero` | No resistance and close at or past the 52-week high gives `d_r` 0; mirror for support | FR-310, A-29, S3-T03 | Automated |
| TS-SCR-371 | `unit_levels_no_support_below_uses_52_week_low_level` | The 52-week low gives `d_s` when no support exists | FR-310, A-29, S3-T03 | Automated |
| TS-SCR-372 | `unit_levels_missing_inputs_make_the_factor_missing` | No levels block, close, ATR (or zero) or 52-week range is `missing` | FR-310, S3-T03 | Automated |
| TS-SCR-373 | `unit_levels_evidence_and_reasons_use_templates` | Evidence names, units and rendered reasons | FR-5xx, S3-T03 | Automated |
| TS-SCR-374 | `unit_levels_on_real_snapshots_matches_independent_rr` | Computed snapshots equal the rr formula | FR-310, S3-T03 | Automated |

#### 10.4.8 Factor 8: Volatility

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-SCR-130 | `unit_volatility_score_squeeze_up_trend_adds_30` | `+30 * st_dir_d` | FR-3xx | Automated |
| TS-SCR-131 | `unit_volatility_score_squeeze_down_trend_subtracts_30` | Direction sign | FR-3xx | Automated |
| TS-SCR-132 | `unit_volatility_score_squeeze_boundary_rank_15_is_not_squeeze` | `bbw_rank < 15` strict | FR-3xx | Automated |
| TS-SCR-133 | `unit_volatility_score_expansion_with_move_in_trend_direction_adds_20` | `+20 * st_dir_d` | FR-3xx | Automated |
| TS-SCR-134 | `unit_volatility_score_expansion_move_against_trend_adds_0` | Move over 3 bars opposes direction | FR-3xx | Automated |
| TS-SCR-135 | `unit_volatility_score_atr_pct_rank_above_90_halves_score` | Multiplier 0.5 | FR-3xx | Automated |
| TS-SCR-136 | `unit_volatility_score_atr_pct_rank_exactly_90_no_halving` | Boundary | FR-3xx | Automated |
| TS-SCR-137 | `unit_volatility_score_neither_squeeze_nor_expansion_returns_zero` | No rule | FR-3xx | Automated |
| TS-SCR-138 | `unit_volatility_evidence_expected_1d_move_equals_atr14` | Risk evidence on every card | FR-3xx, FR-7xx | Automated |
| TS-SCR-380 | `unit_volatility_expansion_rank_85_is_not_expansion` | `bbw_rank > 85` is strict even with the flag set | FR-311, S3-T03 | Automated |
| TS-SCR-381 | `unit_volatility_expansion_needs_the_rising_flag` | A high rank without the rising flag scores 0 | FR-311, S3-T03 | Automated |
| TS-SCR-382 | `unit_volatility_null_atr_rank_or_atr_degrades` | Null ATR rank or ATR degrades; the score stays | FR-311, S3-T03 | Automated |
| TS-SCR-383 | `unit_volatility_missing_direction_or_rank_is_missing` | No direction or band width rank is `missing` | FR-311, S3-T03 | Automated |
| TS-SCR-384 | `unit_volatility_evidence_and_reasons_use_templates` | Rendered reasons for every evidence item | FR-5xx, S3-T03 | Automated |
| TS-SCR-385 | `unit_volatility_on_real_snapshots_agrees_with_snapshot_flags` | Computed snapshots: in range, squeeze equals the flag, score equals the rules | FR-311, S3-T03 | Automated |
| TS-SCR-386 | `unit_volatility_null_risk_inputs_are_left_out_of_the_evidence` | Null ATR %, HV20 and band width drop their items; score unchanged | FR-311, S3-T03 | Automated |
| TS-SCR-390 | `unit_factors_5_to_8_are_pure_and_deterministic` | Same snapshot same result, snapshot not mutated, JSON-safe, reasons and units set | ADR-061, S3-T03 | Automated |
| TS-SCR-391 | `unit_factors_5_to_8_read_only_declared_inputs` | A snapshot reduced to the declared input paths gives the same result | ADR-061, S3-T03 | Automated |

#### 10.4.9 Factor 9: Volume oscillator

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-SCR-140 | `unit_volume_osc_score_positive_vo_rising_price_vo_part_positive` | Rising volume confirms an up move | FR-3xx | Automated |
| TS-SCR-141 | `unit_volume_osc_score_positive_vo_falling_price_vo_part_negative` | Selling on rising volume | FR-3xx, S3-T04 | Automated |
| TS-SCR-142 | `unit_volume_osc_score_negative_vo_rising_price_vo_part_negative` | Rally on fading volume | FR-3xx | Automated |
| TS-SCR-143 | `unit_volume_osc_score_negative_vo_falling_price_vo_part_positive` | Decline on fading volume | FR-3xx | Automated |
| TS-SCR-144 | `unit_volume_osc_score_vo_part_clipped_at_60` | `clip(vo*2, -60, 60)` | FR-3xx | Automated |
| TS-SCR-145 | `unit_volume_osc_score_ret5_zero_vo_part_zero` | `sign(0) == 0` | FR-3xx | Automated |
| TS-SCR-146 | `unit_volume_osc_score_obv_slope_positive_adds_40` | `obv_part` | FR-3xx | Automated |
| TS-SCR-147 | `unit_volume_osc_score_obv_slope_negative_subtracts_40` | `obv_part` | FR-3xx | Automated |
| TS-SCR-148 | `unit_volume_osc_score_total_clipped_to_100` | Clip | FR-3xx | Automated |
| TS-SCR-400 | `unit_volume_osc_null_input_is_missing_score_zero` | Any of `vo`, `ret5`, `obv_slope` in warm-up gives a missing factor | FR-312, S3-T04 | Automated |
| TS-SCR-401 | `unit_volume_osc_evidence_lists_inputs_and_parts_with_reasons` | Evidence has vo, ret5, OBV sign, vo_part, obv_part | FR-312, S3-T04 | Automated |
| TS-SCR-402 | `unit_volume_osc_reason_names_confirm_or_fade` | The vo_part reason says confirms or fades | FR-312, S3-T04 | Automated |
| TS-SCR-403 | `unit_volume_osc_input_paths_resolve` | Declared input paths resolve | FR-312, S3-T04 | Automated |
| TS-SCR-404 | `unit_volume_osc_pure_and_deterministic` | Same snapshot, equal results, no mutation | FR-301, S3-T04 | Automated |

#### 10.4.10 Factor 10: Buy / sell volume

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-SCR-150 | `unit_flow_score_delta_pct_10_clip_50_plus_cmf_clip_50` | Both parts and both clips | FR-3xx | Automated |
| TS-SCR-151 | `unit_flow_score_delta_pct_10_0_2_clipped_at_50` | `0.2*300 = 60` clips to 50 | FR-3xx | Automated |
| TS-SCR-152 | `unit_flow_score_cmf20_negative_part_clipped_at_minus_50` | Clip low | FR-3xx | Automated |
| TS-SCR-153 | `unit_flow_score_quality_intraday_weight_multiplier_1_0` | No weight change | FR-3xx | Automated |
| TS-SCR-154 | `unit_flow_score_quality_daily_estimate_weight_multiplier_0_6` | Weight times 0.6 | FR-3xx, S3-T04 | Automated |
| TS-SCR-155 | `unit_flow_score_quality_stored_and_shown_in_evidence` | Quality visible in evidence | FR-3xx, FR-7xx | Automated |
| TS-SCR-156 | `unit_flow_score_accumulation_distribution_days_reported_as_evidence` | 20-session counts | FR-3xx | Automated |
| TS-SCR-157 | `unit_flow_score_trades_quality_path_accepts_provider_flag` | Optional upgrade is accepted by the interface | FR-3xx, A§7 | Automated |
| TS-SCR-405 | `unit_flow_null_input_is_missing_score_zero` | `delta_pct_10` or `cmf20` in warm-up gives a missing factor | FR-313, S3-T04 | Automated |
| TS-SCR-406 | `unit_flow_unknown_quality_is_rejected` | A quality outside intraday, daily_estimate, trades raises ValueError | FR-313, S3-T04 | Automated |
| TS-SCR-407 | `unit_flow_null_day_counts_leave_out_evidence_items` | Null accumulation or distribution counts are left out; score unchanged | FR-313, S3-T04 | Automated |
| TS-SCR-408 | `unit_flow_evidence_lists_delta_and_cmf_with_reasons` | Evidence has delta_pct_10 and cmf_20 with formatted reasons | FR-313, S3-T04 | Automated |
| TS-SCR-409 | `unit_flow_input_paths_resolve_and_pure` | Declared paths resolve; compute is pure | FR-301, S3-T04 | Automated |

#### 10.4.11 Factor 11: Fundamentals overlay

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-SCR-160 | `unit_fundamentals_score_revenue_growth_minus_10pct_gives_minus_20` | Linear anchor low | FR-3xx, S5-T04 | Automated |
| TS-SCR-161 | `unit_fundamentals_score_revenue_growth_plus_20pct_gives_plus_20` | Linear anchor high | FR-3xx | Automated |
| TS-SCR-162 | `unit_fundamentals_score_revenue_growth_plus_5pct_interpolates_linearly` | Midpoint | FR-3xx | Automated |
| TS-SCR-163 | `unit_fundamentals_score_revenue_growth_beyond_range_clips_at_20` | Clip | FR-3xx | Automated |
| TS-SCR-164 | `unit_fundamentals_score_eps_growth_minus_20_to_plus_30_maps_minus_20_to_plus_20` | Anchors | FR-3xx | Automated |
| TS-SCR-165 | `unit_fundamentals_score_gross_margin_change_minus_3pt_to_plus_3pt_maps_minus_15_to_plus_15` | Anchors | FR-3xx | Automated |
| TS-SCR-166 | `unit_fundamentals_score_fcf_margin_minus_5_to_plus_20_maps_minus_15_to_plus_15` | Anchors | FR-3xx | Automated |
| TS-SCR-167 | `unit_fundamentals_score_net_debt_ebitda_le_1_gives_plus_10` | Boundary | FR-3xx | Automated |
| TS-SCR-168 | `unit_fundamentals_score_net_debt_ebitda_ge_4_gives_minus_10` | Boundary | FR-3xx | Automated |
| TS-SCR-169 | `unit_fundamentals_score_net_debt_ebitda_2_5_interpolates_linearly` | Between | FR-3xx | Automated |
| TS-SCR-170 | `unit_fundamentals_score_valuation_10th_percentile_gives_plus_20` | Valuation anchor | FR-3xx | Automated |
| TS-SCR-171 | `unit_fundamentals_score_valuation_90th_percentile_gives_minus_20` | Valuation anchor | FR-3xx | Automated |
| TS-SCR-172 | `unit_fundamentals_score_negative_earnings_uses_ev_sales_percentile` | Valuation basis switch | FR-3xx | Automated |
| TS-SCR-173 | `unit_fundamentals_score_sum_clipped_to_minus_100_and_100` | Sum of sub-scores clip | FR-3xx | Automated |
| TS-SCR-174 | `unit_fundamentals_score_etf_quality_missing_no_score` | QQQ, SPY | FR-3xx | Automated |
| TS-SCR-175 | `unit_fundamentals_score_older_than_120_days_quality_degraded_weight_halved` | Boundary 120 versus 121 days | FR-3xx | Automated |
| TS-SCR-176 | `it_fundamentals_ingest_rows_stored_with_known_at_point_in_time` | `known_at` column | FR-3xx, NFR-007 | Automated |
| TS-SCR-177 | `it_fundamentals_query_as_of_date_before_known_at_does_not_see_row` | Point in time | FR-3xx, S5-T04 | Automated |
| TS-SCR-178 | `unit_fundamentals_days_to_earnings_stored_in_trading_days_not_in_score` | Event-risk input, excluded from score | FR-3xx | Automated |
| TS-SCR-179 | `unit_fundamentals_refresh_weekly_and_day_after_earnings` | Refresh schedule logic | FR-3xx, FR-1xx | Automated: tests/unit/test_ingest_plan.py, tests/integration/test_ingest.py |

#### 10.4.12 Factor 12: Ripster EMA Clouds

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-SCR-180 | `unit_ripster_score_close_above_c3_bias_adds_30` | `bias` = +30 | FR-333 | Automated |
| TS-SCR-181 | `unit_ripster_score_close_below_c3_bias_subtracts_30` | `bias` = -30 | FR-333 | Automated |
| TS-SCR-182 | `unit_ripster_score_close_inside_c3_pos_0_bias_is_0` | `pos(c3)` = 0 scores 0 for `bias` | FR-333, S3-T14 | Automated |
| TS-SCR-183 | `unit_ripster_score_c2_bullish_trend_adds_20` | `trend` = +20 | FR-333 | Automated |
| TS-SCR-184 | `unit_ripster_score_c2_bearish_trend_subtracts_20` | `trend` = -20 | FR-333 | Automated |
| TS-SCR-185 | `unit_ripster_score_c2_fully_above_c3_stacking_adds_20` | `stack` = +1 | FR-333 | Automated |
| TS-SCR-186 | `unit_ripster_score_c2_fully_below_c3_stacking_subtracts_20` | `stack` = -1 | FR-333 | Automated |
| TS-SCR-187 | `unit_ripster_score_c2_overlapping_c3_stacking_is_0` | Overlapping clouds give 0 | FR-333 | Automated |
| TS-SCR-188 | `unit_ripster_score_c3_bullish_mid_adds_10` | `mid` = +10 | FR-333 | Automated |
| TS-SCR-189 | `unit_ripster_score_c3_bearish_mid_subtracts_10` | `mid` = -10 | FR-333 | Automated |
| TS-SCR-190 | `unit_ripster_score_close_above_c5_long_adds_10` | `long` = +10 | FR-333 | Automated |
| TS-SCR-191 | `unit_ripster_score_close_below_c5_long_subtracts_10` | `long` = -10 | FR-333 | Automated |
| TS-SCR-192 | `unit_ripster_score_close_inside_c5_long_is_0` | `pos(c5)` = 0 | FR-333 | Automated |
| TS-SCR-193 | `unit_ripster_score_pullback_held_low_2_bars_ago_close_above_bot_c1_adds_10` | Held bullish pullback | FR-333, S3-T14 | Automated |
| TS-SCR-194 | `unit_ripster_score_pullback_failed_close_at_or_below_bot_c1_is_0` | Failed bullish pullback | FR-333, S3-T14 | Automated |
| TS-SCR-195 | `unit_ripster_score_pullback_stale_test_4_bars_ago_is_0` | Stale test (4 bars ago) does not count | FR-333, S3-T14 | Automated |
| TS-SCR-196 | `unit_ripster_score_pullback_test_3_bars_ago_counts` | Boundary, resolved with PRD A-25: the window is t-2..t, so a test 2 bars ago (the oldest bar of the 3-bar window) counts and a test 3 bars ago (t-3) does not | FR-333 | Automated |
| TS-SCR-197 | `unit_ripster_score_pullback_bearish_held_stack_minus_1_high_at_or_above_bot_c1_close_below_top_c1_subtracts_10` | Held bearish pullback | FR-333 | Automated |
| TS-SCR-198 | `unit_ripster_score_pullback_bearish_failed_close_at_or_above_top_c1_is_0` | Failed bearish pullback | FR-333 | Automated |
| TS-SCR-199 | `unit_ripster_score_pullback_stack_0_is_0_even_when_c1_tested` | Pullback requires `stack != 0` | FR-333 | Automated |
| TS-SCR-200 | `unit_ripster_score_all_components_bullish_maximum_30_20_20_10_10_10_is_100` | Upper bound | FR-333 | Automated |
| TS-SCR-201 | `unit_ripster_score_all_components_bearish_maximum_is_minus_100` | Lower bound | FR-333 | Automated |
| TS-SCR-202 | `unit_ripster_score_c4_72_89_cloud_is_evidence_only_not_scored` | Changing the 72/89 cloud leaves the score unchanged | FR-333 | Automated |
| TS-SCR-203 | `unit_ripster_score_pullback_lookback_read_from_config_ripster_key` | `ripster.pullback_lookback_bars` | FR-333, A§13 | Automated |
| TS-SCR-204 | `unit_ripster_score_evidence_lists_six_components_and_derived_rc_values` | Components and `rc_*` values in the evidence | FR-333, FR-5xx | Automated |
| TS-SCR-420 | `unit_ripster_score_clip_to_plus_minus_100_when_points_exceed` | Sum above 100 or below -100 is clipped | FR-333, S3-T14 | Automated |
| TS-SCR-421 | `unit_ripster_score_points_read_from_config_ripster_key` | `ripster.points` sets every component | FR-333, S3-T14 | Automated |
| TS-SCR-422 | `unit_ripster_score_reasons_are_deterministic_and_name_the_rule` | Reason templates, one per rule line | FR-333, S3-T14 | Automated |
| TS-SCR-423 | `unit_ripster_score_missing_core_input_is_missing_quality_score_zero` | Null bias, stack, c2 or c3 direction (under 50 bars) gives `missing`, score 0 | FR-333, A-31, S3-T14 | Automated |
| TS-SCR-424 | `unit_ripster_score_c5_not_defined_yet_scores_long_zero_and_is_degraded` | Null 180/200 position (50 to 199 bars): `long` 0, quality `degraded` | FR-333, A-31, S3-T14 | Automated |
| TS-SCR-425 | `unit_ripster_score_is_pure_and_does_not_mutate_the_snapshot` | Purity | FR-333, S3-T14 | Automated |
| TS-SCR-426 | `unit_ripster_score_pullback_bearish_end_to_end_held_failed_and_stale` | Bearish held, failed and stale tests from hand-built bars | FR-333, S3-T14 | Automated |
| TS-SCR-427 | `unit_ripster_score_on_computed_snapshot_reads_every_declared_input` | Factor on `compute_snapshot` output equals an independent evaluation of the rule lines | FR-333, S3-T14 | Automated |
| TS-SCR-428 | `unit_ripster_score_registry_factor_is_the_module_factor` | Registry `ripster` is the implemented factor, not the stub | FR-333, S3-T14 | Automated |
| TS-SCR-429 | `unit_ripster_score_null_cloud_edges_and_weekly_direction_stay_null_in_evidence` | Null edges and weekly direction stay null in the evidence | FR-333, FR-5xx, S3-T14 | Automated |
| TS-SCR-430 | `unit_confidence_stack_penalty_rule_lines (opposing)` | `confidence_stack_penalty` is 10 when `rc_stack == -st_dir_d`, both signs (helper for TS-CMP-031) | FR-335, S3-T14 | Automated |
| TS-SCR-431 | `unit_confidence_stack_penalty_rule_lines (same sign or zero)` | No deduction for same sign or `rc_stack` 0 (helper for TS-CMP-032) | FR-335, S3-T14 | Automated |
| TS-SCR-432 | `unit_confidence_stack_penalty_reads_amount_from_config` | `ripster.confidence_stack_conflict_penalty` | FR-335, S3-T14 | Automated |
| TS-SCR-433 | `unit_confidence_stack_penalty_null_input_gives_no_deduction` | Warm-up nulls never deduct | FR-335, S3-T14 | Automated |

### 10.5 Regime and weights (TS-REG)

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-REG-001 | `unit_regime_classify_adx_25_is_trending` | Boundary: ADX >= 25 | FR-3xx, S5-T05 | Automated |
| TS-REG-002 | `unit_regime_classify_adx_24_99_is_transitional` | Just below 25 | FR-3xx | Automated |
| TS-REG-003 | `unit_regime_classify_adx_20_is_transitional` | Boundary: ranging is `< 20` | FR-3xx | Automated |
| TS-REG-004 | `unit_regime_classify_adx_19_99_is_ranging` | Just below 20 | FR-3xx | Automated |
| TS-REG-005 | `unit_weights_base_sum_equals_100` | Twelve base weights sum to 100 | FR-3xx, A§13 | Automated |
| TS-REG-006 | `unit_config_weights_not_summing_to_100_fails_validation_naming_key` | Schema rejects | FR-3xx, S0-T09 | Automated |
| TS-REG-007 | `unit_weights_multiplier_table_every_cell_trending_matches_spec` | One parametrized row per cell, trending column (12 cells) | FR-3xx, S5-T05 | Automated |
| TS-REG-008 | `unit_weights_multiplier_table_every_cell_ranging_matches_spec` | Ranging column (12 cells) | FR-3xx, S5-T05 | Automated |
| TS-REG-009 | `unit_weights_multiplier_table_every_cell_transitional_all_1_0` | Transitional column (12 cells) | FR-3xx, S5-T05 | Automated |
| TS-REG-010 | `unit_weights_renormalize_after_regime_multipliers_sum_exactly_100` | Renormalization | FR-3xx | Automated |
| TS-REG-011 | `unit_weights_event_adjust_days_to_earnings_5_multiplies_fundamentals_1_5` | Boundary: 5 trading days | FR-3xx | Automated |
| TS-REG-012 | `unit_weights_event_adjust_days_to_earnings_6_no_change` | Boundary: 6 | FR-3xx | Automated |
| TS-REG-013 | `unit_weights_event_adjust_sets_event_risk_flag` | `event_risk` flag | FR-3xx, US-010 | Automated |
| TS-REG-014 | `unit_weights_event_adjust_applied_after_regime_before_renormalize` | Order of operations | FR-3xx | Automated |
| TS-REG-015 | `unit_thresholds_fundamentals_score_minus_40_raises_buy_threshold_5` | Boundary: `<= -40` | FR-3xx | Automated |
| TS-REG-016 | `unit_thresholds_fundamentals_score_minus_39_no_buy_shift` | Just above | FR-3xx | Automated |
| TS-REG-017 | `unit_thresholds_fundamentals_score_plus_40_lowers_sell_threshold_5` | Boundary: `>= +40` | FR-3xx | Automated |
| TS-REG-018 | `unit_market_regime_both_benchmarks_down_is_risk_off_buy_plus_5` | QQQ and SPY down | FR-3xx | Automated |
| TS-REG-019 | `unit_market_regime_both_benchmarks_up_is_risk_on_sell_minus_5` | Both up | FR-3xx | Automated |
| TS-REG-020 | `unit_market_regime_mixed_is_neutral_no_change` | One up one down | FR-3xx | Automated |
| TS-REG-021 | `unit_thresholds_adjustments_stack_risk_off_plus_weak_fundamentals_buy_75` | 65 + 5 + 5 | FR-3xx, S5-T05 | Automated |
| TS-REG-022 | `unit_thresholds_adjustments_stack_risk_on_plus_strong_fundamentals_sell_25` | 35 - 5 - 5 | FR-3xx | Automated |
| TS-REG-023 | `unit_regime_adjustments_list_records_every_fired_adjustment` | Stored list includes regime, earnings, threshold shifts | FR-3xx, FR-5xx | Automated |
| TS-REG-024 | `prop_weights_after_any_adjustment_combination_sum_to_100` | All combinations of regime, event, missing factors | FR-3xx, S5-T05 | Automated |
| TS-REG-025 | `unit_weights_missing_factor_redistributes_proportionally_across_others` | ETF fundamentals missing | FR-3xx | Automated |
| TS-REG-026 | `unit_weights_degraded_factor_weight_halved_then_renormalized` | Fundamentals older than 120 days | FR-3xx | Automated |
| TS-REG-027 | `unit_weights_daily_estimate_flow_multiplier_0_6_then_renormalized` | Flow weight times 0.6 | FR-3xx | Automated |
| TS-REG-028 | `unit_weights_all_but_one_factor_missing_remaining_weight_100` | Extreme redistribution | FR-3xx | Automated |
| TS-REG-029 | `unit_weights_sprint3_defaults_all_multipliers_1_fundamentals_missing_paths_exist` | Code paths exist with injected values | FR-3xx, S3-T05 | Automated |
| TS-REG-030 | `it_regime_benchmarks_spy_qqq_used_even_when_not_on_watchlist` | Market regime source | FR-3xx, FR-0xx | Automated |
| TS-REG-031 | `unit_weights_base_ripster_is_10_and_supertrend_is_20` | New base weights: supertrend 20, sma 7, macd 8, divergence 9, mean_reversion 7, fibonacci 5, levels 7, volatility 4, volume_osc 6, flow 9, fundamentals 8, ripster 10 | FR-3xx, A§13, S3-T14 | Automated |
| TS-REG-032 | `unit_weights_multiplier_ripster_trending_1_20_ranging_0_70_transitional_1_00` | Ripster row of the regime table | FR-3xx, S5-T05 | Automated |
| TS-REG-033 | `unit_config_ripster_block_missing_key_fails_validation_naming_key` | `ripster` block keys validated by the schema (twelve weights) | FR-3xx, S0-T09 | Automated: `tests/unit/test_scoring_config.py` |
| TS-REG-700 | `unit_config_ripster_nested_key_and_twelfth_weight_required` | A missing cloud, a missing points key or a missing `weights.ripster` fails validation naming the key | FR-3xx, S9-T02 | Automated: `tests/unit/test_scoring_config.py` |
| TS-REG-101 | `unit_weights_adjustments_name_regime_when_it_tilts` | Adjustments list names the regime when multipliers differ from 1.0; empty for transitional or no regime | FR-318, FR-323, S3-T05 | Automated |
| TS-REG-102 | `unit_regime_classify_null_or_nan_adx_is_transitional` | ADX in warm-up gives no tilt | FR-317, S3-T05 | Automated |
| TS-REG-103 | `unit_regime_classify_thresholds_read_from_config` | `regime.trending_min` and `regime.ranging_max` drive the boundaries | FR-317, S3-T05 | Automated |
| TS-REG-104 | `unit_weights_results_must_cover_exactly_the_factor_ids` | Absent, unknown or mislabelled result is a ValueError | FR-324, S3-T05 | Automated |
| TS-REG-105 | `unit_weights_all_factors_missing_raises_no_scorable_factors` | No composite without a scorable factor | FR-324, S3-T05 | Automated |
| TS-REG-106 | `unit_weights_result_is_frozen_with_read_only_mappings` | Frozen record, read-only mappings | FR-318, S3-T05 | Automated |
| TS-REG-107 | `unit_regime_multipliers_unknown_regime_raises` | Unknown regime name is a ValueError naming it | FR-318, S3-T05 | Automated |
| TS-REG-108 | `unit_weights_event_adjust_negative_days_to_earnings_no_change` | A past earnings date is not an event | FR-319, S3-T05 | Automated |
| TS-REG-109 | `unit_weights_event_risk_flag_from_context_without_weight_change` | Injected `event_risk` is carried through | FR-319, S3-T05 | Automated |

### 10.6 Composite, display, bands, confidence (TS-CMP)

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-CMP-001 | `unit_composite_compute_weighted_mean_over_non_missing_factors` | `sum(w*s)/sum(w)` | FR-3xx | Automated |
| TS-CMP-002 | `unit_composite_compute_contributions_sum_to_composite_within_1e9` | `contribution = weight*score/100` | FR-3xx, S3-T05 | Automated |
| TS-CMP-003 | `unit_composite_compute_removing_factor_redistributes_weight_proportionally` | Missing factor | FR-3xx, S3-T05 | Automated |
| TS-CMP-004 | `unit_display_compute_composite_zero_is_50_0` | `round((c+100)/2, 1)` | FR-3xx, S3-T05 | Automated |
| TS-CMP-005 | `unit_display_compute_composite_plus_100_is_100` | Upper bound | FR-3xx | Automated |
| TS-CMP-006 | `unit_display_compute_composite_minus_100_is_0` | Lower bound | FR-3xx | Automated |
| TS-CMP-007 | `unit_display_compute_rounds_to_one_decimal_half_even_defined` | Rounding rule is defined and tested | FR-3xx | Automated |
| TS-CMP-008 | `unit_band_assign_80_0_strong_buy` | Boundary | FR-3xx | Automated |
| TS-CMP-009 | `unit_band_assign_79_9_buy` | Boundary | FR-3xx | Automated |
| TS-CMP-010 | `unit_band_assign_65_0_buy` | Boundary | FR-3xx | Automated |
| TS-CMP-011 | `unit_band_assign_64_9_neutral_leaning_up` | Boundary | FR-3xx | Automated |
| TS-CMP-012 | `unit_band_assign_50_0_neutral_leaning_up` | Boundary | FR-3xx | Automated |
| TS-CMP-013 | `unit_band_assign_49_9_neutral_leaning_down` | Boundary | FR-3xx | Automated |
| TS-CMP-014 | `unit_band_assign_35_1_neutral_leaning_down` | Boundary | FR-3xx | Automated |
| TS-CMP-015 | `unit_band_assign_35_0_sell` | Boundary | FR-3xx | Automated |
| TS-CMP-016 | `unit_band_assign_20_1_sell` | Boundary | FR-3xx | Automated |
| TS-CMP-017 | `unit_band_assign_20_0_strong_sell` | Boundary | FR-3xx | Automated |
| TS-CMP-018 | `unit_band_assign_0_0_strong_sell` | Boundary | FR-3xx | Automated |
| TS-CMP-019 | `prop_band_assign_every_display_value_maps_to_exactly_one_band` | No gaps or overlaps over 0.0 to 100.0 step 0.1 | FR-3xx | Automated |
| TS-CMP-020 | `unit_confidence_agreement_share_of_weight_with_same_sign_as_composite` | Agreement in 0..1 | FR-3xx | Automated |
| TS-CMP-021 | `unit_confidence_all_factors_agree_is_100_before_penalties` | Upper bound | FR-3xx | Automated |
| TS-CMP-022 | `unit_confidence_atr_pct_rank_above_90_subtracts_15` | Penalty | FR-3xx | Automated |
| TS-CMP-023 | `unit_confidence_any_factor_degraded_subtracts_10` | Penalty | FR-3xx | Automated |
| TS-CMP-024 | `unit_confidence_weekly_direction_differs_from_daily_subtracts_10` | Penalty | FR-3xx | Automated |
| TS-CMP-025 | `unit_confidence_event_risk_subtracts_10` | Penalty | FR-3xx | Automated |
| TS-CMP-026 | `unit_confidence_all_penalties_stack_subtracts_55` | Sum of penalties (15 + 10 + 10 + 10 + 10) | FR-3xx | Automated |
| TS-CMP-027 | `unit_confidence_clipped_to_0_when_penalties_exceed_agreement` | Lower clip | FR-3xx | Automated |
| TS-CMP-028 | `unit_confidence_zero_composite_sign_handling_defined` | A composite of exactly 0 has a defined agreement rule | FR-3xx | Automated |
| TS-CMP-029 | `unit_confidence_missing_factors_excluded_from_agreement_denominator` | Weight base is over non-missing factors | FR-3xx | Automated |
| TS-CMP-030 | `prop_composite_all_stages_outputs_in_range_for_random_factor_scores` | Composite -100..100, display 0..100, confidence 0..100 | FR-3xx | Automated |
| TS-CMP-031 | `unit_confidence_ripster_stack_opposes_daily_supertrend_subtracts_10` | `rc_stack == -st_dir_d`: confidence reduced by 10 and the deduction is shown | FR-335, S3-T14 | Automated |
| TS-CMP-032 | `unit_confidence_ripster_stack_same_sign_or_zero_no_deduction` | `st_dir_d` = +1 with `rc_stack` = +1 or 0 gives no Ripster deduction | FR-335 | Automated |
| TS-CMP-033 | `unit_confidence_ripster_worked_example_agreement_0_80_gives_70` | Agreement 0.80, `st_dir_d` = -1, `rc_stack` = +1 gives 80 - 10 = 70 | FR-335 | Automated |
| TS-CMP-101 | `unit_scorecard_worked_example_end_to_end` | Composite 3000/92, display 66.3, Buy, confidence 6200/92 on a hand example | FR-324 to FR-327, S3-T05 | Automated |
| TS-CMP-102 | `unit_scorecard_is_frozen_with_read_only_mappings` | Frozen record, read-only mappings | FR-328, S3-T05 | Automated |
| TS-CMP-103 | `unit_scorecard_injected_regime_applies_multipliers_adx_regime_reported` | `regime` from ADX, `regime_applied` from the context | FR-317, FR-318, S3-T05 | Automated |
| TS-CMP-104 | `unit_scorecard_earnings_sets_event_risk_adjustment_and_deduction` | Earnings in 3 days: flag, adjustment text, confidence minus 10 | FR-319, FR-327, S3-T05 | Automated |
| TS-CMP-105 | `unit_scorecard_all_missing_raises` | NoScorableFactorsError | FR-324, S3-T05 | Automated |
| TS-CMP-106 | `unit_scorecard_missing_adx_regime_is_transitional` | Null ADX labels the regime transitional | FR-317, S3-T05 | Automated |
| TS-CMP-107 | `unit_scorecard_deterministic_and_inputs_not_mutated` | Equal cards for equal inputs; inputs untouched | FR-329, S3-T05 | Automated |
| TS-CMP-108 | `unit_scorecard_deductions_listed_in_order_with_reasons` | Order: atr, degraded, weekly, ripster, event; each has a reason | FR-327, S3-T05 | Automated |
| TS-CMP-110 | `unit_band_labels_match_spec` | Band strings are the spec labels | FR-326, S3-T05 | Automated |
| TS-CMP-111 | `unit_band_edges_follow_config_thresholds` | Buy floor and Sell ceiling read from `thresholds` | FR-326, S3-T05 | Automated |
| TS-CMP-112 | `unit_confidence_daily_estimate_is_not_degraded` | Only quality `degraded` costs 10 | FR-327, S3-T05 | Automated |
| TS-CMP-113 | `unit_confidence_ripster_stack_zero_direction_or_null_no_deduction` | `-0 == 0` and null inputs do not fire | FR-335, S3-T05 | Automated |
| TS-CMP-114 | `unit_confidence_ripster_penalty_read_from_config` | Deduction is `ripster.confidence_stack_conflict_penalty` | FR-335, S3-T05 | Automated |
| TS-CMP-115 | `unit_confidence_fr327_worked_example_atr_and_weekly` | 80 - 15 - 10 = 55 | FR-327, S3-T05 | Automated |
| TS-CMP-116 | `unit_confidence_missing_snapshot_path_names_it` | KeyError naming the absent path | FR-327, S3-T05 | Automated |

### 10.7 Selection (TS-SEL)

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-SEL-001 | `unit_selection_buy_candidate_all_conditions_met_qualifies` | display, direction, confidence, quality, liquidity | FR-4xx | Automated |
| TS-SEL-002 | `unit_selection_buy_candidate_display_64_9_not_qualified` | Boundary of 65 | FR-4xx | Automated |
| TS-SEL-003 | `unit_selection_buy_candidate_display_65_0_qualifies` | Boundary | FR-4xx | Automated |
| TS-SEL-004 | `unit_selection_buy_candidate_st_dir_down_not_qualified` | Direction condition | FR-4xx | Automated |
| TS-SEL-005 | `unit_selection_buy_candidate_confidence_49_not_qualified` | Boundary of 50 | FR-4xx | Automated |
| TS-SEL-006 | `unit_selection_buy_candidate_confidence_50_qualifies` | Boundary | FR-4xx | Automated |
| TS-SEL-007 | `unit_selection_buy_candidate_stale_data_not_qualified` | Data quality | FR-4xx, US-020 | Automated |
| TS-SEL-008 | `unit_selection_buy_candidate_dollar_volume_below_20m_not_qualified` | Liquidity floor | FR-4xx | Automated |
| TS-SEL-009 | `unit_selection_buy_candidate_dollar_volume_exactly_20m_qualifies` | Boundary | FR-4xx | Automated |
| TS-SEL-010 | `unit_selection_buy_candidate_threshold_adjustments_raise_bar_to_75` | Uses per-ticker adjusted threshold | FR-4xx, FR-3xx | Automated |
| TS-SEL-011 | `unit_selection_sell_candidate_all_conditions_met_qualifies` | Mirror rules | FR-4xx | Automated |
| TS-SEL-012 | `unit_selection_sell_candidate_display_35_0_qualifies` | Boundary | FR-4xx | Automated |
| TS-SEL-013 | `unit_selection_sell_candidate_display_35_1_not_qualified` | Boundary | FR-4xx | Automated |
| TS-SEL-014 | `unit_selection_sell_candidate_st_dir_up_not_qualified` | Direction | FR-4xx | Automated |
| TS-SEL-015 | `unit_selection_sell_candidate_threshold_adjustments_lower_bar_to_25` | Adjusted threshold | FR-4xx | Automated |
| TS-SEL-016 | `unit_selection_rank_buys_by_display_descending` | Buy ranking | FR-4xx | Automated |
| TS-SEL-017 | `unit_selection_rank_sells_by_display_ascending` | Sell ranking | FR-4xx | Automated |
| TS-SEL-018 | `unit_selection_tiebreak_equal_display_higher_confidence_wins` | Tie-breaker 1 | FR-4xx | Automated |
| TS-SEL-019 | `unit_selection_tiebreak_equal_confidence_more_recent_flip_wins` | Tie-breaker 2 | FR-4xx | Automated |
| TS-SEL-020 | `unit_selection_tiebreak_equal_flip_higher_relative_volume_wins` | Tie-breaker 3 | FR-4xx | Automated |
| TS-SEL-021 | `unit_selection_tiebreak_all_equal_alphabetical_ticker_wins` | Tie-breaker 4 | FR-4xx | Automated |
| TS-SEL-022 | `prop_selection_rank_independent_of_input_order` | Shuffled input gives the same result | FR-4xx, NFR-002 | Automated |
| TS-SEL-023 | `unit_selection_publish_top_3_buys_and_top_2_sells_by_default` | Max counts | FR-4xx | Automated |
| TS-SEL-024 | `unit_selection_max_counts_read_from_config_selection_keys` | `max_buys`, `max_sells` | FR-4xx, A§13 | Automated |
| TS-SEL-025 | `unit_selection_only_one_qualifying_buy_result_has_one_buy_not_three` | Never pad | FR-4xx, S3-T06 | Automated |
| TS-SEL-026 | `unit_selection_zero_qualifying_sells_result_has_empty_sell_side` | Empty side is valid | FR-4xx | Automated |
| TS-SEL-027 | `unit_selection_empty_side_records_nearest_miss_with_reason` | Nearest-miss record | FR-4xx, S3-T06 | Automated |
| TS-SEL-028 | `unit_selection_correlation_guard_skips_candidate_above_0_9_with_selected_pick` | Guard | FR-4xx | Automated |
| TS-SEL-029 | `unit_selection_correlation_guard_exactly_0_9_is_not_skipped` | Boundary: "above 0.9" | FR-4xx | Automated |
| TS-SEL-030 | `unit_selection_correlation_guard_spy_voo_ivv_only_top_one_selected` | Three near-duplicates qualify | FR-4xx, S3-T06 | Automated |
| TS-SEL-031 | `unit_selection_correlation_guard_skipped_listed_as_also_qualified_with_duplicate_of` | "Also qualified" entry names the duplicated pick | FR-4xx | Automated |
| TS-SEL-032 | `unit_selection_correlation_guard_applied_per_side_not_across_sides` | Buy and sell sides independent | FR-4xx | Automated |
| TS-SEL-033 | `unit_selection_correlation_guard_uses_60_day_return_window` | Window | FR-4xx, A§13 | Automated |
| TS-SEL-034 | `unit_selection_correlation_guard_walks_past_skipped_to_fill_side` | Continue until full or exhausted | FR-4xx | Automated |
| TS-SEL-035 | `unit_selection_excluded_stale_and_insufficient_history_listed_with_reasons` | Exclusions never silently dropped | FR-4xx, US-020 | Automated |
| TS-SEL-036 | `unit_selection_stickiness_none_ticker_may_repeat_consecutive_days` | No stickiness rule | FR-4xx | Automated |
| TS-SEL-037 | `unit_selection_day_n_on_list_counter_counts_consecutive_days` | "day N on the list" | FR-4xx, FR-7xx | Automated |
| TS-SEL-038 | `unit_selection_sell_is_bearish_label_no_short_instruction_in_output` | No shorting, sizing, instrument advice in payload text | FR-4xx, FR-5xx | Automated |
| TS-SEL-039 | `unit_selection_buy_candidate_rc_bias_minus_1_not_qualified_reason_close_below_34_50_cloud` | Close below the 34/50 cloud rejects a buy and records the reason | FR-334, S3-T14 | Automated |
| TS-SEL-040 | `unit_selection_buy_candidate_rc_bias_0_close_inside_34_50_cloud_qualifies` | Close inside the cloud passes the buy gate | FR-334, S3-T14 | Automated |
| TS-SEL-041 | `unit_selection_buy_candidate_rc_bias_plus_1_passes_ripster_gate` | Close above the cloud passes the buy gate | FR-334 | Automated |
| TS-SEL-042 | `unit_selection_sell_candidate_rc_bias_plus_1_not_qualified_reason_close_above_34_50_cloud` | Close above the 34/50 cloud rejects a sell and records the reason | FR-334, S3-T14 | Automated |
| TS-SEL-043 | `unit_selection_sell_candidate_rc_bias_0_close_inside_34_50_cloud_qualifies` | Close inside the cloud passes the sell gate | FR-334, S3-T14 | Automated |
| TS-SEL-044 | `unit_selection_sell_candidate_rc_bias_minus_1_passes_ripster_gate` | Close below the cloud passes the sell gate | FR-334 | Automated |
| TS-SEL-045 | `unit_selection_ripster_gate_rejection_listed_in_nearest_miss_reasons` | A gate rejection appears as the nearest-miss reason when a side is empty | FR-334, FR-4xx | Automated |
| TS-SEL-101 | `unit_selection_input_from_snapshot_reads_selection_input_paths` | The selection input builder reads exactly `SELECTION_INPUT_PATHS`; a null or NaN value (warm-up) becomes None, never 0; an absent path is a KeyError naming it | FR-4xx, ADR-065, S3-T06 | Automated |
| TS-SEL-102 | `unit_selection_candidate_reasons_in_rule_order` | Every failing rule is listed, in the order of the selection rules | FR-4xx, ADR-050 | Automated |
| TS-SEL-103 | `unit_selection_candidate_null_inputs_fail_with_reasons` | Null direction, bias or dollar volume fail closed with a reason; an unrounded confidence prints with up to two decimals | FR-4xx, ADR-065 | Automated |
| TS-SEL-104 | `unit_selection_rc_bias_gate_disabled_and_unknown_side` | `ripster.selection_bias_gate: false` passes everything; a bad side, empty ticker, or a negative or non-finite threshold shift raises | FR-334, S3-T06 | Automated |
| TS-SEL-105 | `unit_selection_nearest_miss_score_clearing_threshold_is_distance_zero` | Nearest-miss distance is the score shortfall against the adjusted threshold, 0 when the score clears it and another rule failed; ties use the side's ranking | FR-4xx, ADR-065 | Automated |
| TS-SEL-106 | `unit_selection_nearest_miss_absent_when_full_or_nothing_missed` | A full side has no nearest miss; stale and guard-skipped candidates are not misses | FR-4xx, ADR-065 | Automated |
| TS-SEL-107 | `unit_selection_correlation_undefined_never_skips` | Too little shared history, a flat series, or no closes has no correlation and is never "above 0.9" | FR-4xx, A-33 | Automated |
| TS-SEL-108 | `unit_selection_return_correlation_uses_shared_dates_only` | Simple returns and Pearson on hand values; only dates both series share are used | FR-4xx, A-33 | Automated |
| TS-SEL-109 | `unit_selection_duplicate_names_most_correlated_pick` | A guard-skipped candidate correlated with two picks is listed under the more correlated one | FR-4xx, ADR-065 | Automated |
| TS-SEL-110 | `unit_selection_candidates_after_side_full_not_walked` | The walk stops when the side is full, so a later duplicate is not listed as also qualified | FR-4xx, ADR-065 | Automated |
| TS-SEL-111 | `unit_selection_select_rejects_duplicate_tickers_and_bad_side` | The same ticker twice, an unknown side, a non-positive or non-finite close, or a window below 2 is a ValueError | FR-4xx | Automated |
| TS-SEL-112 | `unit_selection_select_is_pure_and_deterministic` | Same inputs give an equal result; inputs are not mutated | FR-4xx, NFR-002 | Automated |
| TS-SEL-113 | `unit_selection_import_boundary_no_api_cli_mcp_data_runs` | Selection imports nothing from api, cli, mcp, data, runs or narrative | A§2 | Automated |
| TS-SEL-114 | `unit_selection_null_tie_breakers_rank_last` | An unknown flip age or relative volume ranks after any known one | FR-4xx, ADR-065 | Automated |
| TS-SEL-115 | `unit_selection_max_zero_publishes_nothing_and_no_nearest_miss` | `max_buys: 0` publishes no buys; the side is full, so no nearest miss | FR-4xx, A§13 | Automated |
| TS-SEL-150 | `unit_selection_bias_gate_rule_lines (buy, close below cloud)` | `selection_bias_gate(snapshot, 'buy')` rejects with reason `close below the 34/50 cloud` (helper for TS-SEL-039) | FR-334, S3-T14 | Automated |
| TS-SEL-151 | `unit_selection_bias_gate_rule_lines (buy, inside)` | Buy passes inside the cloud (helper for TS-SEL-040) | FR-334, S3-T14 | Automated |
| TS-SEL-152 | `unit_selection_bias_gate_rule_lines (buy, above)` | Buy passes above the cloud (helper for TS-SEL-041) | FR-334, S3-T14 | Automated |
| TS-SEL-153 | `unit_selection_bias_gate_rule_lines (sell, close above cloud)` | Sell rejected with reason `close above the 34/50 cloud` (helper for TS-SEL-042) | FR-334, S3-T14 | Automated |
| TS-SEL-154 | `unit_selection_bias_gate_rule_lines (sell, inside)` | Sell passes inside the cloud (helper for TS-SEL-043) | FR-334, S3-T14 | Automated |
| TS-SEL-155 | `unit_selection_bias_gate_rule_lines (sell, below)` | Sell passes below the cloud (helper for TS-SEL-044) | FR-334, S3-T14 | Automated |
| TS-SEL-156 | `unit_selection_bias_gate_disabled_passes_everything` | `ripster.selection_bias_gate: false` disables the gate | FR-334, S3-T14 | Automated |
| TS-SEL-157 | `unit_selection_bias_gate_null_bias_fails_closed_with_reason` | Undefined bias rejects with `34/50 cloud bias not available` | FR-334, A-31, S3-T14 | Automated |
| TS-SEL-158 | `unit_selection_bias_gate_unknown_side_raises` | Side other than buy or sell raises ValueError | FR-334, S3-T14 | Automated |
| TS-SEL-159 | `unit_selection_bias_gate_does_not_read_other_fields_or_mutate` | Verdict depends on `ripster.bias` only; no mutation | FR-334, S3-T14 | Automated |

### 10.8 Justification and narrative (TS-NAR)

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-NAR-001 | `unit_evidence_build_document_validates_against_committed_json_schema` | Evidence JSON schema | FR-5xx, S3-T08 | Automated |
| TS-NAR-002 | `unit_evidence_build_contributions_sum_to_composite` | `contribution = weight*score/100` | FR-5xx | Automated |
| TS-NAR-003 | `unit_evidence_build_includes_invalidation_level_and_rule` | Supertrend line and rule text | FR-5xx, US-007 | Automated |
| TS-NAR-004 | `unit_evidence_build_includes_levels_support_resistance_fib_next_target` | Levels block | FR-5xx | Automated |
| TS-NAR-005 | `unit_evidence_build_includes_adjustments_flags_and_config_hash` | Adjustments, flags, `config_hash` | FR-5xx | Automated |
| TS-NAR-006 | `unit_narrative_template_leads_with_supertrend_and_34_50_cloud_bias_then_top_two_then_opposing_then_invalidation` | Order: Supertrend state and the 34/50 cloud bias first | FR-5xx | Automated |
| TS-NAR-007 | `unit_narrative_template_every_number_appears_in_evidence_document` | Template passes its own guard | FR-5xx, S3-T08 | Automated |
| TS-NAR-008 | `unit_narrative_template_three_to_five_sentences` | Length | FR-5xx | Automated |
| TS-NAR-009 | `unit_narrative_template_no_opposing_factor_omits_line_without_inventing` | No factor argues against | FR-5xx | Automated |
| TS-NAR-010 | `unit_narrative_prompt_token_budget_all_30_fixtures_at_most_900_tokens` | NFR-012 prompt side | NFR-012, S5-T01 | Automated |
| TS-NAR-011 | `unit_narrative_request_max_completion_tokens_220_enforced` | Completion cap in the request | NFR-012 | Automated |
| TS-NAR-012 | `unit_narrative_prompt_over_budget_fixture_fails_ci_check` | The check can fail | NFR-012 | Automated |
| TS-NAR-013 | `it_ops_metrics_emitted_run_duration_state_total_excluded_freshness_picks` | `supertrends_narrative_tokens{kind}` on `/metrics` (tests/integration/test_metrics.py; names also in `test_unit_ops_every_spec_metric_is_emitted_by_the_api`) | NFR-012, A§11, S6-T05 | Automated |
| TS-NAR-014 | `eval_narrative_live_acceptance_rate_at_least_90pct_on_stoke_model` | Live evaluation against the configured endpoint, results recorded in `docs/NARRATIVE_EVAL.md` | FR-5xx, S5-T03 | Manual: `make narrative-eval` against the Stoke gateway is an owner item (no gateway reachable from the agent). The command itself is tested against a local mock (TS-NAR-206), and local `llama3.2` scored 30/30 (recorded in `docs/NARRATIVE_EVAL.md`) |
| TS-NAR-015 | `eval_narrative_recorded_responses_30_documents_no_unmatched_number` | Recorded-response test in CI (`test_eval_no_stored_narrative_in_either_set_has_an_unmatched_number`) | FR-5xx, S5-T03 | Automated |
| TS-NAR-016 | `unit_numeric_guard_number_not_in_evidence_rejects` | Unmatched number rejects | FR-5xx, S5-T02 | Automated |
| TS-NAR-017 | `unit_numeric_guard_number_matching_within_rounding_accepts` | 212.4 versus 212.40 matches, 212.46 does not; `tests/unit/narrative/test_template_guard.py` (shared with TS-NAR-110) | FR-5xx, S9 | Automated |
| TS-NAR-018 | `unit_numeric_guard_percent_and_decimal_formats_extracted` | `3.2%`, `1,234.5`, `-4`; `tests/unit/narrative/test_template_guard.py` (shared with TS-NAR-111) | FR-5xx, S9 | Automated |
| TS-NAR-019 | `unit_numeric_guard_number_words_and_digits_both_checked` | "three bars" matches bars_since_flip 3 | FR-5xx | Automated |
| TS-NAR-020 | `unit_numeric_guard_price_target_beyond_next_target_rejected` | No targets beyond `next_target` | FR-5xx | Automated |
| TS-NAR-021 | `unit_banned_phrases_guaranteed_rejected` | Forbidden word | FR-5xx, S5-T02 | Automated |
| TS-NAR-022 | `unit_banned_phrases_will_rejected_word_boundary_aware` | "will" rejected, "willing" and "Williams" not falsely rejected | FR-5xx | Automated |
| TS-NAR-023 | `unit_banned_phrases_cant_lose_variants_rejected` | `can't lose`, `cannot lose`, curly apostrophe | FR-5xx | Automated |
| TS-NAR-024 | `unit_banned_phrases_position_size_options_leverage_advice_rejected` | Advice terms | FR-5xx | Automated |
| TS-NAR-025 | `unit_narrative_length_check_two_sentences_rejected_six_rejected` | 3 to 5 | FR-5xx | Automated |
| TS-NAR-026 | `it_narrative_llm_timeout_8s_retry_once_temperature_0_then_template` | Timeout path | FR-5xx, S5-T02 | Automated |
| TS-NAR-027 | `it_narrative_llm_endpoint_error_500_falls_back_to_template_run_publishes` | Error path | FR-5xx, US-019 | Automated |
| TS-NAR-028 | `it_narrative_llm_rejected_first_accepted_on_retry_source_llm` | Retry success | FR-5xx | Automated |
| TS-NAR-029 | `it_narrative_llm_rejected_twice_source_template_model_recorded` | Both attempts rejected | FR-5xx | Automated |
| TS-NAR-030 | `it_narrative_stored_record_has_source_model_name_and_prompt_version` | Stored fields | FR-5xx, S5-T01 | Automated |
| TS-NAR-031 | `it_narrative_metrics_count_accepted_rejected_fallback` | `supertrends_narrative_total{source,result}` | FR-5xx, A§11 | Automated |
| TS-NAR-032 | `it_narrative_failure_never_changes_score_rank_or_selection` | Link to determinism 7.1 item 5 | NFR-002 | Automated |
| TS-NAR-033 | `unit_narrative_prompt_excludes_provider_supplied_strings_company_names_news` | Prompt injection control | FR-5xx, A§9 | Automated |
| TS-NAR-034 | `unit_narrative_output_rendered_as_plain_text_html_and_markdown_links_escaped` | Untrusted output: the validator rejects HTML, Markdown links, URLs and lists (`tests/unit/narrative/test_validate_writer.py`); the UI renders narrative text as text, a script or img tag stays inert (TS-UI-044) | FR-5xx, A§9, S9 | Automated |
| TS-NAR-035 | `unit_narrative_provider_base_url_only_from_config_not_request_input` | SSRF control | A§9 | Automated |
| TS-NAR-036 | `it_narrative_mock_endpoint_run_publishes_llm_narratives` | Sprint 5 checklist item | FR-5xx | Automated |
| TS-NAR-037 | `unit_narrative_prompt_versioned_in_prompts_directory_version_in_record` | Prompt versioning | FR-5xx | Automated |
| TS-NAR-038 | `unit_narrative_disclaimer_present_in_every_narrative_payload` | Every API response schema that can carry a narrative requires `disclaimer`, and the live payloads carry the exact string; `tests/unit/api/test_read_api.py` | FR-5xx, A§9, S9 | Automated |
| TS-NAR-039 | `unit_evidence_build_includes_ripster_block_and_levels_cloud_34_50` | `ripster` block and `levels.cloud_34_50` validate against the committed schema | FR-5xx, S3-T14 | Automated |
| TS-NAR-101 | `unit_evidence_build_is_json_serializable_pure_and_deterministic` | Plain JSON, no NaN, no argument mutation, same input same bytes | FR-5xx, S3-T08 | Automated |
| TS-NAR-102 | `unit_evidence_build_flags_event_risk_degraded_and_estimated_flow` | Flags from the card, factor qualities and data quality | FR-5xx, S3-T08 | Automated |
| TS-NAR-103 | `unit_evidence_build_embeds_duplicates_from_also_qualified` | Guard-skipped candidates listed under the pick they duplicate; market regime passed through | FR-5xx, S3-T08 | Automated |
| TS-NAR-104 | `unit_evidence_schema_rejects_missing_and_unknown_fields` | The schema can fail: missing key, extra key, bad side | FR-5xx, S3-T08 | Automated |
| TS-NAR-105 | `unit_evidence_build_rejects_results_that_do_not_match_the_card` | Results must cover exactly the twelve factors | FR-5xx, S3-T08 | Automated |
| TS-NAR-106 | `unit_narrative_template_sell_is_bearish_label_without_trade_advice` | Sell reads bearish; no shorting, sizing, options, leverage, "will" | FR-5xx, S3-T08 | Automated |
| TS-NAR-107 | `unit_narrative_template_is_deterministic_and_reports_numbers` | Same document, same result; numbers and sentence count reported | FR-5xx, S3-T08 | Automated |
| TS-NAR-108 | `unit_narrative_template_handles_missing_line_and_unknown_cloud_bias` | Nulls never print None or an invented number | FR-5xx, S3-T08 | Automated |
| TS-NAR-109 | `unit_numeric_guard_number_not_in_evidence_rejects` | Template-side check of the guard (S5-T02 hardens it) | FR-5xx, S3-T08 | Automated |
| TS-NAR-110 | `unit_numeric_guard_number_matching_within_rounding_accepts` | Match within the narrative number's own rounding | FR-5xx, S3-T08 | Automated |
| TS-NAR-111 | `unit_numeric_guard_percent_and_decimal_formats_extracted` | Extraction of percent, thousands comma, signs, 34/50 | FR-5xx, S3-T08 | Automated |
| TS-NAR-112 | `unit_numeric_guard_collects_numbers_from_values_and_reason_strings` | Evidence pool: numeric leaves and numbers inside strings | FR-5xx, S3-T08 | Automated |
| TS-NAR-113 | `unit_evidence_schema_is_shipped_as_package_data_and_matches_the_committed_file` | `evidence_schema()` reads the packaged schema | FR-5xx, S3-T08 | Automated |
| TS-NAR-150 | `unit_evidence_ripster_block_has_exactly_the_spec_keys_with_integer_signs` | `ripster_evidence` keys and int/float types match the spec example | FR-5xx, S3-T14 | Automated |
| TS-NAR-151 | `unit_evidence_ripster_block_bearish_values` | Negative signs and zero stack | FR-5xx, S3-T14 | Automated |
| TS-NAR-152 | `unit_evidence_ripster_block_null_fields_stay_null_never_zero` | Nulls stay None | FR-5xx, S3-T14 | Automated |
| TS-NAR-153 | `unit_evidence_ripster_block_is_json_serializable_and_pure` | Plain JSON types, no aliasing or mutation | FR-5xx, S3-T14 | Automated |
| TS-NAR-154 | `unit_evidence_ripster_block_from_computed_snapshot_matches_its_fields` | On a real snapshot every key equals the snapshot field | FR-5xx, S3-T14 | Automated |
| TS-NAR-180 | `it_narrative_endpoint_unreachable_publishes_with_source_template` | Connection refused: run publishes, every narrative `source: template`, counters `llm/error` x2 and `template/fallback` per pick | FR-5xx, US-019, S5-T02 | Automated |
| TS-NAR-181 | `it_narrative_rejected_twice_counts_rejected_and_stores_reasons` | Two rejected drafts: stored `template`, model and reasons kept, counters `llm/rejected` x2 | FR-5xx, S5-T02 | Automated |
| TS-NAR-182 | `unit_narrative_prompt_error_skips_retry_and_falls_back` | A prompt over budget is deterministic, so no retry | NFR-012, S5-T02 | Automated |
| TS-NAR-183 | `unit_narrative_template_output_passes_whole_validation_chain` | Template text passes plain, length, banned and numeric checks | FR-5xx, S5-T02 | Automated |
| TS-NAR-201 | `eval_set_has_30_schema_valid_documents_covering_bands_sides_flags` | Every band, both sides, every flag, every market regime | FR-515, S5-T03 | Automated |
| TS-NAR-202 | `eval_recorded_llama_meets_acceptance_target_with_no_unmatched_numbers` | Replayed `llama3.2` responses: acceptance >= 90 percent | FR-515, S5-T03 | Automated |
| TS-NAR-203 | `eval_recorded_weak_model_falls_back_to_template_and_never_raises` | Replayed `qwen3:0.6b` (empty completions, short drafts): 30 template fallbacks | FR-515, S5-T02, S5-T03 | Automated |
| TS-NAR-204 | `eval_no_stored_narrative_in_either_set_has_an_unmatched_number` | Numeric guard over every published narrative | FR-515, S5-T03 | Automated |
| TS-NAR-205 | `eval_unrecorded_attempt_is_a_connect_error_and_falls_back` | Endpoint down: `source: template` | FR-515, S5-T02 | Automated |
| TS-NAR-206 | `eval_live_command_against_local_openai_compatible_mock` | `make narrative-eval` reports acceptance, tokens, latency and records | FR-515, S5-T03 | Automated |
| TS-NAR-207 | `eval_live_command_without_endpoint_exits_2` | Missing endpoint configuration | FR-515 | Automated |
| TS-NAR-208 | `eval_set_prompts_fit_the_token_budget` | NFR-012 on the 30 documents | NFR-012, S5-T03 | Automated |
| TS-NAR-209 | `unit_narrative_template_quotes_confidence_as_the_api_integer` | Template quotes confidence as the API's rounded integer, so the demo numeric check over API values matches | FR-327, FR-5xx, S6 demo | Automated |
| TS-NAR-650 | `it_demo_llm_mock_gives_llm_narratives_and_one_forced_template_fallback` | Demo latest run against the LLM mock: 4 accepted LLM narratives named `supertrends-llm-mock`, DAB gets HTTP 500 twice and falls back to the template with no model; `tests/integration/test_demo_latest_run.py` | A§10, GD-020, GD-026, S9 | Automated |
| TS-NAR-651 | `unit_llm_mock_answer_every_evidence_passes_validation_accepted`, `unit_llm_mock_answer_prompt_without_evidence_returns_none`, `unit_llm_mock_server_completion_and_forced_failure_http_500`, `unit_llm_mock_server_readyz_ok_unknown_path_404` | `supertrends llm-mock`: answers built from the rendered evidence pass the whole validation chain; a forced ticker gets 500; readyz and models answer; `tests/unit/narrative/test_mock_server.py` | A§10, GD-020, S9 | Automated |
| TS-NAR-652 | `unit_narrative_provider_disable_thinking_sends_chat_template_kwargs`, `unit_narrative_provider_disable_thinking_comes_from_settings` | With `SUPERTRENDS_LLM_DISABLE_THINKING` on, the narrative request carries `chat_template_kwargs: {"enable_thinking": false}`; off by default and then omitted; `tests/unit/narrative/test_prompt_provider.py` | ADR-137, S10-T10 | Automated |

### 10.9 Track record (TS-TRK)

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-TRK-001 | `test_it_outcomes_entry_price_is_next_session_open` | `entry_price` set when the next session has opened | FR-6xx, S6-T01 | Automated |
| TS-TRK-002 | `test_it_outcomes_entry_price_not_set_before_next_session_opens` | No early fill | FR-6xx | Automated |
| TS-TRK-003 | `test_unit_outcomes_forward_returns_1_5_10_20_match_handcomputed_on_fixture` | Horizons | FR-6xx, S6-T01 | Automated |
| TS-TRK-004 | `test_unit_outcomes_spy_return_same_window_as_pick` | Benchmark window alignment | FR-6xx | Automated |
| TS-TRK-005 | `test_unit_outcomes_not_computed_before_horizon_session_has_closed` | Horizon not yet closed | FR-6xx, NFR-007 | Automated |
| TS-TRK-006 | `test_unit_outcomes_split_between_entry_and_exit_uses_adjusted_prices` | Corporate action | FR-6xx | Automated |
| TS-TRK-007 | `test_it_outcomes_append_only_per_recommendation_and_horizon` | No update of an outcome | FR-6xx, A§5 | Automated |
| TS-TRK-008 | `test_it_outcomes_rerun_is_idempotent_no_duplicate_rows` | Repeat run | FR-6xx | Automated |
| TS-TRK-009 | `unit_stats_buy_hit_is_positive_excess_return_vs_spy` | Buy hit | FR-6xx | Automated |
| TS-TRK-010 | `unit_stats_sell_hit_is_negative_excess_return_vs_spy` | Sell hit | FR-6xx | Automated |
| TS-TRK-011 | `unit_stats_excess_return_exactly_zero_is_not_a_hit_either_side` | Zero handling defined | FR-6xx | Automated |
| TS-TRK-012 | `unit_stats_hit_rate_mean_median_worst_match_pandas_reference` | Reference computation | FR-6xx, S6-T02 | Automated |
| TS-TRK-013 | `unit_stats_sample_size_reported_next_to_every_statistic` | n beside each stat | FR-6xx | Automated |
| TS-TRK-014 | `unit_stats_sample_19_labeled_small_sample` | Boundary under 20 | FR-6xx | Automated |
| TS-TRK-015 | `unit_stats_sample_20_not_labeled_small_sample` | Boundary 20 | FR-6xx | Automated |
| TS-TRK-016 | `unit_stats_group_by_side_horizon_overall_and_by_band` | Groupings | FR-6xx | Automated |
| TS-TRK-017 | `unit_stats_empty_range_returns_zeros_sample_size_0_not_error` | Empty range (also `contract_api_track_record_empty_range_is_200_with_zeros`, `it_track_record_empty_range_returns_zeros`) | FR-6xx, S6-T02 | Automated |
| TS-TRK-018 | `unit_stats_worst_pick_reported_per_side_per_horizon` | Worst pick | FR-6xx | Automated |
| TS-TRK-019 | `contract_api_track_record_filters_from_to_side_band_config_version` | Filter params and validation (also `it_track_record_filters_by_date_side_band_and_config`, `test_it_track_record_stats_match_pandas_reference_overall_and_by_band`) | FR-6xx, A§6.1 | Automated |
| TS-TRK-020 | `unit_stats_losing_picks_included_with_same_weight_as_winners` | No survivorship filter | FR-6xx | Automated |
| TS-TRK-021 | `it_config_versions_every_distinct_hash_stored_with_full_document` | `config_versions` holds one row per distinct hash, insert is idempotent | FR-331, S5-T07 | Automated |
| TS-TRK-022 | `it_recommendation_displays_exact_config_that_produced_it` | `GET /api/v1/config/scoring/{hash}` returns the stored document (also `test_contract_api_config_scoring_by_hash_*` for 404 and 422) | FR-332, US-012, US-013, S5-T07 | Automated |
| TS-TRK-023 | `unit_config_version_check_weight_change_without_bump_fails_ci_script` | `scripts/check_scoring_version.py` against temp git repos: weight change without bump fails, with bump passes, comment-only passes, lowered version fails (`tests/unit/test_check_scoring_version.py`); wired into `ci / lint-and-typecheck` | FR-331, S5-T07 | Automated |

### 10.10 Backtest (TS-BKT)

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-BKT-001 | `test_it_backtest_fixture_dataset_reproduces_live_run_picks_for_same_dates` | Same code path as live: live runs over 14 fixture sessions, then the backtest; picks, scores, confidence, bands and evidence equal | FR-6xx, S6-T03 | Automated |
| TS-BKT-002 | `test_unit_backtest_indicators_at_t_use_only_bars_up_to_t` | No look-ahead: snapshots at t equal snapshots from bars cut at t (seeded synthetic bundles, via the engine check) | NFR-007, FR-6xx | Automated |
| TS-BKT-003 | `test_unit_backtest_entry_is_next_session_open_and_outcomes_use_live_returns` | Entry rule | FR-6xx | Automated |
| TS-BKT-004 | `test_it_backtest_fundamentals_use_value_known_at_t` | Point in time | FR-6xx, S5-T04 | Automated |
| TS-BKT-005 | `test_it_backtest_leaky_indicator_injected_is_caught_by_lookahead_check` and `test_unit_backtest_leaky_snapshot_function_raises_lookahead_error` | Negative control | NFR-007, S6-T03 | Automated |
| TS-BKT-006 | `test_it_backtest_writes_only_to_backtests_schema_never_published_recommendations` | Isolation, with the run lock held | FR-6xx, A§5 | Automated |
| TS-BKT-007 | `test_unit_backtest_equity_curve_matches_handcomputed_numbers` | Curve definition (hand-computed 110, 121 versus 101) | FR-6xx | Automated |
| TS-BKT-008 | `test_unit_backtest_write_report_writes_json_and_markdown_to_file_dir_or_default` and `test_unit_backtest_markdown_report_has_label_disclaimer_and_stats_table` | Outputs | FR-6xx | Automated |
| TS-BKT-009 | `test_unit_backtest_json_report_is_labelled_hypothetical_with_disclaimer`, `test_unit_backtest_markdown_report_has_label_disclaimer_and_stats_table` and `test_it_backtest_read_api_returns_what_the_writer_stored` | Label on every surface (the API routes always return `hypothetical: true`, S6-T02) | FR-6xx | Automated |
| TS-BKT-010 | `test_it_backtest_perf_two_years_twenty_tickers_under_three_minutes` | Runtime budget: 504 sessions x 20 tickers, 180 s limit, single process (91.6 s measured at S6, about 58 s of CPU after the S9-T03 profile, see `docs/PERFORMANCE.md`); asserted in the untraced `integration-tests` job and skipped under coverage tracing | FR-6xx, S6-T03 | Automated |
| TS-BKT-011 | `test_unit_backtest_cli_from_after_to_is_a_usage_error` | Argument validation (exit 2) | FR-6xx, A§6.2 | Automated |
| TS-BKT-012 | `test_it_backtest_other_config_records_its_own_hash` | `--config` path | FR-6xx | Automated |
| TS-BKT-013 | `test_unit_backtest_non_trading_dates_are_skipped_and_empty_ranges_rejected` | Calendar | FR-6xx | Automated |
| TS-BKT-014 | `test_unit_backtest_statistics_come_from_the_live_stats_functions` | Reuse of `trackrecord.stats` | FR-6xx | Automated |
| TS-BKT-015 | `test_unit_demo_backtest_runs_the_last_ten_sessions_and_is_idempotent` | The demo seed ends with a 10-session backtest, once (also `test_unit_demo_backtest_failure_exits_1`) | S6-T03 | Automated |
| TS-BKT-016 | `test_demo_verify_track_record_row_reports_sample_sizes_and_the_hypothetical_backtest` | Demo matrix row "Track record and backtest" PASS; broken variants (no statistics, no disclaimer, no completed backtest) FAIL only that row | S6-T03 | Automated |
| TS-BKT-017 | `test_unit_backtest_cli_failed_run_exits_1` | A failed backtest (for example look-ahead) exits 1; invalid date, symbol or config exits 2; database down exits 3 | A§6.2, S6-T03 | Automated |
| TS-BKT-980 | `test_e1_fresh_flip_enters_at_next_open`, `test_e1_skips_a_pick_that_is_not_a_fresh_flip` | E1 enters at the next open only within 3 bars of a flip up and 1.5 ATR of the line; otherwise skipped `not_fresh_flip` | FR-1572, S10-T17 | Automated: tests/unit/trackrecord/test_rules_backtest.py |
| TS-BKT-981 | `test_e2_takes_an_unstretched_pick_now` | E2 takes an unstretched pick at the next open | FR-1573, S10-T17 | Automated: tests/unit/trackrecord/test_rules_backtest.py |
| TS-BKT-982 | `test_e2_defers_a_stretched_pick_and_fills_on_the_pullback` | E2 defers a stretched pick and fills at the next open after a close in the buy zone | FR-1573, S10-T17 | Automated: tests/unit/trackrecord/test_rules_backtest.py |
| TS-BKT-983 | `test_e2_deferred_pick_expires_without_a_pullback`, `test_e2_pullback_after_the_window_does_not_fill`, `test_e2_deferred_pick_is_dropped_when_the_trend_breaks` | E2 expiry after 10 sessions, no fill outside the window, `trend_broken` when the trend flips first | FR-1573, S10-T17 | Automated: tests/unit/trackrecord/test_rules_backtest.py |
| TS-BKT-984 | `test_chase_reasons_cover_distance_rsi_and_reward_risk` | Each no-chase reason (distance, RSI, reward to risk) defers on its own | FR-1573, S10-T17 | Automated: tests/unit/trackrecord/test_rules_backtest.py |
| TS-BKT-985 | `test_e12_needs_both_gates`, `test_one_position_per_symbol` | E12 applies both gates; one position per symbol per variant | FR-1573, FR-1578, S10-T17 | Automated: tests/unit/trackrecord/test_rules_backtest.py |
| TS-BKT-986 | `test_x0_exits_at_next_open_after_a_close_below_the_line` | X0 exit | FR-1574, S10-T17 | Automated: tests/unit/trackrecord/test_rules_backtest.py |
| TS-BKT-987 | `test_x1_moves_the_stop_to_break_even_at_1r`, `test_x1_without_break_even_stops_on_the_ratcheted_line` | X1 break-even at +1R and the ratcheted line stop | FR-1575, S10-T17 | Automated: tests/unit/trackrecord/test_rules_backtest.py |
| TS-BKT-988 | `test_x1_takes_half_off_at_2r_then_trails`, `test_x1_take_profit_is_the_first_resistance_when_below_2r` | X1 partial at 2R or the first resistance, then the trail (hand-computed return 2.1 percent, 1.05 R) | FR-1575, S10-T17 | Automated: tests/unit/trackrecord/test_rules_backtest.py |
| TS-BKT-989 | `test_x2_trails_the_rest_with_a_chandelier_stop` | X2 chandelier trail after the partial | FR-1576, S10-T17 | Automated: tests/unit/trackrecord/test_rules_backtest.py |
| TS-BKT-990 | `test_x3_exits_on_a_close_below_the_cloud` | X3 cloud exit | FR-1577, S10-T17 | Automated: tests/unit/trackrecord/test_rules_backtest.py |
| TS-BKT-991 | `test_leaky_features_raise_lookahead_error`, `test_future_bars_do_not_change_the_entry_decision`, `test_live_indicator_features_are_truncation_invariant`, `test_run_variants_on_live_indicators` | No look-ahead: a leaky feature function fails, future bars change nothing, live indicator features equal those from truncated bars | FR-1578, NFR-007, S10-T17 | Automated: tests/unit/trackrecord/test_rules_backtest.py |
| TS-BKT-992 | `test_metrics_and_equity_curve`, `test_open_trade_is_marked_at_the_last_close`, `test_costs_are_charged_per_side` | Metrics by hand (win rate, R, expectancy, MFE captured, CAGR over the window), open trades at the last close, per-side costs | FR-1578, FR-1579, S10-T17 | Automated: tests/unit/trackrecord/test_rules_backtest.py |
| TS-BKT-993 | `test_it_backtest_rules_comparison_is_stored_in_the_summary` | The database backtest stores the variant table (no trade list) in the run summary and the query reads it | FR-1580, S10-T17 | Automated: tests/integration/test_backtest.py |
| TS-BKT-994 | `test_backtest_rules_cli_usage_errors_exit_2`, `test_backtest_rules_cli_missing_rules_config_exits_2` | `backtest-rules` usage errors (dates, symbols, unknown variant, missing or invalid rules config) exit 2 | FR-1580, A§6.2, S10-T17 | Automated: tests/unit/trackrecord/test_rules_backtest_cli.py |
| TS-BKT-995 | `test_backtest_rules_cli_fixture_writes_json_markdown_and_csv` | `--fixture` writes JSON, Markdown and CSV, all labelled hypothetical with the disclaimer | FR-1580, S10-T17 | Automated: tests/unit/trackrecord/test_rules_backtest_cli.py |
| TS-BKT-996 | `test_backtest_rules_cli_database_mode_stores_the_comparison` | Database mode passes the rules and variants to the stored backtest | FR-1580, S10-T17 | Automated: tests/unit/trackrecord/test_rules_backtest_cli.py |
| TS-BKT-997 | `test_backtest_rules_cli_failed_backtest_exits_1` | A failed backtest exits 1 | FR-1580, S10-T17 | Automated: tests/unit/trackrecord/test_rules_backtest_cli.py |
| TS-BKT-998 | `test_contract_api_backtest_rules_comparison_is_hypothetical`; UI `entry and exit rules comparison (TS-BKT-998)` and the Backtest tab tests in `TrackRecord.test.tsx` | `GET /api/v1/backtests/{id}/rules` is hypothetical with the disclaimer, empty without a comparison, 404 when missing; the Backtest tab table (C-69) is labelled hypothetical and a failed load leaves the rest in place | FR-1580, S10-T17 | Automated: tests/unit/api/test_read_api.py, ui/src |
| TS-BKT-999 | `test_contract_api_recommendations_pick_carries_supertrend_distance_atr`, `test_rules_config_and_variant_names`, `test_unknown_variant_is_rejected`, `test_comparison_document_is_labelled_hypothetical`, `test_signals_from_days_keeps_buy_picks` | Picks carry `supertrend.distance_atr` from the evidence (was always null); rules config and variant grid; the comparison document and Markdown and CSV renderings | FR-1570, FR-1580, S10-T17 | Automated: tests/unit/api/test_read_api.py, tests/unit/trackrecord/test_rules_backtest.py |
| TS-BKT-1000 | `test_et_takes_only_the_top_ranked_pick` | ET takes rank 1 and skips rank 2 or an unknown rank as `not_top_ranked`; E0 still takes them | FR-1581, S10-T19 | Automated: tests/unit/trackrecord/test_rules_backtest.py |
| TS-BKT-1001 | `test_em_needs_the_market_supertrend_up` | EM takes a pick with SPY's daily Supertrend up, skips `market_down` and `no_market_data` | FR-1582, S10-T19 | Automated: tests/unit/trackrecord/test_rules_backtest.py |
| TS-BKT-1002 | `test_ew_needs_the_weekly_supertrend_up` | EW takes a weekly uptrend, skips `weekly_down` and `no_weekly_data` | FR-1583, S10-T19 | Automated: tests/unit/trackrecord/test_rules_backtest.py |
| TS-BKT-1003 | `test_weekly_direction_uses_only_bars_up_to_the_signal` | The weekly Supertrend from all bars equals the one from bars truncated at the signal; too few weeks give NaN | FR-1583, FR-1578, S10-T19 | Automated: tests/unit/trackrecord/test_rules_backtest.py |
| TS-BKT-1004 | `test_ee_skips_picks_with_earnings_soon`, `test_signals_from_days_keeps_buy_picks` | EE skips earnings 0 to 5 trading days out, takes 6 or unknown; signals carry rank and point-in-time days to earnings | FR-1584, S10-T19 | Automated: tests/unit/trackrecord/test_rules_backtest.py |
| TS-BKT-1005 | `test_ea_applies_every_filter` | EA applies all four filters | FR-1585, S10-T19 | Automated: tests/unit/trackrecord/test_rules_backtest.py |
| TS-BKT-1006 | `test_x4_takes_the_partial_at_one_and_a_half_r`, `test_rules_config_and_variant_names` | X4 sells the partial at 1.5R where X2 does not; the version 2 grid has 27 variants | FR-1586, S10-T19 | Automated: tests/unit/trackrecord/test_rules_backtest.py |

### 10.11 API (TS-API)

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-API-001 | `contract_api_healthz_returns_200_status_ok` | `{"status":"ok"}` | FR-8xx, A§6.1 | Automated |
| TS-API-002 | `contract_api_readyz_database_down_returns_503` | Readiness | FR-8xx, S1-T08 | Automated |
| TS-API-003 | `contract_api_readyz_migrations_behind_head_returns_503` | Migration check | FR-8xx | Automated |
| TS-API-900 | `unit_api_readyz_schema_ahead_returns_200_and_logs_schema_ahead` | Unknown (newer) revision: 200 `{"status": "ready", "migrations": "ahead"}` and a `schema_ahead` warning | A§5.4, A§6.1, ADR-133 | Automated: tests/unit/test_api_observability.py |
| TS-API-901 | `unit_api_readyz_known_non_head_revision_returns_503_behind` | Known revision below head: 503 `migrations_behind` | A§5.4, ADR-133 | Automated: tests/unit/test_api_observability.py |
| TS-API-902 | `it_api_readyz_schema_ahead_returns_200_and_migrate_is_a_no_op` | Real Postgres at an unknown revision: `/readyz` 200 with `migrations: ahead` | A§5.4, ADR-133 | Automated: tests/integration/test_api_readyz.py |
| TS-API-903 | `it_api_readyz_known_older_revision_returns_503_behind` | Real Postgres at 0001: 503 `migrations_behind` | A§5.4, ADR-133 | Automated: tests/integration/test_api_readyz.py |
| TS-API-910 | `contract_api_ticker_history_returns_scores_picks_and_disclaimer` | `/tickers/{symbol}/history` returns `ticker`, `scores`, `picks` (with the four outcome horizons) and the exact disclaimer; lower-case symbol is normalised | FR-804, FR-803, A§6.1 | Automated: tests/unit/api/test_ticker_history_api.py |
| TS-API-911 | `contract_api_ticker_history_orders_newest_first_and_honours_limit_from_to` | Most recent first; `limit` 1..500 default 120; `from`/`to` bound the dates (inclusive) | FR-804, A§6.1 | Automated: tests/unit/api/test_ticker_history_api.py |
| TS-API-912 | `contract_api_ticker_history_unknown_ticker_returns_404_ticker_not_found` | Unknown symbol: 404 `ticker-not-found` problem JSON | FR-804, A§6.1 | Automated: tests/unit/api/test_ticker_history_api.py |
| TS-API-913 | `contract_api_ticker_history_bad_limit_from_after_to_or_unknown_query_returns_422` | `limit` 0 or 501, `from` after `to`, bad symbol, unknown parameter: 422 | FR-804, A§6.1 | Automated: tests/unit/api/test_ticker_history_api.py |
| TS-API-914 | `contract_api_ticker_history_openapi_snapshot_lists_the_route` | The committed OpenAPI document contains the history route (snapshot regenerated) | FR-804, A§6.1 | Automated: tests/unit/api/test_ticker_history_api.py |
| TS-API-915 | `it_api_ticker_history_excludes_superseded_runs_and_reports_outcomes` | Real Postgres: only current published runs; a superseded run's score and pick never appear; known outcomes are returned and pending ones are null | FR-804, A§6.1 | Automated: tests/integration/test_ticker_history_api.py |
| TS-API-916 | `test_unit_status_lists_models_that_wrote_narratives` | `llm.models_used` lists model, narrative count and latest date; empty with only templates | FR-1528 | Automated: tests/unit/test_ticker_identity.py |
| TS-API-917 | `test_version_get_deployed_at_reads_the_env`, `test_status_reports_the_deploy_time` | `deployed_at` on `GET /api/v1/status` comes from `SUPERTRENDS_DEPLOYED_AT` (ISO 8601, UTC when no offset); blank or unparsable gives null | FR-1533 | Automated: tests/unit/test_version.py, tests/unit/api/test_status_api.py |
| TS-API-930 | `contract_api_ticker_signals_returns_every_widget_in_order_with_disclaimer` | Eight widgets in the fixed order, each with a guide anchor, the price path hypothetical, and the disclaimer | FR-1560, S10-T16 | Automated: tests/unit/api/test_ticker_signals_api.py |
| TS-API-931 | `contract_api_ticker_signals_without_bars_degrades_to_unavailable` | A ticker with no bars returns widgets as unavailable, not an error | FR-1560, S10-T16 | Automated: tests/unit/api/test_ticker_signals_api.py |
| TS-API-932 | `contract_api_ticker_signals_is_deterministic_and_read_only` | Two reads return equal bodies and no provider or write call is made | FR-1559, FR-1561, S10-T16 | Automated: tests/unit/api/test_ticker_signals_api.py |
| TS-API-933 | `contract_api_ticker_signals_unknown_ticker_and_bad_input` | Unknown ticker is a 404 problem, a malformed symbol a 422 | FR-1560, S10-T16 | Automated: tests/unit/api/test_ticker_signals_api.py |
| TS-API-934 | `contract_api_ticker_signals_openapi_snapshot_lists_the_route` | `docs/openapi.json` lists the route | FR-1562, S10-T16 | Automated: tests/unit/api/test_ticker_signals_api.py |
| TS-UI-910 | `unit_ui_ticker_score_history_renders_table_loading_empty_error_states` | Score history section: captioned table (Date, Score, Band, Pick) with a text pick label, Skeleton while loading, empty text, ErrorState with retry, disclaimer kept | FR-804, D§9.2 | Automated: ui/src/components/ticker/ScoreHistory.test.tsx |
| TS-UI-911 | `unit_ui_header_logo_and_product_name_link_home` | Header wordmark: the Logo SVG (`aria-hidden`) and "Super Trends" in one link to `/` named "Super Trends home"; `ui/src/components/AppShell.test.tsx` and against `make up`: `ui/tests/e2e/stack/shell.spec.ts` (`e2e_ui_logo_favicon_and_legal_footer_served`) | FR-724, D§C-13 | Automated |
| TS-UI-912 | `unit_ui_footer_terms_privacy_links_and_copyright_line` | Footer "Legal" navigation with Terms of Use (`TERMS_URL`) and Privacy Policy (`PRIVACY_URL`) links and "© 2026 Serverless Ventures LLC. All rights reserved."; the license notice is still present; `ui/src/components/AppShell.test.tsx` and `ui/tests/e2e/stack/shell.spec.ts` | FR-720, D§C-48 | Automated |
| TS-UI-913 | `unit_ui_favicon_svg_served_from_the_shell_and_follows_the_color_scheme` | `ui/index.html` links `/favicon.svg`; the SVG is self-contained (no external reference or script), uses the light moss tile and switches under `prefers-color-scheme: dark`; `ui/src/styles/favicon.test.ts`; served as `image/svg+xml` against `make up`: `ui/tests/e2e/stack/shell.spec.ts` | FR-724, D§C-13 | Automated |
| TS-UI-914 | `unit_ui_pick_card_key_levels_strip` | The card shows the key-levels strip named "Key levels for T": invalidation with its rule, next target, and "Expected 1-day move*" as ±value with sr-only "plus or minus", plus the ATR footnote | FR-727, FR-703, D§C-07 | Automated: ui/src/components/PickCard.test.tsx |
| TS-UI-915 | `unit_ui_pick_card_all_levels_disclosure` | Resistance, support, Fibonacci and the 34/50 cloud sit in a collapsed "All levels for T" disclosure (`aria-expanded`) that opens on click | FR-727, D§C-19 | Automated: ui/src/components/PickCard.test.tsx |
| TS-UI-916 | `unit_ui_pick_card_no_all_levels_toggle_without_extra_levels` | No "All levels" toggle when the pick stores no resistance, support, Fibonacci or cloud | FR-727 | Automated: ui/src/components/PickCard.test.tsx |
| TS-UI-917 | `unit_ui_pick_card_long_narrative_read_more` | A narrative over 180 characters is clamped with "Read more of the T narrative" (`aria-expanded`) that toggles to "Show less"; the full text stays in the DOM | FR-727, D§C-20 | Automated: ui/src/components/PickCard.test.tsx |
| TS-UI-918 | `unit_ui_pick_card_short_narrative_no_toggle` | A short narrative shows no Read more toggle | FR-727 | Automated: ui/src/components/PickCard.test.tsx |
| TS-UI-919 | `unit_ui_group_chips_all_counts_and_change` | GroupChips: `role="group"` with its label, "All (N)" first, one `aria-pressed` chip per non-empty list with its count, onChange with the slug or empty, emptyHint when no list has tickers | FR-728, D§C-24 | Automated: ui/src/components/PickCard.test.tsx |
| TS-UI-920 | `unit_ui_today_watchlist_chips` | Today shows "Filter picks by watchlist" chips with counts, All pressed, empty lists hidden; a chip opens the group view | FR-728, D§9.1 | Automated: ui/src/routes/Today.test.tsx; e2e ui/tests/e2e/mocked/today-screen.spec.ts |
| TS-UI-921 | `unit_ui_watchlist_defaults_to_all_lists` | The Watchlist defaults to All: chips with counts, All pressed, empty lists hidden, no `group` in the rankings request, count line "N of M tickers in all lists" | FR-729, D§9.3 | Automated: ui/src/routes/Watchlist.test.tsx |
| TS-UI-922 | `unit_ui_watchlist_chip_filters_and_sets_group_param` | A list chip sends `group=` to the rankings API, is pressed, and is kept in the URL as `?group=`; the count line names the list | FR-729 | Automated: ui/src/routes/Watchlist.test.tsx; e2e ui/tests/e2e/mocked/watchlist.spec.ts |
| TS-UI-923 | `unit_ui_watchlist_search_filters_by_symbol_or_name` | "Search tickers" filters rows by symbol or company name, asks for the 200-row page while searching, and shows "No matching tickers" when nothing matches | FR-731 | Automated: ui/src/routes/Watchlist.test.tsx; e2e ui/tests/e2e/mocked/watchlist.spec.ts |
| TS-UI-924 | `unit_ui_watchlist_manage_lists_collapsed` | "Manage lists" is collapsed by default (`aria-expanded="false"`); opening it shows the add form, the list editor and the token hint | FR-730, D§C-34 | Automated: ui/src/routes/Watchlist.test.tsx |
| TS-UI-925 | `unit_ui_watchlist_not_ranked_today_collapsed` | Excluded tickers sit in a collapsed "Not ranked today (N)" disclosure that lists each with its reason when opened | FR-732, D§C-33 | Automated: ui/src/routes/Watchlist.test.tsx; e2e TS-UI-021 |
| TS-UI-926 | `unit_ui_ticker_research_links` | `researchLinks` builds the Yahoo Finance and Morningstar URLs with the symbol trimmed, uppercased and URL-encoded; the Ticker screen renders them in "Research elsewhere" with `target="_blank"`, `rel="noopener noreferrer"`, names ending "(opens in a new tab)", the third-party note, and no iframe | FR-733, D§9.2 | Automated: ui/src/lib/research.test.ts, ui/src/routes/Ticker.test.tsx |
| TS-UI-927 | `e2e_a11y_open_disclosures_on_today_and_watchlist_{light,dark}_theme` | axe finds no violation on Today with "All levels" and "Read more" open, and on the Watchlist with "Manage lists" and "Edit lists for T" open, in both themes | FR-727, FR-730, NFR a11y | Automated: ui/tests/e2e/mocked/a11y.spec.ts |
| TS-UI-930 | `unit_ui_trades_page_loading_empty_error_populated_states` | Trades page: status banner (off, key missing, on, breaker tripped), stats with n and small-sample note, captioned trades table, Skeleton while loading, empty state explaining the opt-in, ErrorState with retry, disclaimer and paper notice; `ui/src/routes/Trades.test.tsx` | FR-1520, D§C-60 | Automated |
| TS-UI-931 | `unit_ui_risk_guide_route_renders_the_guide_and_keeps_the_disclaimer` | `/guide/risk-and-trades` renders the in-app risk and paper-trade guide (same numbers as `docs/RISK_AND_TRADING.md`), headings in order, the disclaimer; `ui/src/routes/Guide.test.tsx` | FR-1521, D§C-61 | Automated |
| TS-UI-932 | `unit_ui_header_nav_has_trades_then_guide_with_matching_accessible_name` | Header nav lists Trades then Guide; the Guide link shows "Guide" and its accessible name starts with the visible text (WCAG 2.5.3); active state; `ui/src/components/AppShell.test.tsx` | FR-1520, FR-1521, D§C-13 | Automated |
| TS-UI-933 | `unit_ui_lib_trades_formats_status_reason_and_pnl` | Status, skip and exit reason labels, signed P&L through `lib/format.ts`; `ui/src/lib/trades.test.ts` | FR-1520 | Automated |
| TS-UI-934 | `unit_ui_settings_token_naming_and_alpaca_section_without_key_inputs` | Settings names the Super Trends API token plainly, and the Alpaca section shows the gate status and how to opt in, with no input for a brokerage key; `ui/src/routes/Settings.test.tsx` | FR-1502, FR-1521, D§C-62 | Automated |
| TS-UI-935 | `e2e_ui_trades_guide_and_settings_alpaca_in_the_mocked_browser` | Mocked Playwright: Trades page populated and empty, Guide nav entry after Runs marks active and is followed by Signals guide then Settings, Settings Alpaca section has no key inputs; `ui/tests/e2e/mocked/trades.spec.ts`; axe on `/trades` and `/guide/risk-and-trades` in `a11y.spec.ts` | FR-1520, FR-1521, NFR-011 | Automated |
| TS-UI-940 | `unit_ui_active_trades_screen_states_and_next_run_exit` | Active trades: loading, empty, error, populated; "Next run" shows Hold, waiting for fill, or the exit in words; no second trades nav (the header links the views, S10-T12); disclaimer; axe | FR-1523, FR-1524 | Automated |
| TS-UI-941 | `unit_ui_trade_journal_screen_entries_filter_and_hours_flag` | Journal: entries with pick, plan, risk, fill, outcome and timeline; outcome filter; "Executed outside regular hours" badge; disclaimer; axe | FR-1522, FR-1525 | Automated |
| TS-UI-942 | `e2e_ui_active_trades_and_journal_{desktop,mobile}` | Mocked Playwright: header nav between the three views (no trades sub-nav, S10-T12), both pages render; axe on `/trades/active` and `/trades/journal` in `a11y.spec.ts` | FR-1522, FR-1523, NFR-011 | Automated |
| TS-UI-943 | `unit_ui_raised_stop_on_active_trades_and_journal` | Active trades shows "raised from" the planned stop; the journal shows "Stop raised" with risk still on the planned stop, and the timeline step | FR-1526 | Automated |
| TS-UI-944 | `links Active trades and Journal from the header` | Header nav carries Active trades and Journal after Trades; only the current view is marked | FR-1523, FR-1522 | Automated: ui/src/components/AppShell.test.tsx |
| TS-UI-945 | `lists the language models that wrote narratives, or says none did` | Settings lists models used with counts, or says every narrative comes from templates; states models never change scores, picks, or orders | FR-1528 | Automated: ui/src/routes/SettingsScreen.test.tsx |
| TS-UI-946 | `shows the company name and the listing exchange` | Ticker Summary shows "Name · Listed on Exchange", or the exchange alone | FR-1527 | Automated: ui/src/routes/Ticker.test.tsx |
| TS-UI-947 | `shows the stance label, summary, concerns, model line and the advisory text` | Ticker "AI review (advisory)" panel shows the latest accepted review with the advisory notice; nothing when reviews are off or the call fails | FR-1529 | Automated: ui/src/components/Reviews.test.tsx |
| TS-UI-948 | `appears inside the expanded run on the Runs page` | Run detail shows the run review, concerns and per-pick stances with the advisory notice and disclaimer | FR-1530 | Automated: ui/src/components/Reviews.test.tsx |
| TS-UI-949 | `lists suggestions with the reason, measured picks, versions and the adopt text, with no apply button` | Track record "Scoring suggestions (advisory)" lists current and suggested values and how to adopt by hand; no control applies a change | FR-1531 | Automated: ui/src/components/Reviews.test.tsx |
| TS-UI-950 | `shows the version and deploy date next to the theme toggle` | The header reads `v<version>·<date>` just before the theme toggle; its accessible name gives version, commit and the deploy time in UTC | FR-1533 | Automated: ui/src/components/AppShell.test.tsx |
| TS-UI-951 | `shows the bundle version alone until status answers or when no deploy time was recorded` | Without `/status` or `deployed_at` the header shows the bundle version and no date | FR-1533 | Automated: ui/src/components/AppShell.test.tsx |
| TS-UI-960 | `opens on Overview by default and does not fetch signals` | Same URL and content as before; no signals request | FR-1563, S10-T16 | Automated: ui/src/routes/TickerSignals.test.tsx |
| TS-UI-961 | `deep links to the Signals tab with ?tab=signals and shows every widget` | Eight cards, Overview content absent | FR-1563, S10-T16 | Automated: ui/src/routes/TickerSignals.test.tsx |
| TS-UI-962 | `switches tabs and keeps the date in the URL` | Signals and Overview toggle | FR-1563, S10-T16 | Automated: ui/src/routes/TickerSignals.test.tsx |
| TS-UI-963 | `expands and collapses a widget with aria-expanded and aria-controls` | Disclosure button, metrics, notes and chart on expand | FR-1564, S10-T16 | Automated: ui/src/routes/TickerSignals.test.tsx |
| TS-UI-964 | `links each widget to its section of the signals guide` | `/guide/signals#<anchor>` | FR-1567, S10-T16 | Automated: ui/src/routes/TickerSignals.test.tsx |
| TS-UI-965 | `labels the simulation hypothetical and shows the status as text` | HYPOTHETICAL label, status words | FR-1565, S10-T16 | Automated: ui/src/routes/TickerSignals.test.tsx |
| TS-UI-966 | `shows the disclaimer on the Signals tab` | Disclaimer present | FR-1566, S10-T16 | Automated: ui/src/routes/TickerSignals.test.tsx |
| TS-UI-967 | `shows an error with Retry when signals fail, and Overview still works` | Error state; Overview unaffected | FR-1563, S10-T16 | Automated: ui/src/routes/TickerSignals.test.tsx |
| TS-UI-968 | `has no serious accessibility violations with a widget expanded in each theme` | axe, dark and light | FR-1564, S10-T16 | Automated: ui/src/routes/TickerSignals.test.tsx |
| TS-UI-969 | `is linked from the header as Signals guide` | Nav link to `/guide/signals` | FR-1568, S10-T16 | Automated: ui/src/routes/SignalsGuide.test.tsx |
| TS-UI-970 | `renders one h2 per widget ... matches docs/SIGNALS.md heading for heading and item for item` | Anchors and doc parity, disclaimer, axe | FR-1567, FR-1568, S10-T16 | Automated: ui/src/routes/SignalsGuide.test.tsx |
| TS-UI-971 | `names the run the server says is in progress` | Run now answered 409 `run-in-progress` shows the server's detail naming the active run | S10-T18 | Automated: ui/src/routes/Runs.test.tsx |
| TS-UI-973 | `shows an unfilled entry as its limit ceiling and a filled one as the fill`; `Entry column: an unfilled order shows its limit as a ceiling, a filled one its fill` | Header "Entry (fill or limit)"; a filled trade shows its fill; an unfilled buy shows "≤ 758.09 (limit, not filled)", an unfilled sell "≥" | FR-1523 | Automated: ui/src/routes/TradeViews.test.tsx, ui/src/routes/Trades.test.tsx |
| TS-UI-972 | `explains a session that has not closed instead of claiming a run is in progress` | Run now answered 409 `session-not-complete` explains the close, keeps the button enabled and never says a run is in progress | S10-T18 | Automated: ui/src/routes/Runs.test.tsx |
| TS-API-004 | `contract_api_metrics_returns_prometheus_text` | `/metrics` | FR-8xx, A§11 | Automated |
| TS-API-005 | `contract_api_recommendations_latest_shape_matches_openapi` | Schema | FR-8xx | Automated |
| TS-API-006 | `contract_api_recommendations_latest_includes_disclaimer_string` | Disclaimer | FR-8xx, A§9 | Automated |
| TS-API-007 | `contract_api_recommendations_by_date_returns_that_days_published_run` | Date browse | FR-8xx, US-012 | Automated |
| TS-API-008 | `contract_api_recommendations_by_date_non_trading_date_returns_422` | Validation | FR-8xx | Automated |
| TS-API-009 | `contract_api_recommendations_by_date_no_run_returns_404_problem` | Not found | FR-8xx | Automated |
| TS-API-010 | `contract_api_rankings_by_date_sorted_with_data_quality_and_exclusions` | Ranking | FR-8xx | Automated |
| TS-API-011 | `contract_api_ticker_analysis_returns_11_factors_or_stated_reason` | Analysis | FR-8xx, US-016 | Automated |
| TS-API-012 | `contract_api_ticker_analysis_unknown_symbol_returns_404` | Error | FR-8xx | Automated |
| TS-API-013 | `contract_api_ticker_analysis_invalid_symbol_returns_422` | Regex | FR-8xx, A§9 | Automated |
| TS-API-014 | `contract_api_ticker_bars_range_and_pagination_bounded` | Bars endpoint | FR-8xx, A§9 | Automated |
| TS-API-015 | `contract_api_runs_list_pagination_bounded` | Runs list | FR-8xx | Automated |
| TS-API-016 | `contract_api_runs_get_by_id_returns_state_history_and_exclusions` | Run detail | FR-8xx | Automated |
| TS-API-017 | `contract_api_post_runs_without_token_returns_401` | Auth | FR-8xx, A§9 | Automated |
| TS-API-018 | `contract_api_post_runs_wrong_token_returns_401_constant_time_compare` | Auth, compare function is `hmac.compare_digest` | FR-8xx, A§9 | Automated |
| TS-API-019 | `contract_api_post_runs_with_token_returns_202_and_run_id` | Accepted | FR-8xx | Automated |
| TS-API-020 | `contract_api_post_runs_while_running_returns_409_already_running` | Concurrency | FR-8xx, S3-T07 | Automated |
| TS-API-021 | `contract_api_config_scoring_returns_active_config_and_hash` | Config view | FR-8xx | Automated |
| TS-API-022 | `contract_api_status_returns_version_commit_and_license_notice` | License notice | FR-8xx, A§9 | Automated: tests/unit/api/test_status_api.py |
| TS-API-023 | `contract_api_errors_use_rfc_9457_problem_json` | Error format | FR-8xx, S1-T08 | Automated |
| TS-API-024 | `contract_api_openapi_document_matches_committed_docs_openapi_json` | Drift check | FR-8xx, S3-T09 | Automated |
| TS-API-025 | `contract_api_write_endpoints_rate_limited_returns_429` | Rate limit | FR-8xx, A§9 | Automated: tests/unit/test_api_watchlist.py |
| TS-API-026 | `contract_api_unknown_host_header_rejected` | `SUPERTRENDS_ALLOWED_HOSTS` | FR-8xx, A§9 | Automated |
| TS-API-027 | `contract_api_json_logs_valid_json_lines_with_request_id` | Log format | A§9, A§11 | Automated |
| TS-API-028 | `unit_logging_scrubber_secret_values_never_appear_in_log_output` | Log-scrubbing test | NFR-009, S1-T08 | Automated |
| TS-API-029 | `unit_perf_api_read_endpoints_p95_under_200ms_200_tickers_1_year_runs` | NFR-004 benchmark | NFR-004 | Automated (`tests/integration/test_perf_nfr.py::test_it_perf_api_read_endpoints_p95_under_200ms_200_tickers_1_year_runs`; 200 tickers x 252 runs on Postgres, 11 endpoints, results in `docs/PERFORMANCE.md`) |
| TS-API-030 | `contract_api_watchlist_endpoints_cover_every_documented_error` | Per-endpoint errors | FR-8xx, A§6.1 | Automated: tests/unit/test_api_watchlist.py |
| TS-API-031 | `it_api_serves_ui_dist_with_hashed_assets_immutable_index_no_cache` | Cache headers | FR-8xx, S4-T07 | Automated: tests/unit/test_api_ui_serving.py |
| TS-API-032 | `it_api_spa_fallback_deep_link_returns_index_html` | Deep links | FR-8xx, S4-T07 | Automated: tests/unit/test_api_ui_serving.py |
| TS-API-033 | `contract_api_csp_header_present_no_inline_script_connect_src_self` | CSP | FR-8xx, A§9 | Automated: tests/unit/test_api_ui_serving.py |
| TS-API-034 | `contract_api_security_headers_nosniff_referrer_no_referrer_frame_ancestors_none` | Headers | A§9 | Automated: tests/unit/test_api_ui_serving.py |
| TS-API-035 | `contract_api_every_pick_payload_carries_disclaimer_on_all_endpoints` | Disclaimer on rankings, analysis, latest, by date | A§9 | Automated |
| TS-API-036 | `contract_api_request_id_echoed_when_safe_else_generated` | `X-Request-ID` accepted if safe, else replaced; always in the response header | A§6.0, S1-T08 | Automated |
| TS-API-037 | `contract_api_host_allowlist_exempts_healthz_readyz_metrics_only` | 421 problem for foreign Host except the three probe paths | A§9, ADR-024, S1-T08 | Automated |
| TS-API-038 | `contract_api_unhandled_error_returns_500_problem_without_stack_or_secret` | `internal` problem, request ID in body | A§6.1, S1-T08 | Automated |
| TS-API-039 | `contract_api_validation_error_returns_422_problem_with_errors_member` | `validation-error` problem | A§6.1, S1-T08 | Automated |
| TS-API-040 | `contract_api_metrics_http_series_use_route_template_not_raw_path` | No high-cardinality labels | A§11.1, S1-T08 | Automated |
| TS-API-041 | `it_api_readyz_200_at_head_503_when_unmigrated_against_real_postgres` | Real database | A§6.1, S1-T08 | Automated |
| TS-API-042 | `unit_api_write_token_dependency_401_with_www_authenticate_on_missing_or_wrong_token` | `require_write_token` | A§6.1, A§9, S1-T08 | Automated |
| TS-API-101 | `contract_api_recommendations_latest_no_run_returns_404_problem` | `no-published-run` problem | FR-801, A§6.1, S3-T09 | Automated |
| TS-API-102 | `contract_api_recommendations_by_date_future_returns_422_date_in_future` | `date-in-future` problem | FR-801, ADR-022, S3-T09 | Automated |
| TS-API-103 | `contract_api_recommendations_by_date_missing_or_malformed_date_returns_422` | Required `date` | FR-801, S3-T09 | Automated |
| TS-API-104 | `contract_api_unknown_query_parameter_returns_422` | Strict query, `errors[].loc` | A§6.1, ADR-072, S3-T09 | Automated |
| TS-API-105 | `contract_api_rankings_validation_and_errors` | limit, offset, group, date errors | FR-802, S3-T09 | Automated |
| TS-API-106 | `contract_api_ticker_analysis_not_scored_in_run_is_excluded_not_in_run` | `not_in_run` status | FR-803, A-40, S3-T09 | Automated |
| TS-API-107 | `contract_api_ticker_bars_without_stored_bars_returns_empty_list` | Empty bars, null range | FR-804, S3-T09 | Automated |
| TS-API-108 | `contract_api_post_runs_date_errors_and_market_closed` | Date and body validation | FR-806, ADR-022, S3-T09 | Automated |
| TS-API-109 | `contract_api_post_runs_weekend_default_returns_200_market_closed` | Default date on a non-session day | FR-806, S3-T10, S3-T09 | Automated |
| TS-API-110 | `contract_api_post_runs_market_closed_code_returns_200_market_closed` | `TradeDateError.code == market_closed` | FR-806, S3-T10, S3-T09 | Automated |
| TS-API-111 | `contract_api_post_runs_session_not_complete_returns_409` | `session-not-complete` problem | FR-806, ADR-022, S3-T09 | Automated |
| TS-API-112 | `contract_api_read_errors_use_problem_json_with_request_id` | Unknown route | A§6.1, S3-T09 | Automated |
| TS-API-113 | `it_latest_recommendations_from_postgres` | `PgStore` picks, ribbon, ATR, superseded | FR-801, ADR-072, S3-T09 | Automated |
| TS-API-114 | `it_rankings_groups_and_paging` | Group filter, picked, paging | FR-802, S3-T09 | Automated |
| TS-API-115 | `it_ticker_analysis_scored_excluded_and_unknown` | Factor rows from Postgres | FR-803, S3-T09 | Automated |
| TS-API-116 | `it_bars_daily_weekly_intraday_with_overlays` | Overlays over real bars | FR-804, S3-T09 | Automated |
| TS-API-117 | `it_runs_list_detail_and_trigger` | Queued run and 409 | FR-805, FR-806, S3-T09 | Automated |
| TS-API-118 | `it_config_scoring` | Active config | FR-807, S3-T09 | Automated |
| TS-API-119 | `overlays_have_all_keys_and_no_nan` | Overlay keys, NaN-free | FR-804, S3-T09 | Automated |
| TS-API-120 | `overlays_sma_warmup_points_are_omitted` | Warm-up omitted | FR-804, S3-T09 | Automated |
| TS-API-121 | `overlays_weekly_series_labels_the_last_session_of_each_week` | Weekly resample | FR-804, ADR-033, S3-T09 | Automated |
| TS-API-122 | `overlays_ribbon_is_last_sixty_directions_oldest_first` | Ribbon string, 60 sessions (DESIGN 5.1, ADR-076) | FR-801, S4-T04 | Automated |
| TS-API-123 | `overlays_supertrend_flips_marks_every_direction_change` | Flip markers with direction and price | FR-804, S4-T04 | Automated |
| TS-API-124 | `overlays_ripster_has_all_five_clouds_with_state` | `ripster_c1` to `ripster_c5`, bullish or bearish state | FR-804, S4-T04 | Automated |
| TS-API-125 | `overlays_macd_series_matches_indicator_and_omits_warmup` | MACD line, signal, histogram | FR-804, S4-T04 | Automated |
| TS-API-126 | `overlays_rsi_series_and_divergence_markers_have_date_kind_indicator` | RSI(14) and divergence markers | FR-804, S4-T04 | Automated |
| TS-API-127 | `overlays_volume_flow_split_sums_to_volume_and_is_labelled_estimated` | Buy plus sell equals volume; `quality` and `label` | FR-804, S4-T04 | Automated |
| TS-API-128 | `overlays_fibonacci_levels_have_ratio_price_and_kind` | Levels as of the last bar | FR-804, S4-T04 | Automated |
| TS-API-129 | `overlays_support_resistance_strength_word_matches_numeric` | `strong`, `moderate`, `weak` thresholds | FR-804, S4-T04 | Automated |
| TS-API-130 | `overlays_truncated_series_gives_same_points_no_lookahead` | Points up to t unchanged when later bars are dropped | FR-804, S4-T04 | Automated |
| TS-API-131 | `overlays_weekly_timeframe_has_every_key` | Weekly series uses weekly pivot widths | FR-804, S4-T04 | Automated |
| TS-API-132 | `overlays_short_history_gives_empty_lists_not_errors` | Every key present, NaN-free | FR-804, S4-T04 | Automated |
| TS-API-133 | `contract_api_rankings_items_carry_ribbon` | `ribbon` per ranking item | FR-802, S4-T04 | Automated |
| TS-API-134 | `contract_api_analysis_carries_ribbon_for_scored_excluded_and_not_in_run` | `ribbon` on the analysis payload | FR-803, S4-T04 | Automated |
| TS-API-135 | `contract_api_ticker_bars_returns_every_documented_overlay_key` | Key set of the bars response | FR-804, S4-T04 | Automated |
| TS-API-136 | `it_rankings_ribbon_is_60_sessions_from_postgres` | `PgStore.ribbons` batch, one bars query | FR-802, S4-T04 | Automated |
| TS-API-137 | `it_bars_overlays_full_set_over_real_bars_and_range` | All overlay keys over Postgres bars, range filter, weekly | FR-804, S4-T04 | Automated |
| TS-API-650 | `contract_api_picks_carry_name_event_risk_and_earnings_date` | Picks carry `name`, `event_risk`, `days_to_earnings` and `earnings_date` (null when unknown); rendered by `ui/src/components/PickCard.test.tsx` | FR-801, GD-024, S9 | Automated |
| TS-API-651 | `contract_api_rankings_items_carry_name_relative_volume_and_data_quality` | Ranking rows carry `name`, `relative_volume` (2 places) and `data_quality`; rendered as the RelV and Data columns in `ui/src/routes/Watchlist.test.tsx` | FR-802, GD-024, S9 | Automated |

### 10.12 UI (TS-UI)

Component tests use vitest and Testing Library; flows use Playwright against `make up` with the fixture provider.

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-UI-001 | `unit_ui_components_every_state_renders_button_card_badge_dial_ribbon_bar` | Each design-system component in each state (DESIGN C-01 to C-12: D, H, F, X, L, E, R, S where the spec defines them); `ui/src/components/*.test.tsx` | FR-7xx, S4-T01 | Automated |
| TS-UI-002 | `unit_ui_tokens_light_and_dark_themes_define_all_css_custom_properties` | Token completeness: `tokens.css` carries every DESIGN 2.3 color with the same value in both themes, dark is the default, type and spacing scales, no external asset, reduced motion and focus ring rules; `ui/src/styles/tokens.test.ts` | FR-7xx, S4-T01 | Automated |
| TS-UI-003 | `unit_ui_store_theme_selected_date_token_persistence_rules` | Zustand store: theme and overlays persist, selected date and token are memory only, the token goes to its own key only after the warning is acknowledged; `ui/src/store/ui.test.ts`, `ui/src/routes/Settings.test.tsx` | FR-7xx, S4-T02, S4-T06 | Automated |
| TS-UI-004 | `unit_ui_lib_api_client_error_500_surfaces_error_state` | Typed client from `docs/openapi.json` (`make openapi`, `generate-api-client.sh --check` in `make check`): problem mapping, bearer header on mutations, one hook per endpoint; `ui/src/lib/api/*.test.ts*` | FR-7xx, S4-T02 | Automated |
| TS-UI-005 | `e2e_us001_today_shows_three_buys_two_sells_without_clicks` | Today screen; `ui/src/routes/Today.test.tsx`, `ui/tests/e2e/mocked/today-screen.spec.ts`; against `make up`: `ui/tests/e2e/stack/us001-today.spec.ts` | US-001, FR-7xx | Automated |
| TS-UI-006 | `e2e_us001_today_one_buy_shows_one_card_and_no_more_qualifying_buys_line` | Never pad in UI; `ui/src/routes/Today.test.tsx`, `ui/tests/e2e/mocked/today-screen.spec.ts` | US-001, FR-7xx | Automated |
| TS-UI-007 | `e2e_us001_today_empty_side_shows_nearest_miss_line` | Nearest miss; `ui/src/routes/Today.test.tsx`, `ui/src/components/PickCard.test.tsx` | FR-7xx | Automated |
| TS-UI-008 | `e2e_us001_today_buy_and_sell_distinguishable_in_grayscale` | Not color alone; `ui/src/routes/Today.test.tsx`, `ui/tests/e2e/mocked/today-screen.spec.ts` | NFR-011, S4-T03 | Automated |
| TS-UI-009 | `e2e_us001_today_card_shows_flags_event_risk_and_estimated_order_flow` | Flags; `ui/src/components/PickCard.test.tsx` | FR-7xx | Automated |
| TS-UI-010 | `e2e_us001_today_card_shows_day_n_on_the_list_and_group_membership` | Card fields; `ui/src/components/PickCard.test.tsx`, `ui/src/routes/Today.test.tsx` | FR-7xx | Automated |
| TS-UI-011 | `e2e_us001_today_group_filter_reranks_without_changing_published_picks` | Group filter; `ui/src/routes/Today.test.tsx`, `ui/tests/e2e/mocked/today-screen.spec.ts` | FR-7xx, S4-T03 | Automated |
| TS-UI-012 | `e2e_us002_card_shows_narrative_and_factor_breakdown_in_one_view` | Read a card in under 30 seconds (content present); `ui/src/components/PickCard.test.tsx`; against `make up`: `ui/tests/e2e/stack/us001-today.spec.ts` | US-002, FR-7xx | Automated |
| TS-UI-013 | `e2e_us003_ticker_shows_supertrend_direction_and_bars_since_flip` | Supertrend visible: header reads daily and weekly direction and bars since flip, with the ribbon; `ui/src/routes/Ticker.test.tsx`; against `make up`: `ui/tests/e2e/stack/us003-ticker.spec.ts` | US-003, S4-T04 | Automated |
| TS-UI-014 | `e2e_us004_watchlist_add_remove_group_ticker_roundtrip` | Watchlist management; `ui/src/routes/Watchlist.test.tsx`, `ui/src/lib/sort.test.ts`, `ui/tests/e2e/mocked/watchlist.spec.ts`; against `make up`: `ui/tests/e2e/stack/us004-watchlist.spec.ts` | US-004 | Automated |
| TS-UI-015 | `e2e_us005_ticker_chart_overlays_supertrend_sma_fib_levels_present` | Chart overlays: payload to series, levels, markers and clouds mapping, toggle defaults and hints, engine series per pane; `ui/src/lib/chart/model.test.ts`, `ui/src/lib/chart/engine.test.ts`, `ui/src/routes/Ticker.test.tsx`; against `make up`: `ui/tests/e2e/stack/us003-ticker.spec.ts` | US-005, S4-T04 | Automated |
| TS-UI-016 | `e2e_us005_chart_supertrend_series_length_and_last_value_match_api` | Overlay matches API, and the chart runs under the production CSP with no violation; `ui/src/lib/chart/model.test.ts`, `ui/tests/e2e/mocked/ticker.spec.ts`; against `make up`: `ui/tests/e2e/stack/us003-ticker.spec.ts` | US-005, S4-T04 | Automated |
| TS-UI-017 | `e2e_us005_chart_overlay_toggle_persists_per_browser` | Persistence across a reload, and Reset overlays; `ui/src/routes/Ticker.test.tsx`, `ui/tests/e2e/mocked/ticker.spec.ts`; against `make up`: `ui/tests/e2e/stack/us003-ticker.spec.ts` | S4-T04 | Automated |
| TS-UI-018 | `e2e_us005_chart_keyboard_reachable_and_data_table_alternative_present` | Accessibility of chart: arrow, Shift, Home, End and Escape keys with a live region, zoom and pan buttons, View as table; `ui/src/routes/Ticker.test.tsx`, `ui/tests/e2e/mocked/ticker.spec.ts`; against `make up`: `ui/tests/e2e/stack/us003-ticker.spec.ts` | NFR-011, S4-T04 | Automated |
| TS-UI-019 | `e2e_us005_chart_subpanels_macd_rsi_volume_rendered` | Sub-panels: volume with the estimated buy and sell split, MACD with histogram, RSI with divergence markers; `ui/src/lib/chart/engine.test.ts`, `ui/src/routes/Ticker.test.tsx` | FR-7xx, S4-T04 | Automated |
| TS-UI-020 | `e2e_us006_rankings_table_sortable_stable_with_trend_ribbon` | Rankings; `ui/src/routes/Watchlist.test.tsx`, `ui/src/lib/sort.test.ts`, `ui/tests/e2e/mocked/watchlist.spec.ts`; against `make up`: `ui/tests/e2e/stack/us004-watchlist.spec.ts` | US-006, S4-T05 | Automated |
| TS-UI-021 | `e2e_us006_rankings_excluded_tickers_listed_with_reason` | Exclusions; `ui/src/routes/Watchlist.test.tsx`, `ui/src/lib/sort.test.ts`, `ui/tests/e2e/mocked/watchlist.spec.ts` | US-006, US-020 | Automated |
| TS-UI-022 | `e2e_us006_watchlist_add_invalid_symbol_shows_api_message_inline` | Inline error; `ui/src/routes/Watchlist.test.tsx`, `ui/src/lib/sort.test.ts`, `ui/tests/e2e/mocked/watchlist.spec.ts`; against `make up`: `ui/tests/e2e/stack/us004-watchlist.spec.ts` | S4-T05 | Automated |
| TS-UI-023 | `e2e_us007_card_and_ticker_show_invalidation_level` | Invalidation: the card shows the level and rule (`ui/src/components/PickCard.test.tsx`), and the Ticker draws and lists the level from the published pick (`ui/src/routes/Ticker.test.tsx`, `ui/tests/e2e/mocked/ticker.spec.ts`); against `make up`: `ui/tests/e2e/stack/us001-today.spec.ts` (card) and `us003-ticker.spec.ts` (Ticker) | US-007 | Automated |
| TS-UI-024 | `e2e_us008_track_record_tiles_show_sample_sizes_and_small_sample_label` | Track record; `ui/src/routes/TrackRecord.test.tsx`, `ui/src/components/StatTile.test.tsx`, `ui/src/lib/trackRecord.test.ts`, `ui/tests/e2e/mocked/track-record.spec.ts`; against `make up`: `ui/tests/e2e/stack/us008-track-record.spec.ts` | US-008, S6-T04 | Automated |
| TS-UI-025 | `e2e_us008_track_record_losing_picks_shown_with_equal_prominence` | Honesty; `ui/src/routes/TrackRecord.test.tsx` (identical row class, no dimming, same badge class, shape and word), `ui/src/components/OutcomeBadge.test.tsx`, `ui/tests/e2e/mocked/track-record.spec.ts` (computed style equal for hits and misses); against `make up`: `ui/tests/e2e/stack/us008-track-record.spec.ts` | US-008, S6-T04 | Automated |
| TS-UI-026 | `e2e_us008_backtest_tab_separate_and_labeled_hypothetical` | Backtest label; `ui/src/components/BacktestFigures.test.tsx` (the word "hypothetical" asserted on every backtest figure component), `ui/src/routes/TrackRecord.test.tsx`, `ui/tests/e2e/mocked/track-record.spec.ts`; against `make up`: `ui/tests/e2e/stack/us008-track-record.spec.ts` | US-008, S6-T04 | Automated |
| TS-UI-027 | `e2e_us009_regime_badge_and_weights_adjusted_explanation_with_before_after` | Regime; `ui/src/routes/Ticker.test.tsx`, `ui/src/components/RegimeBadge.test.tsx`, `ui/src/lib/regime.test.ts`, `ui/tests/e2e/mocked/ticker.spec.ts` | US-009, S5-T06 | Automated |
| TS-UI-028 | `e2e_us010_earnings_countdown_and_event_risk_flag_shown` | Event risk; `ui/src/routes/Ticker.test.tsx`, `ui/tests/e2e/mocked/ticker.spec.ts`; API fields `tests/unit/api/test_read_api.py` | US-010, S5-T06 | Automated |
| TS-UI-029 | `e2e_us011_run_now_without_token_prompts_for_token` | Manual run; `ui/src/routes/Runs.test.tsx`, `ui/tests/e2e/mocked/runs-settings.spec.ts`; against `make up`: `ui/tests/e2e/stack/us011-runs.spec.ts` | US-011, S4-T06 | Automated |
| TS-UI-030 | `e2e_us011_run_now_shows_live_progress_by_polling_until_published` | Progress; `ui/src/routes/Runs.test.tsx`, `ui/tests/e2e/mocked/runs-settings.spec.ts`; against `make up`: `ui/tests/e2e/stack/us011-runs.spec.ts` | US-011 | Automated |
| TS-UI-031 | `e2e_us011_run_in_progress_disables_run_now_button` | Concurrency; `ui/src/routes/Runs.test.tsx`, `ui/tests/e2e/mocked/runs-settings.spec.ts`; against `make up`: `ui/tests/e2e/stack/us011-runs.spec.ts` | S4-T06 | Automated |
| TS-UI-032 | `e2e_us012_date_route_shows_that_days_picks_with_config_that_produced_them` | Date browse; `ui/src/routes/Today.test.tsx`; against `make up`: `ui/tests/e2e/stack/us001-today.spec.ts` | US-012, FR-7xx | Automated |
| TS-UI-033 | `e2e_ui_every_screen_loading_empty_error_stale_states_exist` | State coverage per screen (Today, Ticker, Watchlist, Track Record, Runs, Settings): loading, empty, error with Retry and the `/status`-driven stale banner; `ui/src/routes/states.test.tsx`, with Ticker states in `ui/src/routes/Ticker.test.tsx` and Settings in `ui/src/routes/SettingsScreen.test.tsx` | FR-7xx, S4 checklist, GD-023, S9 | Automated |
| TS-UI-034 | `e2e_ui_api_500_renders_error_state_with_retry_never_blank` | Error state with title, detail, request ID and a working Retry; render errors hit AppErrorBoundary; `ui/src/routes/routes.test.tsx`, `ui/tests/e2e/mocked/today.spec.ts` | FR-7xx, S4-T02 | Automated |
| TS-UI-035 | `e2e_ui_disclaimer_visible_on_every_screen_showing_picks` | Disclaimer on Today, the date route, Ticker and Watchlist; against `make up`: `ui/tests/e2e/stack/shell.spec.ts` | A§9, FR-7xx | Automated |
| TS-UI-036 | `e2e_ui_footer_shows_copyright_noncommercial_notice_and_license_link` | License notice, project statement, license link and version in the footer; `ui/src/components/AppShell.test.tsx`, `ui/tests/e2e/mocked/today.spec.ts` | A§9 | Automated |
| TS-UI-037 | `e2e_ui_settings_no_secret_rendered_token_in_memory_by_default` | Secrets; `ui/src/routes/SettingsScreen.test.tsx`, `ui/tests/e2e/mocked/runs-settings.spec.ts` | NFR-009, S4-T06 | Automated |
| TS-UI-038 | `e2e_ui_settings_token_in_local_storage_requires_warning_acknowledgement` | Optional persistence; `ui/src/routes/SettingsScreen.test.tsx`, `ui/tests/e2e/mocked/runs-settings.spec.ts` | S4-T06 | Automated |
| TS-UI-039 | `e2e_ui_today_first_meaningful_paint_under_1_5s_against_kind_install` | NFR-003: first pick card or empty-side line visible under 1.5 s from navigation; against `make up`: `ui/tests/e2e/stack/perf.spec.ts`. The same spec runs against kind with `SMOKE_BASE_URL` set to the kind host port | NFR-003, S4 checklist | Automated |
| TS-UI-040 | `e2e_ui_demo_banner_present_on_every_route_when_demo_mode_absent_otherwise` | Banner on every route only in demo mode (`GET /api/v1/demo` 200), sticky, a "Demo mode" region, not dismissible; no banner and no Demo link when the endpoint is 204 (or 404 from an older server), asked once, so the stack shell spec (TS-UI-036) sees no console error; `ui/src/components/DemoBanner.test.tsx`, `ui/src/routes/Demo.test.tsx`, `ui/tests/e2e/mocked/demo.spec.ts`, `tests/unit/api/test_demo_api.py` | S4-T09 | Automated |
| TS-UI-041 | `e2e_ui_demo_tour_lists_every_function_in_demo_matrix_with_status` | `/demo`: every matrix function with status as word and shape, a link to its screen, the sprint, the counts; skeleton, error with Retry, not-found outside demo mode; read-only live checks cached 30 s; `ui/src/routes/Demo.test.tsx`, `ui/tests/e2e/mocked/demo.spec.ts`, `tests/unit/api/test_demo_api.py`, `tests/unit/test_demo_matrix.py` | S4-T09 | Automated |
| TS-UI-042 | `e2e_ui_stale_data_banner_shown_when_latest_run_older_than_last_session` | Stale state from `GET /api/v1/status`; `ui/src/routes/states.test.tsx`, `ui/tests/e2e/mocked/today.spec.ts` | FR-7xx, US-020, GD-023, S9 | Automated |
| TS-UI-043 | `e2e_ui_narrative_source_tag_shows_model_name_or_template` | Tag shows the model name for an LLM narrative and the template label otherwise; `ui/src/routes/states.test.tsx` | FR-7xx, S5-T06, S9 | Automated |
| TS-UI-044 | `e2e_ui_narrative_rendered_as_plain_text_script_tag_inert` | XSS: `<script>` and `<img onerror>` in a narrative render as literal text on Today and Ticker; `ui/src/routes/states.test.tsx` | A§9, S9 | Automated |
| TS-UI-045 | `e2e_ui_csp_no_violations_in_console_on_every_route` | CSP console clean: no console error or CSP refusal on each route; against `make up`: `ui/tests/e2e/stack/shell.spec.ts` | A§9, S4-T07 | Automated |
| TS-UI-046 | `unit_ui_estimated_order_flow_quality_tag_shown_for_daily_estimate` | Data quality tag: `daily_estimate_flow` maps to "Estimated order flow: daily estimate" with the 0.6 weight tooltip; `ui/src/components/DataQualityTag.test.tsx` | FR-7xx, S4-T01 | Automated |
| TS-UI-047 | `e2e_ui_visual_report_one_screenshot_per_screen_opens_offline` | `demo-report/index.html`: one full-page screenshot per screen (7) with relative paths, inline CSS, no external link or script; the screens row fails naming the screen when one fails or none is written; `--no-ui` skips; `tests/unit/test_demo_report.py`, `ui/tests/e2e/demo/screens.spec.ts` (run by `make demo-verify`) | S4-T09 | Automated |
| TS-UI-048 | `e2e_ui_color_scheme_light_default_dark_available_and_persisted` | Theme toggle light, dark, system on `data-theme`, persisted (light default since 2026-12-10, FR-724); `ui/src/components/AppShell.test.tsx` and against `make up`: `ui/tests/e2e/stack/shell.spec.ts` | FR-7xx, DESIGN | Automated |
| TS-UI-049 | `e2e_ui_visual_regression_today_and_ticker_light_and_dark_baseline` | Screenshot comparison | FR-7xx | Skipped: pixel baselines are brittle across OS and font rendering; manual: review `demo-report/` screenshots in section 12 and attach to the release PR; manual result: reviewed 2026-12-02 (demo stack, all screens, 1280 px): two layout defects found and fixed in #266 (pick card content overflowed the card; factor table split numbers mid-word), now guarded by TS-A11Y-931; attach the screenshots to the v1.0.0 release PR |

### 10.13 CLI (TS-CLI)

Exit codes: 0 ok, 1 error, 2 usage, 3 not ready.

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-CLI-001 | `unit_cli_version_prints_version_and_commit_and_license_notice` | `supertrends {VERSION} ({commit})` | FR-8xx, S0-T01 | Automated |
| TS-CLI-002 | `unit_cli_every_command_has_help_text` | `--help` for each command | FR-8xx, S7-T01 | Automated: tests/unit/test_cli_reads.py |
| TS-CLI-003 | `unit_cli_today_json_validates_against_api_schema` | `--json` | FR-8xx | Automated: tests/unit/test_cli_reads.py |
| TS-CLI-004 | `unit_cli_today_json_matches_api_payload` | Same answers as API | FR-8xx, S7 checklist | Automated: tests/unit/test_cli_reads.py |
| TS-CLI-005 | `unit_cli_today_text_output_includes_disclaimer` | Disclaimer | A§9 | Automated: tests/unit/test_cli_reads.py |
| TS-CLI-006 | `unit_cli_analyze_ticker_date_json_validates` | `analyze` | FR-8xx | Automated: tests/unit/test_cli_reads.py |
| TS-CLI-007 | `unit_cli_rank_top_n_limits_rows` | `rank --top` | FR-8xx | Automated: tests/unit/test_cli_reads.py |
| TS-CLI-008 | `unit_cli_watchlist_list_add_remove_roundtrip` | Watchlist | FR-8xx | Automated: tests/unit/test_cli_reads.py (remote mode); local mode by the watchlist integration tests |
| TS-CLI-009 | `unit_cli_run_daily_non_trading_day_exits_0_market_closed` | Calendar | FR-8xx, S3-T10 | Automated |
| TS-CLI-010 | `unit_cli_run_daily_date_flag_runs_that_date` | `--date` | FR-8xx | Automated: tests/unit/test_cli_run_daily.py |
| TS-CLI-011 | `unit_cli_ingest_fixture_provider_fills_database` | `ingest` | FR-8xx | Automated: tests/integration/test_cli_serve.py |
| TS-CLI-012 | `test_unit_backtest_cli_prints_the_hypothetical_label_and_writes_both_files` | Label, disclaimer and both files | FR-6xx, FR-8xx | Automated |
| TS-CLI-013 | `unit_cli_track_record_prints_sample_sizes` | Track record | FR-8xx | Automated: tests/unit/test_cli_reads.py |
| TS-CLI-014 | `unit_cli_status_prints_latest_run_and_freshness` | Status | FR-8xx | Automated: tests/unit/test_cli_reads.py; `/status` by tests/unit/api/test_status_api.py and tests/integration/test_read_api.py |
| TS-CLI-015 | `unit_cli_healthcheck_exits_0_when_ready_3_when_not_ready` | Exit codes | FR-8xx, A§6.2 | Automated: tests/unit/test_cli_healthcheck.py |
| TS-CLI-016 | `unit_cli_usage_error_exits_2` | Bad flags | FR-8xx | Automated: tests/unit/test_cli_reads.py |
| TS-CLI-017 | `unit_cli_runtime_error_exits_1` | Generic error | FR-8xx | Automated: tests/unit/test_cli_reads.py |
| TS-CLI-018 | `unit_cli_remote_mode_api_url_and_token_env_used` | `--api-url`, `SUPERTRENDS_API_TOKEN` | FR-8xx | Automated: tests/unit/test_cli_reads.py |
| TS-CLI-019 | `unit_cli_remote_mode_write_without_token_exits_1_with_message` | Auth failure | FR-8xx | Automated: tests/unit/test_cli_reads.py |
| TS-CLI-020 | `unit_cli_config_show_and_validate_unknown_key_fails_naming_key` | Config commands | FR-8xx, S0-T09 | Automated |
| TS-CLI-021 | `unit_cli_db_migrate_and_backup_invoke_expected_operations` | DB commands | FR-8xx | Automated: `db migrate` by TS-CLI-024; `db backup` and `db prune` by TS-ING-077 to TS-ING-079 |
| TS-CLI-022 | `unit_cli_output_never_prints_secrets_token_redacted_in_errors` | Secret hygiene | NFR-009 | Automated: tests/unit/test_cli_reads.py (token absent from output) |
| TS-CLI-023 | `it_cli_serve_binds_address_and_healthcheck_passes` | `serve` | FR-8xx | Automated: tests/integration/test_cli_serve.py |
| TS-CLI-024 | `unit_cli_db_migrate_prints_applied_revision_and_exits_3_when_unreachable` | `supertrends db migrate [--revision]` | A§6.2, S1-T01 | Automated |

### 10.14 MCP and harnesses (TS-MCP)

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-MCP-001 | `it_mcp_stdio_client_lists_seven_tools` | `supertrends_recommend`, `supertrends_analyze`, `supertrends_rank`, `supertrends_watchlist`, `supertrends_status`, `supertrends_track_record`, `supertrends_run` | FR-8xx, A§6.3 | Automated (`tests/unit/test_mcp.py`) |
| TS-MCP-002 | `it_mcp_http_client_lists_seven_tools_with_bearer_token` | Streamable HTTP at `/mcp` | FR-8xx, A§6.3 | Automated (`tests/unit/test_mcp.py`) |
| TS-MCP-003 | `it_mcp_recommend_returns_picks_with_evidence_and_disclaimer` | US-015 | US-015, FR-8xx | Automated (`tests/unit/test_mcp.py`) |
| TS-MCP-004 | `it_mcp_analyze_returns_full_factor_breakdown_and_levels` | US-016 | US-016, FR-8xx | Automated (`tests/unit/test_mcp.py`) |
| TS-MCP-005 | `it_mcp_rank_top_n_returns_ranked_list` | Rank | FR-8xx | Automated (`tests/unit/test_mcp.py`) |
| TS-MCP-006 | `it_mcp_status_and_track_record_return_expected_shape` | Read tools | FR-8xx | Automated (`tests/unit/test_mcp.py`) |
| TS-MCP-007 | `it_mcp_watchlist_add_remove_over_http_without_token_returns_error` | Write tool auth | FR-8xx, A§9 | Automated (`tests/unit/test_mcp.py`) |
| TS-MCP-008 | `it_mcp_run_over_http_without_token_returns_error` | Write tool auth | FR-8xx | Automated (`tests/unit/test_mcp.py`) |
| TS-MCP-009 | `contract_mcp_tool_schemas_strict_no_additional_properties` | Strict schemas | FR-8xx, S7-T02 | Automated (`tests/unit/test_mcp.py`) |
| TS-MCP-010 | `contract_mcp_every_tool_description_ends_with_informational_notice` | "Informational market analysis only..." | FR-8xx, A§9 | Automated (`tests/unit/test_mcp.py`) |
| TS-MCP-011 | `contract_mcp_every_pick_result_includes_disclaimer` | Disclaimer | A§9 | Automated (`tests/unit/test_mcp.py`) |
| TS-MCP-012 | `contract_mcp_invalid_ticker_input_rejected_by_schema` | Input validation | FR-8xx | Automated (`tests/unit/test_mcp.py`) |
| TS-MCP-013 | `it_mcp_no_trade_or_sizing_fields_in_any_tool_output` | No order instructions | A§9 | Automated (`tests/unit/test_mcp.py`) |
| TS-MCP-014 | `unit_pi_extension_tools_mirror_mcp_tool_schemas` | TypeBox mirrors MCP | FR-8xx, S7-T03 | Automated: `integrations/pi/tests/tools.test.ts`, `integrations/pi/tests/mcp-mirror.test.ts` (against `docs/schemas/mcp-tools.json`) |
| TS-MCP-015 | `unit_pi_extension_slash_commands_call_http_api_mocked` | `/supertrends today`, `analyze`, `rank` | S7-T03 | Automated: `integrations/pi/tests/extension.test.ts` |
| TS-MCP-016 | `unit_pi_extension_run_streams_progress_through_on_update` | Progress | S7-T03 | Automated: `integrations/pi/tests/run.test.ts` |
| TS-MCP-017 | `it_harness_goose_opencode_claude_code_configs_start_stdio_server_and_list_tools` | Config validation script | S7-T04 | Automated: `tests/unit/test_harness_configs.py` (`make harness-validate`) |
| TS-MCP-018 | `it_harness_smoke_mcp_client_runs_all_read_tools_on_staging_and_tags` | CI `harness-smoke-tests` | S7-T05 | Automated: `scripts/harness_smoke.py` in `.github/workflows/harness-smoke.yml` (`make harness-smoke`; checks unit-tested in `tests/unit/test_harness_smoke.py`) |
| TS-MCP-019 | `unit_agent_skill_daily_brief_run_sh_prints_picks_from_running_instance` | Skill script | S7-T06 | Automated: `tests/unit/test_scripts.py` (fake CLI); checked by hand against `make demo` on 2026-12-01 |
| TS-MCP-020 | `unit_agent_skills_run_tests_and_check_types_run_sh_exit_0` | Agent harness skills | S0-T07 | Automated |
| TS-MCP-021 | `unit_pi_extension_picks_results_keep_api_disclaimer_and_text_ends_with_it` | Recommend, analyze, rank, track record | FR-805, S7-T03 | Automated: `integrations/pi/tests/tools.test.ts`, `integrations/pi/tests/mcp-mirror.test.ts` (against `docs/schemas/mcp-tools.json`) |
| TS-MCP-022 | `unit_pi_extension_rank_pages_by_200_to_reach_top_and_validates_bounds` | `top` 1..300 | S7-T03 | Automated: `integrations/pi/tests/tools.test.ts`, `integrations/pi/tests/mcp-mirror.test.ts` (against `docs/schemas/mcp-tools.json`) |
| TS-MCP-023 | `unit_pi_extension_validates_date_and_ticker_and_uppercases_before_call` | No API call on bad input | S7-T03 | Automated: `integrations/pi/tests/tools.test.ts`, `integrations/pi/tests/mcp-mirror.test.ts` (against `docs/schemas/mcp-tools.json`) |
| TS-MCP-024 | `unit_pi_extension_watchlist_writes_need_token_and_send_bearer` | list, add, remove | S7-T03 | Automated: `integrations/pi/tests/tools.test.ts`, `integrations/pi/tests/mcp-mirror.test.ts` (against `docs/schemas/mcp-tools.json`) |
| TS-MCP-025 | `unit_pi_extension_api_problem_json_surfaces_title_and_detail_without_token` | RFC 9457 errors, unreachable API | S7-T03 | Automated: `integrations/pi/tests/tools.test.ts`, `integrations/pi/tests/mcp-mirror.test.ts` (against `docs/schemas/mcp-tools.json`) |
| TS-MCP-026 | `unit_pi_extension_run_market_closed_already_running_failed_abort_and_timeout` | Non-happy run paths | S7-T03 | Automated: `integrations/pi/tests/run.test.ts` |
| TS-MCP-027 | `unit_pi_extension_config_env_defaults_and_extension_registers_tools_and_command` | `SUPERTRENDS_API_URL`, `SUPERTRENDS_API_TOKEN` | S7-T03 | Automated: `integrations/pi/tests/extension.test.ts` |

### 10.15 Operations and run state machine (TS-OPS)

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-OPS-001 | `it_runs_state_machine_transitions_queued_to_published_in_order` | Each state persisted | FR-9xx, A§8 | Automated |
| TS-OPS-002 | `unit_runs_state_machine_illegal_transition_raises` | Cannot skip or reverse | FR-9xx, A§8 | Automated (`tests/unit/runs/test_runs_state.py::test_unit_runs_state_machine_illegal_transition_raises`) |
| TS-OPS-003 | `it_runs_publish_writes_recommendations_and_published_at_in_single_transaction` | Atomic publication | NFR-006, A§8 | Automated |
| TS-OPS-004 | `it_runs_publish_midrun_process_kill_previous_run_stays_latest` | Kill during narrating | NFR-006, S3-T07 | Automated |
| TS-OPS-005 | `it_runs_publish_failure_during_commit_rolls_back_all_rows` | No partial publication | NFR-006, S9-T02 | Automated: `tests/integration/test_resilience.py` (publishing backend terminated before commit) |
| TS-OPS-006 | `it_runs_failed_run_leaves_previous_published_run_as_latest` | Failed state | NFR-006 | Automated |
| TS-OPS-007 | `it_runs_two_simultaneous_triggers_one_run_one_already_running_response` | Advisory lock | FR-9xx, S3-T07 | Automated |
| TS-OPS-008 | `it_runs_rerun_same_date_new_row_supersedes_only_on_success_both_stored` | Supersession | FR-9xx, S3-T07 | Automated |
| TS-OPS-009 | `it_runs_rerun_same_date_failing_keeps_old_run_published` | Failed rerun | NFR-006 | Automated |
| TS-OPS-010 | `it_runs_summary_lists_stale_and_insufficient_history_exclusions_with_reasons` | Exclusions | FR-9xx, US-020 | Automated |
| TS-OPS-011 | `it_runs_daily_on_a_holiday_exits_0_and_writes_no_run_row` | Holiday | FR-9xx, S3-T10 | Automated |
| TS-OPS-012 | `it_runs_daily_twice_from_clean_databases_identical_picks` | Determinism (live path) | NFR-002, S3 checklist | Automated |
| TS-OPS-013 | `it_runs_fault_provider_429_storm_ends_in_correct_publish_or_clean_failure` | Resilience | S9-T02 | Automated: `tests/integration/test_resilience.py` (all-429 through the Massive client: clean failure; 429 on a subset: publish without them) |
| TS-OPS-014 | `it_runs_fault_provider_outage_midrun_clean_failure_previous_latest` | Resilience | S9-T02 | Automated: `tests/integration/test_resilience.py` |
| TS-OPS-015 | `it_runs_fault_database_restart_midrun_clean_failure_previous_latest` | Resilience | S9-T02 | Automated: `tests/integration/test_resilience.py` (`pg_terminate_backend` on every backend of the database during scoring, then recovery) |
| TS-OPS-016 | `it_runs_fault_llm_timeout_publishes_with_template_narratives` | Resilience | S9-T02, US-019 | Automated: `tests/integration/test_resilience.py` (local socket that never answers) |
| TS-OPS-017 | `it_runs_fault_half_day_session_publishes_correctly` | Resilience | S9-T02 | Automated: `tests/integration/test_resilience.py` |
| TS-OPS-018 | `it_runs_fault_missing_intraday_data_uses_daily_estimate_and_flags` | Resilience | S9-T02 | Automated: `tests/integration/test_resilience.py` (empty and failing intraday endpoint) |
| TS-OPS-019 | `it_runs_fault_ticker_delisted_mid_history_excluded_run_publishes` | Resilience | S9-T02 | Automated: `tests/integration/test_resilience.py` |
| TS-OPS-020 | `it_runs_fault_split_on_run_day_refetches_and_scores_adjusted` | Resilience | S9-T02 | Automated: `tests/integration/test_resilience.py` (scores equal a clean database that only saw the adjusted series) |
| TS-OPS-021 | `unit_perf_full_scoring_200_tickers_under_60s_2_cores` | NFR-001 | NFR-001 | Automated (`tests/unit/scoring/test_perf_scoring.py`; about 3 s for 200 tickers x 756 bars on one core, results in `docs/PERFORMANCE.md`) |
| TS-OPS-022 | `it_ops_metrics_emitted_run_duration_state_total_excluded_freshness_picks`, `it_ops_provider_calls_increment_request_and_rate_limited_counters`, `it_ops_publication_overdue_and_freshness_when_next_session_has_no_run`, `it_ops_metrics_endpoint_serves_run_metrics_and_survives_unreachable_database`, `unit_ops_every_spec_metric_is_emitted_by_the_api` | Metric names and values on `/metrics` | A§11, S6-T05 | Automated |
| TS-OPS-023 | `unit_ops_alert_rules_are_well_formed_and_use_emitted_metrics` (structure, metric names) plus `make obs-check` (`promtool check rules` in `prom/prometheus:v3.16.0`) | Alerts | A§11, S6-T05 | Automated (promtool step runs in CI job `observability`) |
| TS-OPS-024 | `unit_ops_dashboard_json_valid_schema_and_uses_emitted_metrics`, `unit_ops_dashboard_expressions_have_balanced_brackets` plus `make obs-check` (POST `/api/dashboards/db` into `grafana/grafana:13.3.2`) | Grafana JSON | A§11, S6-T05 | Automated (structure and import; panel rendering against live data is manual on kind or Stoke) |
| TS-OPS-025 | `unit_ops_promtool_unit_tests_cover_every_alert` plus `promtool test rules deploy/prometheus/supertrends.rules.test.yaml` in `make obs-check`; `it_ops_publication_not_overdue_before_deadline_on_an_empty_database` for the gauge | Alert logic via promtool unit tests | A§11, S6-T05 | Automated |
| TS-OPS-026 | `it_ops_provider_calls_table_records_status_and_latency_per_call` | Provider health | A§5, A§11 | Automated (`tests/integration/test_ingest.py::test_it_provider_calls_recorded_without_api_key_in_path_or_params` records status and duration per call; counters in `test_metrics.py`) |
| TS-OPS-027 | `it_ops_memory_api_pod_under_512_mib_and_run_job_under_1_5_gib` | NFR-010 | NFR-010 | Automated, local half (`tests/integration/test_perf_nfr.py`: API peak RSS 177 MiB under 512 MiB, run job 404 MiB under 1.5 GiB). Skipped, Stoke half: needs cluster metrics under real load; manual: `make stokeai-perf-verify KUBE_CONTEXT=<ctx> STAGE_URL=<url>` and cross-check `container_memory_working_set_bytes` during a run (ADR-119); manual result: pending owner (owner checklist #38) |
| TS-OPS-028 | `it_ops_full_daily_run_200_symbols_under_10_minutes_on_stoke` | NFR-001 end to end | NFR-001 | Automated, local half (`tests/integration/test_perf_nfr.py::test_it_perf_full_daily_run_200_symbols_under_10_minutes_and_1_5_gib`: 200 symbols published in 119 s wall under heavy load, budget 600 s). Skipped, Stoke half: requires the Stoke cluster; manual: `make stokeai-perf-verify` after the 200-symbol load and record the run time in `docs/PERFORMANCE.md` (ADR-119); manual result: pending owner (owner checklist #38) |
| TS-OPS-029 | `chart_daily_run_cronjob_schedule_timezone_forbid` | CronJob (same test as TS-DEP-102) | FR-9xx, S3-T10 | Automated |
| TS-OPS-030 | `it_ops_structured_logs_include_request_id_run_id_and_no_secret_values` | Logging | A§11, NFR-009 | Automated (`tests/integration/test_run_logs.py` for run_id and no secrets in a run; request_id is TS-API-027, `tests/unit/test_logging_scrubber.py`) |
| TS-OPS-850 | `it_ops_narrative_fallback_ratio_counts_real_fallbacks_when_llm_fails` plus the 0 ratio assertion in `it_ops_metrics_emitted_run_duration_state_total_excluded_freshness_picks` (template provider reports 0) | Fallback ratio counts only real fallbacks (GD-030) | FR-9xx, S6-T05, S9-T05 | Automated |
| TS-OPS-851 | `unit_ops_narrative_fallback_has_a_template_only_promtool_case` plus the `promtool test rules` case "template-only install reports a zero fallback ratio" in `make obs-check` | The alert stays quiet when the ratio is 0 | FR-9xx, S9-T05 | Automated |
| TS-DOC-850 | `unit_docs_runbook_has_a_section_for_every_alert_rule` | Every alert rule has a runbook section whose anchor matches its `runbook_url` | FR-9xx, S9-T05 | Automated |
| TS-DOC-851 | `unit_docs_runbook_sections_name_an_action` | Every runbook section has Check and Fix | FR-9xx, S9-T05 | Automated |
| TS-DOC-852 | `ui/src/lib/factorGuide.test.tsx` (every factor id has a link in the pick card factor bar and the ticker factor table, and its `factor-<id>` anchor exists in docs/USER_GUIDE.md) | Every factor links to the user guide | FR-7xx, S9-T05 | Automated |
| TS-OPS-031 | `chart_observability_resources_are_off_by_default`, `chart_prometheusrule_renders_the_rules_file_when_enabled`, `chart_servicemonitor_selects_the_api_service_metrics_path_when_enabled`, `chart_dashboard_configmap_carries_the_grafana_label_and_valid_json`, `unit_ops_chart_files_match_the_deploy_sources` | PrometheusRule, ServiceMonitor, dashboard ConfigMap behind `metrics.*` flags | A§10.6, A§11, S6-T05 | Automated |
| TS-OPS-101 | `it_runs_publish_stores_full_evidence_and_template_narrative` | Every stored evidence document validates against the committed schema; each pick has a `template` narrative naming its ticker | FR-901, ADR-069 | Automated |
| TS-OPS-102 | `it_runs_narrator_failure_falls_back_to_minimal_and_run_publishes` | A narrator that raises does not fail the run; picks keep the minimal evidence and the summary counts errors | ADR-069, A-37 | Automated |
| TS-OPS-131 | `unit_runs_trade_date_without_date_on_holiday_is_market_closed_exit_0` | No `--date` on a holiday is `market_closed` with exit code 0 (fake clock) | FR-905, ADR-022, A-42 | Automated |
| TS-OPS-132 | `unit_runs_trade_date_without_date_on_weekend_is_market_closed_exit_0` | A weekend is also market closed | FR-905, ADR-022 | Automated |
| TS-OPS-133 | `unit_runs_trade_date_clock_defaults_to_utc_now` | The default clock is `dates.utc_now`, which tests replace | S3-T10 | Automated |
| TS-OPS-134 | `unit_runs_daily_market_closed_json_reports_no_run` | `--json` prints status `market_closed`, the date, and a null run id | FR-905, ADR-074 | Automated |
| TS-OPS-135 | `unit_runs_daily_explicit_holiday_date_still_exits_2` | An explicit `--date` holiday stays `not_a_trading_date`, exit 2, nothing run | ADR-022, A-42 | Automated |
| TS-OPS-136 | `unit_runs_daily_before_close_still_exits_3_not_market_closed` | A session day before close plus 30 minutes stays exit 3 | ADR-022 | Automated |
| TS-OPS-137 | `it_runs_daily_on_a_holiday_exits_0_and_writes_no_run_row` | Real Postgres: holiday run exits 0, prints market closed, `runs` stays empty | FR-905, S3-T10 | Automated |
| TS-OPS-138 | `chart_daily_run_cronjob_calls_the_no_date_command` | The CronJob runs `supertrends run daily` with no `--date` | FR-905, S3-T10 | Automated |
| TS-OPS-139 | `unit_runs_make_run_daily_calls_the_cli_locally_or_in_compose` | `make run-daily` uses `uv run` with a database URL, else the Compose app | FR-905, S3-T10 | Automated |
| TS-OPS-140 | `unit_runs_make_run_daily_passes_date` | `DATE=` becomes `--date` | FR-905, S3-T10 | Automated |
| TS-OPS-141 | `unit_cli_healthcheck_heartbeat_fresh_0_stale_3_missing_1` | `supertrends healthcheck --heartbeat FILE [--max-age S]`: fresh exits 0, stale 3, missing 1 | ADR-075, S3-T12 | Automated |
| TS-OPS-750 | `unit_perf_supertrend_weekly_direction_last_equals_series_last_at_every_cut` | The last-value weekly Supertrend direction equals the last element of the full series at every history cut | NFR-007, S9-T03 | Automated |
| TS-OPS-751 | `unit_perf_ripster_weekly_direction_last_equals_series_last_at_every_cut` | Same for the Ripster weekly direction | NFR-007, S9-T03 | Automated |
| TS-OPS-752 | `unit_stoke_perf_verify_refuses_without_context_url_or_in_production` | `scripts/stoke-perf-verify.sh` exits 2 and touches nothing without `KUBE_CONTEXT`, `SMOKE_BASE_URL`, or in the production namespace | NFR-001, NFR-004, NFR-010, ADR-119 | Automated |
| TS-OPS-753 | `unit_stoke_perf_verify_records_latency_run_and_memory_passes` | Stub `kubectl` and `uv`: latency, run and memory steps run, the context is named on every `kubectl` call, the token never reaches argv, PASS lines are recorded | ADR-119 | Automated |
| TS-OPS-754 | `unit_stoke_perf_verify_fails_when_a_budget_is_missed` | A slow endpoint, a slow run, a large API pod or a large run pod each gives a FAIL line and exit 1 | ADR-119 | Automated |
| TS-OPS-755 | `unit_stoke_perf_makefile_target_and_p95_helper` | `make stokeai-perf-verify` is wired and the p95 helper uses the nearest-rank definition | ADR-119 | Automated |

### 10.16 Deployment and packaging (TS-DEP)

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-DEP-001 | `it_build_clean_clone_setup_build_check_succeed` | `make setup && make build && make check` | A§10, S0-T03 | Automated |
| TS-DEP-002 | `unit_version_check_script_passes_when_all_files_agree` | `scripts/check-versions.sh` | A§10, S0-T04 | Automated |
| TS-DEP-003 | `unit_version_check_script_fails_naming_ui_package_json_on_mismatch` | Negative | A§10, S0-T04 | Automated |
| TS-DEP-004 | `unit_changelog_extract_script_returns_section_for_version` | `scripts/extract-changelog.sh` | A§10, S0-T04 | Automated |
| TS-DEP-005 | `it_image_runs_as_non_root_uid_10001_read_only_root_fs` | Container hardening | A§9, S0-T06 | Automated |
| TS-DEP-006 | `it_image_compose_up_healthz_returns_ok_then_down_cleans_volumes` | Compose loop | A§10, S0-T06 | Automated |
| TS-DEP-007 | `it_image_builds_for_linux_amd64_and_linux_arm64_in_ci` | NFR-005 | NFR-005, S0-T05 | Automated |
| TS-DEP-008 | `it_image_arm64_runs_smoke_under_emulation_or_arm_runner` | Prove arm64, do not assume | NFR-005, Impl. Notes 14 | Skipped: CI builds linux/arm64 (TS-DEP-007) but no arm64 runner or emulated run exists in CI; manual: `make kind-up image kind-load helm-install helm-test smoke` on an arm64 host (kind nodes are arm64 there); manual result: passed 2026-12-01 on an Apple M4 arm64 host, smoke 13 passed, helm test Succeeded (ADR-117 run); a CI arm64 runner is pending owner (owner checklist #7) |
| TS-DEP-009 | `it_image_no_gpu_requested_in_any_chart_profile` | CPU only | NFR-005, A§10 | Automated (`tests/unit/test_chart_full.py::test_chart_no_gpu_in_any_profile`) |
| TS-DEP-010 | `it_chart_helm_lint_and_template_pass_for_kind_stoke_selfhost_hosted_profiles` | `make helm-lint` | A§10, S8-T01 | Automated (`tests/unit/test_chart_full.py::test_chart_every_profile_lints_and_templates (and `make helm-lint` with kubeconform)`) |
| TS-DEP-011 | `it_chart_values_schema_rejects_secret_value_in_values` | Negative schema test | A§10, S8-T01 | Automated (`tests/unit/test_chart_full.py::test_chart_values_schema_rejects_secret_value_in_values`) |
| TS-DEP-012 | `it_chart_values_schema_rejects_invalid_cron_expression` | Negative | S8-T01 | Automated (`tests/unit/test_chart_full.py::test_chart_values_schema_rejects_invalid_cron_expression`) |
| TS-DEP-013 | `it_chart_values_schema_rejects_weights_not_summing_to_100_in_override` | Negative | S8-T01 | Automated (`tests/unit/test_chart_full.py::test_chart_values_schema_rejects_weights_not_summing_to_100_in_override`) |
| TS-DEP-014 | `tests/unit/test_chart_stoke.py::test_chart_stoke_profile_renders_only_arm64_compatible_images_no_gpu` | Stoke profile: rendered images equal the known multi-arch set, every pod selects arm64, no `*/gpu` resource, no runtime class | S8-T02 | Automated |
| TS-DEP-015 | `tests/unit/test_chart_stoke.py::test_chart_stoke_values_contain_no_cluster_identifiers_or_hostnames` | Public repo rule: no hostnames, IPs, storage class names, model names in `values-stoke.yaml` or `deploy/flux` | A§9, S8-T02 | Automated |
| TS-DEP-016 | `it_chart_security_context_probes_pdb_networkpolicy_hpa_present_in_render` | Template checks | A§9, S8-T01 | Automated (`tests/unit/test_chart_full.py::test_chart_hardening_probes_pdb_networkpolicy_hpa_present_when_enabled`) |
| TS-DEP-017 | `it_chart_every_container_has_requests_and_limits` | Resources | A§9 | Automated (`tests/unit/test_chart_full.py::test_chart_every_container_has_requests_and_limits`) |
| TS-DEP-018 | `it_chart_automount_service_account_token_false` | Least privilege | A§9 | Automated (`tests/unit/test_chart_full.py::test_chart_automount_service_account_token_false`) |
| TS-DEP-019 | `it_kind_install_helm_test_and_smoke_pass` | `make kind-up image kind-load helm-install helm-test smoke` (CI job `kind-e2e`; the run trigger lands after S3-T07/T09) | A§10, S3-T11 | Automated |
| TS-DEP-020 | `it_kind_migration_job_runs_before_api_and_completes` | Migration hook | A§10 | Automated (`tests/unit/test_chart_full.py::test_chart_migrate_job_is_pre_hook_with_lowest_job_weight; kind run recorded in the S8-T01 PR`) |
| TS-DEP-021 | `it_kind_upgrade_previous_chart_to_current_with_migration_then_rollback_smoke_green` | Upgrade and rollback | A§10, S8-T06 | Automated (`scripts/upgrade-rollback-test.sh` via `make helm-upgrade-test` and the `kind-upgrade` workflow job `upgrade-rollback`; kind run recorded in the S8-T06 PR; static wiring in `tests/unit/test_upgrade_airgap.py`) |
| TS-DEP-022 | `it_kind_air_gap_install_from_local_registry_with_global_image_registry` | Air gap | A§10, S8-T06 | Automated (`scripts/airgap-install-test.sh` via `make airgap-test` and the `kind-upgrade` workflow job `airgap`; kind run recorded in the S8-T06 PR; static wiring in `tests/unit/test_upgrade_airgap.py`) |
| TS-DEP-023 | `tests/unit/test_flux_manifests.py::test_flux_kustomize_build_succeeds_for_stage_and_prod_overlays` | Flux manifests | A§10, S8-T04 | Automated |
| TS-DEP-024 | `tests/unit/test_flux_manifests.py::test_flux_manifests_validate_with_kubeconform_and_flux_crd_schemas` | Validation | A§10, S8-T04 | Automated |
| TS-DEP-025 | `tests/unit/test_flux_manifests.py::test_flux_helmrelease_image_by_digest_and_rollback_remediation_enabled` | Digest, remediation | A§10, S8-T04 | Automated |
| TS-DEP-026 | `it_release_image_scan_trivy_fails_on_seeded_critical_cve_in_test_branch` | Supply chain | A§10, S8-T03 | Automated: `test_seeded_cve_check_runs_image_scan_and_asserts_failure`, `test_seeded_cve_fixture_pins_an_old_base_by_digest`; CI job `seeded-cve-check` runs the real scan (local run 2026-12-01: exit 1, 1 CRITICAL) |
| TS-DEP-027 | `it_release_cosign_verify_succeeds_for_image_and_chart` | Signatures | A§10, S8-T03 | Skipped: needs a published signed artifact in GHCR, which cannot exist inside a PR build; manual after the first `staging` publish and again after v1.0.0: `make image-verify IMAGE_REF=ghcr.io/mohnishbasha/stokeai-supertrends@<digest from the job summary>` and `make image-verify SIGNER_WORKFLOW=release-chart.yml IMAGE_REF=ghcr.io/mohnishbasha/charts/stokeai-supertrends@<chart digest from the job summary>`; then `docker buildx imagetools inspect ghcr.io/mohnishbasha/stokeai-supertrends@<digest> --format '{{json .SBOM}}'` and `--format '{{json .Provenance}}'` (the command shape is tested by `test_make_image_verify_pins_workflow_identity_and_oidc_issuer`); manual result: passed 2026-12-02 on the first successful `staging` publish (0c2c922, #265): `make image-verify` verified the image index `@sha256:5224693b…` (linux/amd64 and linux/arm64) and the chart `0.1.0-sha-0c2c922` `@sha256:7b5f57ce…`; `imagetools inspect` shows an SPDX SBOM (syft) and SLSA provenance for both platforms. Repeat for v1.0.0 after the owner merges `staging` to `main` (owner checklist #8) |
| TS-DEP-028 | `it_release_sbom_and_provenance_attached_to_image_manifest` | SBOM | A§10, S8-T03 | Automated: `test_release_images_builds_both_architectures_with_sbom_and_max_provenance` checks the workflow inputs; the attached manifests are checked by TS-DEP-027 manual step `docker buildx imagetools inspect` |
| TS-DEP-029 | `it_release_chart_pullable_from_oci_registry_at_version` | OCI chart | A§10, S9-T06 | Skipped: requires the real registry after release; manual: `helm pull oci://ghcr.io/mohnishbasha/charts/stokeai-supertrends --version 1.0.0`; manual result: pending owner (owner checklist #8) |
| TS-DEP-030 | `it_stoke_staging_helm_test_and_smoke_pass_and_rollback_verified_once` | Stoke staging | A§10, S8-T05 | Skipped: needs Stoke cluster access and owner-held secrets; manual: `make stokeai-gitops-bundle`, owner opens the GitOps PR, then `make stokeai-stage-verify KUBE_CONTEXT=<ctx> STAGE_URL=<url> ROLLBACK=1` (ADR-118, owner checklist item 7); record digest and result in `docs/RETROSPECTIVES.md`; manual result: pending owner (owner checklist #7) |
| TS-DEP-031 | `it_stoke_production_first_scheduled_run_publishes_by_digest` | Production | A§10, S9-T07 | Skipped: production cluster only; manual: section 12 items, confirm the CronJob run reached `published`; manual result: pending owner (owner checklist #8) |
| TS-DEP-032 | `demo_compose_runs_app_worker_and_a_one_shot_seed_in_demo_mode`, `demo_watchlist_is_the_fixture_universe_plus_one_ticker_without_data`, `make_demo_builds_starts_and_prints_the_url`, `ci_demo_job_runs_make_demo_then_demo_verify_and_uploads_the_report` | Demo mode: Compose wiring, demo watchlist with one excluded ticker, `make demo` ends with the URL; CI job `demo` runs it live and logs the duration (3-minute budget) | A§10, S3-T13 | Automated |
| TS-DEP-033 | `demo_verify_rows_up_to_sprint_7_pass_and_later_rows_skip`, `demo_verify_each_broken_function_fails_only_its_row`, `demo_verify_main_exits_nonzero_on_fail_and_writes_the_report`, `every_matrix_function_has_a_screen`, `verify_read_only_mode_never_writes_and_checks_the_watchlist_listing`, `screens_row_is_skip_in_the_api_and_names_playwright`, `run_ui_invokes_the_demo_playwright_config`, `ci_demo_job_installs_the_playwright_browser_before_demo_verify`, `make_demo_verify_and_demo_down` | Demo verify: one PASS, FAIL, or SKIP line per demo-matrix function, rows checked by Sprint 7 PASS (narrative numeric guard and source, weights sum to 100 with regime, market-regime shift and event risk; the broken narrative and weights fakes FAIL only their row), later-sprint rows SKIP, the read-only mode sends only GET requests (the parity row checks the CLI half and leaves `POST /mcp` to `make demo-verify`), exit 1 on any FAIL, `demo-report/index.html` with the banner and the screenshots (S4-T09), token never printed. Since S9 (GD-021, GD-025, GD-026) the picks row needs exactly 3 buys and 2 sells, the factors row a divergence, a Fibonacci hold and a breakout, the Supertrend row a flip within 5 bars, the narrative row at least one LLM and one template narrative, and the weights row all three regimes plus an event-risk pick inside the earnings window; each missing case FAILs only its row | A§10, S3-T13, S4-T09, S9 | Automated |
| TS-DEP-034 | `unit_demo_mode_cannot_use_a_real_provider`, `unit_demo_seed_requires_demo_mode` | Guard: demo mode with a real provider is a configuration error; the seed refuses to run without `SUPERTRENDS_DEMO=1` | A§10, S3-T13 | Automated |
| TS-DEP-035 | `unit_demo_seed_replays_the_last_60_sessions_in_order`, `unit_demo_seed_skips_published_dates_and_honours_days`, `unit_demo_seed_failed_run_exits_1`, `demo_verify_replayed_history_needs_60_published_days` | Seed: the last 60 XNYS sessions oldest first with trigger `demo`, resumable, a failed run exits 1; the live replay through the real orchestrator is CI job `demo` (matrix row "Replayed history") | A§10, S3-T13 | Automated |
| TS-DEP-036 | `it_demo_latest_run_has_3_buys_2_sells_by_construction`, `ci_e2e_stack_seeds_the_demo_matrix_watchlist_and_expects_exact_counts` | Demo-only fixture tickers (DBA, DEH, DMF buys; DFJ, DAB sells; outside the golden universe) give exactly 3 buys and 2 sells, DEH inside the earnings window; CI e2e seeds the demo watchlist and `ui/tests/e2e/stack/us001-today.spec.ts` asserts the exact picks; `tests/integration/test_demo_latest_run.py` | A§10, S3-T13, GD-021, GD-025, S9 | Automated |
| TS-DEP-037 | `unit_systemd_units_and_install_script_pass_shellcheck_and_unit_verify`, `unit_install_script_passes_shellcheck`, `unit_systemd_analyze_verify_passes_on_installed_units` | Single host path | A§10 | Automated (`tests/unit/test_systemd_units.py`; `systemd-analyze verify` runs where available, i.e. the ubuntu CI runner, and is skipped on macOS); manual: a real host install, `sudo scripts/install.sh`, then `systemctl list-timers supertrends-daily.timer` and `curl localhost:8080/readyz`; manual result: pending owner (owner checklist #7 covers the host install) |
| TS-DEP-960 | `unit_systemd_api_service_runs_serve_as_unprivileged_user_from_env_file` | `supertrends.service` | A§10 | Automated |
| TS-DEP-961 | `unit_systemd_daily_service_is_oneshot_run_daily` | `supertrends-daily.service` | A§10 | Automated |
| TS-DEP-962 | `unit_systemd_timer_matches_publication_schedule` | `Mon..Fri 17:30 America/New_York` equals the CronJob `30 17 * * 1-5` | A§10, FR-905 | Automated |
| TS-DEP-963 | `unit_systemd_services_carry_the_hardening_directives`, `unit_systemd_units_hold_no_secrets_and_have_spdx` | NoNewPrivileges, ProtectSystem=strict and more; no secrets in units | A§10 | Automated |
| TS-DEP-964 | `unit_install_script_writes_0600_env_file_units_and_is_idempotent` | Re-run keeps the edited env file; ExecStart follows the prefix | A§10 | Automated |
| TS-DEP-965 | `unit_install_script_uninstall_keeps_env_and_removes_units`, `unit_install_script_without_wheel_fails_clearly` | Uninstall and missing wheel | A§10 | Automated |
| TS-DEP-966 | `deploy_stoke_refuses_missing_inputs_and_the_production_namespace`, `deploy_stoke_stops_until_the_private_values_are_filled_in`, `deploy_stoke_runs_every_step_in_order_and_opens_the_gitops_pr`, `deploy_stoke_is_idempotent_secrets_and_unchanged_bundle_are_skipped`, `deploy_stoke_verify_reads_the_token_from_the_existing_secret_on_stoke`, `deploy_stoke_stops_when_the_gitops_pr_is_closed_unmerged`, `deploy_stoke_looks_up_chart_version_and_digest_from_staging`, `deploy_stoke_failure_names_the_step_and_points_at_the_log`, `deploy_stoke_is_strict_executable_and_shellcheck_clean`, `deploy_stoke_make_target_exists_with_help_comment` | `make stokeai-deploy`. Checks: refuses missing inputs and the production namespace; inventory against one context; Secrets created only when missing, values never in argv, the log or the terminal; chart version and digest from `staging`; strict bundle; GitOps PR from a scratch worktree, then waits for the merge; Flux sync; `stokeai-stage-verify`, which reads the API token from `supertrends-secrets` when the chart uses `existingSecret`; a rerun resumes; a failure names the step and the log. Runs against stub cluster tools and a local bare GitOps repository (`tests/unit/test_deploy_stoke.py`) | A§10, S8-T05, ADR-118 | Automated (stubs); manual: the real run is TS-DEP-030 (owner checklist #7) |
| TS-DEP-967 | `make_target_wraps_the_script`, `spark_values_are_fixture_with_bundled_postgres`, `deploy_installs_tests_and_smokes`, `explicit_digest_skips_lookup_and_smoke_can_be_skipped`, `refuses_unsafe_inputs`, `failure_names_the_step_and_log` | `make stokeai-deploy-spark`: staging on one Spark node with Helm, outside GitOps. Checks: the chart comes from the ref and the image digest from its `sha-` tag; `helm upgrade --install` with `values-stoke.yaml` and `deploy/spark/values.yaml` in `supertrends-stage` on `stoke-bundle1-1` by default; `helm test`; smoke through a port-forward that is stopped afterwards; the target does not inherit the Makefile's kind `KUBE_CONTEXT` or production `NAMESPACE`; it refuses the production namespace and non-fixture providers; a failure names the step and the log. Runs against stub cluster tools (`tests/unit/test_deploy_spark.py`) | A§10, S9-T07 | Automated (stubs); manual: the owner runs `make stokeai-deploy-spark` |
| TS-DEP-968 | `help_is_grouped_and_lists_every_documented_target`, `stoke_targets_are_prefixed_and_old_names_point_at_them`, `stoke_targets_never_inherit_the_kind_context`, `spark_target_defaults_to_the_platform_node_and_staging`, `kind_loop_keeps_its_kind_default` | Makefile shape: `make help` prints targets under section headers; every StokeAI target is `stokeai-*` and its old name exits non-zero naming the new one; `stokeai-deploy`, `stokeai-stage-verify` and `stokeai-perf-verify` pass an empty `KUBE_CONTEXT` unless the caller gives one; `stokeai-deploy-spark` defaults to `stoke-bundle1-1` and `supertrends-stage`; the kind loop keeps `kind-supertrends` (`tests/unit/test_make_targets.py`) | A§10.2, S9-T09 | Automated |
| TS-DEP-969 | `make_target_wraps_the_script_without_the_kind_context`, `spark_values_allow_the_route_host`, `applies_route_and_gateway_policy_then_checks_the_host`, `inputs_override_and_verify_can_be_skipped`, `a_rejected_host_header_names_the_fix`, `refuses_unsafe_inputs` | `make stokeai-deploy-routes`: an HTTPRoute on `gateway/stoke-gw` for `supertrends-stage.openstoke.com` backed by `svc/supertrends:8080`, and a NetworkPolicy admitting `envoy-gateway-system` to the API on 8080, both in `supertrends-stage` on `stoke-bundle1-1` by default; waits for `Accepted`, then checks `/healthz` and `/api/v1/status` over HTTPS; a 421 names `api.allowedHosts`; the Spark values allow the host; refuses the production namespace and an empty host (`tests/unit/test_deploy_spark_routes.py`, stub kubectl and curl) | A§10, S9-T10 | Automated (stubs); manual: the owner runs `make stokeai-deploy-routes` |
| TS-DEP-970 | `chart_alternate_secret.off_by_default`, `renders_joined_key_and_every_app_pod_loads_it`, `property_names_and_remote_key_are_validated`, `spark_alpaca_layer_renders_on_the_stoke_profile`; `deploy_spark.alpaca_layer_reads_the_key_pair_from_openbao_on_the_market_data_host`, `fixture_provider_skips_the_alpaca_layer`, `deploy_installs_tests_and_smokes` (Alpaca layer by default), `refuses_unsafe_inputs` (massive) | `providers.alternateSecret` renders an ExternalSecret that joins the Alpaca key id and secret into `SUPERTRENDS_ALTERNATE_API_KEY` and is loaded by every app pod; Spark staging defaults to Alpaca market data from OpenBao on the Market Data host, never a trading endpoint | A§7.7, ADR-032, FR-918 | Automated |
| TS-DEP-971 | `deploy_spark_routes.home_service_is_shared_and_mirrors_route_to_it_on_the_other_gateways`, `mirror_contexts_can_be_turned_off`, `a_mirror_on_the_home_context_is_refused`, `chart_service_takes_annotations_and_spark_values_share_it` | `make stokeai-deploy-routes` shares `svc/supertrends` on the home node as a Cilium ClusterMesh global service and applies a selector-less consumer Service and the same HTTPRoute on every other gateway behind the tailnet entry point, so the host never answers 404 `route_not_found`; it refuses the home context as a mirror | A§10.6, ADR-134 | Automated |
| TS-DEP-972 | `upgrade_airgap.each_smoke_run_expects_the_version_of_the_pods_it_hits` | `scripts/upgrade-rollback-test.sh` builds the previous image with the previous ref's `VERSION` and passes `SMOKE_EXPECTED_VERSION` to every smoke run: the previous version before the upgrade and after a plain rollback, the current version after the upgrade and after a strict rollback (the current pods keep serving). Before this, smoke always expected the current `VERSION`, which only held while both refs were 0.1.0. | A§10.6, ADR-117, S9-T06 | Automated |
| TS-DEP-973 | `workflows.coverage_job_timeout_leaves_headroom_over_its_usual_runtime` | The `ci` coverage job (with Postgres) has `timeout-minutes` of at least 35. It usually takes about 20 minutes, and a 25-minute cap cancelled it on the 1.0.0 staging → main PR (#303) when runners were busy. | A§9, S9-T06 | Automated |
| TS-DEP-974 | `deploy_spark_routes.gateway_policy_admits_the_mirror_gateways_across_the_clustermesh` | The `supertrends-api-from-gateway` NetworkPolicy from `make stokeai-deploy-routes` admits the Envoy proxy namespace on the home node and, through a peer that names the `io.cilium.k8s.policy.cluster` label, on every ClusterMesh cluster. Cilium's `policy-default-local-cluster` scoped the original peer to bundle1-1, so the mirror gateways were dropped and the host answered 503. | A§10.6, S9-T06 | Automated |
| TS-DEP-975 | `stoke_stage.stoke_bundle_accepts_a_prerelease_staging_chart`, `stoke_bundle_rejects_bad_version_or_digest` (bare prerelease, empty prerelease) | `scripts/stoke_gitops_bundle.py` takes a staging chart `X.Y.Z-sha-<sha>` or `X.Y.Z-<prerelease>-sha-<sha>`, because after v1.0.0 develop is `1.0.1-dev` and `release-chart.yml` names staging charts `<VERSION>-sha-<sha>`. It still refuses a release version or a malformed prerelease. | A§10.6, S9-T06 | Automated |
| TS-DEP-976 | `deploy_spark.prod_make_targets_pin_the_namespace_and_pass_the_confirmation`, `prod_values_serve_the_production_host_only`, `prod_installs_the_signed_release_chart_and_image`, `staging_does_not_take_the_prod_layer`, `a_bad_signature_stops_before_install`, `refuses_unsafe_inputs` (production without CHART_VERSION or confirmation, a non-release version, signatures off); `deploy_spark_routes.production_needs_the_confirmation` | `make stokeai-deploy-prod` installs production into `supertrends` only from the published chart and the release image digest, after `cosign verify` of both against the release workflows at `v<CHART_VERSION>`, with `deploy/spark/values-prod.yaml` layered last; then helm test and smoke. It refuses without `CONFIRM_PRODUCTION=supertrends`, without a plain release version, or with signature checks off. `make stokeai-deploy-prod-routes` publishes `supertrends.openstoke.com` with the same confirmation | A§10.6, ADR-135, S9-T07 | Automated |
| TS-DEP-977 | `deploy_spark.release_mode_on_staging_smokes_the_released_version`, `deploy_installs_tests_and_smokes`, `prod_installs_the_signed_release_chart_and_image` | `make stokeai-deploy-spark CHART_VERSION=<x.y.z>` installs the signed release (cosign-checked) into `supertrends-stage` without the prod values, so the production artifact is tested on staging first. Smoke expects `/healthz` to report the installed version: `CHART_VERSION` in release mode, else `VERSION` at `REF`, never the checkout's `x.y.z-dev` (found 2026-12-10: the first release deploy to staging failed TS-DEP-139 on `1.0.0` vs `1.0.1-dev`) | A§10.6, ADR-135, S9-T07 | Automated |
| TS-DEP-978 | `deploy_spark.make_targets_pass_chart_version_only_when_given` | `make stokeai-deploy-spark` and `make stokeai-deploy-prod` forward `CHART_VERSION` only when the caller sets it, never the Makefile's Chart.yaml default (`x.y.z-dev`), so plain `make stokeai-deploy-spark` deploys `REF` (found 2026-12-10: it failed with "CHART_VERSION must be a released chart version") | A§10.6, ADR-135, S9-T07 | Automated |
| TS-DEP-980 | `litellm.script_is_strict_executable_and_shellcheck_clean`, `make_target_wraps_the_script`, `creates_the_server_when_absent_and_verifies_the_tools`, `updates_the_server_when_present` | `make stokeai-register-litellm` lists `/v1/mcp/server`, then creates (POST) or updates (PUT with the `server_id`) one server with transport `http`, the in-cluster `/mcp` URL and the API token as a static `Authorization` header, then lists tools through `<LiteLLM>/<alias>/mcp` and expects seven; reruns do not duplicate | A§10.6, ADR-137, S10-T04 | Automated |
| TS-DEP-981 | `litellm.secrets_never_reach_argv_or_output`, `dry_run_prints_the_plan_and_calls_nothing` | The LiteLLM admin key and the Super Trends token reach curl only on stdin; neither appears in argv, stdout or stderr; `DRY_RUN=1` calls nothing | A§10.6, ADR-137, S10-T04 | Automated |
| TS-DEP-982 | `litellm.a_server_that_lists_too_few_tools_fails`, `refuses_unsafe_inputs`, `production_needs_the_confirmation_and_names_the_server` | The script fails with the likely causes when LiteLLM lists fewer than seven tools, refuses a bad URL or name before any call, and needs `CONFIRM_PRODUCTION=supertrends` for production | A§10.6, ADR-137, S10-T04 | Automated |
| TS-DEP-983 | `litellm.litellm_layer_points_narratives_at_the_in_cluster_proxy`, `default_spark_values_keep_template_narratives`, `chart_has_no_llm_key_env_by_default`, `chart_takes_the_llm_key_from_a_named_secret`, `spark_litellm_layer_renders_egress_and_ingress_for_litellm`, `the_in_cluster_service_host_is_in_the_api_allowlist` | `deploy/spark/values-litellm.yaml` sets `openai_compatible`, the in-cluster LiteLLM base URL, no model, a Secret reference for the key, egress to the LiteLLM pods on 4000 and ingress from them; `llm.apiKeySecret` renders a `secretKeyRef` on every app pod; default values stay on templates; the in-cluster Service host is in `SUPERTRENDS_ALLOWED_HOSTS` | A§9.4, A§10.6, ADR-137, S10-T04 | Automated |
| TS-DEP-984 | `litellm.deploy_spark_make_target_passes_the_litellm_switches`, `deploy_spark_default_does_not_layer_litellm`, `deploy_spark_layers_litellm_with_the_model_last`, `deploy_spark_litellm_refuses_unsafe_inputs` | `make stokeai-deploy-spark LITELLM=1 LLM_MODEL=<model>` layers the file after the Alpaca layer and sets `llm.model`, checks the key Secret first, and refuses `LITELLM=1` without a model; default deploys do not layer it | A§10.6, ADR-137, S10-T04 | Automated |
| TS-DEP-985 | `litellm.mcp_layer_only_admits_the_litellm_pods`, `spark_mcp_layer_renders_ingress_and_keeps_template_narratives`, `deploy_spark_mcp_mode_needs_no_model_or_key_secret`, `register_defaults_to_the_master_key_field` | `make stokeai-deploy-spark LITELLM=mcp` layers `deploy/spark/values-litellm-mcp.yaml`, which only adds the LiteLLM ingress peer: no model, no key Secret check, template narratives; `make stokeai-register-litellm` reads the admin key from field `master-key` by default | A§10.6, ADR-137, S10-T04 | Automated |
| TS-DEP-986 | `litellm_key.make_targets_wrap_the_script`, `dry_run_calls_nothing` | `make stokeai-litellm-models` and `stokeai-litellm-key` wrap `scripts/litellm-key.sh`; DRY_RUN calls nothing | ADR-137 | Automated: tests/unit/test_litellm_key.py |
| TS-DEP-987 | `litellm_key.models_lists_matching_names` | Models mode lists `/v1/models` names with a case-insensitive filter | ADR-137 | Automated: tests/unit/test_litellm_key.py |
| TS-DEP-988 | `litellm_key.key_is_created_checked_and_stored_over_stdin` | A key limited to `LLM_MODEL` is created with the admin key, checked with a one-token chat call, and stored in `supertrends-litellm` over stdin; no key in argv or output | ADR-137 | Automated: tests/unit/test_litellm_key.py |
| TS-DEP-989 | `litellm_key.existing_secret_is_kept_unless_rotate` | An existing Secret is kept; ROTATE=1 stores a new key and deletes the old one in LiteLLM | ADR-137 | Automated: tests/unit/test_litellm_key.py |
| TS-DEP-990 | `litellm_key.a_failed_chat_check_deletes_the_key_and_stores_nothing`, `refuses_unsafe_inputs` | A refused key is deleted and nothing is stored; bad inputs and production without confirmation stop before any call | ADR-137 | Automated: tests/unit/test_litellm_key.py |
| TS-DEP-991 | `litellm.chart_disable_thinking_off_by_default_on_in_the_litellm_layer` | `SUPERTRENDS_LLM_DISABLE_THINKING` renders `"false"` by default and `"true"` with `deploy/spark/values-litellm.yaml` | ADR-137, S10-T10 | Automated: tests/unit/test_litellm.py |
| TS-DEP-992 | `automerge_workflow.workflow_triggers_permissions_and_checkout`, `script_is_strict_executable_and_shellcheck_clean`, `pr_mode_turns_auto_merge_on_only_for_eligible_prs`, `title_with_shell_metacharacters_is_inert` | `.github/workflows/automerge.yml` and `scripts/automerge.sh pr`: on `pull_request` (never `_target`) into develop or staging, the owner's `chore:` titles and Dependabot patch and minor bumps get auto-merge with a merge commit; majors, grouped bumps, other titles and authors, drafts and the `no-automerge` label turn it off; staging is left to the sweep; the base commit is checked out and the title is data | ADR-139, S10-T11 | Automated: tests/unit/test_automerge_workflow.py |
| TS-DEP-993 | `automerge_workflow.sweep_enables_eligible_open_prs_and_skips_the_rest`, `sweep_moves_builtin_token_auto_merge_to_the_secret` | `automerge-sweep.yml` / `scripts/automerge.sh sweep` turns auto-merge on for open pull requests that qualify, including ones opened before the workflow, moves auto-merge enabled with `GITHUB_TOKEN` to `AUTOMERGE_TOKEN`, and leaves the rest alone; `automerge.yml` uses no secrets | ADR-139, S10-T11 | Automated: tests/unit/test_automerge_workflow.py |
| TS-DEP-994 | `automerge_workflow.sweep_brings_one_behind_pr_up_to_date_at_a_time` | The sweep brings one eligible pull request that is behind its base up to date (`@dependabot rebase` or `gh pr update-branch`), only with `AUTOMERGE_TOKEN` and only when no other eligible one is still running checks; conflicts are left to the author | ADR-139, S10-T11 | Automated: tests/unit/test_automerge_workflow.py |
| TS-DEP-995 | `chart_api_token_secret.renders_the_token_and_every_app_pod_loads_it_after_the_credentials` | `secrets.apiTokenSecret` (off by default) renders an ExternalSecret into `<release>-api-token`, loaded by every app pod right after the credentials Secret; remote key and property are validated; Spark staging reads `SUPERTRENDS_API_TOKEN` and production `SUPERTRENDS_PROD_API_TOKEN` at `stoke/applications/supertrends` | ADR-141, S10-T14 | Automated: tests/unit/test_chart_api_token_secret.py |
| TS-DEP-996 | `deploy_spark.generated_api_token_skips_the_openbao_layer`, `deploy_spark.openbao_api_token_needs_a_chart_that_supports_it` | `make stokeai-deploy-spark` layers `values-api-token.yaml` by default, before the prod layer, and smokes with the synced token; `API_TOKEN=generated` keeps the chart's token; a chart without `secrets.apiTokenSecret` stops in the resolve step | ADR-141, S10-T14 | Automated: tests/unit/test_deploy_spark.py |
| TS-DEP-997 | `chart_deployed_at.*`, `deploy_spark.a_chart_without_deployed_at_gets_no_deploy_time` | Chart value `deployedAt` sets `SUPERTRENDS_DEPLOYED_AT` on every app Deployment, unset by default, schema accepts only `YYYY-MM-DDTHH:MM:SSZ`; `make stokeai-deploy-spark` passes the UTC deploy time, and skips it for a chart without the value | FR-1533, S10-T15 | Automated: tests/unit/test_chart_deployed_at.py, tests/unit/test_deploy_spark.py |
| TS-DEP-038 | `unit_scripts_shellcheck_passes_for_all_scripts` | Shell hygiene | A§10, S0-T10 | Automated |
| TS-DEP-039 | `unit_scripts_stoke_inventory_no_kubeconfig_writes_unknown_rows_exit_0` | Inventory script | S0-T10 | Automated |
| TS-DEP-040 | `unit_scripts_stoke_inventory_is_read_only_only_get_commands_issued` | Read-only | S0-T10 | Automated |
| TS-DEP-041 | `unit_repo_private_directory_and_logs_are_git_ignored_and_untracked` | Public repo hygiene | A§9, S0-T07 | Automated |
| TS-DEP-042 | `unit_repo_operator_files_runner_mk_and_run_scripts_not_ignored_and_untouched` | Operator files | S0-T07 | Automated |
| TS-DEP-043 | `it_ci_lint_error_in_pr_fails_lint_and_typecheck_job` | CI guard | S0-T05 | Automated |
| TS-DEP-044 | `it_ci_workflows_use_pull_request_not_pull_request_target_and_pinned_actions` | Workflow lint | A§9 | Automated |
| TS-DEP-045 | `contract_api_openapi_document_matches_committed_docs_openapi_json` | Drift: the test and the `diff -u` step in `ci / lint-and-typecheck` | S3-T09 | Automated |
| TS-DEP-046 | `it_ci_test_step_runs_with_outbound_network_blocked` | No network in tests (network namespace, ADR-071) | S1 checklist, S3-T11 | Automated |
| TS-DEP-101 | `unit_chart_version_equals_version_file` | Chart version and appVersion | S3-T11 | Automated |
| TS-DEP-102 | `unit_chart_daily_run_cronjob_schedule_timezone_forbid` | `30 17 * * 1-5` America/New_York, Forbid, `supertrends run daily` | S3-T11 | Automated |
| TS-DEP-103 | `unit_chart_daily_run_suspend_and_disable` | dailyRun.suspend and enabled | S3-T11 | Automated |
| TS-DEP-104 | `unit_chart_every_workload_hardened` | uid 10001, read-only root, no caps, seccomp | S3-T11 | Automated |
| TS-DEP-105 | `unit_chart_postgres_pod_hardened` | Bundled Postgres pod hardening | S3-T11 | Automated |
| TS-DEP-106 | `unit_chart_api_probes_tmp_rolling_update` | Probes, /tmp emptyDir, rollout | S3-T11 | Automated |
| TS-DEP-107 | `unit_chart_service_and_allowed_hosts` | Service 8080, allowed hosts | S3-T11 | Automated |
| TS-DEP-108 | `unit_chart_migration_job_hook` | pre-install/pre-upgrade hook, waits for Postgres | S3-T11 | Automated |
| TS-DEP-109 | `unit_chart_postgres_hooks_ordered_before_migration` | Hook weights | S3-T11 | Automated |
| TS-DEP-110 | `unit_chart_bundled_postgres_only_in_kind` | Default values render no Postgres | S3-T11 | Automated |
| TS-DEP-111 | `unit_chart_postgres_digest_matches_ci_and_compose` | One Postgres digest everywhere | S3-T11 | Automated |
| TS-DEP-112 | `unit_chart_generated_secret_only_with_bundled_postgres` | Secret generation | S3-T11 | Automated |
| TS-DEP-113 | `unit_chart_default_values_use_existing_secret` | No literal credentials by default | S3-T11 | Automated |
| TS-DEP-114 | `unit_chart_values_hold_no_secret_data` | Values files are secret-free | S3-T11 | Automated |
| TS-DEP-115 | `unit_chart_kind_profile_fixture_provider_local_image` | kind profile | S3-T11 | Automated |
| TS-DEP-116 | `unit_chart_kind_nodeport_matches_cluster_config` | NodePort 30080 and extraPortMappings | S3-T11 | Automated |
| TS-DEP-117 | `unit_chart_kind_node_image_pinned_by_digest` | Node image digest | S3-T11 | Automated |
| TS-DEP-118 | `unit_chart_helm_test_pod_checks_readyz` | helm test Pod | S3-T11 | Automated |
| TS-DEP-119 | `unit_chart_helm_lint_default_and_kind` | helm lint | S3-T11 | Automated |
| TS-DEP-120 | `unit_chart_requests_no_gpu` | CPU only (kind and default profiles) | S3-T11 | Automated |
| TS-DEP-121 | `unit_make_kind_up_config_and_host_port` | kind-up recipe | S3-T11 | Automated |
| TS-DEP-122 | `unit_make_kind_load_install_test_down` | Recipes implemented | S3-T11 | Automated |
| TS-DEP-123 | `unit_make_helm_install_profile` | PROFILE selects values file | S3-T11 | Automated |
| TS-DEP-124 | `unit_make_smoke_base_url_from_host_port` | SUPERTRENDS_HOST_PORT | S3-T11 | Automated |
| TS-DEP-125 | `unit_dockerfile_serve_uid_10001` | Dockerfile entrypoint and user | S3-T11 | Automated |
| TS-DEP-126 | `unit_ci_kind_e2e_runs_whole_loop` | CI job `kind-e2e` | S3-T11 | Automated |
| TS-DEP-127 | `unit_ci_kind_e2e_actions_pinned` | SHA-pinned actions, tool versions | S3-T11 | Automated |
| TS-DEP-128 | `unit_ci_kind_e2e_diagnostics_on_failure` | Diagnostics step | S3-T11 | Automated |
| TS-DEP-129 | `unit_ci_unit_tests_run_network_blocked` | Network namespace ordering and proof (see TS-DEP-046) | S3-T11 | Automated |
| TS-DEP-130 | `smoke_latest_recommendations_bounded_with_evidence` | At most 3 buys and 2 sells with evidence; skips on 404 or no run until S3-T07/T09 | S3-T11 | Automated (skips until the API exists) |
| TS-DEP-131 | `unit_worker_once_executes_next_queued_run_exit_0` | `supertrends worker --once` runs one queued run through `service.run_next_queued` and prints `published <id>` | ADR-020, ADR-075, S3-T12 | Automated |
| TS-DEP-132 | `unit_worker_once_idle_exit_0` | An empty queue prints `idle` and exits 0 | ADR-020, S3-T12 | Automated |
| TS-DEP-133 | `unit_worker_loop_polls_until_stopped_survives_db_error` | The loop runs queued work back to back, waits when idle, outlives a database error | ADR-020, S3-T12 | Automated |
| TS-DEP-134 | `unit_compose_hardened_single_worker_fixture_provider` | Compose `worker` service: read-only, uid 10001, caps dropped, after migrate, fixture providers, token in env | ADR-075, S3-T12 | Automated |
| TS-DEP-135 | `chart_single_replica_worker_deployment_every_profile` | Deployment `supertrends-worker`, 1 replica, Recreate, runs `worker`; `worker.enabled=false` removes it | ADR-020, S3-T12 | Automated |
| TS-DEP-136 | `unit_smoke_token_script_kind_secret_then_env_then_dev` | `scripts/smoke-token.sh` order of sources; prints only the token | ADR-075, S3-T12 | Automated |
| TS-DEP-137 | `unit_make_smoke_token_in_environment_not_command_line` | `make smoke` resolves the token with the script and passes it in the environment | ADR-075, S3-T12 | Automated |
| TS-DEP-138 | `unit_ci_kind_e2e_smoke_after_helm_test` | CI `kind-e2e` runs `make smoke` after `make helm-test` | S3-T12 | Automated |
| TS-DEP-139 | `smoke_healthz_ok_with_version_and_commit` | `/healthz` is ok with the deployed version and a commit | 9.1 check 1, S3-T12 | Automated |
| TS-DEP-140 | `smoke_readyz_ready` | `/readyz` reports ready | 9.1 check 1, S3-T12 | Automated |
| TS-DEP-141 | `smoke_triggered_run_reaches_published` | `POST /api/v1/runs` then poll to `published` with scored tickers | 9.1 check 5, FR-8xx, S3-T12 | Automated |
| TS-DEP-142 | `smoke_run_trigger_without_token_is_401` | The trigger is closed without the token | 9.1 check 5, S3-T12 | Automated |
| TS-DEP-143 | `smoke_latest_recommendations_bounded_with_evidence` | Bounded picks with factors, narrative, invalidation, levels, disclaimer (supersedes the skip in TS-DEP-130) | 9.1 check 2, S3-T12 | Automated |
| TS-DEP-144 | `smoke_latest_recommendations_match_triggered_run` | Latest is the run the smoke just published | 9.1 check 2, S3-T12 | Automated |
| TS-DEP-145 | `smoke_ticker_analysis_contributions_sum_to_composite` | 12 factors (or a stated reason); contributions sum within 1e-6 | 9.1 check 3, S3-T12 | Automated |
| TS-DEP-146 | `smoke_watchlist_round_trip_with_token` | Add then remove a symbol; the list reflects each step | 9.1 check 4, S3-T12 | Automated |
| TS-DEP-147 | `smoke_watchlist_writes_without_token_are_401` | The same writes without the token are 401 and change nothing | 9.1 check 4, S3-T12 | Automated |
| TS-DEP-148 | `smoke_ui_shell_served` | `/` serves the UI shell | 9.1 check 7, S3-T12 | Automated |
| TS-DEP-149 | `smoke_ui_root_shows_as_of_date_and_disclaimer` | `/` loads a bundle carrying the "As of" line and the disclaimer, and `recommendations/latest` serves the date and the disclaimer; `tests/smoke/test_health.py`. The rendered page is asserted in a browser by `ui/tests/e2e/stack/shell.spec.ts` and `us001-today.spec.ts` | 9.1 check 7 | Automated |
| TS-DEP-150 | `smoke_track_record_responds_with_sample_sizes` | `GET /api/v1/track-record` returns 200 with `benchmark` SPY, a row for buy and sell at 1, 5, 10 and 20 sessions, and every row has an integer `n` and `small_sample` true exactly when `n` is below `track_record.small_sample` in `config/scoring.yaml` | 9.1 check 6 | Automated |
| TS-DEP-151 | `unit_dependabot_never_bumps_the_postgres_major` | Compose Postgres stays on the major that CI and the chart pin; majors are an owner decision | fix | Automated |
| TS-DEP-152 | `unit_worker_loop_beats_before_every_poll` | The worker touches its heartbeat before each poll | ADR-075, S3-T12 | Automated |
| TS-DEP-153 | `unit_compose_worker_heartbeat_healthcheck_fixture_watchlist` | The Compose worker healthcheck reads the heartbeat on its tmpfs; app and worker seed the fixture watchlist | ADR-075, S3-T12 | Automated |
| TS-DEP-154 | `chart_kind_profile_seeds_the_fixture_watchlist_only` | kind sets `SUPERTRENDS_WATCHLIST_SEED`; the default profile leaves it unset | ADR-075, S3-T12 | Automated |
| TS-DEP-155 | `unit_ui_assets_served_with_immutable_year_long_cache` | `/assets/app-abc123.js` returns 200 with `Cache-Control: public, max-age=31536000, immutable` | A§6.1, A§10, S4-T07 | Automated |
| TS-DEP-156 | `unit_ui_index_html_served_with_no_cache` | `/` and `/index.html` return the shell with `Cache-Control: no-cache` | A§6.1, S4-T07 | Automated |
| TS-DEP-157 | `unit_ui_deep_links_fall_back_to_index_html_with_200` | `/ticker/NVDA`, `/ticker/BRK.B` (dotted symbols, SYMBOL_PATTERN), `/date/2026-11-27`, `/watchlist` return index.html with 200 and `no-cache` | A§6.1, S4-T07 | Automated |
| TS-DEP-158 | `unit_ui_fallback_does_not_swallow_api_probe_or_unknown_file_paths` | Unknown `/api/...` paths stay problem+json 404 and `GET /mcp` is the MCP endpoint's problem+json 405 (S7-T02); `/healthz`, `/readyz`, `/metrics` still answer; a missing `/assets/x.js` or `/x.png` is a 404 problem, not index.html; non-GET on a deep link is 405 | A§6.1, S4-T07 | Automated |
| TS-DEP-159 | `smoke_ui_deep_link_returns_shell_with_csp` | On a running deployment `/` and `/ticker/NVDA` return the shell and the CSP header | 9.1 check 7, S4-T07 | Automated |
| TS-DEP-160 | `unit_chart_values_schema_rejects_unknown_keys_bad_types_and_enums` | Unknown key, bad type, bad enum fail; every object has `additionalProperties: false` | A§10, S8-T01, ADR-111, ADR-112 | Automated |
| TS-DEP-161 | `unit_chart_every_profile_renders_with_an_image_digest` | `image.digest` renders `@sha256:...` in every profile; a short digest fails | A§10, S8-T01, ADR-111, ADR-112 | Automated |
| TS-DEP-162 | `unit_chart_global_image_registry_prefixes_every_image` | `global.imageRegistry` prefixes every image (air-gap) | A§10, S8-T01, ADR-111, ADR-112 | Automated |
| TS-DEP-163 | `unit_chart_networkpolicy_default_deny_and_allowances` | Default deny, DNS, Postgres, API ingress, provider and LLM egress, metrics scrape, kind NodePort | A§10, S8-T01, ADR-111, ADR-112 | Automated |
| TS-DEP-164 | `unit_chart_hosted_and_selfhost_profiles` | Hosted: external DB, ExternalSecret, HPA 2 to 3, PDB, ingress; self-host: bundled DB, template narratives, ingress off | A§10, S8-T01, ADR-111, ADR-112 | Automated |
| TS-DEP-165 | `unit_chart_stoke_profile_generic_arm64_with_placeholders` | Stoke generic profile: arm64, ServiceMonitor, rule, dashboard, `REPLACE_FROM_STOKE_INVENTORY`, no hostnames or IPs | A§10, S8-T01, ADR-111, ADR-112 | Automated |
| TS-DEP-166 | `unit_chart_scoring_override_rendered_and_mounted_everywhere` | `scoring.config` becomes a ConfigMap the app parses, mounted in API, worker, CronJob | A§10, S8-T01, ADR-111, ADR-112 | Automated |
| TS-DEP-167 | `unit_chart_notes_disclaimer_and_api_test_checks_latest` | NOTES.txt disclaimer; `test-api` accepts 200 or a well-formed 404 | A§10, S8-T01, ADR-111, ADR-112 | Automated |
| TS-DEP-168 | `unit_make_helm_lint_kubeconform_negatives_and_uninstall` | `make helm-lint` runs kubeconform and schema negatives; `helm-uninstall` implemented | A§10, S8-T01, ADR-111, ADR-112 | Automated |
| TS-DEP-169 | `unit_ci_kubeconform_pinned_and_seed_job_fixture_only` | CI installs kubeconform with a pinned version and sha256; `job-seed` only with fixture providers | A§10, S8-T01, ADR-111, ADR-112 | Automated |
| TS-DEP-170 | `test_release_workflows_trigger_on_staging_push_version_tags_and_dispatch` | Release triggers | A§10.7, S8-T03 | Automated |
| TS-DEP-171 | `test_release_workflows_pin_actions_by_sha_and_set_least_privilege_permissions` | Permissions, pins | A§9, S8-T03 | Automated |
| TS-DEP-172 | `test_release_workflows_use_a_concurrency_group_per_ref_without_cancelling` | Concurrency | S8-T03 | Automated |
| TS-DEP-173 | `test_release_images_builds_both_architectures_with_sbom_and_max_provenance` | Multi-arch, SBOM | A§10.5, S8-T03 | Automated |
| TS-DEP-174 | `test_release_images_signs_by_digest_only_after_the_digest_scan` | Sign by digest | A§9, S8-T03 | Automated |
| TS-DEP-175 | `test_release_images_scans_before_push_and_again_by_digest_for_each_platform` | Scan gates | ADR-113, S8-T03 | Automated |
| TS-DEP-176 | `test_release_images_tag_must_equal_version_file` | Tag equals VERSION | A§10.16, S8-T03 | Automated |
| TS-DEP-177 | `test_release_chart_version_scheme_staging_sha_and_tag_version` | Chart version scheme | ADR-114, S8-T03 | Automated |
| TS-DEP-178 | `test_release_chart_pushes_to_oci_and_signs_by_digest` | Chart push and sign | ADR-114, S8-T03 | Automated |
| TS-DEP-179 | `test_make_image_scan_fails_on_high_and_critical_and_requires_image_ref` | Scan target | ADR-113, S8-T03 | Automated |
| TS-DEP-180 | `tests/unit/test_flux_manifests.py::test_flux_kustomize_build_succeeds_for_stage_and_prod_overlays` | Namespaces: stage builds into `supertrends-stage`, prod into `supertrends`; Namespace, OCIRepository, HelmRelease only | A§10.6, S8-T04 | Automated |
| TS-DEP-181 | `tests/unit/test_flux_manifests.py::test_flux_ocirepository_has_cosign_keyless_verification_for_release_chart_workflow` | OCIRepository url, `verify.provider: cosign`, OIDC issuer and the `release-chart.yml` subject regex | A§9, A§10.6, S8-T04 | Automated |
| TS-DEP-182 | `tests/unit/test_flux_manifests.py::test_flux_helmrelease_image_by_digest_and_rollback_remediation_enabled` | chartRef, install retries, upgrade remediation `strategy: rollback`, `test.enable`, `rollback.cleanupOnFail`, digest and inventory placeholders, `secrets.existingSecret` | A§10.6, S8-T04 | Automated |
| TS-DEP-183 | `tests/unit/test_flux_manifests.py::test_flux_stage_pins_sha_chart_tag_and_prod_uses_semver` | Stage pins `ref.tag` placeholder, prod uses an exact semver | A§10.6, S8-T04 | Automated |
| TS-DEP-184 | `tests/unit/test_flux_manifests.py::test_flux_manifests_carry_no_secret_values_and_no_foreign_hostnames` | No `kind: Secret`, no `data` or `stringData`, no literal token or password in built output or sources (`test_flux_sources_in_git_have_no_secret_kind_or_inline_data`) | A§9, S8-T04 | Automated |
| TS-DEP-185 | `tests/unit/test_flux_manifests.py::test_flux_manifests_carry_no_secret_values_and_no_foreign_hostnames` | Only `ghcr.io`, `github.com`, and the OIDC issuer host appear; no cluster or Stoke hostnames | A§9, S8-T04 | Automated |
| TS-DEP-186 | `tests/unit/test_flux_manifests.py::test_flux_external_secrets_component_builds_and_references_placeholder_store` | Optional component renders two ExternalSecrets with a placeholder ClusterSecretStore and placeholder remote keys | A§10.6, S8-T04 | Automated |
| TS-DEP-187 | `tests/unit/test_flux_manifests.py::test_flux_validate_workflow_is_pinned_and_runs_on_pull_request` | `flux-validate.yml`: `pull_request` on `deploy/flux/**`, push to `develop` and `staging`, SHA-pinned actions, pinned tool versions, `make flux-validate` | A§10.7, S8-T04 | Automated |
| TS-DEP-188 | `tests/unit/test_flux_manifests.py::test_flux_validate_make_target_exists_and_uses_strict_kubeconform` | Makefile target `flux-validate` with a help comment; `scripts/flux-validate.sh` uses `kubeconform -strict -summary` and a commit-pinned CRD schema catalog | A§10.7, S8-T04 | Automated |
| TS-DEP-189 | `tests/unit/test_flux_manifests.py::test_flux_manifests_validate_with_kubeconform_and_flux_crd_schemas` | Runs `scripts/flux-validate.sh` for both overlays and the component (set `FLUX_SCHEMA_TEST=1`; needs network; runs in the `flux-validate` workflow, skipped in `unit-tests` where kustomize is not installed) | A§10.7, S8-T04 | Automated |
| TS-DEP-190 | `tests/unit/test_chart_stoke.py::test_chart_stoke_profile_resources_are_set_for_every_workload` | Every container of the Stoke render has CPU and memory requests and limits | A§10.6, S8-T02 | Automated |
| TS-DEP-191 | `tests/unit/test_chart_stoke.py::test_chart_stoke_values_cluster_specific_keys_are_placeholders` | LLM URL, model, and NetworkPolicy peers are `REPLACE_FROM_STOKE_INVENTORY` | A§10.6, S8-T02 | Automated |
| TS-DEP-192 | `tests/unit/test_chart_stoke.py::test_stoke_inventory_script_maps_every_row_to_values_keys` | The inventory output maps each row to the values keys it resolves | A§10.6, S8-T02 | Automated |
| TS-DEP-193 | `tests/unit/test_chart_stoke.py::test_flux_overlay_values_over_stoke_profile_pass_schema_and_render` | Stage and prod overlay `spec.values` (placeholders filled with dummies) over `values-stoke.yaml` pass the schema and render (skips without helm or kustomize when `CI` is unset) | A§10.6, S8-T02 | Automated |
| TS-DEP-194 | `tests/unit/test_chart_stoke.py::test_private_directory_is_git_ignored` | `git check-ignore` matches `private/stoke-values.yaml` and `private/STOKE_INVENTORY.md`; `git ls-files private` is empty | A§9, S8-T02 | Automated |
| TS-DEP-195 | `tests/unit/test_upgrade_airgap.py::test_scripts_are_strict_executable_and_shellcheck_clean` | Both S8-T06 scripts use `set -euo pipefail`, are executable, and pass shellcheck | A§10.6, S8-T06 | Automated |
| TS-DEP-196 | `tests/unit/test_upgrade_airgap.py::test_makefile_targets_exist_with_help_comment_and_phony` | Targets `helm-upgrade-test` and `airgap-test` exist with a help comment | A§10.6, S8-T06 | Automated |
| TS-DEP-197 | `tests/unit/test_upgrade_airgap.py::test_kind_upgrade_workflow_triggers_history_pins_and_timeouts` | `kind-upgrade.yml`: `pull_request` on src, migrations, chart, Dockerfile; push to `staging`; `fetch-depth: 0`; timeouts; pinned actions and oras checksum | A§10.7, S8-T06 | Automated |
| TS-DEP-198 | `tests/unit/test_upgrade_airgap.py::test_upgrade_script_covers_install_upgrade_rollback_with_smoke` | Script order: install previous, smoke, upgrade (hook Job must complete), smoke, rollback, smoke; acts only on a kind context and exports the ref with `git archive` | A§10.6, S8-T06 | Automated |
| TS-DEP-199 | `tests/unit/test_upgrade_airgap.py::test_airgap_registry_is_pinned_by_digest_and_chart_goes_through_oci` | Registry image pinned by digest, chart pushed with `helm push --plain-http`, `oras copy`, `global.imageRegistry`, no `kind load`; `cluster-airgap.yaml` adds `certs.d` and leaves `cluster.yaml` unchanged | A§10.6, S8-T06 | Automated |
| TS-DEP-200 | `tests/unit/test_stoke_stage.py::test_stoke_bundle_writes_stage_overlay_with_version_digest_and_merged_values` | Bundle: Kustomization in `supertrends-stage`, base copied, OCIRepository pinned to the sha- version, HelmRelease values = common then stage, digest, fixture provider, no prod values | A§10.6, ADR-118, S8-T05 | Automated |
| TS-DEP-201 | `tests/unit/test_stoke_stage.py::test_stoke_bundle_provider_massive_switches_to_the_real_provider` | `--provider massive` sets market and fundamentals to massive | A§10.6, ADR-118, S8-T05 | Automated |
| TS-DEP-202 | `tests/unit/test_stoke_stage.py::test_stoke_bundle_lists_unresolved_placeholders_and_strict_fails` | Unresolved `REPLACE_` names are listed; `--strict` exits 1 | A§10.6, ADR-118, S8-T05 | Automated |
| TS-DEP-203 | `tests/unit/test_stoke_stage.py::test_stoke_bundle_rejects_bad_version_or_digest` | Release version, `latest`, short or placeholder digest: exit 2, nothing written | A§10.6, ADR-118, S8-T05 | Automated |
| TS-DEP-204 | `tests/unit/test_stoke_stage.py::test_stoke_bundle_refuses_to_write_into_tracked_repository_paths` | Output inside the repository outside `private/`: exit 2 | A§10.6, ADR-118, S8-T05 | Automated |
| TS-DEP-205 | `tests/unit/test_stoke_stage.py::test_stoke_bundle_default_output_is_under_git_ignored_private` | Defaults read and write under `private/`, which git ignores | A§10.6, ADR-118, S8-T05 | Automated |
| TS-DEP-206 | `tests/unit/test_stoke_stage.py::test_stoke_bundle_output_builds_with_kustomize` | `kustomize build` of the bundle: namespace, digest, arm64 selector, Helm tests on, exact chart tag, no placeholders | A§10.6, ADR-118, S8-T05 | Automated |
| TS-DEP-207 | `tests/unit/test_stoke_stage.py::test_stoke_bundle_values_render_with_the_chart_schema` | The effective values render with `values-stoke.yaml` under the chart schema | A§10.6, ADR-118, S8-T05 | Automated |
| TS-DEP-208 | `tests/unit/test_stoke_stage.py::test_stoke_stage_verify_refuses_without_context_url_or_outside_stage_namespace` | Verify: no context, no URL, or the prod namespace: exit 2 before any cluster call | A§10.6, ADR-118, S8-T05 | Automated |
| TS-DEP-209 | `tests/unit/test_stoke_stage.py::test_stoke_stage_verify_runs_health_helm_test_smoke_run_then_rollback_in_order` | Order: reconcile, wait, helm test, smoke, run, suspend, rollback, smoke, resume; token only in the environment; context on every call; record written | A§10.6, ADR-118, S8-T05 | Automated |
| TS-DEP-210 | `tests/unit/test_stoke_stage.py::test_stoke_stage_verify_rollback_is_opt_in` | No `ROLLBACK=1`: no suspend, resume or rollback | A§10.6, ADR-118, S8-T05 | Automated |
| TS-DEP-211 | `tests/unit/test_stoke_stage.py::test_stoke_stage_verify_resumes_flux_when_the_rollback_fails` | A failed rollback still resumes Flux, exits non-zero, records FAIL | A§10.6, ADR-118, S8-T05 | Automated |
| TS-DEP-212 | `tests/unit/test_stoke_stage.py::test_stoke_stage_verify_skip_run_leaves_out_the_pipeline_run` | `RUN=0` skips the pipeline run | A§10.6, ADR-118, S8-T05 | Automated |
| TS-DEP-213 | `tests/unit/test_stoke_stage.py::test_stoke_stage_verify_is_strict_executable_and_shellcheck_clean` | Strict mode, executable bits, shellcheck clean | A§10.6, ADR-118, S8-T05 | Automated |
| TS-DEP-214 | `tests/unit/test_stoke_stage.py::test_stoke_make_targets_exist_with_help_comment` | `stokeai-gitops-bundle` and `stokeai-stage-verify` targets with help | A§10.6, ADR-118, S8-T05 | Automated |
| TS-DEP-215 | `tests/unit/test_deployment_doc.py::test_deployment_doc_has_every_required_section` | DEPLOYMENT.md has local build, local deploy, images, chart, kind loop, Stoke through Flux, secrets, upgrades, rollback, backup and restore, troubleshooting with provider rate limits, stale data, LLM gateway down, CronJob time zone | A§10, S8-T07 | Automated |
| TS-DEP-216 | `tests/unit/test_deployment_doc.py::test_every_command_is_exercised_by_ci_or_marked_owner_cluster_only` | Every command in a bash block is a `make` target a workflow runs, appears verbatim in a workflow, names an existing `# ci: <path>`, or is marked `# owner, cluster only` | A§10, S8-T07 | Automated |
| TS-DEP-217 | `tests/unit/test_deployment_doc.py::test_the_checker_rejects_an_unmarked_command_and_a_missing_reference` | The checker flags an unmarked command, a make target no workflow runs, and a `# ci:` path that does not exist; env prefixes are ignored | A§10, S8-T07 | Automated |
| TS-DEP-218 | `tests/unit/test_deployment_doc.py::test_every_make_target_in_the_doc_exists_with_help` | Every `make` target named in the guide exists in the Makefile with a `##` help comment | A§10, S8-T07 | Automated |
| TS-DEP-219 | `tests/unit/test_deployment_doc.py::test_kind_from_a_clean_clone_is_one_ordered_ci_backed_sequence` | The kind loop lists setup, image, kind-up, kind-load, helm-install, helm-test, smoke, kind-down in order, none owner-only, all run by CI | A§10, S8-T07 | Automated |
| TS-DEP-220 | `tests/unit/test_deployment_doc.py::test_cluster_commands_against_stoke_are_marked_owner_only` | Every kubectl, helm, flux, and `stokeai-stage-verify` command in the Stoke section is marked owner, cluster only | A§10, S8-T07 | Automated |
| TS-DEP-221 | `tests/unit/test_deployment_doc.py::test_doc_names_no_cluster_details_or_secret_values` | No digest, IP address, or secret value in the guide; secrets are generated with `openssl rand` | A§10, S8-T07 | Automated |
| TS-DEP-222 | `tests/unit/test_deployment_doc.py::test_architecture_points_at_the_deployment_doc_as_built` | ARCHITECTURE section 10 has the S8-T07 as-built paragraph naming the guide and its test | A§10, S8-T07 | Automated |
| TS-DEP-223 | manual: a second agent session follows only `docs/DEPLOYMENT.md` section 5 from a clean clone | kind comes up, `make helm-test` and `make smoke` pass, `make kind-down` cleans up | A§10, S8-T07 | Manual (passed 2026-12-01 at f268610: setup, image, kind-up, kind-load, helm-install, helm-test 2/2, smoke 13 passed, kind-down) |
| TS-DEP-224 | `tests/unit/test_release_publishing.py::test_every_workflow_running_helm_lint_installs_kubeconform_first` | Every workflow job that runs `make helm-lint` installs a pinned, checksum-verified kubeconform first (the first staging push failed `release-chart` without it) | ADR-114, S8-T03 | Automated |
| TS-DEP-225 | `tests/unit/test_release_publishing.py::test_runtime_image_applies_debian_security_updates_before_dropping_root` | The runtime stage runs `apt-get update && apt-get upgrade -y` and clears the lists before `USER`, so fixed Debian CVEs do not fail the pre-push Trivy gate | ADR-113, S8-T03 | Automated |
| TS-DEP-226 | `unit_upgrade_script_waits_for_readyz_to_settle_before_each_smoke` | `scripts/upgrade-rollback-test.sh` starts each smoke pass only after `SETTLE_OK` (default 5) consecutive `/readyz` 200 responses within `SETTLE_TIMEOUT` (default 90 s); found when a previous-ReplicaSet pod still in the Service endpoints answered 503 right after `helm upgrade --wait` (kind-upgrade on #267) | A§10, S8-T06 | Automated |
| TS-DEP-227 | `tests/unit/test_make_dev.py` (5 tests), `tests/unit/test_scripts.py::test_check_versions_fails_when_a_versioned_file_is_missing` | `make dev` runs `scripts/dev.sh` (strict, executable, shellcheck clean): Postgres only in `docker-compose.dev.yml`, pinned by digest and bound to 127.0.0.1; migrate before the LLM mock, the API with `--reload` and the UI; Vite proxies to `SUPERTRENDS_DEV_API_URL`; `make dev-down` removes the volume; `check-versions.sh` has no file guards, so a missing versioned file fails. Manual: `make dev` serves `/readyz` and the UI, Ctrl-C stops it | A§10.4, S9-T05 | Automated |
| TS-DEP-650 | `it_demo_latest_run_holds_every_matrix_case` | Demo latest run: one ticker per regime, a fresh flip within 5 bars, a divergence, a Fibonacci hold, a breakout and FXZ excluded `no_data`; `make demo-verify` checks the same cases on the API | A§10, GD-021, GD-026, S9 | Automated |
| TS-DEP-651 | `demo_watchlist_is_the_fixture_universe_plus_one_ticker_without_data` | Demo-only symbols come from `FixtureUniverse.demo_symbols()`, never from `symbols()`, so the 14 golden symbols and their hashes are untouched; the demo watchlist holds them plus FXZ | A§10, GD-021, S9 | Automated |
| TS-DEP-652 | `compose_demo_llm_mock_writes_narratives_with_one_forced_fallback` | `docker-compose.demo.yml` runs the `llm-mock` service from the same image (no key, no published port), points app, worker and seed at it, and forces DAB to fail | A§10, GD-020, GD-026, S9 | Automated |
| TS-DEP-900 | `tests/unit/test_release_publishing.py::test_release_workflows_log_cosign_into_ghcr_before_signing` (with `test_cosign_login_detection_rejects_helm_registry_login`) | Each release job logs into ghcr.io where cosign reads credentials (`docker/login-action` or `cosign`/`docker login`) before `cosign sign`; `helm registry login` alone does not count (the first staging `release-chart` failed `UNAUTHORIZED`) | ADR-113, ADR-114 | Automated |
| TS-DEP-901 | `tests/unit/test_upgrade_airgap.py::test_upgrade_script_asserts_safe_rollback_when_previous_readiness_is_strict` (with `test_current_readiness_carries_the_marker_the_upgrade_script_detects`) | A previous ref without `schema_ahead` handling plus a migration change: rollback without `--wait`, old pod started and not restarted, its `/readyz` 503 `migrations_behind`, a current pod still Ready, smoke green, schema unchanged; otherwise the full rollback; run on kind by the `kind-upgrade` job | ADR-117, ADR-133 | Automated |
| TS-DEP-902 | `tests/unit/test_chart_full.py::test_unit_chart_secret_values_are_ignored_by_the_gpu_scan` | The TS-DEP-009 GPU scan blanks Secret `data` and `stringData` values first (a random password once contained "gpu") | NFR-005, A§10 | Automated |

### 10.17 Security (TS-SEC)

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-SEC-001 | `it_security_no_outbound_connection_except_configured_provider_and_llm_mocks` | App run with egress blocked except mocks; any other connection attempt fails the test | NFR-008, A§9 | Automated |
| TS-SEC-002 | `it_security_no_third_party_telemetry_in_ui_bundle_or_api` | Scan built UI for external hosts; CSP `connect-src 'self'`. Allowed hosts are only plain links that are never fetched: the TradingView attribution and, since S10-T02, the Yahoo Finance and Morningstar research links (FR-733) | NFR-008 | Automated |
| TS-SEC-003 | `unit_security_api_key_never_in_logs_errors_or_provider_calls` | Key redaction Covered by `unit_provider_massive_key_never_in_logs_even_when_vendor_echoes_url`, `unit_provider_massive_key_never_in_exception_when_vendor_echoes_url`, and `unit_alternate_key_never_leaks_into_repr_status_errors_or_logs`. | NFR-009, S1-T04 | Automated |
| TS-SEC-004 | `unit_security_structlog_processor_redacts_known_secret_fields` | Redaction processor | NFR-009 | Automated |
| TS-SEC-005 | `contract_security_no_api_response_contains_secret_value` | Walk all endpoint responses with seeded secrets in the environment | NFR-009 | Automated |
| TS-SEC-006 | `it_security_metrics_output_contains_no_secret_value` | `/metrics` scan | NFR-009 | Automated |
| TS-SEC-007 | `unit_security_token_compare_uses_constant_time_function` | `hmac.compare_digest` | A§9 | Automated |
| TS-SEC-008 | `unit_security_input_validation_symbol_regex_dates_pagination_bounds` | Parameter validation | A§9 | Automated |
| TS-SEC-009 | `unit_security_llm_and_provider_base_urls_from_config_only` | SSRF | A§9 | Automated |
| TS-SEC-010 | `unit_security_disclaimer_text_identical_to_disclaimer_md_everywhere` | Single source of truth | A§9 | Automated |
| TS-SEC-011 | `contract_security_disclaimer_present_on_api_cli_mcp_and_ui_pick_surfaces` | Surface matrix test, a surface without it is a p0 bug | A§9, Impl. Notes 20 | Automated |
| TS-SEC-012 | `unit_security_no_output_field_for_position_size_options_leverage_or_orders` | Schema scan | A§9 | Automated |
| TS-SEC-013 | `unit_security_no_brokerage_dependency_or_credential_setting_in_codebase` | Hard boundary | A§9 | Automated |
| TS-SEC-014 | `unit_security_app_never_stores_holdings_account_size_or_risk_tolerance_fields` | Schema scan | A§9 | Automated |
| TS-SEC-015 | `it_security_gitleaks_full_history_scan_reports_no_findings` | CI gate Skips locally when `gitleaks` is not installed; CI runs the full-history scan in `ci / lint-and-typecheck`. | A§9, S9-T01 | Automated |
| TS-SEC-016 | `it_security_pip_audit_and_npm_audit_no_high_or_critical` | Dependency audit | A§9, S0-T05 | Automated |
| TS-SEC-017 | `it_security_license_script_fails_on_gpl_agpl_sspl_or_unknown` | Dependency licenses | A§9, S0-T08 | Automated |
| TS-SEC-018 | `it_security_spdx_header_check_fails_on_source_file_without_header` | SPDX | A§9, S0-T08 | Automated |
| TS-SEC-019 | `it_security_cla_check_blocks_pr_from_non_owner_without_signed_cla` | CLA | A§9, S0-T08 | Skipped: needs a real fork PR from a second GitHub account; manual: open a PR from a test account with no CLA and confirm the check blocks, then sign and confirm it passes; manual result: pending owner (owner checklist #19) |
| TS-SEC-020 | `unit_security_docs_and_package_metadata_never_say_open_source` | Wording scan for README, docs, UI, package metadata, topics | A§9 | Automated |
| TS-SEC-021 | `unit_security_docs_contain_no_em_dash_or_hype_words` | Style lint for files written by the agent | Impl. Notes 19 | Automated |
| TS-SEC-022 | `unit_security_docs_contain_no_certainty_language_about_markets` | Banned phrase list over UI copy and templates | Impl. Notes 19 | Automated |
| TS-SEC-023 | `unit_security_recorded_fixtures_contain_no_real_vendor_prices_or_keys` | Fixture scrub check | A§9 | Automated |
| TS-SEC-024 | `unit_security_repo_has_no_committed_published_picks_or_run_output` | Scan for run output files | A§9 | Automated |
| TS-SEC-025 | `it_security_networkpolicy_default_deny_with_only_documented_allow_rules` | Render check | A§9 | Automated |
| TS-SEC-026 | `it_security_networkpolicy_enforced_on_stoke_cni` | Enforcement depends on the CNI | A§9 | Skipped: depends on the cluster CNI, only checkable on Stoke; manual: from a test pod in the namespace attempt a connection that policy should block and confirm failure; manual result: pending owner (needs the Stoke cluster, see `docs/SECURITY_REVIEW.md` owner-only items) |
| TS-SEC-027 | `it_security_host_header_not_in_allowed_hosts_rejected_with_421_or_400` | Allowed hosts Covered by `test_api_host_allowlist_rejects_foreign_host_with_421` in `tests/unit/test_api_observability.py`. | A§9 | Automated |
| TS-SEC-028 | `it_security_default_profiles_have_no_public_loadbalancer_service` | Render check | A§9 | Automated |
| TS-SEC-029 | `it_security_secrets_only_via_existing_secret_env_not_values_files` | Chart render | NFR-009, A§9 | Automated |
| TS-SEC-030 | `it_security_env_example_lists_names_with_empty_values_and_env_files_ignored` | `.env.example` | A§9 | Automated |
| TS-SEC-031 | `it_security_base_images_pinned_by_digest_and_actions_pinned_by_sha` | Supply chain | A§9 | Automated |
| TS-SEC-032 | `it_security_workflow_permissions_minimal_per_job_fork_prs_no_secrets` | CI hygiene | A§9 | Automated |
| TS-SEC-033 | `it_security_write_endpoints_rate_limit_burst_returns_429_then_recovers` | Rate limit Covered by `test_contract_api_write_endpoints_rate_limited_returns_429_with_retry_after` in `tests/unit/test_api_watchlist.py` and the MCP and limiter checks in `tests/unit/test_api_write_rate_limit.py`. | A§9 | Automated |
| TS-SEC-034 | `it_security_llm_prompt_and_provider_strings_excluded_from_prompt_no_injection_path` | Duplicate coverage at integration level | A§9 | Automated |
| TS-SEC-035 | `unit_security_license_notice_shown_in_footer_version_output_and_status_endpoint` | Required notice | A§9 | Automated |
| TS-SEC-036 | `it_security_review_document_records_evidence_for_every_guideline_item` | `docs/SECURITY_REVIEW.md` completeness check | A§9, S9-T01 | Skipped: requires human judgment on evidence quality; manual: reviewer walks Security Guidelines line by line against `docs/SECURITY_REVIEW.md`; manual result: performed 2026-12-01 by the S9-T01 author, every Security Guidelines subsection has an evidence row in `docs/SECURITY_REVIEW.md` |
| TS-SEC-037 | `unit_network_outbound_connection_attempt_fails_blocked` | Unit tests run with sockets disabled (`pytest-socket`: `--disable-socket --allow-unix-socket --allow-hosts=127.0.0.1,localhost,::1`); an outbound connection raises `SocketConnectBlockedError`, loopback still works | A§7, Sprint 1 checklist, S1-T02 | Automated |
| TS-SEC-038 | `unit_security_headers_on_every_response_including_api_probe_and_error_responses` | CSP (exact string), nosniff, Referrer-Policy, COOP, Permissions-Policy on UI, API, 404, and 421 responses | A§6.1, A§9, S4-T07 | Automated |
| TS-SEC-039 | `unit_security_csp_forbids_inline_script_and_style_and_external_connect` | The CSP has no `unsafe-inline`, `unsafe-eval`, or wildcard source; `connect-src 'self'`; `object-src 'none'`; `frame-ancestors 'none'` | A§9, S4-T07 | Automated |
| TS-SEC-040 | `it_security_built_index_html_has_no_inline_script_or_style` | When `ui/dist/index.html` exists (after `npm run build`), it holds no inline `<script>`, `<style>`, `style=`, or `on*=` handler | A§9, S4-T07 | Automated |
| TS-SEC-800 | `contract_security_no_api_response_contains_secret_value` | Companion checks in `tests/unit/test_security_secrets_walk.py`: `/metrics` after traffic, Settings repr and dump, committed templates hold no seeded secret | NFR-009, S9-T01 | Automated |
| TS-SEC-801 | `unit_security_write_rate_limiter_allows_burst_then_reports_retry_after` | Per-client token bucket allows the burst, then returns Retry-After seconds, keeps clients separate, and refills with time; unauthorized `/mcp` calls draw from the same bucket | A§9, FR-805, S9-T01 | Automated |

### 10.18 Accessibility (TS-A11Y)

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-A11Y-001 | `e2e_a11y_axe_zero_serious_or_critical_on_every_route_dark_theme` | Playwright mocked project, `ui/tests/e2e/mocked/a11y.spec.ts`; @axe-core/playwright, wcag2a/2aa/21a/21aa/22aa tags, one test per route (including `/trades` and `/guide/risk-and-trades`), zero serious or critical (real layout, so color-contrast is checked) | NFR-011, S4 checklist | Automated |
| TS-A11Y-002 | `e2e_a11y_axe_zero_serious_or_critical_on_every_route_light_theme` | Same spec with `supertrends.ui` theme set to light; asserts `data-theme="light"` | NFR-011 | Automated |
| TS-A11Y-003 | `unit_a11y_contrast_tokens_meet_wcag_2_2_aa_in_both_themes` | Computed contrast on token pairs (WCAG relative luminance in `ui/src/lib/contrast.ts`, pairs from DESIGN 2.1, 2.2 and 2.5, with a negative control); `ui/src/styles/tokens.test.ts`. jsdom does not lay out or paint, so axe in vitest cannot compute contrast; the token pairs are checked here and rendered contrast is left to the Playwright axe runs (TS-A11Y-001, TS-A11Y-002) | NFR-011, S4-T01 | Automated |
| TS-A11Y-004 | `e2e_a11y_buy_sell_distinguished_by_label_icon_or_shape_not_color_alone` | DOM check: buy and sell badges carry different words and different glyph geometry; page stays legible under `filter: grayscale(1)` | NFR-011 | Automated |
| TS-A11Y-005 | `e2e_a11y_trend_ribbon_has_text_alternative_for_direction_changes` | Ribbon `aria-label` names direction and the flip; cell heights differ for up and down | NFR-011 | Automated |
| TS-A11Y-006 | `e2e_a11y_score_dial_exposes_value_and_band_to_assistive_tech` | Dial `role="img"` label reads score, "out of 100" and the band in words (defect fixed: PickCard passed `strong_buy` raw; now `Strong Buy`); unit `PickCard.test.tsx` | NFR-011 | Automated |
| TS-A11Y-007 | `e2e_a11y_keyboard_only_navigation_reaches_every_interactive_element` | Tab through six routes; every visible interactive control in `main` takes focus (radio groups and roving-tabindex members count once) | NFR-011 | Automated |
| TS-A11Y-008 | `e2e_a11y_focus_visible_on_all_controls_and_chart_keyboard_reachable` | Every focused control on Ticker matches `:focus-visible` with a 2px outline or shadow; chart region focus and End key | NFR-011, S4-T04 | Automated |
| TS-A11Y-009 | `e2e_a11y_chart_has_data_table_alternative_with_same_values` | Table view row count and newest-row values equal the bars payload | NFR-011, S4-T04 | Automated |
| TS-A11Y-010 | `e2e_a11y_error_and_empty_states_announced_via_live_region_or_role_alert` | 500 response shows `role="alert"`; empty picks render a `role="status"` region | NFR-011 | Automated |
| TS-A11Y-011 | `e2e_a11y_reduced_motion_preference_disables_animations` | With `reducedMotion: reduce` no element has a running animation or transition | NFR-011 | Automated |
| TS-A11Y-012 | `e2e_a11y_text_resize_200_percent_no_loss_of_content` | Root font-size 200%: heading, disclaimer and nav links visible, no horizontal page overflow on six routes (defect fixed: the Ticker factor table did not wrap; it now scrolls inside its own labelled region and numbers never break mid-word) | NFR-011 | Automated |
| TS-A11Y-931 | `e2e_a11y_cards_and_factor_table_fit_at_default_text_size` | At default text size and 1280px: no descendant of a Today pick card extends past the card's right edge, factor-table header and numeric cells do not wrap mid-word, and neither the page nor the factors card scrolls sideways (defects found in the S9 screenshot review: card score row overflowed the grid track; `overflow-wrap: anywhere` split `85.0` and `Reasons`) | NFR-011, S9-T04 | Automated |
| TS-A11Y-930 | `e2e_a11y_axe_negative_control_flags_seeded_contrast_and_label_violations` | Seeds a low-contrast paragraph and an unnamed button; the axe helper must report `color-contrast` and `button-name`, proving TS-A11Y-001 and 002 can fail | NFR-011, S9-T04 | Automated |
| TS-A11Y-013 | `e2e_a11y_screen_reader_pass_on_today_and_ticker_screens` | VoiceOver or NVDA reading order and labels | NFR-011 | Skipped: automated tools cannot judge reading quality; manual: section 12 screen reader step on Today and Ticker, record the result in the release PR; manual result: 2026-12-02 the agent checked the Chromium accessibility tree that screen readers read (headings, landmarks, names of the dial, factor links and the scrollable factor region) on Today and Ticker; the human listening pass is pending owner (owner checklist #44) |
| TS-A11Y-014 | `unit_a11y_base_components_axe_zero_serious_or_critical_in_both_themes` | axe-core on every base component state with `data-theme` dark and light; zero serious or critical violations. The color-contrast rule is disabled in jsdom (see TS-A11Y-003); `ui/src/components/a11y.test.tsx` | NFR-011, S4-T01 | Automated |

### 10.19 Paper trading, opt-in (TS-TRD)

Scenarios for ADR-136 and PRD section 8.11. Every Alpaca call in these tests goes to an in-process fake; no test reaches a real Alpaca host.

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-TRD-001 | `unit_trading_base_url_is_the_paper_host_constant` | The only base URL is `https://paper-api.alpaca.markets`; no setting or env var changes it | FR-1501, ADR-136 | Automated: tests/unit/trading/test_trading_alpaca.py |
| TS-TRD-002 | `unit_trading_non_paper_host_is_refused_before_any_request` | A live, plain-http, look-alike or other host is refused by the host assertion and by the request hook before anything is sent; redirects are never followed | FR-1501, ADR-136 | Automated: tests/unit/trading/test_trading_alpaca.py |
| TS-TRD-003 | `unit_trading_client_sends_key_headers_and_records_calls_without_secrets` | Auth goes only in the APCA headers; recorded calls and logs never hold the key | FR-1502, ADR-136 | Automated: tests/unit/trading/test_trading_alpaca.py |
| TS-TRD-004 | `unit_trading_order_body_is_an_oto_limit_with_a_stop_leg` | Entry body: GTC limit, `order_class: oto`, `stop_loss.stop_price`, whole shares, `client_order_id` set | FR-1506, FR-1507 | Automated: tests/unit/trading/test_trading_alpaca.py |
| TS-TRD-005 | `unit_trading_post_is_never_retried_but_get_is` | A 503 on POST is returned once (the lookup by client order id handles recovery); GET retries | FR-1505 | Automated: tests/unit/trading/test_trading_alpaca.py |
| TS-TRD-006 | `unit_trading_lookup_by_client_order_id_returns_none_on_404` | An unknown client order id is `None`, not an error | FR-1505 | Automated: tests/unit/trading/test_trading_alpaca.py |
| TS-TRD-010 | `unit_trading_rules_defaults_match_settings` | The rule defaults are the Settings defaults (one source of numbers) | FR-1508, FR-1509 | Automated: tests/unit/trading/test_trading_rules.py |
| TS-TRD-011 | `unit_trading_catastrophic_stop_sits_below_invalidation_by_atr` | Stop = invalidation minus 1.0 x ATR14 for a long (plus for a short), at least $0.01 from the base | FR-1507 | Automated: tests/unit/trading/test_trading_rules.py |
| TS-TRD-012 | `unit_trading_gap_guard_limit_is_close_plus_max_gap_atr` | Entry limit = signal close plus 1.5 x ATR14 (minus for a short) | FR-1506 | Automated: tests/unit/trading/test_trading_rules.py |
| TS-TRD-013 | `unit_trading_risk_sizing_and_position_cap` | Shares = floor(0.5% x equity / (entry - stop)), capped at 10% of equity; `sizing: notional` buys floor(notional / entry), still capped | FR-1508 | Automated: tests/unit/trading/test_trading_rules.py |
| TS-TRD-014 | `unit_trading_invalidation_uses_the_daily_close_and_direction` | A daily close below the Supertrend line, or a flip to -1, invalidates a long; an intraday wick does not | FR-1511 | Automated: tests/unit/trading/test_trading_rules.py |
| TS-TRD-015 | `unit_trading_drawdown_and_pnl` | Drawdown from peak in percent; P&L signed by side | FR-1513, FR-1518 | Automated: tests/unit/trading/test_trading_rules.py |
| TS-TRD-016 | `unit_trading_stats_carry_sample_size_and_small_sample_flag` | Win rate, averages, expectancy and max drawdown carry n; `small_sample` when n < 20 | FR-1518 | Automated: tests/unit/trading/test_trading_rules.py |
| TS-TRD-017 | `unit_trading_package_never_imports_narrative_or_llm_code` | AST scan: no module in `supertrends.trading` imports narrative or LLM code; orders come only from published picks | FR-1503, ADR-136 | Automated: tests/unit/trading/test_trading_rules.py |
| TS-TRD-020 | `unit_trading_disabled_is_a_no_op` | Trading off sends nothing and writes nothing, even with a key pair set | FR-1500 | Automated: tests/unit/trading/test_trading_service.py |
| TS-TRD-021 | `unit_trading_enabled_without_key_records_key_missing` | Enabled without the separate paper key pair: no client, no request, one account-level `key_missing` event | FR-1500, FR-1502 | Automated: tests/unit/trading/test_trading_service.py |
| TS-TRD-022 | `unit_trading_entry_is_risk_sized_oto_limit` | A buy pick becomes a risk-sized GTC OTO limit with the catastrophic stop leg | FR-1503, FR-1506 | Automated: tests/unit/trading/test_trading_service.py |
| TS-TRD-023 | `unit_trading_rerun_is_idempotent` | Deterministic `st-{date}-{symbol}-{side}-{role}` id within 128 chars; a second pass sends no second entry; a `pending` row after a crash resolves by lookup, no re-POST | FR-1505 | Automated: tests/unit/trading/test_trading_service.py |
| TS-TRD-024 | `unit_trading_sell_pick_not_held_is_skipped` | Shorting off by default: a sell on a ticker not held is recorded `skipped`; with `allow_short` the stop sits above invalidation | FR-1510 | Automated: tests/unit/trading/test_trading_service.py |
| TS-TRD-025 | `unit_trading_caps_and_no_pyramiding` | At most 3 new positions a day, max open positions, no add to a held ticker | FR-1509 | Automated: tests/unit/trading/test_trading_service.py |
| TS-TRD-026 | `unit_trading_drawdown_breaker_blocks_entries_until_reset` | Equity 16% below its peak trips the breaker; no new entries until the owner reset | FR-1513 | Automated: tests/unit/trading/test_trading_service.py |
| TS-TRD-027 | `unit_trading_unfilled_entry_is_cancelled_next_run` | An entry not filled by the next run (the open gapped past the limit) is cancelled | FR-1506 | Automated: tests/unit/trading/test_trading_service.py |
| TS-TRD-028 | `unit_trading_sync_is_read_only_when_disabled` | Kill switch: sync reads but sends no cancel or order while disabled | FR-1514, FR-1515 | Automated: tests/unit/trading/test_trading_service.py |
| TS-TRD-029 | `unit_trading_fill_sets_stop_leg_exit_due_and_unrealized` | A fill records the stop leg id, the time-exit session and unrealized P&L | FR-1512, FR-1515 | Automated: tests/unit/trading/test_trading_service.py |
| TS-TRD-030 | `unit_trading_stop_fill_closes_with_reason_stop` | The stop leg filling closes the trade with `exit_reason` stop | FR-1507 | Automated: tests/unit/trading/test_trading_service.py |
| TS-TRD-031 | `unit_trading_daily_close_below_line_exits_invalidated` | A daily close below the line exits at the next open (`invalidated`) | FR-1511 | Automated: tests/unit/trading/test_trading_service.py |
| TS-TRD-032 | `unit_trading_sell_pick_on_held_long_exits_sell_signal` | A sell pick on a held long closes it (`sell_signal`) | FR-1510, FR-403 | Automated: tests/unit/trading/test_trading_service.py |
| TS-TRD-033 | `unit_trading_time_exit_and_exit_fill_realizes_pnl` | At `max_hold_sessions` the run exits (`time`) even if the ticker is still a buy; the exit fill realizes P&L | FR-1512 | Automated: tests/unit/trading/test_trading_service.py |
| TS-TRD-034 | `unit_trading_close_all_only_touches_own_orders` | `close --all` exits only app-opened positions (`manual`), even while disabled | FR-1514 | Automated: tests/unit/trading/test_trading_service.py |
| TS-TRD-035 | `unit_trading_api_failure_never_raises` | An Alpaca outage becomes an `error` event; the run is not failed | FR-1504 | Automated: tests/unit/trading/test_trading_service.py |
| TS-TRD-040 | `unit_trades_api_lists_with_filters_and_disclaimer` | `GET /api/v1/trades` filters by run date, status and symbol; disclaimer and paper notice on the payload | FR-1517 | Automated: tests/unit/trading/test_trading_api.py |
| TS-TRD-041 | `unit_trades_api_rejects_unknown_and_bad_query` | Unknown query parameters, a bad status or a bad symbol: 422 | FR-1517 | Automated: tests/unit/trading/test_trading_api.py |
| TS-TRD-042 | `unit_trades_api_has_no_write_route` | The route table has only GET and HEAD on the trading paths; POST and DELETE are 404 or 405; no endpoint accepts a key | FR-1502, FR-1517 | Automated: tests/unit/trading/test_trading_api.py |
| TS-TRD-043 | `unit_trades_summary_stats_exits_and_track_record` | Summary: realized and unrealized P&L, win rate, expectancy, n, small sample, exits by reason, track-record comparison | FR-1518 | Automated: tests/unit/trading/test_trading_api.py |
| TS-TRD-044 | `unit_trading_status_gate_rules_breaker_never_leaks_key` | Status reports `off`, `key_missing` or `on`, the rules and the breaker; the key never appears | FR-1502, FR-1517 | Automated: tests/unit/trading/test_trading_api.py |
| TS-TRD-045 | `unit_trading_run_hook_never_fails_the_run` | The post-publish hook swallows any trading failure | FR-1504 | Automated: tests/unit/trading/test_trading_api.py |
| TS-TRD-050 | `unit_trades_cli_list_and_status` | `trades list` prints trades with the paper notice and disclaimer; `trades status` the gate | FR-1519 | Automated: tests/unit/trading/test_trading_cli.py |
| TS-TRD-051 | `unit_trades_cli_owner_actions_need_yes` | `close` and `reset-breaker` refuse without `--yes`; `close` needs `--all` | FR-1514, FR-1519 | Automated: tests/unit/trading/test_trading_cli.py |
| TS-TRD-052 | `unit_trades_cli_close_all_and_reset` | `close --all --yes` exits held trades; `reset-breaker --yes` records the reset | FR-1513, FR-1514 | Automated: tests/unit/trading/test_trading_cli.py |
| TS-TRD-053 | `unit_trades_cli_sync_without_key_exits_3` | `sync` and `close` without a key pair exit 3 and make no request | FR-1519 | Automated: tests/unit/trading/test_trading_cli.py |
| TS-TRD-060 | `unit_trading_risk_guide_numbers_match_config_and_settings` | `docs/RISK_AND_TRADING.md` numbers match `config/scoring.yaml`, the confidence code and the Settings defaults; it states off by default, the paper host and the approved choices | FR-1521 | Automated: tests/unit/trading/test_risk_guide_doc.py |
| TS-TRD-070 | `unit_chart_trading_off_by_default_in_every_profile` | No chart profile turns paper trading on, and no pod loads a trading Secret | FR-1500, A§9 | Automated: tests/unit/test_chart_trading.py |
| TS-TRD-071 | `unit_chart_staging_layers_keep_trading_off` | The stoke profile plus the spark layers stay disabled | FR-1500 | Automated: tests/unit/test_chart_trading.py |
| TS-TRD-072 | `unit_chart_trading_enabled_wires_rules_and_secret_into_every_app_pod` | When enabled, every app pod gets the gate, the rules and the paper key Secret via `envFrom` | FR-1502 | Automated: tests/unit/test_chart_trading.py |
| TS-TRD-073 | `unit_chart_trading_values_are_validated` | The values schema refuses bad rules, a base URL, an inline key and a bad Secret name | FR-1501, FR-1502 | Automated: tests/unit/test_chart_trading.py |
| TS-TRD-074 | `deploy_spark_trading.default_leaves_trading_alone`, `trading_layers_the_openbao_pair`, `trading_zero_changes_nothing`, `trading_takes_another_secret_name`, `trading_refuses_unsafe_inputs`, `make_target_passes_the_trading_switch` | `make stokeai-deploy-spark TRADING=1` layers `deploy/spark/values-trading.yaml` after the Alpaca layer; with `TRADING_SECRET=<name>` it checks that Secret, then sets `trading.enabled=true` and `trading.existingSecret` instead; the default deploy sets no trading values; a bad switch or Secret name is refused before any call | FR-1501, ADR-136 | Automated: tests/unit/test_deploy_spark_trading.py |
| TS-TRD-075 | `chart_trading_secret.no_external_secret_by_default_or_while_trading_is_off`, `renders_the_trading_keys_and_every_app_pod_loads_them`, `external_secret_needs_a_remote_key`, `external_secret_values_are_validated`, `spark_trading_layer_reads_the_paper_pair_from_openbao` | `trading.externalSecret` renders an ExternalSecret (pre-install hook, Orphan target `<release>-paper-trading`) mapping the two remote properties onto `SUPERTRENDS_ALPACA_TRADING_KEY_ID` and `SUPERTRENDS_ALPACA_TRADING_SECRET_KEY`, only while trading is enabled; every app pod loads it; a missing remote key or bad value is refused; the Spark layer reads the OpenBao paper pair | FR-1501, ADR-136 | Automated: tests/unit/test_chart_trading_secret.py |
| TS-TRD-080 | `it_trading_migration_0004_creates_tables_and_append_only_trigger` | Migration 0004 on real Postgres: unique client order id and (trade date, symbol, side), status and exit-reason checks, append-only `paper_order_events`, clean downgrade to 0003 | FR-1505, FR-1516 | Automated: tests/integration/test_paper_trading_schema.py |
| TS-TRD-081 | `unit_trading_exit_reason_precedence` | One exit check for the run and the page: time, then invalidated, then a sell signal, else none | FR-1523, FR-1524 | Automated: tests/unit/trading/test_trading_journal.py |
| TS-TRD-082 | `unit_trading_r_multiple_and_return` | R multiple is P&L per share over planned risk per share, long and short; none when risk is below a tick; return percent | FR-1522 | Automated: tests/unit/trading/test_trading_journal.py |
| TS-TRD-083 | `unit_active_trades_lists_open_trades_with_their_exit_check` | Every open trade (entry sent, filled, exit sent) and nothing closed or skipped, with last close, line, distances, sessions held and the exit check | FR-1523 | Automated: tests/unit/trading/test_trading_journal.py |
| TS-TRD-084 | `unit_active_trades_flags_a_held_long_with_a_published_sell_pick` | A held long whose ticker is a Sell pick of the latest published run shows `sell_signal` | FR-1523, FR-1524 | Automated: tests/unit/trading/test_trading_journal.py |
| TS-TRD-085 | `unit_daily_run_sends_every_exit_the_active_page_shows` | The run's executions include an exit for every active trade whose check fails, with the same reason the page shows | FR-1524 | Automated: tests/unit/trading/test_trading_journal.py |
| TS-TRD-086 | `unit_journal_has_one_entry_per_executed_trade` | Only filled trades, open or closed, newest fill first; symbol and outcome filters | FR-1522 | Automated: tests/unit/trading/test_trading_journal.py |
| TS-TRD-087 | `unit_journal_entry_records_setup_plan_execution_and_outcome`, `unit_journal_event_detail_keeps_only_known_keys` | A closed entry has the pick, plan, fill, slippage, exit, P&L, R multiple and sessions held; event details are allowlisted | FR-1522 | Automated: tests/unit/trading/test_trading_journal.py |
| TS-TRD-088 | `unit_trades_api_active_and_journal` | `GET /trades/active` and `/trades/journal` are read only and carry the paper notice and the disclaimer; bad filters are 422 | FR-1522, FR-1523 | Automated: tests/unit/trading/test_trading_journal.py |
| TS-TRD-089 | `unit_trading_orders_are_regular_hours_only` | Every order body (entry with its stop leg, exits) has `extended_hours` false and a time in force of day or gtc; building a request with true fails | FR-1525 | Automated: tests/unit/trading/test_trading_journal.py |
| TS-TRD-090 | `unit_calendar_in_regular_hours`, `unit_journal_flags_a_fill_outside_regular_hours` | Regular hours are the XNYS session open to close, half days included; a 22:00 UTC fill is flagged | FR-1525 | Automated: tests/unit/trading/test_trading_journal.py |
| TS-TRD-091 | `unit_trading_raised_stop_only_moves_toward_profit` | Pure rule: line minus 1.0 x ATR14 (plus, short) only when the trend points the trade's way, at least a tick tighter, and beyond the last close; never loosens | FR-1526 | Automated: tests/unit/trading/test_trading_trail_stop.py |
| TS-TRD-092 | `unit_trail_stop_is_off_by_default` | Rules and Settings default off; a run with it off sends no stop and cancels nothing | FR-1526 | Automated: tests/unit/trading/test_trading_trail_stop.py |
| TS-TRD-093 | `unit_trail_stop_replaces_the_leg_with_a_higher_gtc_stop` | The OTO leg is cancelled, a GTC stop with `extended_hours` false and a fixed client id is sent, the planned stop is kept, and a `stop_submitted` event records the move | FR-1526, FR-1525 | Automated: tests/unit/trading/test_trading_trail_stop.py |
| TS-TRD-094 | `unit_trail_stop_runs_once_per_day_and_never_loosens` | A retried run sends nothing new; the resting stop is the latest raised level | FR-1526 | Automated: tests/unit/trading/test_trading_trail_stop.py |
| TS-TRD-095 | `unit_trail_stop_skips_trades_that_exit_this_run` | A trade the run exits gets its market exit, not a stop move | FR-1524, FR-1526 | Automated: tests/unit/trading/test_trading_trail_stop.py |
| TS-TRD-096 | `unit_trail_stop_failures_keep_the_position_protected` | Old stop already filled: nothing sent. New stop refused: the old level is resent; both refused: `unprotected` error event, run continues | FR-1526 | Automated: tests/unit/trading/test_trading_trail_stop.py |
| TS-TRD-097 | `unit_trail_stop_shown_on_active_trades_and_closes_as_stop` | Active trades shows the raised stop; a raised stop that fills closes the trade as `stop` | FR-1523, FR-1526 | Automated: tests/unit/trading/test_trading_trail_stop.py |
| TS-TRD-098 | `test_enabled_wires_rules_and_secret_into_every_app_pod`, `test_trading_values_are_validated` | Helm `trading.trailStop` defaults false, reaches the pods as `SUPERTRENDS_TRADING_TRAIL_STOP`, and the schema refuses a non-boolean | FR-1526 | Automated: tests/unit/test_chart_trading.py |

### 10.20 Model reviews, advisory (TS-REV)

Scenarios for ADR-138 and FR-1529 to FR-1532. Every model call goes to an in-process stub gateway; no test reaches a real model.

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-REV-001 | `unit_review_client_posts_chat_completion_with_cap_and_bearer` | One chat completion, capped tokens, key sent only as a bearer header | FR-1529, ADR-138 | Automated: tests/unit/review/test_review_core.py |
| TS-REV-002 | `unit_review_client_maps_http_errors_and_timeouts` | Non-200, transport errors and timeouts become ReviewError | FR-1532, ADR-138 | Automated: tests/unit/review/test_review_core.py |
| TS-REV-003 | `unit_review_parse_object_accepts_one_object_only` | Fenced or wrapped objects parse; arrays, prose and broken JSON do not | FR-1529, ADR-138 | Automated: tests/unit/review/test_review_core.py |
| TS-REV-004 | `unit_review_prompts_ask_for_json_and_forbid_advice` | Each prompt asks for one JSON object and says it cannot change anything | FR-1532, ADR-138 | Automated: tests/unit/review/test_review_core.py |
| TS-REV-005 | `unit_review_client_off_unless_enabled_and_gateway` | Off by default; needs the OpenAI-compatible provider | FR-1529, ADR-138 | Automated: tests/unit/review/test_review_core.py |
| TS-REV-006 | `unit_review_client_disable_thinking_from_settings` | The thinking switch adds `chat_template_kwargs` to review requests; off by default | ADR-137, ADR-138, S10-T10 | Automated: tests/unit/review/test_review_core.py |
| TS-REV-010 | `unit_review_pick_accepts_grounded_answer` | A grounded pick review is accepted on the first attempt | FR-1529, ADR-138 | Automated: tests/unit/review/test_reviews.py |
| TS-REV-011 | `unit_review_pick_rejects_ungrounded_or_advice` | Invented numbers, banned phrases, advice and markup are rejected twice | FR-1529, ADR-138 | Automated: tests/unit/review/test_reviews.py |
| TS-REV-012 | `unit_review_pick_retries_then_accepts` | A rejected first answer is retried at temperature 0.0 | FR-1529, ADR-138 | Automated: tests/unit/review/test_reviews.py |
| TS-REV-013 | `unit_review_pick_gateway_down_is_error_and_bad_evidence_skipped` | A dead gateway gives `error`; evidence that cannot render gives `skipped` | FR-1532, ADR-138 | Automated: tests/unit/review/test_reviews.py |
| TS-REV-014 | `unit_review_run_digest_keeps_engine_values_and_drops_unsafe_labels` | The run digest carries picks and counts only | FR-1530, ADR-138 | Automated: tests/unit/review/test_reviews.py |
| TS-REV-015 | `unit_review_run_accepts_and_skips_empty_run` | A grounded run review is accepted; a run without picks is skipped | FR-1530, ADR-138 | Automated: tests/unit/review/test_reviews.py |
| TS-REV-016 | `unit_review_run_rejects_invented_numbers` | A number absent from the digest is rejected | FR-1530, ADR-138 | Automated: tests/unit/review/test_reviews.py |
| TS-REV-017 | `unit_review_tunables_cover_allow_list_from_config` | Every allow-listed path reads a number from scoring.yaml | FR-1531, ADR-138 | Automated: tests/unit/review/test_reviews.py |
| TS-REV-018 | `unit_review_scoring_skipped_below_minimum_sample` | Fewer than 20 measured picks never reach the model | FR-1531, ADR-138 | Automated: tests/unit/review/test_reviews.py |
| TS-REV-019 | `unit_review_scoring_accepts_bounded_suggestion_with_current_value` | An allow-listed, in-bounds change is accepted with the current value | FR-1531, ADR-138 | Automated: tests/unit/review/test_reviews.py |
| TS-REV-020 | `unit_review_scoring_rejects_unlisted_or_out_of_bounds` | Unknown paths, out-of-range, non-finite and non-integer values are rejected | FR-1531, ADR-138 | Automated: tests/unit/review/test_reviews.py |
| TS-REV-021 | `unit_review_scoring_rejects_unchanged_and_duplicate_paths` | A suggestion equal to the current value or a repeated path is rejected | FR-1531, ADR-138 | Automated: tests/unit/review/test_reviews.py |
| TS-REV-022 | `unit_review_scoring_digest_uses_five_day_rows_only` | The digest reports 5-day rows with hit rates in percent | FR-1531, ADR-138 | Automated: tests/unit/review/test_reviews.py |
| TS-REV-030 | `unit_review_service_stores_pick_run_and_weekly_scoring_rows` | One row per pick, one per run, and a first scoring review | FR-1529, FR-1530, ADR-138 | Automated: tests/unit/review/test_review_service.py |
| TS-REV-031 | `unit_review_service_rejected_rows_keep_reasons_not_text` | Rejected reviews keep their reasons and store no model text | FR-1532, ADR-138 | Automated: tests/unit/review/test_review_service.py |
| TS-REV-032 | `unit_review_service_scoring_runs_weekly` | A scoring review younger than 7 days is not repeated | FR-1531, ADR-138 | Automated: tests/unit/review/test_review_service.py |
| TS-REV-033 | `unit_review_service_never_raises` | A gateway outage stores error rows; a database failure is swallowed | FR-1532, ADR-138 | Automated: tests/unit/review/test_review_service.py |
| TS-REV-034 | `unit_review_orchestrator_hook_never_fails_run` | The post-publish hook is optional and swallows reviewer exceptions | FR-1532, ADR-138 | Automated: tests/unit/review/test_review_service.py |
| TS-REV-035 | `unit_review_build_reviewer_off_by_default` | No reviewer unless SUPERTRENDS_MODEL_REVIEW and the gateway provider | FR-1529, ADR-138 | Automated: tests/unit/review/test_review_service.py |
| TS-REV-036 | `unit_review_engine_never_imports_review` | No engine package imports supertrends.review | FR-1532, ADR-138 | Automated: tests/unit/review/test_review_service.py |
| TS-REV-037 | `unit_review_no_code_writes_scoring_yaml` | The review package and its CLI never open a file for writing | FR-1531, ADR-138 | Automated: tests/unit/review/test_review_service.py |
| TS-REV-040 | `unit_review_api_run_shows_accepted_reviews_only` | The run endpoint lists the latest accepted pick reviews and the run review | FR-1530, ADR-138 | Automated: tests/unit/review/test_review_api.py |
| TS-REV-041 | `unit_review_api_run_unknown_and_invalid` | An unknown run is 404; a malformed id is 422 | FR-1530, ADR-138 | Automated: tests/unit/review/test_review_api.py |
| TS-REV-042 | `unit_review_api_ticker_latest_accepted` | The ticker endpoint returns the newest accepted review or null | FR-1529, ADR-138 | Automated: tests/unit/review/test_review_api.py |
| TS-REV-043 | `unit_review_api_scoring_suggestions_for_owner` | Suggestions show current and suggested values and how to adopt by hand | FR-1531, ADR-138 | Automated: tests/unit/review/test_review_api.py |
| TS-REV-044 | `unit_review_api_is_read_only` | No review route accepts a write method | FR-1532, ADR-138 | Automated: tests/unit/review/test_review_api.py |
| TS-REV-045 | `unit_review_cli_off_exits_3_and_scoring_prints_without_writing` | Reviews off exit 3; `review scoring` prints suggestions, notice and disclaimer, text and JSON, and leaves scoring.yaml unchanged | FR-1531, ADR-138 | Automated: tests/unit/review/test_review_cli.py |
| TS-REV-050 | `it_model_reviews_defaults_and_checks`, `it_model_reviews_are_append_only` | Migration 0006: defaults fill in, unknown kind or status refused, UPDATE and DELETE rejected | FR-1532, ADR-138 | Automated: tests/integration/test_model_reviews_schema.py |

### 10.20.1 Ticker signals (TS-SIG)

| ID | Scenario name | Description | Spec ref | Status |
|---|---|---|---|---|
| TS-SIG-001 | `test_unusual_volume_flags_a_spike_and_counts_unusual_days` | Ratio, z-score, Watch or Alert, unusual days | FR-1550, S10-T16 | Automated: tests/unit/signals/test_widgets.py |
| TS-SIG-002 | `test_unusual_volume_needs_70_sessions` | Short history says so | FR-1550, S10-T16 | Automated: tests/unit/signals/test_widgets.py |
| TS-SIG-003 | `test_volatility_squeeze_detects_contraction_with_flat_price` | Squeeze flagged | FR-1551, S10-T16 | Automated: tests/unit/signals/test_widgets.py |
| TS-SIG-004 | `test_volatility_squeeze_ok_for_ordinary_bars` | No squeeze on ordinary bars | FR-1551, S10-T16 | Automated: tests/unit/signals/test_widgets.py |
| TS-SIG-005 | `test_stretched_flags_a_parabolic_run_with_poor_reward_to_risk` | ATR distance, RSI and reward to risk flags | FR-1552, S10-T16 | Automated: tests/unit/signals/test_widgets.py |
| TS-SIG-006 | `test_stretched_ok_in_a_calm_series_and_unavailable_when_short` | Calm series OK; short series unavailable | FR-1552, S10-T16 | Automated: tests/unit/signals/test_widgets.py |
| TS-SIG-007 | `test_relative_strength_compares_horizons_with_the_benchmark` | Three horizons, SPY only, says no sector | FR-1553, S10-T16 | Automated: tests/unit/signals/test_widgets.py |
| TS-SIG-008 | `test_earnings_graceful_without_data_and_watch_inside_the_window` | Not available without data; Watch within 5 days | FR-1554, S10-T16 | Automated: tests/unit/signals/test_widgets.py |
| TS-SIG-009 | `test_score_history_reports_change_band_moves_and_new_factors` | Change, band changes, new and dropped factors | FR-1555, S10-T16 | Automated: tests/unit/signals/test_widgets.py |
| TS-SIG-010 | `test_price_path_is_deterministic_hypothetical_and_ordered` | Fixed seed, p10 <= p50 <= p90, hypothetical | FR-1556, S10-T16 | Automated: tests/unit/signals/test_widgets.py |
| TS-SIG-011 | `test_not_available_lists_every_social_prompt` | Six prompts, social data provider note | FR-1557, S10-T16 | Automated: tests/unit/signals/test_widgets.py |
| TS-SIG-012 | `test_every_widget_has_a_guide_anchor` | Anchor per widget id | FR-1567, S10-T16 | Automated: tests/unit/signals/test_widgets.py |
| TS-SIG-013 | `test_no_engine_package_imports_signals` | No scoring, selection, runs, trading, indicators, data or narrative module imports `supertrends.signals` | FR-1558, S10-T16 | Automated: tests/unit/signals/test_widgets.py |

### 10.21 Scenario count summary

| Area | Prefix | Scenarios |
|---|---|---|
| Watchlist | TS-WL | 21 |
| Ingestion and data | TS-ING | 100 |
| Indicators | TS-IND | 168 |
| Scoring (12 factors plus framework) | TS-SCR | 238 |
| Regime and weights | TS-REG | 43 |
| Composite and confidence | TS-CMP | 48 |
| Selection | TS-SEL | 70 |
| Justification and narrative | TS-NAR | 73 |
| Track record | TS-TRK | 23 |
| Backtest | TS-BKT | 44 |
| API | TS-API | 91 |
| UI | TS-UI | 74 |
| CLI | TS-CLI | 24 |
| MCP and harnesses | TS-MCP | 27 |
| Operations and run state machine | TS-OPS | 52 |
| Deployment and packaging | TS-DEP | 191 |
| Security | TS-SEC | 42 |
| Accessibility | TS-A11Y | 15 |
| Paper trading | TS-TRD | 66 |
| Model reviews | TS-REV | 35 |
| Documentation | TS-DOC | 3 |
| Ticker signals | TS-SIG | 13 |

As built Sprint 9: the counts above were taken from the ID column of this file at the Sprint 9 audit (rows per prefix, 1,276 in all). No `scripts/count-scenarios.sh` exists. `tests/unit/test_spec_ids.py` fails CI when a `TS-` ID appears twice.

---

## 11. Test infrastructure and maintenance

### 11.1 Layout and runners

| Type | When | Runner | Location |
|---|---|---|---|
| Unit | Pure logic, no I/O | pytest, vitest | `tests/unit/`, `ui/src/**/*.test.tsx` |
| Golden | Indicator and factor math against fixed expected values | pytest | `tests/golden/` |
| Property | No look-ahead, bounds, invariants | pytest with hypothesis | `tests/unit/` |
| Integration | Real Postgres, mocked providers and LLM | pytest with testcontainers | `tests/integration/` |
| Smoke | Minimal end-to-end sanity against any deployment | pytest | `tests/smoke/` |
| E2E | Full user flows through the UI | Playwright | `ui/tests/e2e/` |
| Narrative eval | Guard and prompt quality | pytest plus `make narrative-eval` | `tests/narrative_eval/` |
| Regression | Every fixed bug | pytest, vitest | `tests/regression/` |

Shared fixtures live in `tests/fixtures/`. Providers and the LLM are always injected, never reached through the network.

### 11.2 Naming (Appendix G forms)

```
Unit:        test_{module}_{function}_{scenario}_{expected_outcome}
Integration: it_{component}_{operation}_{scenario}
Smoke:       smoke_{feature}_{minimal_assertion}
E2E:         e2e_{user_story_id}_{scenario}
Regression:  regression_{gh_issue_number}_{what_was_broken}
```

### 11.3 Regression test lifecycle

```
Bug reported -> GitHub issue created (type:bug)
  -> reproduction confirmed -> regression test written (FAILS)
  -> fix implemented -> regression test passes
  -> PR: regression test and fix in the same commit
  -> merged -> issue closed -> test runs in CI forever
```

Regression tests are never deleted.

### 11.4 Maintenance rules

1. **Scenario ownership.** The PR that adds or changes behavior adds or updates scenario rows in this file (PR template checkbox "TEST_PLAN.md scenarios added or updated"). The status moves `Deferred` to `Automated` in the PR that adds the test.
2. **Sprint end audit.** At the end of each sprint, the spec doc audit includes this file: every row for a feature shipped in the sprint is `Automated` or `Skipped` with a reason; none are silently dropped.
3. **Skipped rows.** Every `Skipped` row carries a written reason and a manual step. At S9-T04 each `Skipped` row has a recorded manual result in the release PR. The TradingView parity rows (TS-IND-021, TS-IND-022, TS-IND-141, TS-IND-142) may not remain skipped for v1.0.0.
4. **Golden files.** Changed only under the policy in section 5.5; `scripts/validate-fixtures.sh` runs in CI.
5. **Flaky tests.** A flaky test is a bug with `type:bug` and `priority:p1`. It is fixed or quarantined within one sprint with the reason recorded; retries are not used to hide non-determinism in scoring tests.
6. **Time and randomness.** Tests inject clocks and seeds. No test depends on the wall clock, the machine time zone, or locale.
7. **Hypothesis.** Seeds are derandomized in CI; the `nightly` profile (1000 examples) runs in `nightly.yml`. Every property failure becomes a regression test.
8. **Performance budgets.** The compute benchmark (NFR-001) and API latency check (NFR-004) are tests, not dashboards; they fail the build on regression. They run on 2 cores in CI to match the Stoke budget.
9. **Coverage.** `make coverage` runs unit and integration with `--cov` and `scripts/check_coverage.py .coverage-thresholds.toml`; thresholds are listed in section 3.
10. **CI jobs.** `lint-and-typecheck`, `unit-tests`, `coverage`, `integration-tests` (Postgres service container), `e2e-tests`, `build-image`, `kind-e2e` (PRs touching `src/`, `deploy/`, `Dockerfile`; pushes to `staging`), `harness-smoke-tests` (push to `staging`, tags), `flux-validate`, and `nightly`.
11. **Artifacts.** Playwright screenshots and traces upload on failure; `demo-report/` uploads from the demo job.
12. **Fixtures hygiene.** `scripts/validate-fixtures.sh` checks that recorded provider responses still match the provider models and that the synthetic dataset hash matches the committed hash.

### 11.5 Definition of Done (test related items)

- New scenarios added to this file before code; statuses current.
- Failing test written first and shown failing for the right reason.
- `make check` exits 0 with 0 warnings; `make coverage` meets thresholds.
- No test calls the network; no vendor data committed.

---

## 12. Manual QA checklist for release

Run against the staging build (and, for items marked P, again on production after deploy). Record results in the release PR. Hostnames and values are never pasted into public files.

### 12.1 Pre-flight

- [ ] `docs/GATE_DEBT.md` is empty and every sprint checklist is checked
- [ ] No `Deferred` rows remain in section 10; every `Skipped` row has a recorded manual result
- [ ] TradingView parity tests (TS-IND-021, TS-IND-022, TS-IND-141, TS-IND-142) are passing, not skipped (release blocker otherwise)
- [ ] `make coverage` meets every threshold in section 3
- [ ] `scripts/check-versions.sh` passes and the changelog section for the version, including a "Scoring" heading if `scoring.version` changed, is written

### 12.2 Smoke and demo

- [ ] `make up && make smoke` passes on the release candidate image (section 9.2)
- [ ] `make demo && make demo-verify` passes with every function PASS; the report shows one screenshot per screen
- [ ] kind install, `helm test`, and smoke pass (section 9.3)
- [ ] Stoke staging smoke passes (section 9.4); image digest recorded
- [ ] Rollback verified once (`flux suspend`, `helm rollback`, resume, smoke)
- [ ] P: production smoke passes after deploy by digest

### 12.3 Product review (owner)

- [ ] One full real-provider run reviewed: picks have evidence, narrative, invalidation level, and disclaimer
- [ ] Fewer than 3 buys or fewer than 2 sells is displayed as a valid result, not padded
- [ ] Spot check three tickers in TradingView against the chart: Supertrend line and direction agree on the latest bars
- [ ] Spot check one pick's factor table: contributions sum to the composite; adjustments listed match the regime and earnings state
- [ ] Narrative for three picks read by a human: no number or claim absent from the factor table; no certainty language
- [ ] LLM gateway down (scale to zero or block in staging): the run still publishes with template narratives and the UI shows the `template` source tag
- [ ] Stale data case: stop ingestion for one ticker; it is excluded, flagged, and never scored
- [ ] Track Record screen (automated by TS-UI-024 to TS-UI-026; confirm by eye on staging): sample sizes beside every statistic, "small sample" label under 20, losing picks as prominent as winners, backtest tab labeled hypothetical

### 12.4 UI, accessibility, and honesty

- [ ] Walk every screen (Today, Ticker, Watchlist, Track Record, Runs, Settings, date view) in dark and light themes at 100 percent and 200 percent zoom
- [ ] Disclaimer visible on every screen that shows a pick; footer shows "Copyright Serverless Ventures LLC. Noncommercial use only." with the license link
- [ ] Buy and sell distinguishable with a grayscale filter applied (TS-UI-008)
- [ ] Keyboard-only pass through Today and Ticker; chart data table reachable (TS-A11Y-007, TS-A11Y-009)
- [ ] Screen reader pass on Today and Ticker (TS-A11Y-013)
- [ ] Visual review of `demo-report/` screenshots (TS-UI-049)
- [ ] First meaningful paint of Today under 1.5 seconds on the tailnet with a warm API (NFR-003), measured and recorded

### 12.5 Security and privacy

- [ ] `docs/SECURITY_REVIEW.md` complete; zero high or critical findings; accepted mediums have a written rationale
- [ ] `gitleaks` over full history clean; `pip-audit`, `npm audit`, and Trivy clean at high and critical
- [ ] `kubectl logs` for API and a run job searched for the token and provider key prefixes: no matches (do not print the matches)
- [ ] Unauthenticated write calls rejected (`POST /api/v1/watchlist/items`, `DELETE /api/v1/watchlist/items/{symbol}`, `POST /api/v1/runs`, MCP write tools `supertrends_watchlist` add/remove and `supertrends_run` over HTTP)
- [ ] Request with an unlisted `Host` header rejected
- [ ] NetworkPolicy block verified with a test pod (TS-SEC-026)
- [ ] `cosign verify` succeeds for the image and the chart (TS-DEP-027)
- [ ] No public LoadBalancer or public ingress exists for the service
- [ ] Owner checklist entries confirmed: vendor plan permits intended use; securities-lawyer note acknowledged before any sharing

### 12.6 Performance and operations

- [ ] NFR-001 full run under 10 minutes for the 200-symbol seed on Stoke, excluding vendor rate-limit waits (TS-OPS-028)
- [ ] NFR-004 API p95 under 200 ms (TS-API-029) and NFR-010 memory ceilings (TS-OPS-027) recorded in `docs/PERFORMANCE.md`
- [ ] Grafana dashboard imports without errors and shows run duration, state, freshness, provider errors (TS-OPS-024)
- [ ] Alert rules loaded; the "no published run by 19:00 ET" rule verified with the promtool unit test
- [ ] Backup and restore round trip on staging

### 12.7 Release and post-release

- [ ] PR `staging` to `main` approved by the owner; annotated tag pushed; release workflow green
- [ ] Production overlay updated to the new chart version and image digest
- [ ] First scheduled production run publishes (TS-DEP-031)
- [ ] Back-merge `main` into `develop`; milestone closed; retrospective written
