# Supertrends Sprint Plan

**Version:** 1.0.0
**Date:** 2026-11-14

This plan seeds all 10 sprints of the Supertrends build. Every task has an ID, title, labels, estimate (S / M / L), dependencies, spec references, description, and acceptance criteria. Each sprint ends with a non-blocking checklist, and the plan ends with the Final Gate. Tasks may be added; tasks and checklist items may not be removed.

## How to use this plan

- Each task becomes one GitHub issue titled `[S{n}-T{nn}] {title}` in the milestone named exactly like its sprint (for example "Sprint 0: Scaffold").
- Labels, estimate, dependencies, description, and acceptance criteria are copied into the issue body. Acceptance criteria become the issue checklist.
- The issue-creation script parses this file. Task headings are exactly `### S{n}-T{nn}: {title}`; do not add other `### S` headings.
- Size labels: S is up to half a day, M is about one to two days, L is about three to five days.
- Spec references point to PRD functional requirement groups (Watchlist FR-0xx, Ingestion FR-1xx, Indicators FR-2xx, Scoring FR-3xx, Selection FR-4xx, Justification FR-5xx, Track record and backtest FR-6xx, UI FR-7xx, API/CLI/MCP FR-8xx, Operations FR-9xx), NFR IDs, ARCHITECTURE section numbers, and TEST_PLAN feature areas.
- At each sprint end, tick the sprint checklist boxes that pass. Log each unmet item in `docs/GATE_DEBT.md` and carry on.

## Sprint Start Protocol

1. Move all sprint issues from Backlog to In Progress on the project board.
2. Assign issues to yourself.
3. Pull latest `develop` and verify it is up to date with `staging`.
4. Pick the highest-priority unblocked issue.
5. Read the relevant PRD, ARCHITECTURE, and TEST_PLAN sections before writing code.
6. Add test scenarios for this feature to `docs/TEST_PLAN.md` before writing code.
7. Create a branch: `git checkout -b feature/s{n}-t{nn}-{short-slug} develop`.
8. Write failing tests first (TDD) and confirm they fail for the right reason.
9. Implement until tests pass.
10. Update `docs/TEST_PLAN.md` to mark new scenarios as Automated.
11. Update the relevant spec doc in the same branch if behavior changed.
12. Open a PR against `develop`. The PR description must state which spec sections were updated.
13. Wait for CI (lint, type-check, unit, integration, coverage threshold).
14. Merge.
15. Add the implementation comment and close the issue.
16. Pick the next issue.

## Spec Change Protocol

Any PR that changes user-facing behavior, API contracts, database schema, scoring rules, or architectural decisions must satisfy one of:

- **A, no spec change:** the PR description explicitly states "internal only, no spec change".
- **B, spec updated in same PR:** the relevant `docs/` file is updated alongside the code.
- **C, spec issue filed:** a separate GitHub issue is created before the code PR merges, scheduled in the current sprint, and closed within the same sprint.

Option C is not a deferral mechanism. Any change to a scoring formula, weight, or threshold is always option B and also bumps `scoring.version` in `config/scoring.yaml`.

## Test Scenario Generation Protocol

1. Open `docs/TEST_PLAN.md` and add scenarios for the feature before writing code.
2. Use the naming convention: `{type}_{module}_{operation}_{scenario}_{outcome}`.
3. Mark new scenarios as Deferred until the test is written, then Automated.
4. Scenarios too hard to automate: Skipped, with a written reason and a manual step.
5. The test file must have a test for every Automated scenario when the feature PR merges.

## Sprint End Protocol

1. All sprint issues closed, or moved to the next sprint with an explanation.
2. Run the sprint checklist and check each box that passes in `docs/SPRINT_PLAN.md`. Log each unmet item in `docs/GATE_DEBT.md` and carry on; do not stop. In the last sprint this step is the Final Gate and every item, including all earlier debt, must be green.
3. Spec doc audit: review all five docs for stale sections and update before proceeding.
4. Coverage check: `make coverage`, confirm it meets `.coverage-thresholds.toml`.
5. Merge `develop` into `staging` via PR.
6. Run the manual smoke checklist from `docs/TEST_PLAN.md` against the staging build (`make up && make smoke`; from Sprint 8 on, also against the Stoke staging namespace).
7. Document the sprint retrospective in `docs/RETROSPECTIVES.md`: what was built (links to closed issues), spec sections updated, tests added (counts by type), coverage delta, what worked, what did not, what to change.
8. Tag the staging build and push the tag. The runner depends on this exact tag name: `git tag sprint-{n}-complete && git push origin sprint-{n}-complete`.

## Definition of Done

A task is done when:

- Code implemented; `make build` succeeds.
- Unit tests written first and passing.
- `make check` exits 0 (ruff, ruff format check, mypy strict, eslint, tsc, with 0 warnings).
- Coverage has not dropped below thresholds.
- PR opened against `develop` with the issue linked.
- CI green.
- Spec doc changes committed in the same PR (or option A / C confirmed).
- New test scenarios added to TEST_PLAN.md.
- Implementation comment added to the issue before closing.

### Coverage thresholds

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

## Sprint Overview

| Sprint | Name | Duration | Goal |
|---|---|---|---|
| 0 | Scaffold | 1 week | Tooling, CI, empty shell, image skeleton, agent files |
| 1 | Data Layer | 1 week | Providers, storage, watchlist, ingestion |
| 2 | Indicator Engine | 1 week | Every indicator, golden-tested, no look-ahead |
| 3 | Scoring and Daily Picks | 2 weeks | The core feature: factors, composite, selection, daily run, API. First real image and chart |
| 4 | UI | 1 week | Design system and all screens on real data |
| 5 | Justification and Dynamic Weights | 1 week | Narratives, fundamentals overlay, regimes |
| 6 | Track Record and Backtest | 1 week | Outcomes, statistics, replay |
| 7 | CLI, MCP, Harnesses | 1 week | `supertrends` CLI, MCP server, Pi, Goose, OpenCode |
| 8 | Packaging and Stoke Deploy | 1 week | Full chart, OCI chart, Flux, staging on Stoke, deployment docs |
| 9 | Release v1.0.0 | 1 week | Hardening, QA, signed multi-arch release, production by digest |

---

## Sprint 0: Scaffold

**Milestone:** Sprint 0: Scaffold
**Duration:** 1 week
**Goal:** a repository where `make setup && make build && make check` passes on a clean clone, CI is green, and an empty image builds for both architectures.

### S0-T01: Repository layout and Python project

- **Labels:** `type:chore` `area:ci` `priority:p0` `size:M` `sprint:0`
- **Estimate:** M
- **Dependencies:** none
- **Spec references:** PRD: Operations FR-9xx; ARCHITECTURE: section 12 Repository Structure, section 10 Build and Deployment; TEST_PLAN: Build and tooling scenarios

**Description:**
Create the tree in Appendix B. `pyproject.toml` with uv, package `supertrends` under `src/`, Python 3.12, ruff, mypy strict, pytest, pytest-cov, hypothesis. A `supertrends` console entry point that prints version and commit.

**Acceptance criteria:**
- [x] `uv sync --locked` works on a clean clone
- [x] `supertrends --version` prints `supertrends {VERSION} ({commit})`
- [x] `mypy --strict src` passes on the empty package

### S0-T02: UI project

- **Labels:** `type:chore` `area:ui` `priority:p0` `size:S` `sprint:0`
- **Estimate:** S
- **Dependencies:** none
- **Spec references:** PRD: UI FR-7xx; ARCHITECTURE: section 12 Repository Structure, section 10 Build and Deployment; TEST_PLAN: UI scenarios

**Description:**
`ui/` with Vite, React, TypeScript strict, ESLint, Vitest, Playwright installed. A single placeholder route.

**Acceptance criteria:**
- [x] `npm --prefix ui ci && npm --prefix ui run build` produces `ui/dist`
- [x] `npm --prefix ui run lint` and `type-check` exit 0 with 0 warnings

### S0-T03: Root Makefile

- **Labels:** `type:chore` `area:ci` `priority:p0` `size:M` `sprint:0`
- **Estimate:** M
- **Dependencies:** S0-T01, S0-T02
- **Spec references:** PRD: Operations FR-9xx; ARCHITECTURE: section 10 Build and Deployment; TEST_PLAN: Build and tooling scenarios

**Description:**
Create the root `Makefile` exactly as specified in Build and Deployment, with `make help`. Targets that depend on later sprints exist now and print "not available until Sprint N" with exit 0.

**Acceptance criteria:**
- [x] `make help` lists every required target
- [x] `make setup`, `make build`, `make check` pass on a clean clone

### S0-T04: Version source of truth and scripts

- **Labels:** `type:chore` `area:ci` `priority:p0` `size:S` `sprint:0`
- **Estimate:** S
- **Dependencies:** S0-T01, S0-T02
- **Spec references:** PRD: Operations FR-9xx; ARCHITECTURE: section 10 Build and Deployment (Versioning); TEST_PLAN: Build and tooling scenarios

**Description:**
Root `VERSION` file containing `0.1.0`. `scripts/check-versions.sh`, `scripts/extract-changelog.sh`, `CHANGELOG.md` with an `[Unreleased]` section. See Versioning.

**Acceptance criteria:**
- [x] `scripts/check-versions.sh` exits 0
- [x] changing `ui/package.json` version alone makes it exit 1 naming that file

### S0-T05: CI pipeline

- **Labels:** `type:chore` `area:ci` `priority:p0` `size:M` `sprint:0`
- **Estimate:** M
- **Dependencies:** S0-T03
- **Spec references:** PRD: Operations FR-9xx; NFR: security and supply chain; ARCHITECTURE: section 10 Build and Deployment, section 9 Security Model; TEST_PLAN: CI scenarios

**Description:**
`.github/workflows/ci.yml` with jobs `lint-and-typecheck`, `unit-tests`, `coverage`, `integration-tests` (Postgres service container), `e2e-tests` (placeholder until Sprint 4), `build-image` (buildx, amd64 and arm64, no push on PRs). Dependabot for pip, npm, GitHub Actions, and Docker. `pip-audit` and `npm audit --audit-level=high` in CI.

**Acceptance criteria:**
- [x] CI is green on `develop`
- [x] a PR with a lint error fails `lint-and-typecheck`
- [x] the image job builds both architectures

### S0-T06: Dockerfile skeleton and Compose

- **Labels:** `type:chore` `area:deploy` `priority:p0` `size:M` `sprint:0`
- **Estimate:** M
- **Dependencies:** S0-T03
- **Spec references:** PRD: Operations FR-9xx; NFR: container hardening; ARCHITECTURE: section 10 Build and Deployment, section 9 Security Model; TEST_PLAN: Deployment and smoke scenarios

**Description:**
Multi-stage `Dockerfile` in the shape given in Build and Deployment, building the placeholder UI and the empty API. `deploy/compose/docker-compose.local.yml` with Postgres and the app.

**Acceptance criteria:**
- [x] `make image` builds
- [x] the container runs as non-root with a read-only root filesystem
- [x] `make up` then `curl -fsS localhost:8080/healthz` returns `{"status":"ok"}`
- [x] `make down` cleans up

### S0-T07: Agent harness files

- **Labels:** `type:docs` `area:ci` `priority:p1` `size:M` `sprint:0`
- **Estimate:** M
- **Dependencies:** S0-T03
- **Spec references:** PRD: Operations FR-9xx; ARCHITECTURE: section 12 Repository Structure; TEST_PLAN: Build and tooling scenarios

**Description:**
Generate `.gitignore`, `AGENTS.md`, `CLAUDE.md`, `SKILLS.md`, `SOUL.md`, `.agent/skills/run-tests/` and `.agent/skills/check-types/` (each with `SKILL.md` and `run.sh`), per Appendix J. `.gitignore` includes `logs/`.

**Acceptance criteria:**
- [x] each file contains every required section
- [x] both skill `run.sh` scripts exit 0
- [x] `runner.mk`, `run-supertrends.sh`, `run-supertrends-status.sh` are untouched and not ignored

### S0-T08: License and community files

- **Labels:** `type:docs` `area:ci` `priority:p1` `size:S` `sprint:0`
- **Estimate:** S
- **Dependencies:** S0-T01, S0-T02
- **Spec references:** PRD: Operations FR-9xx; NFR: licensing and compliance; ARCHITECTURE: section 9 Security Model, section 12 Repository Structure; TEST_PLAN: CI scenarios

**Description:**
`LICENSE` (the unmodified PolyForm Noncommercial License 1.0.0 text, fetched from polyformproject.org, never retyped or edited, preceded only by the line "Required Notice: Copyright 2026 Serverless Ventures LLC (https://serverlessvc.com)"), `COPYRIGHT` (Copyright 2026 Serverless Ventures LLC, a Delaware limited liability company formed on November 26, 2024; the copyright year is the year this software was first published, 2026, not the formation year; all rights reserved except as granted in LICENSE; noncommercial use only; commercial licenses from legal@serverlessvc.com), `COMMERCIAL.md` (plain-language summary: what counts as noncommercial, examples of commercial use that need a license, how to ask for one; states that commercial licenses are governed by Delaware law and that LICENSE controls if the two differ), `CLA.md` (governed by Delaware law; names the company as "Serverless Ventures LLC, a Delaware limited liability company formed on November 26, 2024"; individual contributor license agreement granting Serverless Ventures LLC the right to relicense; base it on a standard template such as the Apache ICLA adapted for this project and flag it in the owner checklist for legal review), a CLA check in CI, SPDX headers on every source file with `scripts/check-spdx.sh`, `CONTRIBUTING.md` (dev setup, TDD and spec rules, Conventional Commits, CLA requirement), `CODE_OF_CONDUCT.md` (Contributor Covenant), `SECURITY.md` (private vulnerability reporting through GitHub Security Advisories, contact legal@serverlessvc.com), `THIRD_PARTY_LICENSES.md` generated by `scripts/gen-third-party-licenses.sh` from the Python and npm lock files, `DISCLAIMER.md` with the text from Security Guidelines.

**Acceptance criteria:**
- [x] files exist
- [x] the license script runs in CI and fails if a dependency has a license outside the allowlist (MIT, BSD, Apache-2.0, ISC, PSF, MPL-2.0, and LGPL for unmodified libraries such as psycopg), and fails on GPL, AGPL, SSPL, or unknown, because strong-copyleft dependencies cannot be combined with a noncommercial license
- [x] `scripts/check-spdx.sh` fails on a source file without the SPDX header
- [ ] a PR from a non-owner account without a signed CLA is blocked (not met: the `cla` check fails such a PR but is not yet a required status check; owner checklist #18 and #19, docs/GATE_DEBT.md GD-001)

### S0-T09: Config and settings skeleton

- **Labels:** `type:feature` `area:scoring` `priority:p1` `size:S` `sprint:0`
- **Estimate:** S
- **Dependencies:** S0-T01
- **Spec references:** PRD: Scoring FR-3xx; ARCHITECTURE: section 13 Configuration, section 3 Decision Log; TEST_PLAN: Scoring configuration scenarios

**Description:**
`config/scoring.yaml` with every default from the Signal Engine Specification, a pydantic settings model, a JSON schema export, and a `config_hash` function (sha256 of the canonical JSON).

**Acceptance criteria:**
- [x] loading the default file succeeds
- [x] an unknown key or out-of-range weight fails with a message naming the key
- [x] the hash is stable across key order

### S0-T10: Stoke inventory script

- **Labels:** `type:chore` `area:deploy` `priority:p1` `size:S` `sprint:0`
- **Estimate:** S
- **Dependencies:** S0-T03
- **Spec references:** PRD: Operations FR-9xx; ARCHITECTURE: section 10 Build and Deployment (Stoke profile), section 9 Security Model; TEST_PLAN: Deployment and smoke scenarios

**Description:**
`scripts/stoke-inventory.sh` that, given a kubeconfig, writes `private/STOKE_INVENTORY.md` (git-ignored: it describes a real cluster and must never be committed to this public repository) classifying each dependency as REUSE, UPGRADE, INSTALL, or NOT NEEDED (see Build and Deployment, Stoke profile). It is read-only: `kubectl get` and `flux get` only.

**Acceptance criteria:**
- [x] with no kubeconfig it writes the table with every row "UNKNOWN: run against the cluster" and exits 0
- [x] `shellcheck` passes
- [x] the owner checklist has an entry asking the owner to run it

### Sprint 0 checklist (non-blocking; unmet items go to docs/GATE_DEBT.md)

- [x] `make setup && make build && make check` pass on a clean clone (proven in CI)
- [x] CI green on `develop` and `staging`
- [x] Image builds for `linux/amd64` and `linux/arm64` in CI
- [x] `make up`, `/healthz`, `make down` work
- [x] All agent harness files and legal files present
- [x] `scripts/check-versions.sh` passes
- [x] Five spec docs audited and current
- [x] Retrospective written; tag `sprint-0-complete` pushed

Checklist run 2026-11-15. All eight items pass. One task-level criterion is unmet and is logged in `docs/GATE_DEBT.md` (GD-001: S0-T08 CLA check not yet merge-blocking).

---

## Sprint 1: Data Layer

**Milestone:** Sprint 1: Data Layer
**Duration:** 1 week
**Goal:** bars and fundamentals for a watchlist land in Postgres, correctly adjusted, with quality flags, from a pluggable provider.

### S1-T01: Database schema and migrations

- **Labels:** `type:feature` `area:data` `priority:p0` `size:M` `sprint:1`
- **Estimate:** M
- **Dependencies:** S0-T01
- **Spec references:** PRD: Ingestion FR-1xx; ARCHITECTURE: section 5 Database Schema; TEST_PLAN: Data layer and schema scenarios

**Description:**
SQLAlchemy 2 models and Alembic migrations for: `tickers`, `watchlists`, `watchlist_items`, `bars_daily`, `bars_intraday`, `fundamentals`, `earnings_calendar`, `runs`, `indicator_snapshots`, `factor_scores`, `recommendations`, `narratives`, `outcomes`, `config_versions`, `provider_calls`. Composite primary keys on (ticker, ts) for bars. `recommendations` and `factor_scores` are append-only (enforced by a trigger that rejects UPDATE and DELETE).

**Acceptance criteria:**
- [x] `alembic upgrade head` and `downgrade base` both succeed on an empty database (#118)
- [x] the append-only trigger rejects an UPDATE in an integration test (#118)

### S1-T02: Provider interfaces

- **Labels:** `type:feature` `area:data` `priority:p0` `size:S` `sprint:1`
- **Estimate:** S
- **Dependencies:** S0-T09
- **Spec references:** PRD: Ingestion FR-1xx; ARCHITECTURE: section 7 Provider Interfaces; TEST_PLAN: Provider contract scenarios

**Description:**
`MarketDataProvider` (daily bars, intraday bars, splits and dividends, capability flags `intraday`, `trades`, `adjusted`), `FundamentalsProvider` (quarterly financials, forward estimates if available, earnings dates), both as Protocols with typed results. A registry selects providers from settings.

**Acceptance criteria:**
- [x] a fake provider passes the shared contract test suite (#117)
- [x] an unknown provider name fails at startup with a clear message (#117)

### S1-T03: Fixture provider

- **Labels:** `type:feature` `area:data` `priority:p0` `size:M` `sprint:1`
- **Estimate:** M
- **Dependencies:** S1-T02
- **Spec references:** PRD: Ingestion FR-1xx; ARCHITECTURE: section 7 Provider Interfaces; TEST_PLAN: Provider contract scenarios, Fixture dataset scenarios

**Description:**
A deterministic synthetic generator (seeded geometric Brownian motion with regime switches, gaps, a split, and volume patterns) that produces 3 years of daily and 30 days of 5-minute bars for 12 synthetic tickers plus `SPY` and `QQQ` stand-ins. No vendor data is committed to the repository. This provider powers dev, CI, kind, and the smoke suite.

**Acceptance criteria:**
- [x] same seed produces identical bars (#120)
- [x] the dataset includes at least one trending, one ranging, and one reversing ticker by construction, asserted in tests (#120)

### S1-T04: Massive (formerly Polygon.io) provider

- **Labels:** `type:feature` `area:data` `priority:p0` `size:L` `sprint:1`
- **Estimate:** L
- **Dependencies:** S1-T02
- **Spec references:** PRD: Ingestion FR-1xx; NFR: secrets handling, provider rate limits; ARCHITECTURE: section 7 Provider Interfaces, section 9 Security Model; TEST_PLAN: Provider contract scenarios

**Description:**
REST adapter for daily aggregates, 5-minute aggregates, splits, dividends, and financials. Base URL is configurable (`https://api.massive.com` default; `https://api.polygon.io` is the legacy host). Token-bucket rate limiter with a configurable calls-per-minute (default 5, the free-tier limit; verify the current plan limits at implementation time), exponential backoff with jitter on 429 and 5xx, response caching by (endpoint, params), and every call recorded in `provider_calls`. The seed watchlist has about 200 symbols, so daily updates must use the grouped daily bars endpoint (one call returns the whole market for a date) with per-ticker calls only for backfill, corporate actions, and intraday bars; record in the owner checklist that a paid plan is likely needed for 5-minute bars on 200 symbols. Tests use recorded, scrubbed fixtures; no test calls the network.

**Acceptance criteria:**
- [x] contract tests pass (#121)
- [x] a 429 sequence is retried and succeeds (#121)
- [x] the API key never appears in logs, errors, or `provider_calls` (#121; the key is never part of a `CallRecord`, and `sanitize` drops credential-named parameters before #128's `DbCallRecorder` writes `provider_calls`)
- [x] with no key configured the provider reports `unconfigured` and the app still starts on the fixture provider (#121)

### S1-T05: Second provider adapter

- **Labels:** `type:feature` `area:data` `priority:p2` `size:M` `sprint:1`
- **Estimate:** M
- **Dependencies:** S1-T02
- **Spec references:** PRD: Ingestion FR-1xx; ARCHITECTURE: section 7 Provider Interfaces, section 3 Decision Log; TEST_PLAN: Provider contract scenarios

**Description:**
One alternate provider behind the same interface so the product is not tied to a single vendor. Choose between Alpaca Market Data and Tiingo by reading their current docs and terms at implementation time; record the choice as an ADR. Fundamentals may come from a different vendor than bars (for example Financial Modeling Prep); the registry allows mixing.

**Acceptance criteria:**
- [x] contract tests pass with recorded fixtures (#119)
- [x] switching `SUPERTRENDS_MARKET_PROVIDER` changes the active provider with no code change (#119)

### S1-T06: Ingestion service

- **Labels:** `type:feature` `area:data` `priority:p0` `size:L` `sprint:1`
- **Estimate:** L
- **Dependencies:** S1-T01, S1-T03
- **Spec references:** PRD: Ingestion FR-1xx; ARCHITECTURE: section 4 Data Flows, section 5 Database Schema; TEST_PLAN: Ingestion scenarios

**Description:**
`supertrends ingest` and an internal function used by runs: incremental fetch per ticker (from last stored bar), upsert, corporate-action handling (on a new split, refetch the full adjusted history for that ticker), weekly resample, and a data-quality pass that sets `ok`, `degraded`, `stale` (latest daily bar older than the last completed session), or `insufficient_history`. Trading calendar from `exchange_calendars` (XNYS), including half days and holidays.

**Acceptance criteria:**
- [x] re-running ingestion is idempotent (#124)
- [x] a simulated split triggers a full refetch (#124)
- [x] a holiday does not mark tickers stale (#124)
- [x] a ticker with a gap of more than 3 sessions is flagged `degraded` (#124)

### S1-T07: Watchlist service and API

- **Labels:** `type:feature` `area:api` `area:data` `priority:p0` `size:M` `sprint:1`
- **Estimate:** M
- **Dependencies:** S1-T01
- **Spec references:** PRD: Watchlist FR-0xx, API FR-8xx; ARCHITECTURE: section 6.1 HTTP, section 5 Database Schema; TEST_PLAN: Watchlist scenarios

**Description:**
CRUD for one default watchlist plus named groups. Symbol validation against the provider's reference data (or a permissive regex on the fixture provider). Seed on first start: the 14 groups and 200 unique symbols in Appendix L, written to `config/watchlist.seed.yaml`, following the seed rules there (many-to-many group membership, provider validation, `unresolved` and `needs_review` handling, VIX not scored, crypto file kept but not ingested). Hard cap 300 tickers. `SPY` and `QQQ` are always ingested as benchmarks even if removed from the watchlist.

**Acceptance criteria:**
- [x] endpoints in the API contract behave as specified (#123)
- [x] adding ticker 301 returns 422 (#123)
- [x] the seed loads all 14 groups (#123)
- [x] a symbol in three groups is stored once with three memberships (#123)
- [x] an unresolvable seed symbol is recorded as `unresolved` with a reason and excluded, never substituted (met in Sprint 9 by #256: migration 0003 allows `watchlist_seed_unresolved` with reason `invalid_symbol_format`, so `000660` is stored as `unresolved`; GD-005 resolved)
- [x] write endpoints require the bearer token; read endpoints do not (#123)

### S1-T08: API skeleton and observability base

- **Labels:** `type:feature` `area:api` `area:observability` `priority:p1` `size:M` `sprint:1`
- **Estimate:** M
- **Dependencies:** S1-T01
- **Spec references:** PRD: API FR-8xx, Operations FR-9xx; NFR: observability, secrets handling; ARCHITECTURE: section 6.1 HTTP, section 11 Observability, section 9 Security Model; TEST_PLAN: API and observability scenarios

**Description:**
FastAPI app with `/healthz` (process up), `/readyz` (database reachable, migrations at head), `/metrics` (Prometheus), structured JSON logs via structlog with a request ID, and RFC 9457 problem responses. Settings from environment with the `SUPERTRENDS_` prefix.

**Acceptance criteria:**
- [x] `/readyz` returns 503 when the database is down (#122)
- [x] logs are valid JSON lines (#122)
- [x] no log line contains a secret (tested by a log-scrubbing unit test) (#122)

### Sprint 1 checklist (non-blocking; unmet items go to docs/GATE_DEBT.md)

All eight Sprint 1 tasks are merged to `develop` (#117 to #124, plus #127 for CI and #128 for provider-call recording) and promoted to `staging` (#129).

- [x] `supertrends ingest` on the fixture provider fills the database; a second run changes nothing (`develop` f9ffd93 on local Postgres 17, 2026-11-15: `db migrate`, `watchlist seed`, then `ingest --symbols` for the 10 fixture symbols plus SPY and QQQ, run twice. Both runs left the same row counts, 9,072 daily, 28,080 intraday, 128 fundamentals, and 20 earnings, and the same `bars_daily` checksum. Also automated as `it_cli_ingest_fills_database_and_second_run_changes_nothing`)
- [x] Provider contract tests pass for fixture, Massive, and the alternate provider (#120, #121, #119; green on `develop`)
- [x] Watchlist API works end to end against Postgres in CI (`integration-tests` job green on `develop` and on the `staging` promotion #129)
- [x] No test touches the network (CI runs with outbound network blocked for the test step). Met: pytest-socket blocks every non-localhost socket in all test runs (#117), and the CI test step runs with an OS-level outbound block since #149 (GD-003 resolved)
- [x] `make up && make smoke` pass (3 of 3 on `develop` 0304bd8 and on `staging` a6bc05d, 2026-11-15)
- [x] Coverage thresholds met; spec docs audited (`staging` a6bc05d: Python 96% line and branch, 3,146 statements, every per-directory threshold met; audit notes in docs/RETROSPECTIVES.md)
- [x] Retrospective written; tag `sprint-1-complete` pushed (on the `staging` promotion of this checklist)

Checklist run 2026-11-15. Six of seven items pass. One task criterion is unmet (S1-T07 unresolved seed symbols, GD-005). Unmet and process items are in `docs/GATE_DEBT.md`: GD-003, GD-005, GD-006, GD-008, and GD-012 to GD-014 are open; GD-002, GD-004, GD-007, and GD-009 to GD-011 are resolved.

---

## Sprint 2: Indicator Engine

**Milestone:** Sprint 2: Indicator Engine
**Duration:** 1 week
**Goal:** every indicator in the Signal Engine Specification implemented as pure, vectorized, tested functions with no look-ahead.

All indicator functions live in `src/supertrends/indicators/`, take a pandas DataFrame or numpy arrays, return arrays of the same length with NaN during warm-up, and have no I/O.

### S2-T01: Primitives

- **Labels:** `type:feature` `area:indicators` `priority:p0` `size:M` `sprint:2`
- **Estimate:** M
- **Dependencies:** S1-T03
- **Spec references:** PRD: Indicators FR-2xx; ARCHITECTURE: section 2 Component Responsibilities; TEST_PLAN: Indicators scenarios

**Description:**
`sma`, `ema`, `rma`, `stdev`, `true_range`, `atr`, `rsi`, `obv`, `percentile_rank`, `linreg_slope`, `pivots` (confirmed, width parameter), `zigzag`, `resample_weekly`.

**Acceptance criteria:**
- [x] each matches a hand-computed fixture to 1e-9 (#131)
- [x] `pivots` never marks a pivot fewer than `width` bars from the end (#131)

### S2-T02: Supertrend with TradingView parity

- **Labels:** `type:feature` `area:indicators` `priority:p0` `size:L` `sprint:2`
- **Estimate:** L
- **Dependencies:** S2-T01
- **Spec references:** PRD: Indicators FR-2xx; ARCHITECTURE: section 2 Component Responsibilities; TEST_PLAN: Indicators scenarios (Supertrend golden and parity)

**Description:**
Implement Factor 1's formula exactly. Golden fixtures: (a) a hand-computed 40-bar case covering both flip directions and band ratcheting; (b) TradingView parity files. For (b), add an owner checklist entry: export from TradingView, for two tickers on the daily chart, a CSV with OHLCV plus the built-in Supertrend (10, 3) columns, and place them in `tests/golden/tradingview/`. Until they exist the parity test is skipped with a visible reason, and the sprint checklist records that. When present, the test asserts the line matches within 0.01 and the direction matches on every bar after a 100-bar warm-up.

**Acceptance criteria:**
- [x] hand-computed fixture passes (#137)
- [x] parity test passes or is skipped pending owner files (#137; skipped, docs/OWNER_CHECKLIST.md #3, GD-016)
- [x] property test: direction is always +1 or -1 after warm-up, and the line is below close when up and above close when down (#137)

### S2-T03: Trend and momentum indicators

- **Labels:** `type:feature` `area:indicators` `priority:p0` `size:M` `sprint:2`
- **Estimate:** M
- **Dependencies:** S2-T01
- **Spec references:** PRD: Indicators FR-2xx; ARCHITECTURE: section 2 Component Responsibilities; TEST_PLAN: Indicators scenarios

**Description:**
SMA 20 / 50 / 200 with slope and cross detection, MACD (12, 26, 9) daily and weekly, ADX(14) with +DI and -DI.

**Acceptance criteria:**
- [x] fixtures match to 1e-6 (#134)
- [x] cross detection reports the bar index of the cross (#134)

### S2-T04: Divergence detector

- **Labels:** `type:feature` `area:indicators` `priority:p0` `size:L` `sprint:2`
- **Estimate:** L
- **Dependencies:** S2-T01
- **Spec references:** PRD: Indicators FR-2xx; ARCHITECTURE: section 2 Component Responsibilities; TEST_PLAN: Indicators scenarios (divergence)

**Description:**
Regular and hidden, bullish and bearish, for RSI, MACD histogram, and OBV, on daily and weekly, using confirmed pivots only. Returns typed divergence records with both pivot bars, prices, and oscillator values.

**Acceptance criteria:**
- [x] constructed fixtures for each of the four types are detected (#135)
- [x] a divergence whose second pivot is not yet confirmed is not reported (#135)
- [x] no false detection on a monotonic series (#135)

### S2-T05: Mean reversion and volatility indicators

- **Labels:** `type:feature` `area:indicators` `priority:p0` `size:M` `sprint:2`
- **Estimate:** M
- **Dependencies:** S2-T01
- **Spec references:** PRD: Indicators FR-2xx; ARCHITECTURE: section 2 Component Responsibilities; TEST_PLAN: Indicators scenarios

**Description:**
Bollinger (20, 2), %B, bandwidth and its percentile rank, z-score, ATR%, ATR% rank, HV20, squeeze and expansion flags.

**Acceptance criteria:**
- [x] fixtures match (#132)
- [x] rank functions use only trailing windows (#132)

### S2-T06: Fibonacci and support / resistance

- **Labels:** `type:feature` `area:indicators` `priority:p0` `size:L` `sprint:2`
- **Estimate:** L
- **Dependencies:** S2-T01
- **Spec references:** PRD: Indicators FR-2xx; ARCHITECTURE: section 2 Component Responsibilities; TEST_PLAN: Indicators scenarios (Fibonacci, support and resistance)

**Description:**
ZigZag leg selection, retracement and extension levels, level clustering with strength, nearest support and resistance, breakout and breakdown detection, 52-week high and low.

**Acceptance criteria:**
- [x] on a constructed up-leg-then-pullback fixture, the 61.8 level is within 1e-6 of the expected price (#133)
- [x] clusters merge pivots within 0.5 ATR (#133)
- [x] a breakout is only flagged on the bar it happens (#133)

### S2-T07: Volume indicators and estimated order flow

- **Labels:** `type:feature` `area:indicators` `priority:p0` `size:M` `sprint:2`
- **Estimate:** M
- **Dependencies:** S2-T01
- **Spec references:** PRD: Indicators FR-2xx; ARCHITECTURE: section 2 Component Responsibilities; TEST_PLAN: Indicators scenarios (volume and order flow)

**Description:**
Volume oscillator (5, 10), relative volume, CMF(20), accumulation and distribution days, intraday buy / sell split and daily delta, with the `intraday` and `daily_estimate` quality paths.

**Acceptance criteria:**
- [x] buy plus sell equals volume for every bar (#136)
- [x] the zero-range bar rule is covered (#136)
- [x] the daily fallback is used and flagged when intraday bars are missing (#136)

### S2-T08: No-look-ahead and determinism harness

- **Labels:** `type:test` `area:indicators` `priority:p0` `size:M` `sprint:2`
- **Estimate:** M
- **Dependencies:** S2-T02, S2-T03, S2-T04, S2-T05, S2-T06, S2-T07, S2-T10
- **Spec references:** PRD: Indicators FR-2xx; NFR-001 compute budget; ARCHITECTURE: section 2 Component Responsibilities; TEST_PLAN: Indicators scenarios (no look-ahead, determinism, benchmark)

**Description:**
A hypothesis property test applied to every public indicator: computing on `bars[:t]` yields the same values for indexes below `t - confirm_lag` as computing on the full series. A determinism test hashes all outputs for the fixture dataset and compares to a committed hash. A benchmark test enforces NFR-001's compute budget.

**Acceptance criteria:**
- [x] all indicators are registered with the harness (a test fails if a public indicator function is missing from the registry) (#138)
- [x] the benchmark passes in CI on 2 cores (#138)

### S2-T09: Indicator snapshot persistence

- **Labels:** `type:feature` `area:data` `area:indicators` `priority:p1` `size:S` `sprint:2`
- **Estimate:** S
- **Dependencies:** S2-T08, S1-T01
- **Spec references:** PRD: Indicators FR-2xx; ARCHITECTURE: section 5 Database Schema, section 4 Data Flows; TEST_PLAN: Indicators scenarios (snapshot persistence)

**Description:**
Compute-all function producing one snapshot row per ticker per date (JSONB of indicator values plus levels), stored in `indicator_snapshots` with the config hash.

**Acceptance criteria:**
- [x] snapshot for the fixture dataset round-trips (#139)
- [x] recomputing with the same inputs produces an identical JSON document (#139)

### S2-T10: Ripster EMA Clouds with TradingView parity

- **Labels:** `type:feature` `area:indicators` `priority:p0` `size:M` `sprint:2`
- **Estimate:** M
- **Dependencies:** S2-T01
- **Spec references:** PRD: Indicators FR-2xx (FR-224); ARCHITECTURE: section 2 Component Responsibilities; TEST_PLAN: Indicators scenarios (Ripster EMA Clouds golden and parity)

**Description:**
Implement Factor 12's clouds exactly: the five EMA pairs on `hl2`, cloud top, bottom and direction, `pos`, `stack`, `rc_bars_since_stack_flip`, the 8/9 pullback test, and the weekly 34/50 direction. Golden fixtures: (a) a hand-computed case covering a stack flip in each direction, close inside a cloud, and a held and a failed 8/9 pullback; (b) TradingView parity files. For (b), add an owner checklist entry: export, for the same two tickers as S2-T02, a daily CSV with OHLCV plus the Ripster EMA Clouds plots at default settings, into `tests/golden/tradingview/`. Until they exist the parity test is skipped with a visible reason. When present, the test computes on the export's own bars and asserts each EMA matches within 0.01 and each cloud direction matches on every bar after a 200-bar warm-up.

**Acceptance criteria:**
- [x] hand-computed fixture passes (#144)
- [x] parity test passes or is skipped pending owner files (#144: skipped, docs/OWNER_CHECKLIST.md #3 open, GD-018)
- [x] property test: `top >= bot` always, and `stack` is nonzero only when the 5/12 and 34/50 clouds do not overlap (#144)

### Sprint 2 checklist (non-blocking; unmet items go to docs/GATE_DEBT.md)

First filled in at sprint end on the integrated tip of the stacked PRs (#139 branch, 67de23a). The owner then merged #131 to #140. Re-run on 2026-11-15 on the S2-T10 tip (#144, ca1a461), which is `develop` plus S2-T10. The agent's `gh pr merge` is still denied, so #144 and the promotion PR #145 wait on the owner (docs/OWNER_CHECKLIST.md #26, GD-015).

- [x] Every indicator in the specification is implemented and registered with the no-look-ahead harness (#131 to #138: 56 indicators registered, 21 exempt names with reasons; TS-IND-091 fails on an unregistered public function)
- [x] Supertrend hand-computed fixture passes; TradingView parity passes, or is skipped with the owner checklist entry open (#137: TS-IND-020 passes; TS-IND-021 and 022 skipped, docs/OWNER_CHECKLIST.md #3 open, GD-016)
- [x] Ripster EMA Clouds hand-computed fixture passes; TradingView parity passes, or is skipped with the owner checklist entry open (#144: TS-IND-133 passes; TS-IND-141 and 142 skipped, docs/OWNER_CHECKLIST.md #3 open, GD-018)
- [x] Determinism hash committed and checked in CI (#138: `tests/golden/determinism.sha256`, floats at 10 significant digits per ADR-056; the synthetic dataset hash is checked by `scripts/validate-fixtures.sh` in CI)
- [x] Indicator coverage at or above 95 percent (99 percent, 1,264 statements with S2-T10; total 97 percent with Postgres, 712 passed)
- [x] Compute benchmark within budget (TS-IND-094: 200 tickers x 756 bars in 2.75 s locally against the 60 s budget; passes in CI)
- [x] `make up && make smoke` pass; spec docs audited (spec docs audited in #140 and again for S2-T10 in #144; smoke passed 3 of 3 on the `staging` build 2831814 after #145, 2026-11-17)
- [x] Retrospective written; tag `sprint-2-complete` pushed (retrospective in #140, extended in #144 and the close-out PR; `sprint-2-complete` pushed on `staging` 2831814, 2026-11-17)

---

## Sprint 3: Scoring and Daily Picks

**Milestone:** Sprint 3: Scoring and Daily Picks
**Duration:** 2 weeks
**Goal:** a scheduled or manual run produces the top 3 buys and top 2 sells with structured evidence, served by the API. The real image and a minimal Helm chart install on kind in CI.

### S3-T01: Factor framework

- **Labels:** `type:feature` `area:scoring` `priority:p0` `size:M` `sprint:3`
- **Estimate:** M
- **Dependencies:** S2-T09
- **Spec references:** PRD: Scoring FR-3xx; ARCHITECTURE: section 2 Component Responsibilities, section 13 Configuration; TEST_PLAN: Scoring scenarios

**Description:**
A `Factor` protocol (`id`, `compute(snapshot, context) -> FactorResult`), `FactorResult` (score, evidence list, quality), a registry, and reason templates. Scores are validated to be within -100 to 100.

**Acceptance criteria:**
- [x] a factor returning 101 raises in tests (#148: `test_unit_factor_result_score_101_raises_validation_error`, TS-SCR-001)
- [x] every factor ID in `config/scoring.yaml` maps to a registered factor and the reverse (#148: `test_unit_factor_registry_every_config_factor_id_registered_and_reverse`, TS-SCR-003)

### S3-T02: Factors 1 to 4 (Supertrend, SMA, MACD, Divergences)

- **Labels:** `type:feature` `area:scoring` `priority:p0` `size:L` `sprint:3`
- **Estimate:** L
- **Dependencies:** S3-T01
- **Spec references:** PRD: Scoring FR-3xx; ARCHITECTURE: section 2 Component Responsibilities; TEST_PLAN: Scoring scenarios (factors 1 to 4)

**Description:**
Implement the scoring rules exactly as specified, each with table-driven tests covering every branch and both signs.

**Acceptance criteria:**
- [x] one test row per rule line in the specification (#151: `test_unit_{supertrend,sma,macd,divergence}_score_rule_lines`, TS-SCR-010 to 023, 030 to 043, 050 to 061, 070 to 080)
- [x] boundary values (for example `bars_since_flip` 5 and 6) are covered (#151: rows TS-SCR-016 `flip-5-adds-15` and TS-SCR-017 `flip-6-adds-0`)

### S3-T03: Factors 5 to 8 (Mean reversion, Fibonacci, Support / resistance, Volatility)

- **Labels:** `type:feature` `area:scoring` `priority:p0` `size:L` `sprint:3`
- **Estimate:** L
- **Dependencies:** S3-T01
- **Spec references:** PRD: Scoring FR-3xx; ARCHITECTURE: section 2 Component Responsibilities; TEST_PLAN: Scoring scenarios (factors 5 to 8)

**Description:**
Same standard as S3-T02.

**Acceptance criteria:**
- [x] one test row per rule line (TS-SCR-090 to 099, 100 to 114, 364 to 367 and the levels and volatility rows in TEST_PLAN 10.4.6 to 10.4.8, one parametrized test each)
- [x] the mirror rules for down legs are covered (TS-SCR-108 to 112 Fibonacci and the levels and volatility mirrors)

### S3-T04: Factors 9 and 10 (Volume oscillator, Buy / sell volume)

- **Labels:** `type:feature` `area:scoring` `priority:p0` `size:M` `sprint:3`
- **Estimate:** M
- **Dependencies:** S3-T01
- **Spec references:** PRD: Scoring FR-3xx; ARCHITECTURE: section 2 Component Responsibilities; TEST_PLAN: Scoring scenarios (factors 9 and 10)

**Description:**
Same standard, including the quality-based weight multiplier for `daily_estimate`.

**Acceptance criteria:**
- [x] one test row per rule line (TS-SCR-140 to 14x volume oscillator and TS-SCR-150 to 157, 405 to 409 buy and sell volume, including the daily_estimate multiplier 0.6)
- [x] sign logic for rising volume on a falling price is covered (TS-SCR-141, vo part is -40 on a falling price)

### S3-T05: Composite, confidence, bands

- **Labels:** `type:feature` `area:scoring` `priority:p0` `size:M` `sprint:3`
- **Estimate:** M
- **Dependencies:** S3-T02, S3-T03, S3-T04, S3-T14
- **Spec references:** PRD: Scoring FR-3xx; ARCHITECTURE: section 2 Component Responsibilities, section 13 Configuration; TEST_PLAN: Scoring scenarios (composite and confidence)

**Description:**
Weighted composite over non-missing factors with weight redistribution, display score, band, confidence. In this sprint all regime multipliers are 1.0 and fundamentals is `missing` (both arrive in Sprint 5); the code paths exist and are tested with injected values.

**Acceptance criteria:**
- [x] contributions sum to the composite within 1e-9 (#150: `test_contributions_sum_to_composite`, TS-CMP-002)
- [x] removing a factor redistributes weight proportionally (#150: `test_removing_a_factor_redistributes_weight_proportionally`, TS-CMP-003)
- [x] display score of composite 0 is 50.0 (#150: `test_display_score` row TS-CMP-004)

### S3-T06: Selection

- **Labels:** `type:feature` `area:scoring` `priority:p0` `size:M` `sprint:3`
- **Estimate:** M
- **Dependencies:** S3-T05
- **Spec references:** PRD: Selection FR-4xx; ARCHITECTURE: section 2 Component Responsibilities; TEST_PLAN: Selection scenarios

**Description:**
Candidate rules, ranking with the full tie-breaker chain, max counts, correlation guard, "also qualified" list, and the nearest-miss record for an empty side.

**Acceptance criteria:**
- [x] with 1 qualifying buy the result has 1 buy, not 3 (evidence: `test_unit_selection_only_one_qualifying_buy_result_has_one_buy_not_three`)
- [x] ties resolve in the documented order (evidence: four `test_unit_selection_tiebreak_*` tests in `tests/unit/selection/test_ranking.py`, ADR-065)
- [x] the correlation guard never lets two picks with correlation above 0.9 onto the same side (evidence: `test_unit_selection_correlation_guard_spy_voo_ivv_only_top_one_selected`; tested with SPY, VOO, and IVV stand-ins all qualifying: only the top one is picked)

### S3-T07: Run orchestrator and atomic publication

- **Labels:** `type:feature` `area:scoring` `area:data` `priority:p0` `size:L` `sprint:3`
- **Estimate:** L
- **Dependencies:** S3-T06, S1-T06
- **Spec references:** PRD: Selection FR-4xx, Operations FR-9xx; ARCHITECTURE: section 8 Run State Machine and Atomic Publication, section 4 Data Flows; TEST_PLAN: Run orchestration and atomic publication scenarios

**Description:**
`supertrends run daily [--date]`: state machine `queued -> ingesting -> computing -> scoring -> selecting -> narrating -> published | failed`. Each state transition is persisted. Publication writes recommendations and flips `runs.published_at` in a single transaction. A failed run leaves the previous published run as "latest". One run per trading date is the published one; a rerun for the same date creates a new run row that supersedes the old one only on success, and both remain stored. An advisory lock prevents concurrent runs. Tickers with `stale` or `insufficient_history` are excluded and listed in the run summary.

**Acceptance criteria:**
- [x] killing the process mid-run leaves the previous run as latest (#158: `test_it_runs_publish_midrun_process_kill_previous_run_stays_latest`, Postgres 17)
- [x] two simultaneous triggers produce one run and one "already running" response (#158: `test_it_runs_two_simultaneous_triggers_one_run_one_already_running_response`; API 409 in #159)
- [x] the run summary lists exclusions with reasons (#158: `test_unit_runs_summary_lists_exclusions_counts_and_selection`, `test_it_runs_summary_lists_stale_and_insufficient_history_exclusions_with_reasons`; live in the demo: FXZ `no_data`)

### S3-T08: Evidence document and template narrative

- **Labels:** `type:feature` `area:narrative` `priority:p0` `size:M` `sprint:3`
- **Estimate:** M
- **Dependencies:** S3-T06
- **Spec references:** PRD: Justification FR-5xx; ARCHITECTURE: section 2 Component Responsibilities, section 4 Data Flows; TEST_PLAN: Narrative and evidence scenarios

**Description:**
Build the evidence document per pick and a deterministic template narrative (lead with Supertrend and the 34/50 cloud bias, top two contributions, top opposing factor, invalidation level). The LLM path arrives in Sprint 5.

**Acceptance criteria:**
- [x] the evidence JSON validates against a committed JSON schema (#156: `test_unit_evidence_build_document_validates_against_committed_json_schema`, TS-NAR-001)
- [x] every number in the template narrative appears in the evidence document (#156: `test_unit_narrative_template_every_number_appears_in_evidence_document`, TS-NAR-007)

### S3-T09: Read API

- **Labels:** `type:feature` `area:api` `priority:p0` `size:M` `sprint:3`
- **Estimate:** M
- **Dependencies:** S3-T07, S1-T08
- **Spec references:** PRD: API FR-8xx; ARCHITECTURE: section 6.1 HTTP; TEST_PLAN: API contract scenarios

**Description:**
`GET /api/v1/recommendations/latest`, `GET /api/v1/recommendations?date=`, `GET /api/v1/rankings?date=`, `GET /api/v1/tickers/{symbol}/analysis?date=`, `GET /api/v1/tickers/{symbol}/bars`, `GET /api/v1/runs`, `GET /api/v1/runs/{id}`, `POST /api/v1/runs` (token required), `GET /api/v1/config/scoring`. OpenAPI document committed at `docs/openapi.json` and diffed in CI. Every recommendation payload includes the disclaimer string.

**Acceptance criteria:**
- [x] contract tests cover every endpoint and error (#159: 30 `test_contract_api_*` tests in `tests/unit/api/test_read_api.py`, integration counterparts in `tests/integration/test_read_api.py`)
- [x] `docs/openapi.json` is regenerated by `make openapi` and CI fails on drift (#159: `make openapi`, `test_contract_api_openapi_document_matches_committed_docs_openapi_json`, and the `diff -u` step in `ci / lint-and-typecheck`)

### S3-T10: Scheduling

- **Labels:** `type:feature` `area:deploy` `priority:p1` `size:S` `sprint:3`
- **Estimate:** S
- **Dependencies:** S3-T07
- **Spec references:** PRD: Operations FR-9xx; ARCHITECTURE: section 10 Build and Deployment, section 8 Run State Machine and Atomic Publication; TEST_PLAN: Scheduling scenarios

**Description:**
The daily run is a Kubernetes CronJob (`30 17 * * 1-5`, time zone `America/New_York`) that calls `supertrends run daily`. The command exits 0 with "market closed" on non-trading days. Locally, `make run-daily` does the same.

**Acceptance criteria:**
- [x] on a holiday date the command exits 0 and publishes nothing (#157: `test_it_runs_daily_on_a_holiday_exits_0_and_writes_no_run_row`, TS-OPS-011)
- [x] the CronJob template sets `concurrencyPolicy: Forbid` and `timeZone` (#157: `test_chart_daily_run_cronjob_schedule_timezone_forbid`, TS-DEP-102)

### S3-T11: Real image, minimal chart, kind install in CI

- **Labels:** `type:feature` `area:deploy` `area:ci` `priority:p0` `size:L` `sprint:3`
- **Estimate:** L
- **Dependencies:** S3-T09, S3-T10
- **Spec references:** PRD: Operations FR-9xx; ARCHITECTURE: section 10 Build and Deployment; TEST_PLAN: Deployment and smoke scenarios

**Description:**
Complete the Dockerfile for the real app. Create the minimal chart (API Deployment, Service, run CronJob, migration Job hook, bundled Postgres StatefulSet for kind, `values-kind.yaml`). Add `kind-up`, `kind-load`, `helm-install`, `helm-test`, `kind-down`. Add the CI job `kind-e2e` that runs the whole loop with the fixture provider, triggers a run, and runs the smoke suite against the cluster.

**Acceptance criteria:**
- [x] `make kind-up image kind-load helm-install helm-test smoke` passes locally and in CI (#149; green in `ci / kind-e2e` on #179; locally on 2026-11-29 with kind v0.30 and `KIND_NODE_IMAGE=kindest/node:v1.34.0`: Helm tests succeeded, smoke 6 passed and 2 skipped)
- [x] the smoke suite asserts that `/api/v1/recommendations/latest` returns at most 3 buys and at most 2 sells with evidence (#179: `test_smoke_2_latest_recommendations_are_bounded_with_evidence`, TS-DEP-130)

### S3-T12: Smoke suite

- **Labels:** `type:test` `area:deploy` `priority:p0` `size:M` `sprint:3`
- **Estimate:** M
- **Dependencies:** S3-T09
- **Spec references:** PRD: Operations FR-9xx, API FR-8xx; ARCHITECTURE: section 10 Build and Deployment; TEST_PLAN: Smoke checklist

**Description:**
`tests/smoke/` driven by `SMOKE_BASE_URL`: health, readiness, trigger run and wait, latest recommendations shape, analysis for one ticker, watchlist round trip. One suite reused by Compose, kind, and Stoke.

**Acceptance criteria:**
- [x] the same command passes against `make up` and against the kind install (#179: `make smoke` 6 passed and 2 skipped against `make up` locally, and green in `ci / kind-e2e` against the kind install; the 2 skips are the Sprint 6 track record and the S4-T01 UI disclaimer)

### S3-T13: Demo mode

- **Labels:** `type:feature` `area:deploy` `priority:p0` `size:M` `sprint:3`
- **Estimate:** M
- **Dependencies:** S3-T11, S3-T12
- **Spec references:** PRD: Operations FR-9xx; ARCHITECTURE: section 10 Build and Deployment (Demo mode); TEST_PLAN: Demo matrix scenarios

**Description:**
Implement `make demo`, `make demo-verify`, and `make demo-down` as specified in Build and Deployment, "Demo mode". In this sprint the demo covers ingestion, scoring, selection, the API, and the CLI; later sprints extend it as they add functions.

**Acceptance criteria:**
- [x] on a machine with only Docker, `make demo` ends with a URL and a populated latest run within 3 minutes (#180: 44 s locally with a cached image, 60 runs replayed; CI job `demo` logs the cold-build time)
- [x] `make demo-verify` prints one PASS or FAIL line per function and exits non-zero on any FAIL (#180: 6 PASS, 5 SKIP for later-sprint rows per PRD A-44; TS-DEP-033)
- [x] no API key, network access, or cluster is needed (#180: fixture providers only, `SUPERTRENDS_DEMO=1` refuses any other, TS-DEP-034)

### S3-T14: Factor 12 (Ripster EMA Clouds)

- **Labels:** `type:feature` `area:scoring` `priority:p0` `size:M` `sprint:3`
- **Estimate:** M
- **Dependencies:** S3-T01, S2-T10
- **Spec references:** PRD: Scoring FR-3xx (FR-333 to FR-335), Selection FR-4xx; ARCHITECTURE: section 2 Component Responsibilities; TEST_PLAN: Scoring scenarios (factor 12)

**Description:**
Same standard as S3-T02, plus the Ripster parts of confidence (`rc_stack` opposing `st_dir_d`) and selection (`rc_bias` gate on both sides), and the `ripster` block of the evidence document.

**Acceptance criteria:**
- [x] one test row per rule line, both signs (#152: `test_unit_ripster_score_rule_line` rows TS-SCR-180 to 199, `test_unit_confidence_stack_penalty_rule_lines` TS-SCR-430, 431)
- [x] `pos(c3) == 0` (close inside the 34/50 cloud) scores 0 for `bias` and passes both selection gates (#152: row TS-SCR-182, gate rows TS-SEL-151 and 154; #155: `test_unit_selection_{buy,sell}_candidate_rc_bias_0_close_inside_34_50_cloud_qualifies`)
- [x] a buy candidate closing below the 34/50 cloud is rejected with the reason recorded (#152: gate row TS-SEL-150; #155: `test_unit_selection_buy_candidate_rc_bias_minus_1_not_qualified_reason_close_below_34_50_cloud`)
- [x] the pullback rule is covered for held, failed, and stale (4 bars ago) tests (#152: TS-SCR-193, 194, 195, and the bearish mirror TS-SCR-426)

### Sprint 3 checklist (non-blocking; unmet items go to docs/GATE_DEBT.md)

Filled in at sprint end on 2026-11-29, on the tip of the stacked PRs (#178, #179, #180, then #181 with these docs). S3-T01 to S3-T10 and S3-T14 are merged on `develop`. The agent's `gh pr merge` is denied, so S3-T11 to S3-T13 wait on the owner (docs/OWNER_CHECKLIST.md #28, GD-019).

- [x] `make demo && make demo-verify` passes and the demo matrix covers the functions added this sprint (#180: 6 PASS rows for ingest and exclusions, 12 factors summing to the composite, bounded picks with the duplicate guard, Supertrend line, direction and flip age, the watchlist round trip, and 60 replayed days; later-sprint rows SKIP per PRD A-44. The LLM mock, banner, tour, and screenshots are GD-020; 3 buys and 2 sells by construction is GD-021)
- [x] `supertrends run daily` on the fixture dataset publishes picks; the result is identical across two clean runs (determinism) (#158: `test_it_runs_daily_twice_from_clean_databases_identical_picks` on Postgres 17)
- [x] Every scoring rule line in the specification has a test row (#151, #153, #154, #150, #152: one parametrized rule-line test per factor, TS-SCR-010 to 199 and 364 to 431, plus TS-CMP and TS-SEL rows)
- [x] Atomic publication and concurrency tests pass (#158: mid-run kill, simultaneous triggers, supersession and abandoned-run recovery against Postgres 17; 1,652 passed locally with Postgres, and `integration-tests` is green in CI)
- [x] API contract tests pass; `docs/openapi.json` current (#159: 30 contract tests; the drift test and the CI `diff -u` step pass)
- [x] Image builds, chart installs on kind, smoke suite passes against it (in CI) (`build-image` and `ci / kind-e2e` green on #179; the same loop passed locally)
- [x] Scoring and selection coverage at or above 92 percent (`scoring` 99 percent, 1,537 statements; `selection` 100 percent, 305 statements)
- [x] Spec docs audited (#181: TEST_PLAN TS-OPS-011, TS-OPS-029, and TS-DEP-045 moved from Deferred to Automated with their real tests; GATE_DEBT GD-003 resolved; DESIGN unchanged, no UI this sprint)
- [x] Retrospective written; tag `sprint-3-complete` pushed (retrospective in #181; tag on `staging` a284835 after #193 and smoke 10 passed, 2 skipped, 2026-11-29)

---

## Sprint 4: UI

**Milestone:** Sprint 4: UI
**Duration:** 1 week
**Goal:** every screen in DESIGN.md, on real API data, served by the same image.

### S4-T01: Design tokens and base components

- **Labels:** `type:feature` `area:ui` `priority:p0` `size:M` `sprint:4`
- **Estimate:** M
- **Dependencies:** S0-T02
- **Spec references:** PRD: UI FR-7xx; NFR: accessibility; ARCHITECTURE: section 12 Repository Structure; TEST_PLAN: UI component and accessibility scenarios

**Description:**
CSS custom properties from the Design System section, light and dark themes, and components: Button, Card, Badge, ScoreDial, TrendRibbon, FactorBar, LevelList, DataQualityTag, Disclaimer, EmptyState, ErrorState, Skeleton.

**Acceptance criteria:**
- [x] component tests for every state (#200: TS-UI-001, every DESIGN C-01 to C-12 state)
- [x] contrast checks pass AA in both themes (automated with axe) (#200 component axe tests; #205 `ui/tests/e2e/stack/a11y.spec.ts` on every route in both themes)

### S4-T02: App shell, routing, data layer

- **Labels:** `type:feature` `area:ui` `priority:p0` `size:M` `sprint:4`
- **Estimate:** M
- **Dependencies:** S4-T01, S3-T09
- **Spec references:** PRD: UI FR-7xx, API FR-8xx; ARCHITECTURE: section 6.1 HTTP, section 12 Repository Structure; TEST_PLAN: UI scenarios

**Description:**
Routes: `/` (Today), `/ticker/:symbol`, `/watchlist`, `/track-record`, `/runs`, `/settings`, plus `/date/:yyyy-mm-dd`. TanStack Query for server state, Zustand for UI state (theme, selected date, token). A typed API client generated from `docs/openapi.json`.

**Acceptance criteria:**
- [x] the client is regenerated by `make openapi` (#201: `generate-api-client.sh`, and `--check` in `make check`)
- [x] a 500 from the API renders the ErrorState with a retry, never a blank screen (#201: TS-UI-034)

### S4-T03: Today screen

- **Labels:** `type:feature` `area:ui` `priority:p0` `size:L` `sprint:4`
- **Estimate:** L
- **Dependencies:** S4-T02
- **Spec references:** PRD: UI FR-7xx, Selection FR-4xx, Watchlist FR-0xx; ARCHITECTURE: section 6.1 HTTP; TEST_PLAN: UI Today screen and e2e scenarios

**Description:**
Header with the as-of date, market regime, run status and data freshness. Three buy cards and two sell cards: ticker, band, ScoreDial, confidence, TrendRibbon (last 60 sessions colored by Supertrend direction), "flipped N bars ago", top factor contributions, narrative, invalidation level, key levels, flags (`event_risk`, `estimated order flow` quality), "day N on the list". Fewer cards when fewer qualify, with the nearest-miss line. Each card shows the watchlist groups the ticker belongs to; an optional group filter re-ranks within one group without changing the published overall picks. Disclaimer always visible.

**Acceptance criteria:**
- [x] e2e: with a fixture run of 3 buys and 2 sells the screen shows exactly those (#202: mocked e2e TS-UI-005; the real fixture run gives 1 and 2, so the `make up` story asserts the published counts (GD-025))
- [x] with 1 buy it shows 1 card and the "no more qualifying buys" line (#202: TS-UI-006; #205 against `make up`)
- [x] buy and sell are distinguishable in grayscale (#202: TS-UI-008 under a grayscale filter)

### S4-T04: Ticker screen with chart

- **Labels:** `type:feature` `area:ui` `priority:p0` `size:L` `sprint:4`
- **Estimate:** L
- **Dependencies:** S4-T02
- **Spec references:** PRD: UI FR-7xx, Indicators FR-2xx; NFR: accessibility; ARCHITECTURE: section 6.1 HTTP; TEST_PLAN: UI Ticker screen and e2e scenarios

**Description:**
Candlestick chart using `lightweight-charts` with overlays: Supertrend line (colored by direction), SMA 20 / 50 / 200, Ripster 5/12 and 34/50 clouds, Fibonacci levels, support and resistance. Sub-panels: MACD with histogram, RSI with divergence markers, volume with estimated buy / sell split. Right rail: full factor table (score, weight, contribution, reasons), regime, adjustments, fundamentals summary, history of this ticker's scores.

**Acceptance criteria:**
- [x] overlays match API values (e2e asserts the Supertrend series length and last value) (#207: TS-UI-016; #205 `us003-ticker.spec.ts` against `make up`)
- [x] toggling an overlay persists per browser (#207: TS-UI-017; #205 against `make up`)
- [x] the chart is keyboard reachable and has a data table alternative (#207: TS-UI-018)

### S4-T05: Watchlist and ranking screen

- **Labels:** `type:feature` `area:ui` `priority:p0` `size:M` `sprint:4`
- **Estimate:** M
- **Dependencies:** S4-T02
- **Spec references:** PRD: UI FR-7xx, Watchlist FR-0xx; ARCHITECTURE: section 6.1 HTTP; TEST_PLAN: UI Watchlist and ranking scenarios

**Description:**
Group filter (the watchlist groups from the seed, such as semis, fab-7, country-etfs) and a sortable ranking table for the selected date (score, band, confidence, Supertrend direction and age, regime, relative volume, data quality) with TrendRibbon per row. Add, remove, and group tickers.

**Acceptance criteria:**
- [x] sorting is stable (#204: TS-UI-020, `ui/src/lib/sort.test.ts`)
- [x] adding an invalid symbol shows the API's message inline (#204: TS-UI-022; #205 against `make up`)
- [x] excluded tickers are listed with their reason (#204: TS-UI-021)

### S4-T06: Runs and Settings screens

- **Labels:** `type:feature` `area:ui` `priority:p1` `size:M` `sprint:4`
- **Estimate:** M
- **Dependencies:** S4-T02
- **Spec references:** PRD: UI FR-7xx, Operations FR-9xx; NFR: secrets handling; ARCHITECTURE: section 6.1 HTTP, section 9 Security Model; TEST_PLAN: UI Runs and Settings scenarios

**Description:**
Runs: history with state, duration, exclusions, and a "Run now" button (token required) with live progress by polling. Settings: read-only view of the active scoring config and its hash, theme, API token entry (stored in memory only by default, optional localStorage with a warning), provider and LLM status.

**Acceptance criteria:**
- [x] "Run now" without a token prompts for it (#203: TS-UI-029; #205 against `make up`)
- [x] a run already in progress disables the button (#203: TS-UI-031; #205 against `make up`)
- [x] no secret is ever rendered (#203: TS-UI-037; #205 checks the token is never shown)

### S4-T07: Serve UI from the API image

- **Labels:** `type:feature` `area:deploy` `area:ui` `priority:p0` `size:S` `sprint:4`
- **Estimate:** S
- **Dependencies:** S4-T03
- **Spec references:** PRD: UI FR-7xx; NFR: security headers; ARCHITECTURE: section 9 Security Model, section 10 Build and Deployment; TEST_PLAN: UI serving and CSP scenarios

**Description:**
FastAPI serves `ui/dist` with correct cache headers (hashed assets immutable, `index.html` no-cache) and SPA fallback. Strict Content-Security-Policy with no inline scripts and `connect-src 'self'`.

**Acceptance criteria:**
- [x] the built image serves the UI at `/` (#198)
- [x] CSP header present and tested (#198; TS-UI-045 console check in #205)
- [x] deep links work after refresh (#198: TS-DEP-159)

### S4-T08: End-to-end tests

- **Labels:** `type:test` `area:ui` `area:ci` `priority:p0` `size:M` `sprint:4`
- **Estimate:** M
- **Dependencies:** S4-T03, S4-T04, S4-T05, S4-T06, S4-T07
- **Spec references:** PRD: UI FR-7xx; ARCHITECTURE: section 10 Build and Deployment; TEST_PLAN: e2e scenarios e2e_US-001 to US-007, US-011, US-012

**Description:**
Playwright against `make up`: e2e_US-001 through e2e_US-007, US-011, US-012. Runs in CI in the `e2e-tests` job.

**Acceptance criteria:**
- [x] all listed stories have a passing e2e test (#205: US-001 to US-007, US-011, US-012 in `ui/tests/e2e/stack/`, 35 of 35 against `make up`, and `e2e-tests` green in CI)
- [x] screenshots are uploaded as CI artifacts on failure (#205: the `e2e-results` artifact)

### S4-T09: Demo tour and visual report

- **Labels:** `type:feature` `area:ui` `area:deploy` `priority:p0` `size:M` `sprint:4`
- **Estimate:** M
- **Dependencies:** S3-T13, S4-T03
- **Spec references:** PRD: UI FR-7xx, Operations FR-9xx; ARCHITECTURE: section 10 Build and Deployment (Demo mode); TEST_PLAN: Demo matrix scenarios

**Description:**
A `/demo` route, shown only when `SUPERTRENDS_DEMO=1`, that lists every product function with a link to the screen that shows it and its live PASS or FAIL status. A persistent "DEMO DATA: synthetic prices, not real markets" banner on every screen in demo mode. `make demo-verify` now also drives the UI with Playwright and writes `demo-report/index.html` with a screenshot per screen.

**Acceptance criteria:**
- [x] the tour lists every function in the demo matrix (#206: TS-UI-041)
- [x] the report opens offline and shows one screenshot per screen (#206: TS-UI-047, 7 screens)
- [x] the banner is present on every route in demo mode and absent otherwise (#206: TS-UI-040)

### Sprint 4 checklist (non-blocking; unmet items go to docs/GATE_DEBT.md)

Filled in at sprint end on 2026-11-29, on the sprint-end branch `docs/s4-sprint-end`, which merges every Sprint 4 PR. #198 to #207 are merged on `develop` and every Sprint 4 issue is closed. The agent's `gh pr merge` is denied, so #210 (the `e2e-tests` fix), this branch (#208), and the promotion #209 wait on the owner (docs/OWNER_CHECKLIST.md #31, GD-022).

- [x] `make demo && make demo-verify` passes and the demo matrix covers the functions added this sprint (#206, rerun on the sprint-end branch: 6 PASS, 0 FAIL, 5 SKIP for Sprint 5 to 7 rows; the screens row drives 7 screens with the banner, and `ci / demo` is green)
- [x] Every screen in DESIGN.md exists with loading, empty, error, and stale states (met in Sprint 9 by #260: `GET /api/v1/status` drives the stale banner (TS-UI-042), shared Toast and ConfirmDialog, Watchlist seed and group management, and the pick and ranking fields (TS-UI-033); Track Record shipped in S6-T04; GD-023 and GD-024 resolved)
- [x] e2e suite green in CI (#205: `e2e-tests` runs the mocked suite and the `make up` stories, and is green; 35 of 35 locally)
- [x] axe reports zero serious or critical issues on every route (#205: `ui/tests/e2e/stack/a11y.spec.ts`, 8 routes in dark and light, 16 of 16 pass)
- [x] Today screen first meaningful paint under 1.5 seconds against the kind install (measured with Playwright) (#205: `ci / kind-e2e` runs `perf.spec.ts` against the kind host port and passed in 320 ms; 240 ms against Compose)
- [x] Image builds, chart installs on kind, smoke suite passes against it (`build-image` and `ci / kind-e2e` green on #205; smoke on kind 11 passed, 2 skipped; on Compose with TS-DEP-149, 12 passed, 1 skipped)
- [x] Spec docs audited (TS-DEP-149 moved from Skipped to Automated; TS-UI rows name their stack specs; no duplicate TS, ADR, or PRD ambiguity IDs; GD-017 and GD-020 updated, GD-022 to GD-025 added)
- [x] Retrospective written; tag `sprint-4-complete` pushed (pushed on `staging` 703dc0d on 2026-11-30 after #209; GD-022 resolved)

---

## Sprint 5: Justification and Dynamic Weights

**Milestone:** Sprint 5: Justification and Dynamic Weights
**Duration:** 1 week
**Goal:** LLM-written narratives that cannot invent numbers, the fundamentals overlay, and regime-driven weights.

### S5-T01: Narrative provider and prompt

- **Labels:** `type:feature` `area:narrative` `priority:p0` `size:M` `sprint:5`
- **Estimate:** M
- **Dependencies:** S3-T08
- **Spec references:** PRD: Justification FR-5xx; NFR-012 token budget; ARCHITECTURE: section 7 Provider Interfaces, section 13 Configuration; TEST_PLAN: Narrative scenarios

**Description:**
`NarrativeProvider` protocol with two implementations: `template` (from Sprint 3) and `openai_compatible` (httpx, `SUPERTRENDS_LLM_BASE_URL`, `SUPERTRENDS_LLM_MODEL`, optional `SUPERTRENDS_LLM_API_KEY`). The system prompt and user prompt template live in `src/supertrends/narrative/prompts/` and are versioned. The user prompt contains a compact rendering of the evidence document only.

**Acceptance criteria:**
- [x] token budget test (NFR-012) passes on the fixture set (`test_unit_narrative_prompt_token_budget_all_30_fixtures_at_most_900_tokens`; also the 30 evaluation documents, TS-NAR-208)
- [x] the prompt version is stored with each narrative (`narratives.prompt_version`, #212)

### S5-T02: Numeric guard and fallback

- **Labels:** `type:feature` `area:narrative` `priority:p0` `size:M` `sprint:5`
- **Estimate:** M
- **Dependencies:** S5-T01
- **Spec references:** PRD: Justification FR-5xx; ARCHITECTURE: section 2 Component Responsibilities, section 11 Observability; TEST_PLAN: Narrative numeric guard scenarios

**Description:**
Implement the numeric guard, banned-phrase check, length check (3 to 5 sentences), retry once at temperature 0, then template fallback. Timeouts and errors never fail the run.

**Acceptance criteria:**
- [x] a narrative containing a number not in the evidence is rejected (`test_unit_numeric_guard_number_not_in_evidence_rejects`, #215)
- [x] a banned phrase is rejected (`test_unit_banned_phrases_*`, #215)
- [x] with the endpoint unreachable the run publishes with `source: template` (`test_it_narrative_endpoint_unreachable_publishes_with_source_template`)
- [x] metrics count accepted, rejected, and fallback narratives (`supertrends_narrative_total{source,result}`, ADR-091)

### S5-T03: Narrative evaluation set

- **Labels:** `type:test` `area:narrative` `priority:p1` `size:M` `sprint:5`
- **Estimate:** M
- **Dependencies:** S5-T02
- **Spec references:** PRD: Justification FR-5xx; ARCHITECTURE: section 7 Provider Interfaces; TEST_PLAN: Narrative evaluation scenarios

**Description:**
`tests/narrative_eval/`: 30 evidence documents covering every band, both sides, every flag. A recorded-response test runs in CI. A live evaluation command `make narrative-eval` runs against a configured endpoint and reports acceptance rate, mean tokens, and latency; target acceptance at or above 90 percent on the Stoke model. Record the result in `docs/NARRATIVE_EVAL.md`.

**Acceptance criteria:**
- [x] CI test green on recorded responses (`llama3.2` 30/30 and `qwen3:0.6b` 0/30 replayed, #218; the Stoke-model run is owner item #32, GD-028)
- [x] the live command works against a local OpenAI-compatible mock (TS-NAR-206, and live against local Ollama)

### S5-T04: Fundamentals ingestion and factor 11

- **Labels:** `type:feature` `area:scoring` `area:data` `priority:p0` `size:L` `sprint:5`
- **Estimate:** L
- **Dependencies:** S3-T05, S1-T04
- **Spec references:** PRD: Ingestion FR-1xx, Scoring FR-3xx; ARCHITECTURE: section 5 Database Schema, section 7 Provider Interfaces; TEST_PLAN: Fundamentals scenarios

**Description:**
Ingest quarterly financials and earnings dates through `FundamentalsProvider`, store point-in-time (each row has `known_at`, so backtests never see a number early), compute the sub-scores and factor score, handle ETFs and stale data.

**Acceptance criteria:**
- [x] one test row per sub-score rule (`tests/unit/scoring/test_factor_fundamentals.py`, #214)
- [x] a backtest date before `known_at` does not see the row (`test_it_scr_177_as_of_before_known_at_does_not_see_the_row`)
- [x] QQQ gets quality `missing` and its weight is redistributed (`test_etf_weight_is_redistributed_across_the_other_factors`, `test_it_scr_176_*`)

### S5-T05: Regime detection and dynamic weights

- **Labels:** `type:feature` `area:scoring` `priority:p0` `size:M` `sprint:5`
- **Estimate:** M
- **Dependencies:** S5-T04
- **Spec references:** PRD: Scoring FR-3xx; ARCHITECTURE: section 2 Component Responsibilities, section 13 Configuration; TEST_PLAN: Scoring regime and dynamic weight scenarios

**Description:**
Per-ticker regime from ADX, market regime from the benchmarks, the multiplier table, event and fundamentals adjustments, threshold adjustments, renormalization, and the stored list of adjustments that fired.

**Acceptance criteria:**
- [x] weights always sum to 100 after adjustment (`test_weights_always_sum_to_100`)
- [x] each multiplier cell in the table has a test (`test_multiplier_table_every_cell`)
- [x] threshold adjustments stack as specified (65+5+5=75 and 35-5-5=25, `tests/unit/scoring/test_thresholds.py`, #216)
- [x] the evidence document lists adjustments (`test_unit_evidence_build_includes_adjustments_flags_and_config_hash`)

### S5-T06: Surface regimes and fundamentals in the UI

- **Labels:** `type:feature` `area:ui` `priority:p1` `size:M` `sprint:5`
- **Estimate:** M
- **Dependencies:** S5-T05, S4-T04
- **Spec references:** PRD: UI FR-7xx, Justification FR-5xx; ARCHITECTURE: section 6.1 HTTP; TEST_PLAN: e2e scenarios e2e_US-009 and US-010

**Description:**
Regime badges, "weights adjusted" explanation with before and after weights, earnings countdown and `event_risk` flag, fundamentals summary panel, narrative source tag (LLM model name or template).

**Acceptance criteria:**
- [x] e2e for US-009 and US-010 pass (TS-UI-027 and TS-UI-028 in `ui/tests/e2e/mocked/ticker.spec.ts`, 28 of 28 mocked e2e on the integrated tip; no `make up` stack spec, because the fixture data has no ranging ticker or earnings date: GD-026)

### S5-T07: Config versioning

- **Labels:** `type:feature` `area:scoring` `area:ci` `priority:p1` `size:S` `sprint:5`
- **Estimate:** S
- **Dependencies:** S0-T09
- **Spec references:** PRD: Scoring FR-3xx; ARCHITECTURE: section 13 Configuration, section 5 Database Schema; TEST_PLAN: Config versioning scenarios

**Description:**
Every distinct config hash is stored in `config_versions` with the full document. `scoring.version` must be bumped when weights, thresholds, or formulas change; a CI check compares the hash of `config/scoring.yaml` on the PR against `develop` and fails if the hash changed without a version bump.

**Acceptance criteria:**
- [x] the CI check fails on a weight change without a bump (`scripts/check_scoring_version.py`, TS-TRK-023)
- [x] any past recommendation can display the exact config that produced it (`GET /api/v1/config/scoring/{hash}`, TS-TRK-021, TS-TRK-022)

### Sprint 5 checklist (non-blocking; unmet items go to docs/GATE_DEBT.md)

- [x] `make demo && make demo-verify` passes and the demo matrix covers the functions added this sprint (0 failed; the narrative and dynamic-weights rows now PASS. The spec'd LLM-mock, ranging and earnings-window demo cases are GD-026)
- [x] Runs publish LLM narratives against a mock endpoint and template narratives when it is down (`test_it_narrative_mock_endpoint_run_publishes_llm_narratives`, `test_it_narrative_endpoint_unreachable_publishes_with_source_template`)
- [x] Numeric guard tests pass; no narrative in the evaluation set contains an unmatched number (TS-NAR-204, 0 unmatched in both recordings)
- [x] Fundamentals are point-in-time; ETFs handled (TS-SCR-176, TS-SCR-177)
- [x] Dynamic weights sum to 100 in every tested combination (unit property test, and the demo weights row)
- [x] Image builds, chart installs on kind, smoke suite passes against it (2026-11-30, integrated tip: helm test Succeeded, smoke 11 passed and 2 skipped; local kind v0.30 needs `KIND_NODE_IMAGE=kindest/node:v1.34.0`)
- [x] Spec docs audited (PRD scoring section matches the code and `config/scoring.yaml`: weights, regime cutoffs and every multiplier cell, event rule, bands, thresholds and shifts, fundamentals anchors, confidence, selection; PRD valuation line now points at ADR-027 for trailing P/E)
- [x] Retrospective written; tag `sprint-5-complete` pushed (on `staging` 51da782, after smoke 11 passed and 2 skipped; GD-027 resolved)

---

## Sprint 6: Track Record and Backtest

**Milestone:** Sprint 6: Track Record and Backtest
**Duration:** 1 week
**Goal:** the product measures itself and shows the result, good or bad.

### S6-T01: Outcome tracker

- **Labels:** `type:feature` `area:track-record` `priority:p0` `size:M` `sprint:6`
- **Estimate:** M
- **Dependencies:** S3-T07
- **Spec references:** PRD: Track record and backtest FR-6xx; ARCHITECTURE: section 5 Database Schema, section 4 Data Flows; TEST_PLAN: Track record scenarios (outcomes)

**Description:**
On each run, fill `entry_price` for picks whose next session has opened and compute forward returns at 1, 5, 10, 20 trading days for the pick and SPY. Outcomes are append-only per (recommendation, horizon).

**Acceptance criteria:**
- [x] returns match hand-computed values on the fixture dataset (`test_unit_outcomes_forward_returns_1_5_10_20_match_handcomputed_on_fixture`, #223)
- [x] splits between entry and exit are handled through adjusted prices (`test_unit_outcomes_split_between_entry_and_exit_uses_adjusted_prices`, `test_it_outcomes_split_after_fill_rescales_entry_and_records_factor`)
- [x] an outcome is never computed before its horizon has closed (`test_unit_outcomes_missing_exit_bar_defers_the_outcome` and the TS-TRK-001 to 008 integration tests)

### S6-T02: Statistics service and API

- **Labels:** `type:feature` `area:track-record` `area:api` `priority:p0` `size:M` `sprint:6`
- **Estimate:** M
- **Dependencies:** S6-T01
- **Spec references:** PRD: Track record and backtest FR-6xx, API FR-8xx; ARCHITECTURE: section 6.1 HTTP; TEST_PLAN: Track record scenarios (statistics)

**Description:**
`GET /api/v1/track-record?from=&to=&side=&band=`: hit rate, mean and median excess return, worst pick, sample size, per horizon; "small sample" flag below 20.

**Acceptance criteria:**
- [x] statistics match a reference computed with pandas in the test (`test_unit_stats_hit_rate_mean_median_worst_match_pandas_reference`, `test_it_track_record_stats_match_pandas_reference_overall_and_by_band`, #222)
- [x] empty ranges return zeros with sample size 0, not errors (TS-TRK-009 to 020, #222)

### S6-T03: Backtest engine

- **Labels:** `type:feature` `area:track-record` `priority:p0` `size:L` `sprint:6`
- **Estimate:** L
- **Dependencies:** S6-T01, S5-T05
- **Spec references:** PRD: Track record and backtest FR-6xx; NFR: performance; ARCHITECTURE: section 4 Data Flows, section 5 Database Schema; TEST_PLAN: Backtest scenarios

**Description:**
`supertrends backtest` as specified: replays the daily loop over stored history through the same factor, composite, and selection code (no separate implementation), with point-in-time fundamentals and next-open entries. Writes results to a separate `backtests` schema and never touches published recommendations. Outputs JSON and a Markdown summary.

**Acceptance criteria:**
- [x] a backtest over the fixture dataset reproduces the live run's picks for the same dates (`test_it_backtest_fixture_dataset_reproduces_live_run_picks_for_same_dates`; `recommendations` unchanged, #227)
- [x] a deliberately leaky indicator injected in a test is caught by the no-look-ahead check (`test_it_backtest_leaky_indicator_injected_is_caught_by_lookahead_check`, #227)
- [x] runtime for 2 years and 20 tickers under 3 minutes on 2 cores (91.6 s and 99.1 s measured, single process; the 180 s assertion runs only without coverage tracing, which takes about 225 s)

### S6-T04: Track Record screen

- **Labels:** `type:feature` `area:ui` `area:track-record` `priority:p0` `size:M` `sprint:6`
- **Estimate:** M
- **Dependencies:** S6-T02
- **Spec references:** PRD: UI FR-7xx, Track record and backtest FR-6xx; ARCHITECTURE: section 6.1 HTTP; TEST_PLAN: e2e scenario e2e_US-008

**Description:**
Summary tiles per side and horizon with sample sizes, a table of every past pick with outcome columns, filters by date range, side, band, and config version, an excess-return distribution chart, and a clearly separated "Backtest (hypothetical)" tab.

**Acceptance criteria:**
- [x] e2e for US-008 passes (5 mocked specs and 2 stack specs, #226)
- [x] losing picks are shown with the same prominence as winners (`TrackRecord.test.tsx` and a computed-style equality check in the mocked e2e)
- [x] backtest figures are never shown without the "hypothetical" label (`BacktestFigures.test.tsx` covers every backtest figure component; the API, CLI and Markdown outputs carry `hypothetical: true`)

### S6-T05: Observability

- **Labels:** `type:feature` `area:observability` `priority:p1` `size:M` `sprint:6`
- **Estimate:** M
- **Dependencies:** S3-T07
- **Spec references:** PRD: Operations FR-9xx; NFR: observability; ARCHITECTURE: section 11 Observability; TEST_PLAN: Observability scenarios

**Description:**
Metrics: `supertrends_run_duration_seconds`, `supertrends_run_state_total{state}`, `supertrends_tickers_scored`, `supertrends_tickers_excluded{reason}`, `supertrends_data_freshness_seconds`, `supertrends_provider_requests_total{provider,status}`, `supertrends_provider_rate_limited_total`, `supertrends_narrative_total{source,result}`, `supertrends_narrative_tokens{kind}`, `supertrends_picks_published{side}`. A Grafana dashboard JSON in `deploy/dashboards/` and PrometheusRule alerts: no published run for the latest completed session by 19:00 ET, data stale, provider error rate above 20 percent for 15 minutes, narrative fallback rate above 50 percent for a run.

**Acceptance criteria:**
- [x] metrics are emitted and scraped in the kind install (ServiceMonitor optional there) (2026-11-30: after a CronJob run in kind, `/metrics` on the host port served `supertrends_run_state_total`, `run_duration_seconds`, `tickers_scored`, `tickers_excluded`, `picks_published`, `narrative_total`, `narrative_tokens` and `data_freshness_seconds`. That was a curl scrape: no Prometheus server runs in kind)
- [x] the dashboard JSON loads in Grafana without errors (`make obs-check`: imported into grafana/grafana:13.3.2, status success)
- [x] alert rules pass `promtool check rules` (6 rules, plus `promtool test rules`; CI job `observability`, #224)

### S6-T06: Data retention and backup notes

- **Labels:** `type:chore` `area:data` `priority:p2` `size:S` `sprint:6`
- **Estimate:** S
- **Dependencies:** S1-T01
- **Spec references:** PRD: Operations FR-9xx; ARCHITECTURE: section 5 Database Schema, section 10 Build and Deployment; TEST_PLAN: Data retention and backup scenarios

**Description:**
Retention job: intraday bars older than 90 days are deleted; daily bars, recommendations, and outcomes are kept forever. `supertrends db backup` wraps `pg_dump` to a file path. Document restore.

**Acceptance criteria:**
- [x] retention never deletes rows referenced by a recommendation's evidence window (`test_it_retention_never_deletes_rows_in_a_recommendation_evidence_window`, `test_it_retention_protects_windows_of_recommendations_older_than_ten_sessions`; ADR-105, #225)
- [x] backup and restore round-trip in an integration test (`test_it_backup_pg_dump_restore_roundtrip_preserves_recommendations`: `pg_dump` then `pg_restore` into a second database; CI installs `postgresql-client-17` to match the server, #225)

### Sprint 6 checklist (non-blocking; unmet items go to docs/GATE_DEBT.md)

- [x] `make demo && make demo-verify` passes and the demo matrix covers the functions added this sprint (2026-11-30, sprint-end branch: 0 failed. The "Track record and backtest" row passes with 8 statistics rows, n up to 85, and a hypothetical 13-pick backtest. The narrative row first failed on that day's data, with the template quoting confidence 76.4 against the API's 76; fixed in #228)
- [x] Outcomes and statistics verified against reference computations (hand-computed forward returns; pandas reference for every statistic, overall and by band)
- [x] Backtest reproduces live picks on the fixture dataset (`test_it_backtest_fixture_dataset_reproduces_live_run_picks_for_same_dates`)
- [x] Track Record screen shows winners and losers with sample sizes (n beside every statistic, a Small sample badge under 20, losers with the same prominence; US-008 e2e)
- [x] Metrics, dashboard, and alert rules validated (`make obs-check`, and `/metrics` in kind after a CronJob run. The fallback alert fires on template-only installs, logged as GD-030)
- [x] Image builds, chart installs on kind, smoke suite passes against it (2026-11-30, sprint-end branch: helm-lint, helm test Succeeded, smoke 11 passed and 2 skipped; `KIND_NODE_IMAGE=kindest/node:v1.34.0`)
- [x] Spec docs audited (PRD FR-601 to 613 and FR-910 match the code and `config/scoring.yaml`: horizons 1, 5, 10, 20, `small_sample` 20, hit definition, 5-session equity curve, 90-day intraday and 30-day `provider_calls` retention. ADR-100 to 105 are folded into the ARCHITECTURE decision log)
- [x] Retrospective written; tag `sprint-6-complete` pushed (2026-12-01, on the `staging` merge commit bcfa14f of #230, after smoke passed there; GD-029 resolved)

---

## Sprint 7: CLI, MCP, Harnesses

**Milestone:** Sprint 7: CLI, MCP, Harnesses
**Duration:** 1 week
**Goal:** agents and the terminal get the same answers as the UI.

### S7-T01: CLI

- **Labels:** `type:feature` `area:cli` `priority:p0` `size:M` `sprint:7`
- **Estimate:** M
- **Dependencies:** S3-T09, S6-T02
- **Spec references:** PRD: API/CLI/MCP FR-8xx; ARCHITECTURE: section 6.2 CLI; TEST_PLAN: CLI scenarios

**Description:**
Typer CLI in the same package. Commands: `supertrends today [--json]`, `supertrends analyze TICKER [--date] [--json]`, `supertrends rank [--date] [--top N]`, `supertrends watchlist list|add|remove`, `supertrends run daily [--date]`, `supertrends ingest`, `supertrends backtest`, `supertrends track-record`, `supertrends status`, `supertrends serve`, `supertrends mcp`, `supertrends healthcheck`, `supertrends db migrate|backup`, `supertrends config show|validate`. Remote mode with `--api-url` and `SUPERTRENDS_API_TOKEN`; local mode talks to the database directly.

**Acceptance criteria:**
- [x] every command has `--help` text and a test (Sprint 9 audit: `tests/unit/test_cli_reads.py::test_unit_cli_every_command_has_help_text`, #233)
- [x] `--json` output validates against the API schemas (Sprint 9 audit: `test_unit_cli_today_json_validates_against_api_schema` and the analyze and config-show schema tests in `tests/unit/test_cli_reads.py`)
- [x] exit codes: 0 ok, 1 error, 2 usage, 3 not ready (Sprint 9 audit: `test_unit_cli_exit_code_mapping` and the exit 1, 2 and 3 tests in `tests/unit/test_cli_reads.py`)

### S7-T02: MCP server

- **Labels:** `type:feature` `area:mcp` `priority:p0` `size:L` `sprint:7`
- **Estimate:** L
- **Dependencies:** S7-T01
- **Spec references:** PRD: API/CLI/MCP FR-8xx; NFR: security; ARCHITECTURE: section 6.3 MCP, section 9 Security Model; TEST_PLAN: MCP scenarios

**Description:**
MCP server using the official Python SDK, exposed two ways: stdio (`supertrends mcp`) and streamable HTTP mounted at `/mcp` on the API (bearer token required). Tools:
- `supertrends_recommend` (date optional): today's picks with evidence
- `supertrends_analyze` (ticker, date optional): full factor breakdown and levels
- `supertrends_rank` (date optional, top N): ranked watchlist
- `supertrends_watchlist` (action list / add / remove, ticker): watchlist management; add and remove require the token
- `supertrends_status`: latest run, data freshness, provider and LLM health
- `supertrends_track_record` (range, side): statistics
- `supertrends_run` (date optional): trigger a run; requires the token

Every tool result that contains a pick includes the disclaimer. Tool descriptions tell the calling agent that results are informational and that Super Trends places no trades.

**Acceptance criteria:**
- [x] an MCP client integration test lists the tools and calls each (Sprint 9 audit: `tests/unit/test_mcp.py`: in-process, stdio and HTTP clients list the seven tools, plus a call test per tool, #235)
- [x] schemas are strict (no additional properties) (Sprint 9 audit: `test_contract_mcp_tool_schemas_strict_no_additional_properties`)
- [x] unauthenticated HTTP calls to write tools return an error (Sprint 9 audit: `test_unit_mcp_watchlist_without_token_returns_error`; unauthenticated `POST /mcp` returns 401)

### S7-T03: Pi extension

- **Labels:** `type:feature` `area:mcp` `priority:p1` `size:M` `sprint:7`
- **Estimate:** M
- **Dependencies:** S7-T02
- **Spec references:** PRD: API/CLI/MCP FR-8xx; ARCHITECTURE: section 6.3 MCP, section 12 Repository Structure; TEST_PLAN: Harness integration scenarios

**Description:**
`integrations/pi/` package `@stokeai-supertrends/pi-extension` built on `pi-agent-core` with TypeBox tool schemas mirroring the MCP tools, slash commands `/supertrends today`, `/supertrends analyze <ticker>`, `/supertrends rank`, and streaming progress for `supertrends_run` through `onUpdate`. It calls the HTTP API. Verify the current `pi-agent-core` package name and API at implementation time.

**Acceptance criteria:**
- [x] unit tests with a mocked API (Sprint 9 audit: `integrations/pi/tests/*.test.ts` with a mocked fetch, run by `make test`, #236)
- [x] README with install and config (Sprint 9 audit: `integrations/pi/README.md` sections Install and Configure)
- [x] coverage at or above 70 percent (Sprint 9 audit: `.coverage-thresholds.toml` sets `integrations/pi/src` to 70, enforced by `scripts/check_coverage.py` in `make coverage` and `ci / coverage`)

### S7-T04: Goose and OpenCode integration

- **Labels:** `type:feature` `area:mcp` `priority:p1` `size:S` `sprint:7`
- **Estimate:** S
- **Dependencies:** S7-T02
- **Spec references:** PRD: API/CLI/MCP FR-8xx; ARCHITECTURE: section 6.3 MCP, section 12 Repository Structure; TEST_PLAN: Harness integration scenarios

**Description:**
`integrations/goose/toolkit.yaml` pointing at the MCP server (stdio and HTTP variants). `integrations/opencode/README.md` with the config snippet. `integrations/claude-code/README.md` with the `.mcp.json` snippet.

**Acceptance criteria:**
- [x] each config is validated by a script that starts the stdio server and lists tools using that config's command line (Sprint 9 audit: `make harness-validate`; `tests/unit/test_harness_configs.py`, #237)

### S7-T05: Harness smoke tests

- **Labels:** `type:test` `area:mcp` `area:ci` `priority:p2` `size:S` `sprint:7`
- **Estimate:** S
- **Dependencies:** S7-T04
- **Spec references:** PRD: API/CLI/MCP FR-8xx; ARCHITECTURE: section 6.3 MCP, section 10 Build and Deployment; TEST_PLAN: Harness smoke scenarios

**Description:**
CI job `harness-smoke-tests` on `staging` and release tags: start the API with the fixture provider, run an MCP client through all read tools, and assert shape.

**Acceptance criteria:**
- [x] job green on `staging` (Sprint 9 audit: `harness-smoke` green on `staging` c1f0adc (46680471522), 0dbae19 (46736061223), 00079ee (46742494738))

### S7-T06: Agent skill for operating Super Trends

- **Labels:** `type:docs` `area:mcp` `priority:p2` `size:S` `sprint:7`
- **Estimate:** S
- **Dependencies:** S7-T01
- **Spec references:** PRD: API/CLI/MCP FR-8xx; ARCHITECTURE: section 6.2 CLI, section 12 Repository Structure; TEST_PLAN: Harness integration scenarios

**Description:**
`.agent/skills/daily-brief/` skill: how an agent should fetch today's picks, summarize them faithfully, and what it must not do (no trade execution, no position sizing, always carry the disclaimer).

**Acceptance criteria:**
- [x] skill listed in `SKILLS.md` (Sprint 9 audit: `SKILLS.md` lists `daily-brief`, #239)
- [x] `run.sh` prints today's picks from a running instance (Sprint 9 audit, 2026-12-02: `SUPERTRENDS_API_URL=http://localhost:18090 .agent/skills/daily-brief/run.sh` against `make up` of the signed staging image `sha-0c2c922` printed the 2026-12-01 picks, the nearest misses and the disclaimer, exit 0)

### Sprint 7 checklist (non-blocking; unmet items go to docs/GATE_DEBT.md)

- [x] `make demo && make demo-verify` passes and the demo matrix covers the functions added this sprint (2026-12-01, sprint-end branch: 0 failed with the UI, 7 screens. The new "CLI and MCP parity with the API" row passes: `supertrends today --json` and `supertrends_recommend` equal `GET /recommendations/latest`, `supertrends_analyze` equals the REST analysis, and `tools/list` returns 7 tools)
- [x] CLI commands tested; `supertrends today --json` matches the API payload (every command has `--help` and a test, exit codes 0/1/2/3, `--json` validated against the API schemas. TS-CLI-011 `ingest` against the fixture provider and TS-CLI-023 `serve` are Deferred, GD-032)
- [x] MCP tools callable over stdio and HTTP; write tools require the token (an MCP SDK client lists and calls every tool over both transports; unauthenticated `POST /mcp` returns 401, and remote stdio writes without a token are refused; TS-MCP-001 to 013)
- [x] Pi, Goose, OpenCode, and Claude Code integration files validated (`make harness-validate` starts each stdio entry with its own command line and gets 7 tools; Pi: Vitest with a mocked API and the TS-MCP-014 schema mirror. The Pi dev tree has high `npm audit` findings, GD-033)
- [x] Image builds, chart installs on kind, smoke suite passes against it (2026-12-01, sprint-end branch: `make image`, kind with `KIND_NODE_IMAGE=kindest/node:v1.34.0`, helm test Succeeded, smoke 12 passed and 1 skipped (no published run before `test_run.py`); unauthenticated `POST /mcp` returns 401 in the cluster)
- [x] Spec docs audited (PRD FR-810 to 819 match the code; FR-813 and the section 12.3 table now list the watchlist tool's `groups` input. ARCHITECTURE 6.2 and 6.3 carry as-built notes and ADR-106 to 110. TEST_PLAN TS-CLI, TS-MCP and TS-DEP-033 and 158 match the tests. DESIGN: no UI change this sprint)
- [x] Retrospective written; tag `sprint-7-complete` pushed (the owner merged #234, #233 and #235 to #240, then #241 promoted `develop` to `staging` as c1f0adc; smoke on `staging` 12 passed and 1 skipped, `staging` CI and `harness-smoke-tests` green; tag pushed on c1f0adc, 2026-12-01, GD-031 resolved)

---

## Sprint 8: Packaging and Stoke Deploy

**Milestone:** Sprint 8: Packaging and Stoke Deploy
**Duration:** 1 week
**Goal:** the complete chart, published as an OCI artifact, deployed to a staging namespace on Stoke through Flux, with deployment docs.

### S8-T01: Complete the Helm chart

- **Labels:** `type:feature` `area:deploy` `priority:p0` `size:L` `sprint:8`
- **Estimate:** L
- **Dependencies:** S3-T11, S6-T05
- **Spec references:** PRD: Operations FR-9xx; NFR: container hardening, availability; ARCHITECTURE: section 10 Build and Deployment, section 9 Security Model, section 11 Observability; TEST_PLAN: Helm chart scenarios

**Description:**
Everything in Build and Deployment, Path 4: all templates, `values.schema.json`, the four profiles, probes, graceful shutdown, PodDisruptionBudget, NetworkPolicy, security contexts, HPA for the API, ServiceMonitor, PrometheusRule, dashboard ConfigMap, Helm tests.

**Acceptance criteria:**
- [x] `helm lint` and `helm template` pass for every profile (Sprint 9 audit: `make helm-lint` in `ci`, every profile; `tests/unit/test_chart_full.py`, #245)
- [x] schema negative tests fail as expected (a secret value in values, an invalid cron, weights that do not sum to 100 in an override) (Sprint 9 audit: `test_chart_values_schema_rejects_secret_value_in_values`, `..._invalid_cron_expression`, `..._weights_not_summing_to_100_in_override`)

### S8-T02: Stoke inventory and profile

- **Labels:** `type:feature` `area:deploy` `priority:p0` `size:M` `sprint:8`
- **Estimate:** M
- **Dependencies:** S8-T01, S0-T10
- **Spec references:** PRD: Operations FR-9xx; ARCHITECTURE: section 10 Build and Deployment (Stoke profile), section 3 Decision Log, section 9 Security Model; TEST_PLAN: Helm chart and Stoke profile scenarios

**Description:**
Run (or ask the owner to run) `scripts/stoke-inventory.sh`. From `private/STOKE_INVENTORY.md`, finalize the Stoke profile. The public `values-stoke.yaml` carries only generic, non-identifying settings (architecture selector, resources, feature toggles) and documented placeholders. Cluster-specific values (LLM gateway URL and model name, hostnames, storage class, ServiceMonitor labels, secret mechanism) go into a values patch that lives only in the owner's Stoke GitOps repository; write it to `private/stoke-values.yaml` for the owner to copy. Anything classified INSTALL needs an ADR explaining why it cannot be avoided; the default answer is to reuse what Stoke already runs.

**Acceptance criteria:**
- [x] `private/stoke-values.yaml` resolves every placeholder, or each unresolved one has an owner checklist entry (Sprint 9 audit: unresolved `REPLACE_*` placeholders are each named in docs/OWNER_CHECKLIST.md #38 with the `--strict` bundle command, #246)
- [x] nothing under `private/` is tracked by git (Sprint 9 audit: `private/` in `.gitignore`, `git ls-files private` empty, `test_repo_private_directory_and_logs_are_git_ignored_and_untracked`)
- [x] `helm template` with the Stoke profile renders only ARM64-compatible images and requests no GPU (Sprint 9 audit: `tests/unit/test_chart_stoke.py::test_chart_stoke_profile_renders_only_arm64_compatible_images_no_gpu`)

### S8-T03: OCI image and chart publishing

- **Labels:** `type:feature` `area:deploy` `area:ci` `priority:p0` `size:M` `sprint:8`
- **Estimate:** M
- **Dependencies:** S8-T01
- **Spec references:** PRD: Operations FR-9xx; NFR: supply chain security; ARCHITECTURE: section 10 Build and Deployment, section 9 Security Model; TEST_PLAN: Release and publishing scenarios

**Description:**
`release-images.yml` and `release-chart.yml`: multi-arch build, push to GHCR, cosign keyless signing, SBOM and provenance attestations, Trivy scan failing on high or critical, `helm package` and `helm push` to `oci://ghcr.io/mohnishbasha/charts`, chart signed with cosign. `sha-` tags on every merge to `staging`.

**Acceptance criteria:**
- [x] a merge to `staging` produces a signed `sha-` image and chart (Sprint 9 audit: staging push 0c2c922, the #265 merge, ran `release-images` (46819971668) and `release-chart` (46819971664) green; `make image-verify` verified `ghcr.io/mohnishbasha/stokeai-supertrends@sha256:5224693b…` (multi-arch manifest list, amd64 and arm64) and the chart `0.1.0-sha-0c2c922` `@sha256:7b5f57ce…` with `SIGNER_WORKFLOW=release-chart.yml`, 2026-12-02)
- [x] `cosign verify` with the documented command succeeds (Sprint 9 audit: staging push 0c2c922, the #265 merge, ran `release-images` (46819971668) and `release-chart` (46819971664) green; `make image-verify` verified `ghcr.io/mohnishbasha/stokeai-supertrends@sha256:5224693b…` (multi-arch manifest list, amd64 and arm64) and the chart `0.1.0-sha-0c2c922` `@sha256:7b5f57ce…` with `SIGNER_WORKFLOW=release-chart.yml`, 2026-12-02)
- [x] a seeded critical CVE fails the scan in a test branch (Sprint 9 audit: `seeded-cve-check.yml` requires `make image-scan` to fail on `tests/fixtures/seeded-cve/`; green on `develop` (46818455485))

### S8-T04: Flux manifests

- **Labels:** `type:feature` `area:deploy` `priority:p0` `size:M` `sprint:8`
- **Estimate:** M
- **Dependencies:** S8-T03
- **Spec references:** PRD: Operations FR-9xx; NFR: secrets handling; ARCHITECTURE: section 10 Build and Deployment, section 9 Security Model; TEST_PLAN: Flux manifest validation scenarios

**Description:**
`deploy/flux/` with base and overlays for `supertrends-stage` and `supertrends` namespaces: Namespace, OCIRepository (chart, with cosign verification), HelmRelease (values from the Stoke profile, image by digest, install and upgrade remediation with automatic rollback, Helm tests enabled), and a Kustomization. Secrets follow the mechanism found in the inventory (SOPS or External Secrets); no secret values in git.

**Acceptance criteria:**
- [x] `kustomize build` succeeds for both overlays (Sprint 9 audit: `tests/unit/test_flux_manifests.py::test_flux_kustomize_build_succeeds_for_stage_and_prod_overlays`, #243)
- [x] `flux build` (or `kubeconform` with Flux CRD schemas) validates them in CI (Sprint 9 audit: `flux-validate.yml` runs `kubeconform -strict` with the Flux CRD schemas; green on `staging` 0dbae19 (46736061197))
- [x] the manifests are ready to be copied or referenced by the Stoke GitOps repository (Sprint 9 audit: `make stoke-gitops-bundle` (#248); `test_flux_manifests.py` checks cosign verification, digest pinning, rollback and no secret values)

### S8-T05: Staging deploy on Stoke

- **Labels:** `type:feature` `area:deploy` `priority:p0` `size:M` `sprint:8`
- **Estimate:** M
- **Dependencies:** S8-T04, S8-T02
- **Spec references:** PRD: Operations FR-9xx; ARCHITECTURE: section 10 Build and Deployment (Stoke profile); TEST_PLAN: Smoke checklist, Staging deploy scenarios

**Description:**
Open a PR to the Stoke GitOps repository adding the `supertrends-stage` overlay (owner merges it), or, if the owner provided direct access, apply it. After reconciliation: `helm test`, `make smoke SMOKE_BASE_URL=...`, trigger a run on the fixture provider, then on the real provider once the owner has created the API key secret.

**Acceptance criteria:**
- [ ] staging namespace healthy on Stoke (not met: owner-only Stoke cluster access, docs/OWNER_CHECKLIST.md #4, #5, #7, #38; GD-037)
- [ ] smoke suite passes against it (not met: owner-only Stoke cluster access, docs/OWNER_CHECKLIST.md #4, #5, #7, #38; GD-037)
- [ ] a real-provider run publishes picks (not met: owner-only Stoke cluster access, docs/OWNER_CHECKLIST.md #4, #5, #7, #38; GD-037)
- [ ] rollback tested once (`flux suspend`, `helm rollback`, resume) and recorded (not met: owner-only Stoke cluster access, docs/OWNER_CHECKLIST.md #4, #5, #7, #38; GD-037)
- [x] If cluster access is not available, everything up to the PR is complete and the remaining steps are in the owner checklist with exact commands (Sprint 9 audit: docs/OWNER_CHECKLIST.md #7 (steps 1 to 7 with exact commands) and #38; tooling in #248)

### S8-T06: Upgrade, rollback, and air-gap tests

- **Labels:** `type:test` `area:deploy` `area:ci` `priority:p1` `size:M` `sprint:8`
- **Estimate:** M
- **Dependencies:** S8-T01
- **Spec references:** PRD: Operations FR-9xx; ARCHITECTURE: section 10 Build and Deployment; TEST_PLAN: Upgrade, rollback, and air-gap scenarios

**Description:**
CI job on kind: install the previous chart version, upgrade to the current one with a database migration, run smoke, roll back, run smoke. Document the air-gapped install for the self-host profile (mirror images and chart with `oras` or `skopeo`, set `global.imageRegistry`).

**Acceptance criteria:**
- [x] upgrade and rollback job green (Sprint 9 audit: `kind-upgrade` job `upgrade-rollback` green on `staging` 0dbae19 (46736061385) and 00079ee (46742494326); safe-rollback path for strict previous images in #263 (ADR-133))
- [x] the air-gap procedure is exercised once on kind with a local registry (Sprint 9 audit: `kind-upgrade` job `airgap` (`scripts/airgap-install-test.sh`) green on the same runs, #247)

### S8-T07: docs/DEPLOYMENT.md

- **Labels:** `type:docs` `area:deploy` `priority:p0` `size:M` `sprint:8`
- **Estimate:** M
- **Dependencies:** S8-T05
- **Spec references:** PRD: Operations FR-9xx; ARCHITECTURE: section 10 Build and Deployment; TEST_PLAN: Deployment documentation scenarios

**Description:**
Local build, local deploy, images, chart, kind loop, Stoke through Flux, secrets, upgrades, rollback, backup and restore, troubleshooting (provider rate limits, stale data, LLM gateway down, CronJob time zone), and the verification command for every step.

**Acceptance criteria:**
- [x] a second agent session following only DEPLOYMENT.md brings up kind from a clean clone (Sprint 9 audit: TS-DEP-223 manual, passed 2026-12-01 at f268610 (kind-up, helm-test 2/2, smoke 13 passed, kind-down))
- [x] every command in the doc is exercised by CI or marked "owner, cluster only" (Sprint 9 audit: `tests/unit/test_deployment_doc.py::test_cluster_commands_against_stoke_are_marked_owner_only` (TS-DEP-220), #249)

### Sprint 8 checklist (non-blocking; unmet items go to docs/GATE_DEBT.md)

- [x] `make demo && make demo-verify` passes and the demo matrix covers the functions added this sprint (2026-12-01, sprint-end branch: 0 failed, 11 rows PASS, 7 screens with the UI. Sprint 8 added no product function, so the matrix has no new row; the deployment paths are checked by `ci / kind-e2e`, `kind-upgrade` and `flux-validate` instead)
- [x] Chart complete; lint, template, and schema tests pass for all four profiles (`make helm-lint`: kind, stoke, selfhost and hosted rendered and validated with kubeconform, plus the schema negatives for a literal secret, an invalid cron and an unknown key; #245, #246)
- [x] Signed multi-arch image and OCI chart published from `staging`; `cosign verify` succeeds (Sprint 9 audit: staging push 0c2c922, the #265 merge, ran `release-images` (46819971668) and `release-chart` (46819971664) green; `make image-verify` verified `ghcr.io/mohnishbasha/stokeai-supertrends@sha256:5224693b…` (multi-arch manifest list, amd64 and arm64) and the chart `0.1.0-sha-0c2c922` `@sha256:7b5f57ce…` with `SIGNER_WORKFLOW=release-chart.yml`, 2026-12-02)
- [x] Flux overlays validate in CI (`flux-validate.yml`, `make flux-validate`: kustomize build of the base and the stage and prod overlays, `kubeconform -strict`; #243)
- [x] Staging on Stoke healthy and smoke-tested, or blocked only on recorded owner actions (blocked on owner checklist items 4, 5, 7 and 38; the bundle and verification tooling are built and tested, #248; GD-037)
- [x] Upgrade and rollback test green (`kind-upgrade` workflow: sprint-7-complete to this commit on kind, migrate hook, smoke, `helm rollback`, smoke; green on #247 and #248)
- [x] `docs/DEPLOYMENT.md` complete and `docs/ARCHITECTURE.md` deployment chapter matches it (#249; every command is run by CI or marked owner, cluster only, enforced by `tests/unit/test_deployment_doc.py`; a second agent session brought up kind from a clean clone using only the guide, TS-DEP-223)
- [x] Retrospective written; tag `sprint-8-complete` pushed (on `staging` 0dbae19, 2026-12-01)

## Sprint 9: Release v1.0.0

**Milestone:** Sprint 9: Release v1.0.0
**Duration:** 1 week
**Goal:** a hardened, signed v1.0.0 running in the production namespace on Stoke, deployed by digest.

Note: where the source lists dependencies as "all prior", they are expressed below as the final task of each earlier sprint, which transitively covers all prior tasks.

### S9-T01: Security review

- **Labels:** `type:security` `area:ci` `priority:p0` `size:M` `sprint:9`
- **Estimate:** M
- **Dependencies:** S0-T10, S1-T08, S2-T09, S3-T13, S4-T09, S5-T07, S6-T06, S7-T06, S8-T07
- **Spec references:** PRD: Operations FR-9xx; NFR: security, secrets handling; ARCHITECTURE: section 9 Security Model, section 10 Build and Deployment; TEST_PLAN: Security scenarios

**Description:**
Walk the Security Guidelines section line by line and record evidence for each item in `docs/SECURITY_REVIEW.md`. Run `pip-audit`, `npm audit`, Trivy (image and chart config), `gitleaks` over the full history, and a check that no response, log, or metric contains a secret. (Dependencies: all prior.)

**Acceptance criteria:**
- [ ] zero high or critical findings open (not met: 0 fixable high or critical (the release gate fails on any, `release-images` green on 0c2c922), but 96 unfixed Debian 12 base-image findings are open; accepting that reading or switching the base image is the owner's call, docs/OWNER_CHECKLIST.md #41; GD-041)
- [x] any accepted medium has a written rationale (`docs/SECURITY_REVIEW.md` section 3 gives the rationale for KSV-0125, the one accepted medium; #257)

### S9-T02: Resilience tests

- **Labels:** `type:test` `area:data` `priority:p0` `size:M` `sprint:9`
- **Estimate:** M
- **Dependencies:** S3-T07
- **Spec references:** PRD: Operations FR-9xx, Ingestion FR-1xx; ARCHITECTURE: section 8 Run State Machine and Atomic Publication, section 4 Data Flows; TEST_PLAN: Resilience and fault injection scenarios

**Description:**
Fault injection in integration tests: provider 429 storm, provider outage mid-run, database restart mid-run, LLM timeout, half-day session, missing intraday data, a ticker delisted mid-history, a split on run day.

**Acceptance criteria:**
- [x] each scenario ends in either a correct published run or a clean failed run with the previous result still latest (TS-OPS-005 and TS-OPS-013 to TS-OPS-020 in `tests/integration/test_resilience.py`, #258, green in `ci / integration`)
- [x] none ends in a partial publication (TS-OPS-005 terminates the publishing backend before commit and asserts no rows from the failed run; #258)

### S9-T03: Performance pass

- **Labels:** `type:chore` `area:observability` `priority:p1` `size:M` `sprint:9`
- **Estimate:** M
- **Dependencies:** S8-T05
- **Spec references:** PRD: Operations FR-9xx; NFR-001, NFR-003, NFR-004, NFR-010; ARCHITECTURE: section 11 Observability, section 10 Build and Deployment; TEST_PLAN: Performance and NFR scenarios

**Description:**
Measure NFR-001, 003, 004, 010 on the Stoke staging namespace and in CI. Fix regressions. Record results in `docs/PERFORMANCE.md`.

**Acceptance criteria:**
- [x] all four NFRs met or an ADR explains the gap and the plan (`docs/PERFORMANCE.md`: NFR-001, 003, 004 and 010 met in CI and locally; ADR-119 records the Stoke half as owner-blocked with the plan, `make stoke-perf-verify`, owner checklist #42; #259)

### S9-T04: Full QA pass

- **Labels:** `type:test` `area:ci` `priority:p0` `size:M` `sprint:9`
- **Estimate:** M
- **Dependencies:** S0-T10, S1-T08, S2-T09, S3-T13, S4-T09, S5-T07, S6-T06, S7-T06, S8-T07
- **Spec references:** PRD: all FR groups; ARCHITECTURE: section 10 Build and Deployment; TEST_PLAN: all scenarios and the manual smoke checklist

**Description:**
Run every scenario in TEST_PLAN.md. Run the manual smoke checklist on staging. Confirm the TradingView parity test is passing (not skipped); if the owner files are still missing, this is a release blocker recorded in the owner checklist. (Dependencies: all prior.)

**Acceptance criteria:**
- [x] no Deferred scenarios remain (`grep -c '| Deferred' docs/TEST_PLAN.md` is 0 outside the legend, 2026-12-02)
- [ ] Skipped ones each have a reason and a manual result (not met: every Skipped row has a reason; manual results are recorded for TS-DEP-008, TS-DEP-027 (staging), TS-UI-049, TS-SEC-036 and TS-A11Y-013 (accessibility tree), but TS-IND-021/022/141/142 need the owner's TradingView exports (GD-016, GD-018), TS-DEP-029/031 need v1.0.0 and production, TS-DEP-030 and TS-SEC-026 need Stoke (GD-037), and TS-SEC-019 needs a second GitHub account (GD-001))

### S9-T05: Documentation pass

- **Labels:** `type:docs` `area:ui` `priority:p1` `size:M` `sprint:9`
- **Estimate:** M
- **Dependencies:** S0-T10, S1-T08, S2-T09, S3-T13, S4-T09, S5-T07, S6-T06, S7-T06, S8-T07
- **Spec references:** PRD: UI FR-7xx, Operations FR-9xx; ARCHITECTURE: section 11 Observability; TEST_PLAN: Documentation scenarios

**Description:**
README from the template, `docs/USER_GUIDE.md` (how to read a card, what each factor means, what confidence and invalidation mean, how to tune `config/scoring.yaml`, how to read the track record), `docs/RUNBOOK.md` (alerts and what to do), CHANGELOG for 1.0.0. (Dependencies: all prior.)

**Acceptance criteria:**
- [x] every factor in the UI links to its section in the user guide (TS-DOC-852 `ui/src/lib/factorGuide.test.tsx`; #255)
- [x] the runbook covers every alert rule (TS-DOC-850 `unit_docs_runbook_has_a_section_for_every_alert_rule`; #255)

### S9-T06: Release

- **Labels:** `type:chore` `area:deploy` `priority:p0` `size:M` `sprint:9`
- **Estimate:** M
- **Dependencies:** S9-T01, S9-T02, S9-T03, S9-T04, S9-T05
- **Spec references:** PRD: Operations FR-9xx; NFR: supply chain security; ARCHITECTURE: section 10 Build and Deployment (Release Checklist); TEST_PLAN: Release scenarios

**Description:**
Follow the Release Checklist in Versioning: bump `VERSION` to `1.0.0`, PR `staging` to `main` (owner approval), annotated tag `v1.0.0`, release workflow publishes signed multi-arch images and the chart, GitHub Release body from `scripts/extract-changelog.sh`.

**Acceptance criteria:**
- [ ] `ghcr.io/mohnishbasha/stokeai-supertrends:1.0.0` exists for both architectures and verifies with cosign (not met: needs the owner's `staging` to `main` approval and merge, then the `v1.0.0` tag (owner checklist #8); GD-042)
- [ ] the chart `1.0.0` is pullable from the OCI registry (not met: needs the owner's `staging` to `main` approval and merge, then the `v1.0.0` tag (owner checklist #8); GD-042)

### S9-T07: Production deploy by digest

- **Labels:** `type:chore` `area:deploy` `priority:p0` `size:S` `sprint:9`
- **Estimate:** S
- **Dependencies:** S9-T06
- **Spec references:** PRD: Operations FR-9xx; ARCHITECTURE: section 10 Build and Deployment, section 11 Observability; TEST_PLAN: Smoke checklist, Production deploy scenarios

**Description:**
Update the `supertrends` overlay to chart `1.0.0` and the image digest from the release, through the Stoke GitOps repository. After reconciliation: Helm tests, smoke suite, first production run, dashboard and alerts confirmed.

**Acceptance criteria:**
- [ ] production namespace healthy (not met: needs v1.0.0 and the Stoke GitOps repository and cluster (owner checklist #8, #45); GD-042)
- [ ] the first scheduled run publishes (not met: needs v1.0.0 and the Stoke GitOps repository and cluster (owner checklist #8, #45); GD-042)
- [ ] post-release actions from Versioning completed (not met: needs v1.0.0 and the Stoke GitOps repository and cluster (owner checklist #8, #45); GD-042)

### Post-plan additions (2026-12-07 to 2026-12-08, owner requests)

These were not in the original plan. The owner asked for them to get staging running on the Spark cluster before the GitOps path (ADR-118) is unblocked. Each was merged into `develop` through its own PR.

| Task | PR | What | Tests |
|---|---|---|---|
| S9-T07a deploy-stoke | #290 | `make stokeai-deploy` runs Stoke staging in one command | TS-DEP-966 |
| S9-T08 deploy-spark | #291 | `make stokeai-deploy-spark`: staging on one Spark node with Helm, outside GitOps | TS-DEP-967 |
| S9-T09 make targets | #292 | `make help` sections; every StokeAI target is `stokeai-*` | TS-DEP-968 |
| S9-T10 spark routes | #293 | `make stokeai-deploy-routes`: HTTPRoute and Gateway NetworkPolicy for `supertrends-stage.openstoke.com` | TS-DEP-969 |
| S9-T11 spark alpaca | #294 | Spark staging on Alpaca market data, paper key pair from OpenBao `stoke/applications/supertrends` | TS-DEP-970 |
| S9-T12 spark edge | #295 | Every Stoke gateway serves the host through Cilium ClusterMesh (ADR-134) | TS-DEP-971 |
| S9-T07b deploy-prod | this PR | `make stokeai-deploy-prod` and `make stokeai-deploy-prod-routes`: production on one Spark node with Helm from the signed v1.0.0 chart and image, at `supertrends.openstoke.com` (ADR-135). The owner chose this over the GitOps path for now (2026-12-10) | TS-DEP-976 |

| S10-T01 handbook theme | merged (#308, #309); on staging 2026-12-12 | Light default and the StokeAI Handbook / Serverless Ventures palette (moss accent, teal bullish), the header logo, the SVG favicon, and the footer Terms of Use, Privacy Policy and copyright line (FR-720, FR-724; owner request 2026-12-10) | TS-UI-002, TS-UI-048, TS-A11Y-003, TS-UI-911 to TS-UI-913 |
| S10-T04 litellm | merged (#312, #315); on staging 2026-12-12 | The MCP server registered with the LiteLLM gateway (`make stokeai-register-litellm`, in-cluster URL, token as a static header, tools checked through LiteLLM) and narratives through LiteLLM (`make stokeai-deploy-spark LITELLM=1 LLM_MODEL=<model>`, `deploy/spark/values-litellm.yaml`, chart `llm.apiKeySecret`); off by default; ADR-137; owner request 2026-12-10 | TS-DEP-980 to TS-DEP-984 |
| S10-T02 today cards and watchlists | merged (#313); on staging 2026-12-12 | Seed v2 with seven themed lists and 189 symbols, `supertrends watchlist reseed [--replace]`, redesigned Today pick cards (two per row, score bar, key-levels strip, All levels, Read more), watchlist chips on Today and the Watchlist, Watchlist search, `?group=`, collapsed Manage lists and Not ranked today, and Ticker research links to Yahoo Finance and Morningstar (FR-006, FR-725 to FR-733; owner request 2026-12-10) | TS-WL-950 to TS-WL-957, TS-UI-914 to TS-UI-927 |
| S10-T03 alpaca paper trading | merged (#314); on staging 2026-12-12 | Opt-in, off by default: published picks become simulated paper trades on an Alpaca paper account only (fixed host `paper-api.alpaca.markets`, separate key pair from env or a Kubernetes Secret). Risk-based sizing, GTC OTO entry with a catastrophic stop, invalidation, sell-signal and time exits, position caps, drawdown breaker, kill switch, idempotent orders and an append-only audit trail; read-only Trades API and page, `supertrends trades` CLI, Settings naming and Alpaca section, the risk and paper trades guide (`docs/RISK_AND_TRADING.md` and `/guide/risk-and-trades`), Helm `trading` values (FR-1500 to FR-1521, ADR-136; owner request 2026-12-10) | TS-TRD-001 to TS-TRD-080, TS-UI-930 to TS-UI-935 |
| S10-T05 trade journal | this PR | Trade journal of every executed paper trade (`/trades/journal`), Active trades with the next run's exit (`/trades/active`), one exit check shared by the daily run and the page so exits are part of each run's executions, and regular-hours-only orders (`extended_hours` false; fills outside hours flagged) (FR-1522 to FR-1525, ADR-136; owner requests 2026-12-12) | TS-TRD-081 to TS-TRD-090, TS-UI-940 to TS-UI-942 |
| S10-T06 stop raise | this PR (stacked on S10-T05) | Optional, off-by-default, paper-only stop raise: each run moves a held trade's stop to the Supertrend line minus 1.0 x ATR14, only toward profit, by cancelling the OTO leg and sending a standalone GTC stop (Alpaca cannot replace OTO legs); restore on failure; Active trades and the journal show the resting stop; Helm `trading.trailStop` (FR-1526, ADR-136; owner decision 2026-12-12). Live trading recorded as a future owner item | TS-TRD-091 to TS-TRD-098, TS-UI-943 |
| S10-T07 nav, ticker identity, models used | this PR | Header nav links for Active trades and Journal; ticker page shows company name and listing exchange (Alpaca asset catalog or Massive overview, filled by each run, display only, migration 0005); Settings lists the language models that wrote narratives (FR-1527, FR-1528, ADR-136; owner requests 2026-12-12) | TS-ING-903 to TS-ING-908, TS-API-916, TS-UI-944 to TS-UI-946 |
| S10-T08 LiteLLM key targets | #326 | `make stokeai-litellm-models` lists LiteLLM models; `make stokeai-litellm-key LLM_MODEL=<model>` creates a one-model virtual key, proves it, and stores it in `supertrends-litellm` without printing it (ADR-137; owner request 2026-12-12) | TS-DEP-986 to TS-DEP-990 |
| S10-T09 advisory model reviews | #328 | Per-pick AI review on the ticker page, run review on the Runs page, and model-suggested scoring.yaml changes on Track record for the owner to adopt by hand; off by default, after publish, guarded, append-only `model_reviews` (migration 0006); never feeds scoring, ranking, selection, narratives or orders (FR-1529 to FR-1532, ADR-138; owner decision 2026-12-12) | TS-REV-001 to TS-REV-050, TS-UI-947 to TS-UI-949 |
| S10-T10 LLM thinking off | #330 | Staging narratives fell back to templates (`error:empty completion`): the Qwen3 model spent the 220-token cap reasoning. `llm.disableThinking` / `SUPERTRENDS_LLM_DISABLE_THINKING` sends `chat_template_kwargs.enable_thinking=false` with narrative and review requests; on in the LiteLLM layer (ADR-137) | TS-NAR-652, TS-REV-006, TS-DEP-991 |
| S10-T11 auto-merge chore PRs | #343 | `.github/workflows/automerge.yml`, `automerge-sweep.yml` and `scripts/automerge.sh`: auto-merge (merge commit) for the owner's `chore:` PRs and Dependabot patch and minor bumps into develop and staging once required checks pass, with a sweep that picks up open PRs and updates one that fell behind at a time; staging and branch updates need the `AUTOMERGE_TOKEN` secret so `release-images` and the checks still run (ADR-139; owner request 2026-12-13) | TS-DEP-992 to TS-DEP-994 |
| S10-T12 one trades nav | this PR | Remove the C-65 TradesNav row from Trades, Active trades and Journal: the header already links the three views (owner request 2026-12-13) | TS-UI-940, TS-UI-942 |
| S10-T13 bar continuity | this PR | Data quality class `inconsistent`: a ticker whose last 60 stored daily bars mix providers, or that jumps more than 50 percent overnight with no split, is excluded; a benchmark in that state fails the run; ingest refetches the whole history when the provider changes. Staging had FXI, SPY and QQQ on synthetic fixture bars with three Alpaca bars on top, which made FXI a false Buy (ADR-140; owner request 2026-12-13) | TS-ING-909 to TS-ING-913 |
| S10-T14 API token from OpenBao | #347 | `secrets.apiTokenSecret` in the chart and `deploy/spark/values-api-token.yaml`: the Super Trends API token comes from OpenBao (`SUPERTRENDS_API_TOKEN` at `stoke/applications/supertrends`, production `SUPERTRENDS_PROD_API_TOKEN`) instead of the chart-generated one; `make stokeai-deploy-spark API_TOKEN=openbao` by default; smoke, LiteLLM registration and verify scripts read the synced token (ADR-141; owner request 2026-12-13) | TS-DEP-995, TS-DEP-996 |
| S10-T15 Version and deploy date in the header | this PR | Header shows `v<version> · <date>` next to the theme toggle (FR-1533, DESIGN C-13). `GET /api/v1/status` gains `deployed_at` from `SUPERTRENDS_DEPLOYED_AT`; chart value `deployedAt` sets it, and `make stokeai-deploy-spark` stamps the UTC deploy time when the chart supports it. TS-API-917, TS-UI-950, TS-UI-951, TS-DEP-997. |
| S10-T16 Ticker Signals tab | this PR | New `supertrends.signals` package and `GET /api/v1/tickers/{symbol}/signals`; ticker page tabs Overview and Signals (`?tab=signals`) with eight expandable widget cards; `/guide/signals`, header link and `docs/SIGNALS.md`. Display only, our data only, no text model, scoring unchanged (FR-1550 to FR-1568, ADR-142). TS-SIG-001 to TS-SIG-013, TS-API-930 to TS-API-934, TS-UI-960 to TS-UI-970. |
| S10-T17 entry-gate and exit-rule backtest | this PR | Hypothetical research backtest: the replay's buy picks under entry gates E0 (baseline), E1 (fresh flip: within 3 bars of a flip up, at most 1.5 ATR above the line), E2 (no chase: defer when over 2 ATR, RSI over 75, or reward to risk under 1.5, fill on a pullback into the line-to-cloud zone within 10 sessions) and E12, times exit rules X0 (close below the line), X1 (ratchet, break-even at 1R, half off at the first resistance or 2R), X2 (X1 with a 3 x ATR(22) chandelier) and X3 (X1 plus a 34/50 cloud exit). `config/backtest_rules.yaml`, `supertrends backtest-rules` (JSON, Markdown, CSV; `--fixture`), `GET /api/v1/backtests/{id}/rules`, Backtest tab table (C-69). Also fixes `supertrend.distance_atr` always null on picks. Live scoring and `scoring.version` unchanged (FR-1570 to FR-1580, ADR-143; owner request 2026-12-13) | TS-BKT-980 to TS-BKT-999 |
| S10-T18 Runs page conflict message | this PR | Run now before the day's close got 409 `session-not-complete`, and the Runs page showed "A run is already in progress" with no run listed. The page now explains that the session has not closed and keeps the button enabled; a real `run-in-progress` 409 shows the server's detail naming the run (owner report 2026-12-14) | TS-UI-971, TS-UI-972 |
| S10-T19 backtest win-rate filters | this PR | Research only: entry filters ET (top-ranked buy), EM (SPY daily Supertrend up), EW (weekly Supertrend up), EE (no earnings within 5 trading days), EA (all four), and exit X4 (X2 with the partial at 1.5R) in the rules backtest; `config/backtest_rules.yaml` version 2. Live scoring and `scoring.version` unchanged (FR-1581 to FR-1586, ADR-143 addendum; owner request 2026-12-14) | TS-BKT-1000 to TS-BKT-1006 |

Status on 2026-12-08: staging runs on bundle1-1 with Alpaca data. The first real-provider run, `01M9C0N9N93EF5NYNHJZETCM4R`, published (owner checklist #9). Owner checklist #51 is to run `make stokeai-deploy-routes` once.

## Final Gate (the only hard gate)

- [ ] Every checklist item from Sprints 0 to 8 is checked and `docs/GATE_DEBT.md` is empty (not met: all agent-verifiable boxes are ticked; GD-001, GD-016, GD-018, GD-028, GD-037, GD-041, GD-042 and GD-043 stay open on owner-only actions and GD-044 on the track-record margin, docs/OWNER_CHECKLIST.md)
- [x] `make demo && make demo-verify` passes with every function PASS (2026-12-02 on `develop` with the S9 changes (#256 to #264): 0 failed, 11 functions PASS, 7 screens; `demo-report/index.html`)
- [ ] Security review complete with zero high or critical findings (not met: review complete (#257), 0 fixable high or critical; 96 unfixed base-image findings await the owner's decision, owner checklist #41; GD-041)
- [x] Resilience scenarios pass (TS-OPS-005, TS-OPS-013 to TS-OPS-020, #258, green in `ci / integration`)
- [ ] NFRs measured and met (not met: the CI half is met, GD-044 resolved 2026-12-08 after #273, and the rest met in CI and locally (`docs/PERFORMANCE.md`, #259); the Stoke staging half needs the cluster, ADR-119, owner checklist #42; GD-037)
- [ ] TradingView parity test passing (not met: the owner's TradingView exports are missing, so TS-IND-021/022/141/142 skip; owner checklist #3; GD-016, GD-018)
- [ ] v1.0.0 tagged, signed, published; chart published (not met: needs the owner to approve and merge `staging` to `main` before the tag, owner checklist #8; GD-042)
- [ ] Production on Stoke running by digest; first scheduled run published (not met: needs v1.0.0 and the Stoke GitOps repository and cluster, owner checklist #45; GD-042)
- [x] All five spec docs final and consistent with the code (audited 2026-12-02 in #269: TEST_PLAN counts recounted, as-built notes corrected, `make dev` built so ARCHITECTURE 10.4 holds, the 10.11 version-check guards removed; PRD and DESIGN need no change)
- [ ] Retrospective written; tag `sprint-9-complete` pushed (not met: the retrospective is written and the tag is on `staging` ac85d4b, but the agent pushed it before the Final Gate was green, against BUILD_PROMPT rule 22; owner checklist #47; GD-043)
