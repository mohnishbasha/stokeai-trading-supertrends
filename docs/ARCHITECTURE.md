# Super Trends Market Agent: Architecture

| Field | Value |
|---|---|
| Document | `docs/ARCHITECTURE.md` |
| Version | 1.0.0 |
| Date | 2026-11-14 |
| Product | Super Trends Market Agent (short form: Super Trends) |
| Owner | Serverless Ventures LLC |
| License of the project | Super Trends Community License (PolyForm Noncommercial 1.0.0, SPDX `PolyForm-Noncommercial-1.0.0`). Source-available, free for noncommercial use. |

**Status of this document.** This document is the source of truth for the structure and the contracts of Super Trends: components, decisions, data flows, database schema, HTTP API, CLI, MCP tools, provider interfaces, the run state machine, the security model, build and deployment, observability, repository layout, and configuration. `docs/PRD.md` is the source of truth for product behavior and carries the Signal Engine Specification formulas verbatim; this document references those formulas and does not restate them in full except where a contract depends on them. Any change to a contract defined here (API, CLI, MCP, schema, provider interface, state machine, deployment shape, configuration schema) follows the Spec Change Protocol: option A (internal only, stated in the PR), option B (this document updated in the same PR), or option C (a spec issue filed, scheduled, and closed in the same sprint). A change to any scoring formula, weight, or threshold is always option B and bumps `scoring.version` in `config/scoring.yaml`.

**Conventions used in this document.**
- "Session" means a regular XNYS trading session. "Trade date" is the session date in America/New_York.
- All timestamps stored in the database are `timestamptz` in UTC. All trade dates are `date` values in exchange time.
- Placeholders that must never be replaced with real values in this public repository are written as `REPLACE_...` or `<...>`.
- Section numbers are stable. Other documents cross-reference them (for example "ARCHITECTURE section 6.1").

---

## 1. System Overview

Super Trends is a CPU-only, single-owner server product. A scheduled job ingests end-of-day market data for a watchlist, computes indicators, scores twelve factors per ticker, combines them into a composite score, selects at most 3 buys and at most 2 sells, writes a justification per pick, and publishes the result atomically. A stateless API serves the published results to a browser UI, a CLI, and an MCP server. An LLM is used only to word the narrative, never to score.

```
                                   Owner (browser, terminal, AI agent)
                                                 |
                       tailnet or private cluster ingress (no public LoadBalancer)
                                                 |
 +--------------------------------------------------------------------------------------------+
 | Kubernetes namespace: supertrends (prod) or supertrends-stage (stage)                       |
 |                                                                                            |
 |   +-------------------------------+        +-----------------------------------------+     |
 |   | API Deployment                |        | CronJob: daily run                      |     |
 |   | `supertrends serve`           |        | `supertrends run daily`                 |     |
 |   |  - FastAPI /api/v1/*          |        | 30 17 * * 1-5 America/New_York          |     |
 |   |  - UI static files (ui/dist)  |        | concurrencyPolicy: Forbid               |     |
 |   |  - MCP streamable HTTP /mcp   |        +-------------------+---------------------+     |
 |   |  - /healthz /readyz /metrics  |                            |                           |
 |   +---------------+---------------+        +-------------------+---------------------+     |
 |                   |                        | Worker Deployment (ADR-020)             |     |
 |                   | read; enqueue manual   | `supertrends worker`                    |     |
 |                   | runs; watchlist writes | executes queued manual runs             |     |
 |                   |                        +-------------------+---------------------+     |
 |                   v                                            v                           |
 |   +--------------------------------------------------------------------------------+      |
 |   | PostgreSQL 17 (bundled StatefulSet + PVC, or external)                          |      |
 |   | bars, fundamentals, runs, scores, append-only picks, outcomes, config versions  |      |
 |   +--------------------------------------------------------------------------------+      |
 |                                                                                            |
 |   Job (Helm hook): `supertrends db migrate` (pre-install, pre-upgrade)                     |
 +-------------------------------+--------------------------------+---------------------------+
                                 | egress 443 only                | egress in-cluster
                                 v                                v
               +-----------------------------------+   +---------------------------------+
               | Market data / fundamentals vendor |   | LLM gateway (OpenAI-compatible) |
               | Massive (formerly Polygon.io),    |   | Stoke: existing gateway in      |
               | alternate adapter, or fixture     |   | front of vLLM. Optional.        |
               +-----------------------------------+   +---------------------------------+

 Daily run pipeline inside the job or worker process (one code path, also used by backtests):

   providers -> ingest + data quality -> indicators -> factors (12) -> regime + weights
     -> composite, display score, band, confidence -> selection (candidates, ranking,
     correlation guard) -> evidence documents -> narrative (LLM with numeric guard, or
     template) -> atomic publication -> outcome tracking for earlier picks -> retention
```

Surfaces and who uses them:

| Surface | Transport | Users | Writes allowed |
|---|---|---|---|
| Web UI | HTTPS through tailnet or private ingress, same origin as the API | trader | run trigger and watchlist edits with the bearer token |
| HTTP API | JSON over HTTP, `/api/v1` | UI, CLI remote mode, Pi extension, smoke tests | `POST /api/v1/runs`, watchlist writes (token) |
| CLI | local process; local mode talks to Postgres, remote mode talks to the API | trader, operator, CronJob | local mode: all; remote mode: token-gated writes |
| MCP | stdio (`supertrends mcp`) or streamable HTTP (`/mcp`, token) | Goose, OpenCode, Claude Code, other MCP clients | `supertrends_run`, `supertrends_watchlist` add and remove |
| Prometheus | `/metrics` scrape | operator | none |

Hard boundaries that the architecture enforces:
- No live brokerage integration, no real-money order placement, no live brokerage credentials, no personal financial data. The one exception is opt-in simulated paper trading on Alpaca's paper host, off by default, with keys server-side (ADR-136).
- No GPU requests, no model deployment, no cluster-wide components installed on Stoke.
- No outbound traffic except the configured market data provider, fundamentals provider, and LLM endpoint, plus `paper-api.alpaca.markets` only while paper trading is enabled (ADR-136). No telemetry.
- The LLM never influences a score, a rank, or a selection.
- Published picks are never edited or deleted.

---

## 2. Component Responsibilities

Module paths are relative to `src/supertrends/` unless stated otherwise. The import rules in the last column are enforced by an import-linter contract in CI (Appendix I principle 1).

| Component | Path | Responsibility | Inputs | Outputs | Import rules and invariants |
|---|---|---|---|---|---|
| Settings | `settings.py` | Load environment settings with the `SUPERTRENDS_` prefix into a pydantic-settings model; validate at startup | environment, `.env` (dev only) | `Settings` object | Unknown provider name fails startup with a message naming the variable. Secret fields are `SecretStr` and never rendered. |
| Errors | `errors.py` | Domain error hierarchy rooted at `SuperTrendsError` | none | exception classes | Every `except` handles, re-raises, or records and fails the run cleanly. |
| Logging | `logging.py` | structlog JSON configuration, request ID binding, secret redaction processor | settings | JSON log lines on stdout | No `print` anywhere. Redaction is unit-tested. |
| Version | `version.py` | Version and commit from `SUPERTRENDS_VERSION` / `SUPERTRENDS_COMMIT` (image) or package metadata (wheel) | build args | `VERSION`, `COMMIT` | `supertrends --version` prints `supertrends {VERSION} ({commit})`. |
| Indicator engine | `indicators/` | Pure, vectorized indicator functions: primitives, Supertrend, Ripster EMA Clouds, SMA, MACD, ADX, divergences, mean reversion, volatility, Fibonacci, levels, volume, estimated order flow; a registry of every public indicator | numpy arrays or pandas frames, parameters | arrays of the same length with NaN during warm-up; typed records for pivots, divergences, legs, levels | Imports nothing from `api`, `cli`, `mcp`, `data`, `runs`. No I/O, clock, randomness, or globals. Every public function is registered with the no-look-ahead harness. |
| Scoring | `scoring/` | `Factor` protocol and registry, the twelve factor modules, regime detection, weight adjustment and renormalization, composite, display score, band, confidence, the scoring config model and `config_hash` | indicator snapshot, context (benchmarks, fundamentals, earnings), scoring config | `FactorResult` per factor, `TickerScore` per ticker | Same import rules as indicators. Factor scores validated in [-100, 100]. Every factor ID in `config/scoring.yaml` maps to a registered factor and the reverse. |
| Selection | `selection/` | Candidate rules, ranking with the tie-breaker chain, max counts, correlation guard, "also qualified" list, nearest-miss record | `TickerScore` list, return series for correlation, config | `Selection` (buys, sells, also qualified, nearest misses) | Same import rules. Never pads a side. |
| Narrative | `narrative/` | Evidence document builder, deterministic template narrative, `NarrativeProvider` implementations (`template`, `openai_compatible`), numeric guard, banned-phrase and sentence-count checks, versioned prompts | evidence document | `Narrative` (text, source, model, prompt version, tokens) | The prompt contains only numbers and enumerated labels from the evidence document. Output treated as untrusted plain text. Never changes a score. |
| Data layer | `data/` | SQLAlchemy 2 models, repository functions, ingestion, trading calendar (XNYS via `exchange_calendars`), data-quality pass, provider protocols, adapters, and registry | provider responses, database | rows in Postgres, typed frames for the engine | Providers are selected only from settings. Base URLs never come from request input. |
| Providers | `data/providers/` | `base.py` protocols and models, `fixture.py` synthetic generator, `massive.py` REST adapter, `alternate.py` second vendor, `registry.py` | settings | typed bars, corporate actions, financials, earnings dates | Every vendor call is recorded in `provider_calls` without secrets. No test touches the network. |
| Run orchestrator | `runs/` | `state.py` state machine, `orchestrator.py` daily loop, `publish.py` atomic publication, abandoned-run reaping, worker loop | trade date, trigger, settings | `runs` rows, transitions, published picks | One run at a time (advisory lock and partial unique index). A failed run never replaces the last good published run. |
| Track record | `trackrecord/` | Outcome tracker (entry prices, forward returns), statistics service, backtest engine | published picks, bars, config | `outcomes` rows, statistics, backtest results in the `backtests` schema | The backtest calls the same factor, composite, and selection code as live runs; there is no second scoring path. |
| HTTP API | `api/` | FastAPI app factory, routes, pydantic schemas, bearer auth, Host allowlist, security headers, rate limiting of writes, RFC 9457 problems, static UI serving with SPA fallback, MCP HTTP mount | HTTP requests, database | JSON responses, UI assets | Stateless; can scale horizontally. Reads never recompute scores; they render stored evidence. |
| MCP server | `mcp/` | Official Python MCP SDK server with seven tools; stdio and streamable HTTP transports | tool calls | structured JSON tool results with disclaimer | Thin adapter over the same service functions and schemas as the API. |
| CLI | `cli/` | Typer application `supertrends` with all commands in section 6.2; local mode (database) and remote mode (`--api-url`) | arguments, environment | text or `--json` output, exit codes 0, 1, 2, 3 | Thin adapter over service functions; `--json` output validates against the API schemas. |
| Observability | `observability/` | Prometheus metric definitions, the database-backed collector for job metrics (ADR-023), counter persistence helpers | runtime events, database | `/metrics` exposition | No metric label carries a secret or an unbounded value (no ticker labels). |
| Web UI | `ui/` | Vite, React 19, TypeScript strict SPA: Today, Ticker, Watchlist, Track Record, Runs, Settings, date browsing, demo tour; typed client generated from `docs/openapi.json` | API JSON | screens | No hand-written fetch calls. Every number formatted through `ui/src/lib/format.ts`. Disclaimer on every screen with a recommendation. |
| Daily CronJob | Helm `cronjob-daily-run.yaml` | Runs `supertrends run daily` at 17:30 America/New_York on weekdays | schedule | a run | `concurrencyPolicy: Forbid`, `startingDeadlineSeconds: 3600`, exits 0 with "market closed" on non-trading days. |
| Worker | Helm `deployment-worker.yaml`, Compose `worker` service | Executes manual runs queued by `POST /api/v1/runs` or `supertrends_run` (ADR-020) | `runs` rows in state `queued` | runs | Single replica; uses the same orchestrator and lock as the CronJob. |
| Migration Job | Helm `job-migrate.yaml` | `supertrends db migrate` as a `pre-install,pre-upgrade` hook | Alembic revisions | schema at head | Migrations are backward compatible for one version so rollback works. |
| PostgreSQL | Helm `statefulset-postgres.yaml` or external | System of record | SQL | rows | Append-only triggers on published history (section 5). |
| LLM gateway | external to Super Trends | Serves an OpenAI-compatible chat completions endpoint | rendered prompt | completion | Optional. On Stoke it is in-cluster so evidence never leaves the cluster; on Spark it can be the LiteLLM proxy (ADR-137), which also fronts the MCP server as a gateway. |
| Integrations | `integrations/` | Pi extension (`@stokeai-supertrends/pi-extension`), Goose toolkit, OpenCode and Claude Code config snippets | API or MCP | agent tools and slash commands | Call the HTTP API or the MCP server only. |

Service functions shared by all surfaces (in `api/` service layer imported by `cli/` and `mcp/`; the names are normative):

| Function | Used by |
|---|---|
| `get_latest_recommendations() -> RecommendationsResponse` | `GET /api/v1/recommendations/latest`, `supertrends today`, `supertrends_recommend` |
| `get_recommendations(date) -> RecommendationsResponse` | `GET /api/v1/recommendations`, `supertrends_recommend` with date |
| `get_rankings(date, limit, offset, group) -> RankingsResponse` | `GET /api/v1/rankings`, `supertrends rank`, `supertrends_rank` |
| `get_analysis(symbol, date) -> AnalysisResponse` | `GET /api/v1/tickers/{symbol}/analysis`, `supertrends analyze`, `supertrends_analyze` |
| `get_watchlist() / add_watchlist_item() / remove_watchlist_item()` | watchlist endpoints, `supertrends watchlist`, `supertrends_watchlist` |
| `enqueue_run(date, trigger) -> RunTriggerResponse` | `POST /api/v1/runs`, `supertrends run daily --api-url`, `supertrends_run` |
| `get_track_record(filters) -> TrackRecordResponse` | `GET /api/v1/track-record`, `supertrends track-record`, `supertrends_track_record` |
| `get_status() -> StatusResponse` | `GET /api/v1/status`, `supertrends status`, `supertrends_status` |

---

## 3. Decision Log

ADRs are numbered and never renumbered. A superseded ADR stays in the log with status "Superseded by ADR-NNN". New ADRs are appended here; long-form supporting notes may live in `docs/adr/` and are linked from the ADR. ADR-001 to ADR-016 are seeded from BUILD_PROMPT Appendix A. ADR-017 onward record ambiguities resolved while writing the specification.

### ADR-001: Web service with a browser UI, not a desktop app
- **Context:** The product's heartbeat is a scheduled end-of-day run. The owner reaches it from several devices over a tailnet.
- **Decision:** Build a web service with a browser UI, deployed on the Stoke k3s cluster.
- **Alternatives rejected:** Tauri desktop app: no server to schedule runs, harder to reach from a phone.
- **Consequences:** Needs a server, a database, and a deployment path; gains scheduling, one source of truth, and access from any device on the tailnet.
- **Status:** Accepted.

### ADR-002: Python 3.12 for the backend
- **Context:** The core work is numeric indicator math that must be verifiable against golden fixtures. The owner's general language preference ranks Go and Rust first for services.
- **Decision:** Python 3.12 for the engine, API, CLI, and MCP server, with numpy and pandas.
- **Alternatives rejected:** Go (matches other Stoke tools, but a weaker numeric ecosystem and more code for the same math); Rust (highest effort for no user-visible gain at this scale).
- **Consequences:** One language for every backend surface. Runtime cost is acceptable: one daily batch for about 200 tickers and a low-traffic read API. Hot loops are limited to recursive indicators and are covered by a benchmark test (NFR-001).
- **Status:** Accepted.

### ADR-003: Indicators implemented in-house, no TA library at runtime
- **Context:** Supertrend must match TradingView within 0.01 per bar; warm-up and look-ahead behavior must be explicit.
- **Decision:** Implement every indicator in `src/supertrends/indicators/`. A TA library may be used in tests only, as an independent cross-check.
- **Alternatives rejected:** TA-Lib (native build on ARM64, formulas differ in seeding); pandas-ta (maintenance risk).
- **Consequences:** More code to write and test (95 percent coverage target for indicators); exact parity and clean ARM64 builds.
- **Status:** Accepted.

### ADR-004: PostgreSQL, bundled single instance by default
- **Context:** The CronJob, the worker, and the API access the same data concurrently; history is append-only and evidence is JSON.
- **Decision:** PostgreSQL 17. The chart bundles a single-replica StatefulSet; an external database is supported.
- **Alternatives rejected:** SQLite on a PVC (blocks the CronJob and API from sharing safely); TimescaleDB (not needed at this volume).
- **Consequences:** JSONB evidence, triggers for append-only rules, advisory locks for run concurrency. Backup is `pg_dump` (`supertrends db backup`).
- **Status:** Accepted.

### ADR-005: Daily run as a Kubernetes CronJob calling the CLI
- **Context:** The run must survive API restarts and must not run twice when the API has several replicas.
- **Decision:** A CronJob runs `supertrends run daily` at `30 17 * * 1-5` in America/New_York with `concurrencyPolicy: Forbid`.
- **Alternatives rejected:** In-process scheduler (ties run lifetime to the API pod, breaks with replicas).
- **Consequences:** The API is stateless and can scale. Run metrics must reach Prometheus from a short-lived pod (see ADR-023). Manual runs need an executor outside the API (see ADR-020).
- **Status:** Accepted.

### ADR-006: One image, several commands
- **Context:** Every artifact must be built, signed, scanned, and mirrored for two architectures.
- **Decision:** One OCI image with entrypoint `supertrends`; commands `serve`, `run daily`, `worker`, `db migrate`, `mcp`, `healthcheck`.
- **Alternatives rejected:** Separate API, worker, and UI images (more supply chain surface for no benefit).
- **Consequences:** The image contains the UI bundle even for the job; size cost is small.
- **Status:** Accepted.

### ADR-007: UI served by the API
- **Context:** A single owner, a strict CSP, one hostname.
- **Decision:** FastAPI serves `ui/dist` with SPA fallback and cache headers.
- **Alternatives rejected:** A separate nginx image.
- **Consequences:** Single origin (`connect-src 'self'`), no CORS, one Service and one route.
- **Status:** Accepted.

### ADR-008: LLM used only for narrative, through an OpenAI-compatible endpoint, with a numeric guard and template fallback
- **Context:** Plain-language explanations help, but a model must not invent numbers or move scores, and the product must work with no LLM.
- **Decision:** The LLM writes 3 to 5 sentences from the evidence document only. A numeric guard rejects any number not in the evidence. On rejection, timeout (8 s), or error: retry once at temperature 0, then fall back to the template.
- **Alternatives rejected:** LLM-in-the-loop scoring (non-deterministic, unverifiable); no LLM (drier justifications).
- **Consequences:** Narrative source is recorded (`llm` or `template`) with the model name and prompt version. Scores are deterministic (NFR-002).
- **Status:** Accepted.

### ADR-009: Pluggable market data and fundamentals providers; Massive (formerly Polygon.io) as the first adapter
- **Context:** Vendors change endpoints, limits, and names; the product should not depend on one vendor.
- **Decision:** `MarketDataProvider` and `FundamentalsProvider` protocols with a registry; Massive is the first real adapter; a synthetic fixture provider powers dev, CI, kind, demo, and smoke.
- **Alternatives rejected:** Unofficial scraping libraries (unreliable, terms risk).
- **Consequences:** Adding a vendor is one module and one registry line. Market data and fundamentals may come from different vendors.
- **Status:** Accepted.
- **Vendor verification (verified 2026-11-15, S1-T04):** Massive docs (massive.com/docs/rest) confirm aggregates `GET /v2/aggs/ticker/{ticker}/range/{mult}/{timespan}/{from}/{to}` (fields `t,o,h,l,c,v,vw,n`, `limit` max 50000), grouped daily `GET /v2/aggs/grouped/locale/us/market/stocks/{date}` (fields `T,t,o,h,l,c,v,vw`; all Stocks plans), and `GET /v3/reference/tickers/{ticker}`. Differences from section 7.6: splits and dividends are now `GET /stocks/v1/splits` (`execution_date`, `split_from`, `split_to`) and `GET /stocks/v1/dividends` (`ex_dividend_date`, `cash_amount`) with `ticker` and date-comparator filters; financials are `GET /stocks/financials/v1/income-statements` (`tickers`, `timeframe=quarterly`, `period_end`, `filing_date`; Stocks Advanced or Financials expansion plans only), so `fcf` and `net_debt` are `None` until balance-sheet and cash-flow endpoints are added; the docs list no earnings calendar endpoint, so `earnings_dates` raises `CapabilityNotSupported`. The docs state no free-tier rate limit; the default of 5 calls per minute is kept and configurable. Both 401 and 403 map to `ProviderUnconfigured` (the vendor also uses 403 for plan gating, which the adapter cannot distinguish). Retries are hand-rolled (full jitter, base 1 s, cap 30 s, 5 attempts, `Retry-After` honored) rather than `tenacity`, which is not a dependency. Grouped daily bars take the requested session as the bar date; the vendor `t` is ignored for them.

### ADR-010: Estimated order flow from 5-minute bars
- **Context:** True order flow needs L2 and tick data that v1 does not buy.
- **Decision:** Estimate buy and sell volume from 5-minute bars (close location in range), with a daily-bar fallback at weight x 0.6, labeled "estimated order flow" with its quality level. A `trades` capability flag leaves room for tick-rule classification later.
- **Alternatives rejected:** Skip the factor (loses the volume-pressure read the owner relies on); buy tick data (cost).
- **Consequences:** The UI never claims to see the order book. Intraday bars are retained for 90 days.
- **Status:** Accepted.

### ADR-011: Rule-based, transparent scoring with a versioned config
- **Context:** Every pick must be explainable and reproducible; there is no track record yet to learn from.
- **Decision:** Fixed rules from the Signal Engine Specification, parameters in `config/scoring.yaml`, every result tagged with `config_hash`.
- **Alternatives rejected:** Learned weights (no track record yet to train on).
- **Consequences:** Tuning is manual and versioned; backtests let the owner test a config before trusting it.
- **Status:** Accepted.

### ADR-012: Flux HelmRelease from a signed OCI chart for Stoke
- **Context:** Stoke deploys everything through Flux; CI must not hold cluster credentials.
- **Decision:** Publish a cosign-signed OCI chart to GHCR; Flux `OCIRepository` verifies it and a `HelmRelease` installs it with the image by digest.
- **Alternatives rejected:** `helm install` from CI (credentials in CI); Argo CD (not what Stoke runs).
- **Consequences:** Promotion and rollback are pull requests to the owner's Stoke GitOps repository.
- **Status:** Accepted.

### ADR-013: MCP server (stdio and HTTP) as the main agent interface, plus a thin Pi extension
- **Context:** Several agent harnesses need the same answers as the UI.
- **Decision:** One MCP server with seven tools over stdio and streamable HTTP; a Pi extension that calls the HTTP API for slash commands and streaming run progress.
- **Alternatives rejected:** Per-harness plugins (duplicated work).
- **Consequences:** Goose, OpenCode, and Claude Code need only config snippets.
- **Status:** Accepted.

### ADR-014: CLI in Python (Typer), not a separate Bun binary
- **Context:** The CLI needs the engine for local mode (ingest, run, backtest).
- **Decision:** Typer CLI in the same package; the wheel is the "local binary".
- **Alternatives rejected:** TypeScript CLI compiled with bun.
- **Consequences:** One language, one release artifact for the CLI.
- **Status:** Accepted.

### ADR-015: Deployments private by default, token on writes, no user accounts
- **Context:** One owner on a tailnet; public access and accounts need legal review first.
- **Decision:** The code is public; an instance is private. Reads are open inside the network boundary; writes require a bearer token from a Kubernetes Secret; no accounts.
- **Alternatives rejected:** Clerk auth now (unneeded complexity).
- **Consequences:** The Host allowlist and NetworkPolicy matter (section 9). Multi-user features are out of scope for v1.
- **Status:** Accepted.

### ADR-016: Community license: PolyForm Noncommercial 1.0.0, with a CLA
- **Context:** The owner wants public source, no commercial use by others, and all rights kept by Serverless Ventures LLC.
- **Decision:** The unmodified PolyForm Noncommercial License 1.0.0 with the Required Notice line, plus a Contributor License Agreement enforced in CI. The project is described as source-available and free for noncommercial use.
- **Alternatives rejected:** AGPL-3.0 (allows commercial use); Apache-2.0 or MIT (allow everything); a custom-written license (untested wording); BUSL (time-limited, converts later).
- **Consequences:** Dependency licenses are restricted to a permissive allowlist (LGPL only for unmodified libraries such as psycopg; Zlib and CC0-1.0 are also accepted, added 2026-11-15 because numpy 2.5, pulled in by `exchange_calendars`, is `BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0`); GPL, AGPL, SSPL, and unknown licenses fail CI. The license notice appears in the UI footer, `supertrends --version`, and `GET /api/v1/status`.
- **Status:** Accepted.

### ADR-017: GitHub repository name
- **Context:** BUILD_PROMPT.md names the GitHub repository `stokeai-supertrends`. The owner provisioned the repository as `mohnishbasha/stokeai-trading-supertrends`. BUILD_PROMPT.md Step 2 says an existing repository is not recreated: add the remote and continue.
- **Decision:** Use the existing repository `mohnishbasha/stokeai-trading-supertrends`. Every other identifier keeps the name from Project Identity: Python package `supertrends`, CLI `supertrends`, image `ghcr.io/mohnishbasha/stokeai-supertrends`, chart `oci://ghcr.io/mohnishbasha/charts/stokeai-supertrends`, npm scope `@stokeai-supertrends`, chart directory `deploy/helm/stokeai-supertrends/`, namespaces `supertrends` and `supertrends-stage`, metric prefix `supertrends_`.
- **Alternatives rejected:** Renaming the repository (an owner action, breaks links already shared); renaming the image, chart, and package to match the repository (churn across every artifact and document).
- **Consequences:** Places that reference the GitHub repository itself use `stokeai-trading-supertrends`: `gh` commands, `SUPERTRENDS_SOURCE_URL` default `https://github.com/mohnishbasha/stokeai-trading-supertrends`, the OCI label `org.opencontainers.image.source`, cosign identity regexps (`^https://github.com/mohnishbasha/stokeai-trading-supertrends/`), and the Flux `matchOIDCIdentity.subject`. Keyless signatures are issued for the workflow identity of the repository that runs the workflow, so the verification regexps must name the real repository or verification fails. Artifact names (image, chart) are unchanged. GHCR packages are linked to the repository through the OCI source label.
- **Status:** Accepted.

### ADR-018: Tables and columns added beyond the Appendix D seed
- **Context:** The seed schema does not hold everything the specified behavior needs: rankings for every ticker, per-ticker exclusions, persisted state transitions, corporate-action detection, job metrics from a short-lived pod, and group membership.
- **Decision:** Add `ticker_scores`, `run_transitions`, `corporate_actions`, `watchlist_groups`, `watchlist_group_members`, `watchlist_seed_unresolved` (ADR-130), and `metric_counters`; add a `backtests` schema (ADR-029). Rename the seed column `outcomes.return` to `pick_return` (avoids a keyword-like identifier in SQL and in pydantic). Remove `group_name` from `watchlist_items` in favor of the many-to-many tables (ADR-019).
- **Alternatives rejected:** Storing rankings and exclusions inside `runs.summary` JSONB only (no indexes, slow history queries, NFR-004 risk); recomputing rankings on read (violates "evidence is the contract").
- **Consequences:** Section 5 is the complete schema. `ticker_scores` and the existing append-only tables are protected by triggers.
- **Status:** Accepted.

### ADR-019: Watchlist groups are many-to-many
- **Context:** The seed has 14 groups and 200 unique symbols; a symbol may belong to several groups and must be scored once. Appendix D placed `group_name` on `watchlist_items`, which would duplicate a symbol per group.
- **Decision:** `watchlist_items` holds one row per (watchlist, symbol). `watchlist_groups` holds groups; `watchlist_group_members` links groups to items. Add group endpoints (ADR-025).
- **Alternatives rejected:** A `group_name` column with one row per membership (duplicates and makes the 300 cap ambiguous); a text array column (no referential integrity).
- **Consequences:** The 300-ticker cap counts `watchlist_items` rows. A symbol in three groups is stored once with three memberships (S1-T07 acceptance).
- **Status:** Accepted. Note (S10-T02, 2026-12-10): seed version 2 has seven themed groups and 189 unique symbols (PRD FR-725); four symbols sit in two groups. The model is unchanged. `supertrends watchlist reseed [--replace]` (`watchlist.reconcile_to_seed`, PRD FR-726) reconciles an existing list to the seed: it rewrites only `watchlist_items`, `watchlist_groups` and `watchlist_group_members`, keeps `tickers` rows, and without `--replace` prints the plan and writes nothing.

### ADR-020: Manual runs are executed by a worker process, not the API
- **Context:** `POST /api/v1/runs` and the MCP `supertrends_run` tool trigger runs. The API pod has a 512 MiB ceiling and a run needs up to 1.5 GiB (NFR-010). The API pod has no Kubernetes API access (`automountServiceAccountToken: false`), so it cannot create Jobs. ADR-005 rejects tying run lifetime to API pods.
- **Decision:** The API inserts a `runs` row in state `queued` and returns 202. A single-replica worker (`supertrends worker`, chart `deployment-worker.yaml`, Compose `worker` service) polls for queued runs every `SUPERTRENDS_WORKER_POLL_SECONDS` (default 5) and executes them through the same orchestrator as the CronJob. Local-mode CLI (`supertrends run daily`) executes inline. The CronJob keeps calling `supertrends run daily` directly.
- **Alternatives rejected:** Running the job inside the API process (breaks NFR-010 and ADR-005); a dispatcher CronJob every minute (1440 pods per day of noise); giving the API RBAC to create Jobs (Kubernetes API access the product otherwise does not need).
- **Consequences:** One more Deployment (`worker.enabled`, default true; replicas follow `replicaCount`, so stage at 0 has no worker). The worker requests little when idle; its limit equals the run job limit. Queued rows not picked up within `SUPERTRENDS_QUEUED_RUN_TIMEOUT_SECONDS` (default 600) are failed with reason `not_picked_up`.
- **Status:** Accepted.

### ADR-021: Run concurrency, abandoned runs, and "already running" semantics
- **Context:** S3-T07 requires an advisory lock and "two simultaneous triggers produce one run and one already running response". A killed process leaves a non-terminal row behind.
- **Decision:** Two layers. (1) A partial unique index allows at most one non-terminal run row (`state NOT IN ('published','failed')`). Inserting a second one fails, which yields HTTP 409 or the CLI "already running" result. (2) The executing process holds the session-level advisory lock `pg_try_advisory_lock(hashtext('supertrends.run'))` for the whole run. Before inserting or claiming a run, an executor that obtains the lock marks any non-terminal row that is not `queued` as `failed` with reason `abandoned` (no live process can be holding it). CLI result for `supertrends run daily` when another run is active: exit 0 with "already running for {date}" when the active run is for the same trade date (the work is in progress), exit 3 when it is for a different date.
- **Alternatives rejected:** Advisory lock only (a crash between insert and lock leaves no trace for the UI); row lock only (`SELECT ... FOR UPDATE` would hold a transaction open for minutes).
- **Consequences:** Killing a run mid-flight leaves the previous published run as latest; the next run reaps the abandoned row.
- **Status:** Accepted.

### ADR-022: Default trade date and "market closed" semantics
- **Context:** The CronJob fires on weekdays, including holidays. Manual triggers can arrive at any time. The spec says the command exits 0 with "market closed" on non-trading days and publishes nothing.
- **Decision:** Without `--date` (or `date` in the request), the trade date is today in America/New_York. If today is not an XNYS session: result `market_closed`, exit 0, no `runs` row, HTTP 200 `{"run_id": null, "state": "market_closed"}`. If today is a session that has not closed plus 30 minutes (half days use their early close): result `session_not_complete`, exit 3, HTTP 409 problem `session-not-complete`. An explicit date must be an XNYS session on or before the last completed session, else exit 2 or HTTP 422 `not-a-trading-date` / `date-in-future`.
- **Alternatives rejected:** Defaulting to the last completed session (a holiday CronJob would rerun the previous day and supersede it every holiday).
- **Consequences:** Holidays produce no run rows; the smoke suite accepts `market_closed`.
- **Status:** Accepted.

### ADR-023: Job metrics are persisted in Postgres and exposed by the API
- **Context:** The CronJob and worker pods are short-lived or idle; Prometheus scraping them is unreliable. Installing a Pushgateway would add a component on Stoke, which the project avoids.
- **Decision:** Run-side counters (`supertrends_run_state_total`, `supertrends_provider_requests_total`, `supertrends_provider_rate_limited_total`, `supertrends_narrative_total`) are incremented in the `metric_counters` table inside the run's transactions. Run-side gauges are derived from the latest runs at scrape time. The API's `/metrics` exposes both through a custom collector, alongside its own in-process HTTP metrics.
- **Alternatives rejected:** Pushgateway (new component); scraping job pods (missed scrapes); deriving counters from `provider_calls` row counts (30-day retention would make counters decrease).
- **Consequences:** Metrics survive pod restarts. Counter values are monotonic because `metric_counters` is never pruned. With several API replicas every replica exposes the same database values; dashboards use `max by (...)` for these series.
- **Status:** Accepted.

### ADR-024: Host allowlist exemptions for probes and in-cluster callers
- **Context:** The API rejects requests whose `Host` is not in `SUPERTRENDS_ALLOWED_HOSTS`. Kubelet probes send the pod IP; Helm tests and Prometheus use the Service DNS name.
- **Decision:** `/healthz`, `/readyz`, and `/metrics` are exempt from the Host check. The chart appends the Service names (`<fullname>`, `<fullname>.<namespace>`, `<fullname>.<namespace>.svc`, `<fullname>.<namespace>.svc.cluster.local`) to the allowlist automatically. A request with a disallowed Host gets 421 Misdirected Request as a problem response.
- **Alternatives rejected:** Disabling the check in cluster (weakens DNS-rebinding protection); a wildcard (same).
- **Consequences:** Helm tests and the smoke suite work by Service name; external hostnames must be listed.
- **Status:** Accepted.

### ADR-025: HTTP endpoints added beyond the Appendix C seed
- **Context:** Specified features need reads and writes the seed table omits: grouping tickers (US-004), the "Backtest (hypothetical)" tab (S6-T04), and showing the exact config that produced any past pick (US-012, S5-T07).
- **Decision:** Add `POST /api/v1/watchlist/groups`, `DELETE /api/v1/watchlist/groups/{slug}`, `PUT /api/v1/watchlist/items/{symbol}/groups` (all token), `GET /api/v1/backtests`, `GET /api/v1/backtests/{id}`, and `GET /api/v1/config/scoring/{hash}`. Backtests are started only from the CLI.
- **Alternatives rejected:** Embedding backtests in the track-record response (mixes hypothetical and real results, which the honesty rules forbid); a backtest trigger endpoint (long CPU work on the API pod).
- **Consequences:** Section 6.1 lists 27 HTTP operations.
- **Status:** Accepted.

### ADR-026: Rule point values are named constants; `scoring.version` is part of the hash
- **Context:** Appendix E exposes periods, thresholds, and weights, but not every rule's point value (for example SMA +30 / +25 / +20). NFR-002 promises identical output for the same bars and config hash.
- **Decision:** Rule point values and clip bounds stay as named constants in each factor module (part of the formula). `config_hash` is computed over the whole validated document including `scoring.version`. Changing a named scoring constant is a formula change: it bumps `scoring.version` (option B), which changes the hash. Golden factor fixtures fail on any constant change, and the golden-fixture policy requires a version bump in the same PR.
- **Alternatives rejected:** Moving every point value into YAML (a large, fragile config surface the owner did not ask for); leaving constants out of versioning (same hash, different scores).
- **Consequences:** `config_hash` plus code version identifies a scoring behavior; `runs.code_version` records the code version too.
- **Status:** Accepted.

### ADR-027: Valuation input when forward estimates are unavailable
- **Context:** Factor 11 valuation uses forward P/E (or EV/Sales when earnings are negative) percentile versus the ticker's own 3-year history. Forward estimates are "if available" from the provider, and a point-in-time history of forward estimates may not exist.
- **Decision:** Most literal reading first: when the provider reports `forward_estimates` capability and point-in-time estimates exist, use forward P/E. Otherwise compute the percentile on trailing twelve-month P/E (or EV/Sales when TTM earnings are negative) built daily from `bars_daily` closes and point-in-time `fundamentals`, and record the evidence item `valuation_basis` = `trailing_pe` or `ev_sales`. Factor quality is not degraded by this substitution alone. An owner checklist entry asks the owner to confirm.
- **Alternatives rejected:** Scoring the valuation sub-score as 0 when forward data is missing (silently changes the factor's range); marking the factor `degraded` for every ticker (a systemic -10 confidence penalty).
- **Consequences:** The basis is visible in the evidence and the UI.
- **Status:** Accepted, pending owner confirmation.

### ADR-028: Fixture provider calendar anchoring
- **Context:** The synthetic dataset must be deterministic for tests yet produce a "latest" session that the demo and smoke runs can publish.
- **Decision:** The fixture provider generates bars on the XNYS calendar ending at `SUPERTRENDS_FIXTURE_END_DATE`. Default: the last completed session at process start. Determinism tests and golden hashes pin `SUPERTRENDS_FIXTURE_END_DATE=2026-11-13` and `SUPERTRENDS_FIXTURE_SEED=20261114`. Bar values depend only on the seed and the session index counted back from the end date, so shapes are identical for any end date.
- **Alternatives rejected:** A fixed historic window (the demo would show stale dates and the data-quality pass would mark everything `stale`).
- **Consequences:** Demo and smoke runs always have a current session; CI determinism is preserved.
- **Status:** Accepted.

### ADR-029: Backtest results live in a separate `backtests` schema
- **Context:** S6-T03 says backtests write to a separate `backtests` schema and never touch published recommendations.
- **Decision:** A Postgres schema `backtests` with tables `backtests.backtest_runs`, `backtests.picks`, `backtests.outcomes`, and `backtests.equity_curve`, created by the same Alembic migrations. The backtest engine never writes to `public.recommendations`, `public.runs`, or `public.outcomes`.
- **Alternatives rejected:** A `kind` column on `runs` (risk of a hypothetical result appearing as real).
- **Consequences:** Every API payload from the `backtests` schema carries `"hypothetical": true`.
- **Status:** Accepted.

### ADR-030: Rounding and presentation boundaries; disclaimer on every score-bearing payload
- **Context:** The coding standard rounds scores to 1 decimal at the API boundary; the example payload shows `confidence` as an integer. Appendix C requires the disclaimer on every payload containing picks.
- **Decision:** All logic (thresholds, ranking, tie-breakers) uses unrounded values except the display score, which the formula itself rounds to 1 decimal. API, CLI, and MCP present `display_score`, `composite`, scores, weights, and contributions at 1 decimal and `confidence` as an integer (round half away from zero). The `disclaimer` field is included on every payload that carries a pick, a score, a ranking, an analysis, or track-record or backtest statistics.
- **Alternatives rejected:** Rounding before comparison (a 49.6 confidence would pass the 50 floor).
- **Consequences:** Stored values keep full precision (`double precision`), except `display_score` which is `numeric(4,1)`.
- **Status:** Accepted.

### ADR-031: Data retention runs as a post-publication step and as a command
- **Context:** S6-T06 requires deleting intraday bars older than 90 days and `provider_calls` older than 30 days, never deleting rows referenced by a pick's evidence window. No schedule is specified.
- **Decision:** `supertrends db prune` performs retention. The daily run calls the same function after publication; a failure there is logged and counted but does not fail the run. Intraday rows needed by any pick published in the last 10 sessions (the flow window) are kept regardless of age.
- **Alternatives rejected:** A second CronJob (more objects for a few deletes).
- **Consequences:** Daily bars, recommendations, narratives, outcomes, and config versions are kept forever.
- **Status:** Accepted.

### ADR-032: Alternate market data provider selection
- **Context:** S1-T05 requires a second provider behind the same interface, chosen between Alpaca Market Data and Tiingo after reading their current docs and terms (verified 2026-11-15).
- **Decision:** Alpaca Market Data. The registry name is `alternate` and the module is `data/providers/alternate.py`.
  - Auth: headers `APCA-API-KEY-ID` and `APCA-API-SECRET-KEY` against `https://data.alpaca.markets`. Alpaca uses a key pair, so `SUPERTRENDS_ALTERNATE_API_KEY` holds `KEY_ID:SECRET`; a value without both parts reports `unconfigured`.
  - Endpoints: `GET /v2/stocks/bars` (`timeframe=1Day` or `5Min`, `adjustment=all`, `feed=iex`, `limit` up to 10000, `page_token` pagination, response `bars.{symbol}[]` with `t o h l c v n vw`) and `GET /v1/corporate-actions` (`forward_splits`, `reverse_splits` with `new_rate` and `old_rate`, `cash_dividends` with `rate`, `ex_date`).
  - Plan: the free Basic plan allows 200 calls per minute, the IEX feed only for equities, and history since 2016; Algo Trader Plus (about $99 per month) has 10,000 calls per minute and the full SIP feed. Intraday 5-minute bars and adjusted daily bars are available on the free plan, so `intraday=True` and `adjusted=True`.
  - Capabilities: `grouped_daily=False` (no whole-market endpoint) and `trades=False` raise `CapabilityNotSupported`. `resolve_symbol` is a recent-bar lookup (the asset catalog is on the trading API host and does not distinguish ETFs), so it returns type `stock` and no name.
  - Terms: market data is licensed under the NASDAQ and NYSE subscriber agreements, which restrict republishing or reselling data. The product publishes derived picks, not raw quotes, but the owner must review the terms before production use (OWNER_CHECKLIST row 20).
- **Why Alpaca over Tiingo:** The free Tiingo plan allows 50 requests per hour and 1,000 per day (a 200-symbol backfill is impractical), and limits use to personal use with no display or sharing of data (the paid personal plan is $30 per month). Alpaca's 200 calls per minute and multi-symbol bars fit the daily run, and header-key auth matches ADR-035. Tiingo remains a documented fallback: its single-token header auth (`Authorization: Token`), `/tiingo/daily/{ticker}/prices` (with `divCash` and `splitFactor`), and a per-ticker `adj*` series would also fit the interface.
- **Alternatives rejected:** Tiingo (rate limits and personal-use terms above); choosing without reading current terms.
- **Consequences:** Settings keys `SUPERTRENDS_ALTERNATE_API_KEY` and `SUPERTRENDS_ALTERNATE_BASE_URL` (added in S1-T02). On the free plan, volume comes from IEX only, so volume-based factors differ from the primary vendor; `feed="sip"` is a constructor option for a paid plan. The adapter has its own retry loop; consolidate with the Massive adapter into one shared HTTP helper (token bucket, per-run cache, `provider_calls` recording) when S1-T04 lands.
- **Deployment note (2026-12-08):** Spark staging reads the key pair from OpenBao through the chart's `providers.alternateSecret` ExternalSecret (TS-DEP-970). Alpaca paper and live trading key pairs also authenticate against the Market Data host. The base URL stays `https://data.alpaca.markets`: the trading hosts (`paper-api.alpaca.markets/v2`, `api.alpaca.markets`) serve accounts and orders, not bars, and FR-918 rules out brokerage integration.
- **Status:** Accepted (verified 2026-11-15).

### ADR-033: Weekly bars are resampled in memory, not persisted
- **Context:** Weekly bars are resampled from daily bars (week ending Friday) for Supertrend, MACD, and divergences.
- **Decision:** `indicators.primitives.resample_weekly` computes weekly bars on demand from `bars_daily`; there is no weekly table. A partial current week is included only through bar t (no look-ahead); a holiday Friday ends the week on the last session of that week.
- **Alternatives rejected:** A `bars_weekly` table (a second copy to keep consistent after split refetches).
- **Consequences:** One source of truth for prices.
- **Status:** Accepted.

### ADR-034: Definition of "day N on the list"
- **Context:** The UI shows "day N on the list"; the spec does not define gaps or side changes.
- **Decision:** `days_on_list` = 1 + the number of consecutive immediately preceding sessions on which the same symbol was published on the same side in the published run of that session. A session with no published run breaks the streak. Computed at publication and stored in the evidence document.
- **Alternatives rejected:** Counting any side (a flip from buy to sell is a new view).
- **Consequences:** Deterministic and reproducible from stored runs.
- **Status:** Accepted.

### ADR-035: Massive authentication by header, never by query string
- **Context:** Massive accepts the API key as a query parameter or an `Authorization: Bearer` header. Query-string keys leak into logs and URLs.
- **Decision:** The adapter sends the key only in the `Authorization` header. `provider_calls.endpoint` stores the path template and `params` stores non-secret parameters. Logged URLs are built without the key.
- **Alternatives rejected:** Query parameter (`apiKey=`) with a scrubber (one missed path leaks the key).
- **Consequences:** If the vendor stops accepting the header, the adapter fails with `ProviderUnconfigured` rather than silently switching to the query parameter; the fix requires a reviewed change.
- **Status:** Accepted. Verified 2026-11-15 (S1-T04): the Massive quickstart documents both `?apiKey=` and `Authorization: Bearer <key>`; the adapter uses only the header, strips any `apiKey` from vendor `next_url` values, scrubs the key from vendor text it quotes, and discards transport exception text (which can echo the URL).

### ADR-036: Forward-return horizon definition
- **Context:** The track record measures forward returns "at 1, 5, 10, and 20 trading days" from an entry at the next session's open; the exit point is not defined.
- **Decision:** The entry session (the first session after the trade date) counts as session 1. The horizon-h exit is the adjusted close of session h. So the 1-day return is the entry session's close over its open. SPY uses the same entry open and exit close sessions. A sell pick's `pick_return` is the raw price return (a sell hit is a negative excess return); returns are never sign-flipped.
- **Alternatives rejected:** Exit at the close h sessions after the trade date (mixes the gap before entry into the result, which the pick could not capture).
- **Consequences:** An outcome for horizon h is computable after session h closes and its bar is stored. Backtests use the identical definition.
- **Status:** Accepted.

### ADR-037: Omitted regime multipliers default to 1.00 inside the validated document
- **Context:** The seed `config/scoring.yaml` lists regime multipliers only for factors whose value differs from 1.00 and sets `transitional: {}`. The schema rule "no silent defaults" would reject the seed as written.
- **Decision:** The pydantic model fills omitted multipliers with 1.00 during validation, so the validated document (the input to `config_hash`) always holds all 33 cells. Writing a cell as 1.00 explicitly or omitting it yields the same hash.
- **Alternatives rejected:** Requiring all 33 cells in YAML (changes the seed file the owner wrote); filling defaults at use time (the hash would not describe the effective values).
- **Consequences:** `GET /api/v1/config/scoring` returns the full table. The PRD multiplier table and the validated config agree cell by cell (tested).
- **Status:** Accepted.

### ADR-038: Weight pipeline order (PRD A-01)
- **Context:** The Signal Engine Specification applies regime multipliers to base weights and places event adjustments "after regime multipliers, before renormalizing", but does not place the quality multipliers (`daily_estimate` x 0.6, fundamentals older than 120 days x 0.5) or the removal of `missing` factors.
- **Decision:** Order: base weights, regime multipliers, event multiplier (`days_to_earnings <= 5`: fundamentals x 1.5), quality multipliers, drop factors with quality `missing`, renormalize the remaining weights to sum 100. Contributions (`weight * score / 100`) then sum to the composite.
- **Alternatives rejected:** Renormalizing after each step (multiplication is commutative, but intermediate renormalization makes the stored adjustment trail harder to audit); applying quality multipliers before regime multipliers (same result, but less literal against the stated sequence).
- **Consequences:** Every multiplier is a product on the base weight before a single renormalization, so the final weights do not depend on the order of the multiplicative steps; the order fixes how the adjustment trail is recorded and shown. Covered by unit tests on the weight pipeline.
- **Status:** Accepted pending owner confirmation.

### ADR-039: Display score rounding mode (PRD A-02)
- **Context:** `display = round((composite + 100) / 2, 1)` does not name a rounding mode. Python's built-in `round` rounds half to even on the binary float, so 78.45 can display as 78.4. ADR-030 covers presentation rounding of other fields but not the display formula itself.
- **Decision:** Compute the display score with `decimal` round half up (`ROUND_HALF_UP`) on the exact composite, quantized to 0.1. Because the display score is never negative, this equals round half away from zero, consistent with ADR-030.
- **Alternatives rejected:** Python built-in `round` (half to even and binary float artifacts make boundary cases such as 64.95 vs a 65 threshold depend on float representation).
- **Consequences:** A boundary test asserts composite 56.9 displays 78.5 (not 78.4). Selection compares the rounded display score with thresholds, as the formula states.
- **Status:** Accepted pending owner confirmation.

### ADR-040: Divergence weekly multiplier scope (PRD A-03)
- **Context:** "If the same divergence type also exists on weekly bars: multiply the total by 1.25" could apply per divergence or to the whole sum, and bullish and bearish divergences can coexist.
- **Decision:** Bullish and bearish points are summed with their signs (hidden at half value). The 1.25 multiplier applies once to that total when at least one counted daily divergence has a weekly divergence (pivot width 3) of the same type (regular or hidden, same direction) on the same oscillator. Then `clip(sum, -100, 100)`.
- **Alternatives rejected:** Per-divergence multiplier (reads "the total" as something other than the total).
- **Consequences:** Weekly confirmation is recorded as an evidence item naming the confirming oscillator.
- **Status:** Accepted pending owner confirmation.

### ADR-041: Fibonacci rule precedence (PRD A-04)
- **Context:** More than one Fibonacci rule can match at once (for example near 61.8 and near 50.0 when ATR is large relative to the leg); the specification gives no precedence.
- **Decision:** Evaluate in this order and take the first match: close above B (+20), close below 78.6 (-50), near 61.8 and holding (+80), near 50.0 and holding (+70), near 38.2 and holding (+60), otherwise 0. Mirrored with flipped signs for a down leg.
- **Alternatives rejected:** Summing matched rules (not stated, and could exceed the listed values); nearest level wins (adds an unstated distance rule).
- **Consequences:** Structural states (leg resumed, swing failed) override retracement holds; the deepest held level wins among holds. Unit tests cover each overlap.
- **Status:** Accepted pending owner confirmation.

### ADR-042: Confidence when the composite is exactly 0 (PRD A-05)
- **Context:** `agreement` counts weight held by factors "whose score has the same sign as composite", which is undefined when the composite is exactly 0.
- **Decision:** When the composite is 0, agreement = 0, so confidence starts at 0 before deductions. Factors with score exactly 0 never count toward agreement.
- **Alternatives rejected:** Treating 0 as positive (biases toward buys); agreement = 1 (overstates confidence).
- **Consequences:** Such a ticker has display 50.0 and cannot be a candidate under any threshold.
- **Status:** Accepted pending owner confirmation.

### ADR-043: Bollinger Bands use population standard deviation (PRD A-06)
- **Context:** The mean-reversion z-score names population stdev; Bollinger Bands (used for `pct_b` and `bbw`) do not state which.
- **Decision:** Population stdev (ddof = 0) for both, matching TradingView's `ta.bb`.
- **Alternatives rejected:** Sample stdev for Bollinger (inconsistent with the z-score and with TradingView).
- **Consequences:** Golden tests compare against TradingView-convention values.
- **Status:** Accepted pending owner confirmation.

### ADR-044: Order flow `daily_estimate` on daily bars (PRD A-07)
- **Context:** The zero-range rule uses `prev_close`; on daily bars `delta_pct_10` becomes the mean of the daily `delta_pct` values.
- **Decision:** Apply the classification formula per daily bar with the prior daily close as `prev_close`, compute `delta_pct` per session, and average over the last 10 sessions. Quality `daily_estimate`, weight x 0.6 (ADR-038 order).
- **Alternatives rejected:** A single 10-day aggregate bar (loses the per-session mean the formula defines).
- **Consequences:** The same code path serves intraday and daily inputs; only the bar source differs.
- **Status:** Accepted pending owner confirmation.

### ADR-045: Stale check kept at selection (PRD A-08)
- **Context:** Selection requires "data quality not `stale`", but stale tickers are already excluded before scoring.
- **Decision:** Both checks stay (defense in depth). A stale ticker never reaches selection; the selection check is asserted by a unit test that injects a stale score directly.
- **Alternatives rejected:** Dropping the selection check (weakens a literal selection rule, Implementation Note 5).
- **Consequences:** None at runtime; one extra guard.
- **Status:** Accepted pending owner confirmation.

### ADR-046: NFR-001 is measured on the full seed ingestion set (PRD A-09)
- **Context:** NFR-001 cites the 200-symbol seed, but VIX is never scored and some `needs_review` symbols start excluded.
- **Decision:** NFR-001 is measured on the full seed ingestion set (up to 200 symbols plus benchmarks). The scored count is lower and reported in the run summary.
- **Alternatives rejected:** Measuring only scored tickers (understates ingestion cost).
- **Consequences:** The benchmark test fixture uses the full seed list.
- **Status:** Accepted pending owner confirmation.

### ADR-047: Bands evaluated on the rounded display score (PRD A-11)
- **Context:** Bands are stated at one decimal (79.9, 35.1). An unrounded value such as 79.95 would fall in no band.
- **Decision:** Bands are evaluated on the rounded display score (ADR-039), so the band table has no gaps.
- **Alternatives rejected:** Evaluating on the unrounded value with half-open intervals (adds boundaries the table does not state).
- **Consequences:** Boundary tests cover 80.0, 79.9, 65.0, 64.9, 50.0, 49.9, 35.1, 35.0, 20.1, 20.0.
- **Status:** Accepted pending owner confirmation.

### ADR-048: Correlation guard return definition (PRD A-12)
- **Context:** "60-day return correlation" does not name the return type or how missing sessions are handled.
- **Decision:** Pearson correlation of daily close-to-close simple returns over the last 60 sessions both tickers traded.
- **Alternatives rejected:** Log returns (near-identical at daily scale, less common in the stated domain); price-level correlation (spurious for trending series).
- **Consequences:** Unit tests with known correlations; the correlation value is shown with each "also qualified" entry.
- **Status:** Accepted pending owner confirmation.

### ADR-049: Fundamentals provider is an allowed outbound destination (PRD A-14)
- **Context:** NFR-008 allows outbound calls only to the market data provider and the LLM endpoint; the Security Guidelines also allow the fundamentals provider, which may be a different vendor.
- **Decision:** The configured fundamentals provider is an allowed destination (FR-916); NFR-008 is read as covering it. The egress allowlist (section 9) lists market data provider, fundamentals provider, LLM gateway, Postgres, and DNS.
- **Alternatives rejected:** Forcing one vendor for both (removes pluggability, ADR-009).
- **Consequences:** The egress-blocked integration test permits exactly these destinations.
- **Status:** Accepted pending owner confirmation.

### ADR-050: Nearest miss selection (PRD A-15)
- **Context:** "The nearest candidate" is not defined when several tickers miss for different reasons.
- **Decision:** Per side, the nearest miss is the scored, non-excluded ticker with the smallest distance between its display score and that side's adjusted threshold; ties use the selection tie-breakers. The reason names the first failing rule in the order of the selection rules (PRD section 7.16).
- **Alternatives rejected:** Counting failed rules (less intuitive, needs its own tie rule).
- **Consequences:** `nearest_miss` (section 6.1) carries `ticker`, `display_score`, and `reason`; present only when that side has fewer picks than the max.
- **Status:** Accepted pending owner confirmation.

### ADR-051: CLA enforced without `pull_request_target`
- **Context:** S0-T08 needs a CLA check that blocks unsigned PRs from other accounts. Common CLA actions run on `pull_request_target`, which section 9 forbids, because it runs with a write token in the context of untrusted PR code.
- **Decision:** Two workflows. `cla.yml` runs on `pull_request` with a read-only token, checks out the base commit (never the PR head), reads `signatures/cla.json` from the `cla-signatures` branch, and runs `scripts/cla.py check`; the owner, `dependabot[bot]`, and `github-actions[bot]` are exempt. `cla-sign.yml` runs on `issue_comment`, never checks out PR code, records a signature when the comment is exactly "I have read the CLA Document and I hereby sign the CLA" (creating the `cla-signatures` branch on first use), and re-runs the `cla` check for that PR.
- **Alternatives rejected:** A hosted CLA bot (third-party write access to the repo); `pull_request_target` actions (forbidden); signatures committed to `develop` (every signature would need a protected-branch PR).
- **Consequences:** The check is merge-blocking only when `cla` is a required status check (owner checklist #18). A fork PR runs workflows from its own head, so a PR that edits `cla.yml` is visible in review and fork PRs from first-time contributors need approval before workflows run.
- **Status:** Accepted.

### ADR-052: Reviewed dev-only license exceptions
- **Context:** The license allowlist (ADR-016) rejects every license outside MIT, BSD, Apache-2.0, ISC, PSF, MPL-2.0, and LGPL. Npm packages that only the UI toolchain uses carry other permissive licenses: `caniuse-lite` (CC-BY-4.0, browser data used by the build), `minimatch`, `lru-cache`, and `@isaacs/nonrecursive-glob-match` (BlueOak-1.0.0). S4-T02 adds `argparse` (Python-2.0, the PSF license under its SPDX id), which `js-yaml` pulls in for the `openapi-typescript` client generator.
- **Decision:** `scripts/gen_third_party_licenses.py` keeps a named list of reviewed exceptions that applies only to dev-only npm packages. The same license on a runtime dependency still fails CI, as does GPL, AGPL, SSPL, or unknown anywhere.
- **Alternatives rejected:** Widening the allowlist for all dependencies (silently admits these licenses at runtime); dropping the tools (not possible without dropping Vite and ESLint).
- **Consequences:** Adding an exception is a reviewed code change with a test. `THIRD_PARTY_LICENSES.md` still lists these packages with their licenses.
- **Status:** Accepted.

### ADR-053: Indicator primitive definitions and package aggregation
- **Context:** S2-T01 needs exact definitions the spec leaves open, and later Sprint 2 tasks must add indicators in parallel without merge conflicts in `indicators/__init__.py`.
- **Decision:** `percentile_rank` is the share of the window's earlier n-1 values strictly below the current value, times 100. RSI of a flat window is 50 (all gains 100, all losses 0). ZigZag runs on closes; a swing is confirmed on the first close reversing by at least the threshold (per-bar array allowed, value at the reversal bar), and the running extreme is returned separately as tentative. `zigzag_threshold` uses the 8% floor while ATR is in warm-up. Pivots are reported only when `p + width <= last index`, with `confirmed_at = p + width`. `resample_weekly` works on numpy arrays and does not import `supertrends.data`; tests assert equality with `data/resample.py`. `indicators/__init__.py` star-imports every module and concatenates their `__all__`; tasks add names only to their own module's `__all__` (ruff `F401`/`F403` are ignored for that one file).
- **Alternatives rejected:** Dynamic `globals()` re-export (mypy cannot see the names); hand-edited `__init__.py` (conflicts across parallel tasks).
- **Consequences:** The number may need renumbering at merge. A new indicator module needs a one-line change here.
- **Status:** Accepted.

### ADR-054: Trend and momentum indicator definitions
- **Context:** Factor 2, Factor 3, and the regime ADX leave several details open (S2-T03).
- **Decision:** ADX uses Wilder: `+DM = up if up > down and up > 0 else 0`, `-DM = down if down > up and down > 0 else 0` (`up = high[t] - high[t-1]`, `down = low[t-1] - low[t]`), TR, +DM, and -DM smoothed with the Wilder RMA over bars 1..14, `+DI = 100 * RMA(+DM) / RMA(TR)`, `DX = 100 * |+DI - -DI| / (+DI + -DI)`, `ADX = RMA(DX, 14)`; any zero denominator yields 0, so a flat series gives DI = DX = ADX = 0. A cross at t needs the prior bar on the other side or equal (`a[t-1] <= b[t-1]` and `a[t] > b[t]` for golden); `last_cross` looks at the last N bars including the latest. Slope is `sma[t] - sma[t-5]`. Weekly MACD is evaluated as of each day from the completed weekly EMA state plus the in-progress week closed at that day's close, so it equals the finished weekly bar's MACD on the last session of a week and never uses later bars. A histogram run is 3 consecutive strict changes.
- **Alternatives rejected:** Forward-filling the last completed weekly MACD (stale by up to 4 days); recomputing the whole weekly series per day (O(n^2)).
- **Consequences:** The number may need renumbering at merge.
- **Status:** Accepted.

### ADR-055: Support and resistance clustering, strength, and Fibonacci projection

- **Context:** Factors 6 and 7 leave the clustering rule, the strength weighting, the "intact yesterday" test, and the extension anchor open.
- **Decision:** Pivot prices are sorted and clusters are anchored on their lowest price (a pivot joins while within `0.5 * atr14` of the anchor); the level is the mean price. Strength is the sum of per-touch weights `1 - 0.7 * age / 250` (identical to `touches * mean weight`). The 52-week high and low are extra levels (touches 1) on top of the 4 strongest per side. Breakout and breakdown use the levels computed as of the previous bar, so the flag appears only on the crossing bar. Fibonacci extensions are `A + ratio * (B - A)`; the ZigZag threshold is the scalar at the as-of bar. Both functions are as-of-last-bar: callers pass `bars[:t+1]`.
- **Alternatives rejected:** Single-linkage chaining (clusters can grow without bound); per-cluster mean weight times touches (same value, less clear).
- **Consequences:** The number may need renumbering at merge. See PRD A-22.
- **Status:** Accepted.

### ADR-056: Indicator registry and the determinism harness

- **Context:** NFR-007 needs every public indicator under the no-look-ahead property, and NFR-002 needs a committed determinism hash.
- **Decision:** `supertrends.indicators.registry` lists every public indicator with an adapter, its kind (series or as-of) and `confirm_lag`; non-indicator public names are exempt with a reason, and a test fails on any name in `indicators.__all__` that is neither. Hypothesis draws only generator parameters and numpy builds the bars. Weekly values are checked as of completed weeks (ADR-033). Hashes of the synthetic dataset and of all indicator outputs (canonical JSON, NaN as null, floats rounded to 10 significant digits by `round_significant`, because full-precision `repr` differed between macOS arm64 and Linux amd64 CI in the last bits of a few recursive indicators) live in `tests/golden/*.sha256` and change only through `scripts/regen-golden.sh --reason`. The package aggregator imports modules under `_m_` aliases so the `supertrend` function can be exported next to the module of the same name.
- **Alternatives rejected:** Registry under `tests/` (the snapshot task needs it too); drawing raw floats in hypothesis (slow shrinking).
- **Consequences:** `indicators.supertrend` is the function, so use `importlib` for the module. Profiles `ci` (100, derandomized) and `nightly` (1000) come from `HYPOTHESIS_PROFILE`.
- **Status:** Accepted.

### ADR-057: Indicator snapshot document and persistence

- **Context:** S2-T09 stores the `computing` output per ticker. The table key is (`run_id`, `symbol`) and has no date or hash column.
- **Decision:** `scoring.snapshot.compute_snapshot(bundle, cfg, as_of)` is pure: it drops bars after `as_of`, computes every registered per-bar indicator at the last bar with parameters from the config (registry defaults where the config has none: BBW rank window 126, ATR% rank window 252, relative volume 20, HV20), and returns canonical JSON (NaN null, floats to 10 significant digits via `indicators.registry.round_significant`, sorted keys in `snapshot_bytes`). It lives in `scoring/` because it reads the config; `indicators/` stays free of it. `data.snapshots.write_snapshot` is `INSERT ... ON CONFLICT DO NOTHING`; on conflict it compares the stored document and returns `unchanged` when equal, else raises `SnapshotConflictError`. `compute_and_store` refuses a config whose hash differs from `runs.config_hash`. No migration: date and hash come from the run row.
- **Alternatives rejected:** Adding `trade_date` and `config_hash` columns (duplicates `runs`, needs a migration); upsert (the table is append-only).
- **Consequences:** A retry of `computing` is safe. Changing bars or config means a new run.
- **Status:** Accepted.

### ADR-058: Ripster EMA Clouds fidelity and parity (PRD A-24)
- **Context:** Factor 12 must "match" Ripster47's TradingView indicator at its default settings, but the seed does not say which price source or EMA seeding to use, or which bars the parity test runs on.
- **Decision:** The price source is `hl2` and the average type is EMA, matching the TradingView Ripster EMA Clouds defaults. EMA is seeded per the Signal Engine conventions (alpha = 2/(n+1), seeded with the SMA of the first n values). Parity is computed on the export's own bars, not on the fixture provider's bars, with a 200-bar warm-up. The 72/89 cloud is evidence only and is not scored. The owner may revisit the weights (Factor 12 base weight 10, regime multipliers 1.20, 0.70, 1.00) after seeing real results; any change bumps `scoring.version`.
- **Alternatives rejected:** `close` as the source (does not match the indicator's defaults); parity on provider bars (differences in adjustment or timestamps would mask indicator errors); scoring the 72/89 cloud (the seed gives it no points).
- **Consequences:** `indicators/ripster_clouds.py` is registered with the no-look-ahead harness; the parity test is skipped with a visible reason until the owner supplies the export (OWNER_CHECKLIST item 3).
- **Status:** Accepted pending owner confirmation.

### ADR-059: Factor framework, quality vocabulary, and snapshot audit (PRD A-25)
- **Context:** Four parallel Sprint 3 tasks (S3-T02, S3-T03, S3-T04, S3-T14) each write factors and must not touch shared code. Spec 1.1.0 adds Factor 12 and its config block, and an audit of every rule input against the snapshot found gaps.
- **Decision:** `scoring.factor` holds the shared framework: `FactorResult` (score in -100 to 100, never NaN, frozen, strict), `EvidenceItem` (name, scalar value, unit, reason), `FactorContext` (config, as-of date, and injectable regime, fundamentals, days to earnings, event risk), the `Factor` protocol (`id`, `input_paths`, `compute(snapshot, context)`), `ReasonTemplate` with one number format, and `FactorRegistry`. Quality is `ok`, `degraded`, `missing`, or `daily_estimate`, the same vocabulary as the `factor_scores.quality` CHECK. A `missing` result has score 0 and is left out of the composite. The weight discount (flow `daily_estimate` x 0.6, stale fundamentals x 0.5) rides on `FactorResult.weight_multiplier` and is applied by the weights step (S3-T05). Confidence deducts for `degraded`; how `daily_estimate` counts is left to S3-T05. The registry is built from the explicit list `scoring.factors.ALL_FACTORS`, ordered by the config `weights` order; there is no import-side-effect registration, and `validate_against` rejects a mismatch both ways. Each factor lives in `scoring/factors/<id>.py` with `FACTOR`, `FACTOR_ID`, `INPUT_PATHS`, and a docstring listing the paths. The snapshot (schema 2) gained `daily.prev_close`, `high`, `low`, `close_lag_3`, `ret_5`, `avg_dollar_volume_20d`, and a `ripster` block (five clouds, bias, stack, bars since stack flip, pullback, c2 and c3 direction, c3 levels, weekly direction). `daily.sma_cross` was SMA20 vs SMA50; Factor 2 needs SMA50 vs SMA200, so it now uses the second and third `sma.periods`. Config spec 1.1.0 equals Appendix E with `scoring.version` 2 and a strict `ripster` model.
- **Alternatives rejected:** A decorator registry (order depends on import order and a missed import silently drops a factor); one shared factors module (the four tasks would conflict); applying the weight multiplier inside each factor (the composite owns weights).
- **Consequences:** Each factor task edits one module and its tests. `snapshot.SCHEMA_VERSION` is 2, so stored version 1 snapshots stay valid history but do not carry the new fields. The determinism hash covers indicators only and is unchanged. TS-SCR-196 (a test 3 bars ago counts) conflicts with the indicator window t-2 to t; PRD A-25 records the window and S3-T14 resolves the row.
- **Status:** Accepted.

### ADR-060: Factors 1 to 4 scoring details (PRD A-26, A-27)
- **Context:** Factors 1 to 4 (Supertrend, SMA, MACD, Divergences) read the indicator snapshot. The seed rules leave open how window boundaries are counted, how ties score, what a weekly divergence "of the same type" is, and what a null input does.
- **Decision:** Each factor is a pure function of the snapshot and the scoring config; thresholds and multipliers (`fresh_flip_bars`, `stretch_atr`, `cross_lookback`, `weekly_disagree_multiplier`, divergence points, `hidden_multiplier`, `weekly_confirm_multiplier`, `recency_bars`) are read from the config, and the fixed point values of the rule lines (60, 25, 15, 10, 30, 20, 35) are module constants. Windows follow the indicators: the as-of bar is bar 1 of a cross window, and divergence recency is `t - p2`; the factors re-check the window so the boundary is tested without the indicator. Ties add 0. The weekly divergence confirmation matches on oscillator, kind and side, multiplies the total once, and needs a counted daily divergence. A null warm-up input makes the factor `missing`; a null weekly or secondary input scores 0 for that part and marks the factor `degraded`. Evidence items and reasons come from `ReasonTemplate`s, one item per rule input, named after the input (`st_line`, `bars_since_flip`, `macd_hist_run`, `rsi_regular_bullish`, and so on).
- **Alternatives rejected:** Trusting the snapshot windows without a re-check (the boundary could then only be tested through full snapshots); matching the weekly confirmation on side and kind only (a weekly OBV divergence would amplify a daily RSI one); scoring a null input as neutral without a flag (hides data gaps from the confidence step).
- **Consequences:** The four modules also declare `bars` and `weekly.weeks` as inputs. A snapshot change to the cross or recency windows must change the factors with it (the pipeline tests TS-SCR-320 to 322 fail otherwise).
- **Status:** Accepted.

### ADR-061: Factors 5 to 8 rule resolution (PRD A-28, A-29)
- **Context:** Mean reversion, Fibonacci, Support and resistance, and Volatility are specified as rule lists. Two lists leave overlaps or empty cases open: several Fibonacci levels can be near at once, and a close at the 52-week extreme leaves one side of the S/R set empty.
- **Decision:** Fibonacci tries its rules in listed order and the first match wins (38.2, 50.0, 61.8 holds, then the failure rule, then the resume rule); `near` and `holding` are the S2-T06 indicator functions, with the `near_atr` config value. S/R takes `d_s` and `d_r` from the snapshot's nearest levels and falls back to the 52-week low and high (floored at 0) when a side is empty; the breakout and breakdown flags from the indicator also need relative volume at or above `levels.breakout_rel_volume`. Volatility derives the squeeze from `bbw_rank < squeeze_rank` (strict) and takes the expansion from the snapshot flag, because "bbw rising 3 bars" is not recoverable from the last bar; it then re-checks `bbw_rank > expansion_rank`. A null z-score or RSI degrades Mean reversion and contributes 0; both null make it `missing`. Percent-like volatility evidence (ATR %, HV20, band width) is stored as percent so the reason's number equals the evidence value. Factors read values through `scoring/factors/_values.py` (`num`, `sign`): null and non-finite read as None, an absent path raises `KeyError`.
- **Alternatives rejected:** Highest score wins among overlapping Fibonacci levels (not in the spec text, and rewards the deepest level); treating an empty S/R side as `rr` 1 (hides the room-to-the-extreme signal); recomputing expansion from the rank alone (drops the rising condition).
- **Consequences:** No config change, so `scoring.version` stays 2. A flat price series makes `compute_snapshot` raise ZeroDivisionError in `support_resistance` (ATR 0), an S2-T06 indicator defect that is outside this task and is reported to the owner.
- **Status:** Accepted.

### ADR-063: Ripster rules outside the factor score (PRD A-31)
- **Context:** Factor 12 touches three modules that do not exist yet in S3-T14 (composite and confidence, selection, evidence), and the spec leaves open what happens before the clouds are defined.
- **Decision:** `scoring/factors/ripster.py` holds the score rules and reads the snapshot's `ripster.pullback` flag (window t-2 to t, ADR-059). `scoring/ripster_rules.py` holds three pure helpers for the later tasks: `confidence_stack_penalty(snapshot, config) -> float`, `selection_bias_gate(snapshot, side, config) -> (passed, reason)`, and `ripster_evidence(snapshot) -> dict`. They read only snapshot paths already declared in `CONFIDENCE_INPUT_PATHS`, `SELECTION_INPUT_PATHS` and the factor's `INPUT_PATHS`. Null core inputs make the factor `missing`; a null 180/200 position makes it `degraded` with `long` 0; the gate fails closed on an undefined bias.
- **Alternatives rejected:** Putting the rules inside the composite and selection modules (three tasks would each re-derive the Ripster rule text); treating a null 180/200 cloud as `missing` (it would drop the whole factor for tickers with 50 to 199 bars although four of six components are defined).
- **Consequences:** S3-T05 calls `confidence_stack_penalty`, S3-T06 calls `selection_bias_gate` and records its reason, S3-T08 embeds `ripster_evidence` as the `ripster` block. Helpers are pure and covered by TS-SCR-430 to 433, TS-SEL-150 to 159 and TS-NAR-150 to 154.
- **Status:** Accepted.

### ADR-064: Score card, interpretations of the composite and confidence rules (PRD A-32)
- **Context:** The selection, orchestrator and evidence tasks all need the composite, display score, band, confidence, contributions and weights of a ticker, and the spec leaves several edge cases open: what "same sign" means for a composite of 0, what a null snapshot input does to a deduction, whether `daily_estimate` counts as degraded, where the 80, 50 and 20 band edges and the 15 and 10 point deductions live (the config has only the 65 and 35 thresholds), and what happens when no factor is scorable.
- **Decision:** `scoring.composite.score_ticker(snapshot, results, context)` is the single pure entry point and returns a frozen `ScoreCard` (read-only mappings). It takes the twelve `FactorResult`s by ID, so it does not depend on the factor implementations; a missing, extra or mislabelled result is a `ValueError`, and all-missing raises `NoScorableFactorsError`. Weights follow ADR-038 using `scoring.weights.compute_weights`; the regime multipliers come only from `context.regime` (None in Sprint 3, so 1.0), while `ScoreCard.regime` still reports the ADX regime for display. Contributions are `weight * score / 100` and the composite is their `fsum`, so the sum matches to float precision. `display = round((composite + 100) / 2, 1)` uses Python's round (half to even on the double) and is clamped to 0..100. Bands use `thresholds.buy_display_min` and `thresholds.sell_display_max` for the Buy floor and Sell ceiling, and constants 80, 50 and 20 for the other edges. Confidence is unrounded; the deduction sizes 15, 10, 10, 10 are constants and the Ripster deduction is `ripster.confidence_stack_conflict_penalty`; the ATR rank limit is `volatility.extreme_atr_rank` (90). Sign 0 equals sign 0 (a composite within 1e-9 of 0 agrees with factors scoring exactly 0); a null snapshot input never fires a deduction; the Ripster deduction needs both `rc_stack` and `st_dir_d` non-zero; only quality `degraded` (not `daily_estimate` or `missing`) counts as degraded. Each deduction that fired is returned with a code and reason. The Ripster deduction calls `scoring.ripster_rules.confidence_stack_penalty` (S3-T14), so the rule lives in one place.
- **Alternatives rejected:** Adding config keys for the band edges and deduction sizes (changes the S3-T01 schema and the spec's Appendix E); rounding confidence to an integer (the selection compares against 50 and a rounded value could move a candidate across the line); returning a zero composite when everything is missing (a false neutral).
- **Consequences:** Selection reads `card.display_score`, `card.confidence` and `card.band`; the evidence task reads `contributions`, `weights`, `weight_detail`, `deductions` and `adjustments`. Threshold shifts (fundamentals, market regime) and the market regime classification are not part of this task (S5-T05).
- **Status:** Accepted pending owner confirmation.

### ADR-065: Selection details beyond the spec (PRD A-33)
- **Context:** The selection rules (BUILD_PROMPT, "Selection rules") and ADR-050 leave open how a warm-up null affects a candidate rule, how far a candidate is from the threshold when its score clears it but another rule failed, which pick an "also qualified" entry duplicates when it correlates with two picks, how unknown tie-breakers rank, and what an undefined correlation means.
- **Decision:** `selection.candidates.selection_input_from_snapshot` builds a frozen `SelectionInput` from a score card and the snapshot, reading exactly `scoring.factor.SELECTION_INPUT_PATHS`; a null or NaN becomes None, never 0, and an absent path is a `KeyError`. A None direction, bias or dollar volume fails its rule with a reason (fail closed). The `rc_bias` gate delegates to `scoring.ripster_rules.selection_bias_gate` (S3-T14). The nearest-miss distance is the score shortfall against the adjusted threshold, 0 when the score clears it; stale and guard-skipped tickers are never misses; ties use the side's ranking. A guard-skipped candidate is listed under the pick it correlates with most. The walk stops when the side is full, so later candidates are not tested. A None `bars_since_flip` or relative volume ranks after any known value. Correlation follows PRD A-33. `selection.ranking.select` is pure and deterministic.
- **Alternatives rejected:** Treating a null as 0 (passes the inside-the-cloud gate on a ticker with no cloud yet); measuring the nearest miss across all failed rules (needs a scale per rule); skipping on undefined correlation (drops new listings for no evidence).
- **Consequences:** The orchestrator (S3-T07) builds `SelectionInput`s and passes the closes for the correlation window; the evidence and API layers read `also_qualified` (with the duplicated pick in `duplicates` and its correlation) and `nearest_miss` from the selection result.
- **Status:** Accepted pending owner confirmation.

### ADR-067: Evidence document, template narrative and numeric guard (PRD A-35)
- **Context:** The spec (BUILD_PROMPT, "Justification") shows an example evidence document and states the narrative order and the numeric guard, but does not fix the schema location, rounding, how the next level is chosen, whether the 34/50 label counts as a number, or how a number "matches within rounding".
- **Decision:** `narrative.evidence.build_evidence` builds a plain dict from the pick, snapshot, factor results and config; it validates against `src/supertrends/narrative/schemas/evidence.schema.json` (JSON Schema 2020-12, `additionalProperties: false`, shipped as package data, validated in tests with `jsonschema`, a dev dependency). Beyond the spec example it adds `schema_version`, `rank`, `days_on_list`, `composite`, `cloud_label` ("34/50"), `confidence_deductions`, `also_qualified` (the guard-skipped candidates that duplicate this pick) and `config_version`. Prices, scores, weights and contributions are rounded to 4 decimals, display score and confidence to 1. `levels.next_target` is the nearest resistance above the close for a buy (support below for a sell), else the nearest Fibonacci extension on that side, else null. Flags are `event_risk`, `degraded_data`, `estimated_order_flow` and `data_<quality>`. The nearest miss is a per-side fact, not a per-pick one, so it stays on the selection result. The disclaimer is attached by each surface, not stored in the evidence. `narrative.template.narrate` is a pure function returning a frozen `NarrativeResult` (it quotes confidence as `round(confidence)`, the integer every surface shows, so the demo check over API values matches); `narrative.guard.check_numbers` compares absolute values within the narrative number's own rounding against every numeric leaf of the document and every number inside its strings.
- **Alternatives rejected:** Generating the schema from pydantic models (a second source of truth for a contract the UI and MCP also read); matching with a fixed tolerance (accepts 212.4 for 212.43 at two decimals); putting the disclaimer in each document (repeats a constant 5 times a day and diverges on edits); an untyped sign-sensitive match (a formatting choice such as "-4" versus "below 4" would reject a true narrative).
- **Consequences:** S3-T07 calls `build_evidence` then `narrate` per pick and stores both. S5 reuses the guard and adds the banned-phrase and length checks (S5-T02); the document and its schema are the only input to the LLM prompt (S5-T01). Narrative code imports scoring and selection types but nothing under scoring or selection imports narrative.
- **Status:** Accepted pending owner confirmation.

### ADR-068: Run orchestrator, executors and atomic publication (PRD A-36, A-38)
- **Context:** ARCHITECTURE sections 4.1 and 8 fix the states, the advisory lock (ADR-021) and the publication transaction, but not how a trigger is executed, what a killed process leaves behind, how a rerun relates to the run it replaces, or what the run summary lists.
- **Decision:** `runs.orchestrator.execute_run` (CLI and CronJob) takes the session-level advisory lock, reaps abandoned runs, inserts a `queued` run and drives it through the states; `runs.service.trigger_run` plus `run_next_queued` is the API and worker path over the same `drive_run`. Each step commits its own transaction (`run_transitions` row with the state), so a SIGKILL leaves a non-terminal run and no recommendations; the next executor holding the lock fails it as `abandoned`. A second trigger while the lock is held, or while another run is active, returns `already_running` and inserts nothing. Publication (`runs.publish`) is one SERIALIZABLE transaction retried 3 times: recommendations and narratives are inserted, the previous current run for the date gets `superseded_by`, and the run moves to `published`. Any failure before or inside it ends in `failed` (`error_code`, `error_detail`) and the previous published run stays current, so a failed rerun never supersedes. `runs.summary` holds counts, the exclusions with their reasons (`unresolved`, `no_data`, `insufficient_history`, `stale`), provider errors, picks, also-qualified, nearest misses, narrative counts per source and the duration. The trade date is validated first (`runs.dates`, ADR-022). The outcome of `execute_run` is a frozen `RunOutcome`, and the read functions in `runs.service` return frozen views.
- **Alternatives rejected:** One long transaction for the whole run (a kill would hold row locks and the run would be invisible to the status API); a heartbeat column to detect dead runs (the advisory lock already proves liveness); deleting the superseded run's rows (the audit trail and track record need both).
- **Consequences:** The Read API (S3-T09) calls `runs.service` only. The CronJob (S3-T10) runs `supertrends run daily`. Fault-injection scenarios (S9-T02, `tests/integration/test_resilience.py`) reuse `RunDeps` to inject providers and narrators, and simulate a database restart by terminating the database's backends with `pg_terminate_backend` (scoring transaction, advisory-lock session, publishing transaction); every scenario ends published or cleanly failed with the previous run current.
- **Status:** Accepted pending owner confirmation.

### ADR-069: Narrator plug-in and fallback (PRD A-37)
- **Context:** The `narrating` step must store the full evidence document and a narrative per pick, from S3-T08 now and an LLM in Sprint 5, and a narrative problem must never fail a run or change a pick (ARCHITECTURE section 4.1).
- **Decision:** `runs.narrator.Narrator` is a protocol, `narrate(PickContext) -> NarratedPick(evidence, narrative)`. `PickContext` carries only engine output (pick, snapshot, factor results, config, selection). `TemplateNarrator` is the default: `build_evidence` then `narrative.template.narrate`, stored as `source = template`. `MinimalNarrator` (a small deterministic document, no narrative text) is the fallback when a narrator raises; the run publishes and the summary counts `narrative_errors`. The orchestrator calls the narrator after selection and stores the result; nothing it returns is read back by scoring, ranking or selection. The schema is checked by the test suite (`jsonschema` stays a dev dependency), not at run time.
- **Alternatives rejected:** Failing the run on a narrator error (violates "a narrative problem never fails a run"); validating against the schema at run time (adds a runtime dependency for a check the builder's tests already make); building the evidence in the selection step (blurs the boundary the LLM must not cross).
- **Consequences:** S5 adds an `LlmNarrator` behind the same protocol with its own template fallback; the disclaimer is attached by `runs.service` views, not stored.
- **Status:** Accepted pending owner confirmation.

### ADR-072: Read API, store port and read-time derivations (PRD A-40)
- **Context:** FR-801 to FR-807 define the read endpoints, but the spec does not say where the pick ribbon, the expected 1-day move and the also-qualified scores come from (none is stored), what "latest" means when a date has several published runs, how a non-session day on `POST /runs` is reported, or how the API is tested without Postgres (the runs tables need Postgres features SQLite cannot host).
- **Decision:** Routes depend on a `ReadStore` protocol (`api/store.py`); `runs.reads.PgStore` implements it over Postgres and unit tests use an in-memory fake. "Latest" is the current published run (`published_at IS NOT NULL AND superseded_by IS NULL`) with the greatest trade date; earlier published runs of the date are listed as `superseded_runs`. The ribbon (last 10 daily Supertrend directions as `U` and `D`; 60 since ADR-076) and bar overlays (Supertrend, SMAs, Ripster c2 and c3; the full set since ADR-076) are computed at read time from stored bars with the active config (`runs.overlays`); `expected_1d_move` is the snapshot's daily ATR. `picked` on rankings comes from the run's recommendations and the summary's also-qualified list. Unknown query parameters are rejected with 422. `POST /runs` only queues a run (ADR-020): 202 with `Location`, 409 `run-in-progress` with `active_run_id`, 409 `session-not-complete`, 422 `not-a-trading-date` or `date-in-future`, and 200 `{"run_id": null, "state": "market_closed"}` when no date is given on a non-session day. Every pick or score payload carries the disclaimer string from `runs.narrator`.
- **Alternatives rejected:** Storing the ribbon and ATR in the evidence document (changes the S3-T08 schema and repeats data); SQLAlchemy queries inside the routes (forces Postgres into every contract test); returning 404 for a non-session `POST /runs` (the schedule treats a closed market as success).
- **Consequences:** Bar overlays are recomputed per request (bounded by the 10-year range limit and the single-user scale). S3-T10 and the smoke suite rely on the `market_closed` body. The API never reads LLM text into a number; narratives are returned as stored.
- **Status:** Accepted pending owner confirmation.

### ADR-073: Committed OpenAPI document and drift check (PRD A-41)
- **Context:** The UI client and MCP tools need a stable HTTP contract, and a contract that is not committed drifts silently.
- **Decision:** `docs/openapi.json` is the FastAPI OpenAPI 3.1 document rendered by `supertrends.api.openapi.render_openapi` (sorted keys, two-space indent, trailing newline) and written by `supertrends config export-openapi --output`. `make openapi` regenerates it and runs the UI client generator only when `ui/scripts/generate-api-client.sh` exists. A unit test and a CI step (`OpenAPI drift` in the lint job) fail when the committed file differs from the generated one.
- **Alternatives rejected:** Generating it only in CI (no reviewable contract diff in a PR); a hand-written document (second source of truth).
- **Consequences:** Any route or model change needs `make openapi` and a commit of `docs/openapi.json`. Field names in `api/schemas/read.py` are the public contract.
- **Status:** Accepted.

### ADR-070: Minimal chart with a bundled Postgres for kind and a migration hook (PRD A-39)
- **Context:** Sprint 3 needs a deployable loop (`kind-up image kind-load helm-install helm-test smoke`) before the full Sprint 8 chart (NetworkPolicy, ingress, signing). The run orchestrator and recommendations API ship in parallel tasks.
- **Decision:** `deploy/helm/stokeai-supertrends` holds the API Deployment and Service, the daily-run CronJob (`30 17 * * 1-5`, `America/New_York`, `concurrencyPolicy: Forbid`, `supertrends run daily`), a migration Job as a pre-install/pre-upgrade hook, and a Helm test Pod. Default values expect an existing Secret and an external database; `values-kind.yaml` turns on a bundled Postgres StatefulSet (pinned by digest, the same as CI and Compose) whose Secret and Service are hooks ordered before the migration. The kind profile uses the fixture provider and template narratives, a kind-loaded image, and NodePort 30080 mapped to the host by `deploy/kind/cluster.yaml`. The smoke check on `/api/v1/recommendations/latest` skips until S3-T07 and S3-T09 land.
- **Alternatives rejected:** A subchart for Postgres (a new dependency and image for a test-only database); Compose in CI instead of kind (does not exercise the chart).
- **Consequences:** Sprint 8 extends this chart rather than replacing it; production never bundles Postgres.
- **Status:** Accepted.

### ADR-071: OS-level outbound network block for unit tests in CI (GD-003, GD-017)
- **Context:** pytest-socket blocks sockets only inside the Python process; a dependency that spawns a subprocess could still reach the network.
- **Decision:** The CI unit-test job proves, then uses, a network namespace (`sudo unshare --net`) that has loopback up and no route out: a loopback connection works and `1.1.1.1:443` fails, then `make test` runs inside it as the runner user (`runuser -u $SUDO_USER -p`, environment preserved). Unprivileged `unshare --user` was tried and rejected: ubuntu-24.04 restricts unprivileged user namespaces (AppArmor), so the uid_map write fails.
- **Alternatives rejected:** iptables with an owner-match group (`sudo -g nonet` is not permitted by the runner sudoers, which allows runas users only); a container with `--network none` (the job needs the host toolchain).
- **Consequences:** The integration and coverage jobs, which need Postgres, are not blocked. Needs passwordless sudo, which GitHub-hosted runners have; on a runner without it the proof step fails visibly and GD-017 stays open.
- **Status:** Accepted.

### ADR-074: Market closed is a non-error result of trade-date resolution (PRD A-42)
- **Context:** The CronJob fires every weekday including holidays, and ADR-022 says the no-date command exits 0 with "market closed" and publishes nothing. The S3-T07 date resolver raised `not_a_trading_date` (exit 2) for that case, which would fail the Job on every holiday.
- **Decision:** `resolve_trade_date(None)` on a non-session day raises `TradeDateError` with code `market_closed` and exit code 0. `supertrends run daily` catches it before opening the database, prints `market closed: <date> is not an XNYS session` (or `{"status": "market_closed", "trade_date", "run_id": null}` with `--json`), and returns 0. An explicit `--date` that is not a session keeps `not_a_trading_date`, exit 2. The clock is `runs.dates.utc_now`, replaced in tests. `make run-daily` runs `uv run supertrends run daily` when `SUPERTRENDS_DATABASE_URL` is set, else `docker compose run --rm app run daily` against the Compose Postgres, with an optional `DATE=`.
- **Alternatives rejected:** Exit 0 for an explicit holiday date too (hides a typo in a manual or backfill call); a return value instead of an exception (every caller of the resolver would have to remember to check it).
- **Consequences:** Holidays leave no `runs` row and no failed Job. The API trigger path (S3-T09) maps the same code to HTTP 200 `market_closed`.
- **Status:** Accepted pending owner confirmation.

### ADR-075: One smoke suite, a worker in every stack, and the token through the environment (S3-T12)
- **Context:** The smoke suite must pass unchanged against Compose, kind, and Stoke, and its triggered-run check (TEST_PLAN 9.1 check 5) needs something to execute the queued run (ADR-020). The write token differs per target: Compose uses a development default, kind generates one in a Secret.
- **Decision:** `tests/smoke/` reads only `SMOKE_BASE_URL` and `SUPERTRENDS_API_TOKEN`. `supertrends worker` (`runs.worker.run_worker`, a loop over `runs.service.run_next_queued`) runs as the Compose `worker` service and the chart Deployment `supertrends-worker` (one replica, Recreate, `worker.enabled`); a database error is logged by type and the loop continues. Compose and the kind profile use the fixture providers, so a run needs no key and no network. `make smoke` resolves the token with `scripts/smoke-token.sh` (kind Secret when the base URL is the kind host port, then `SUPERTRENDS_API_TOKEN`, then `dev-token`) and passes it in the environment only. Compose and the kind profile seed `config/watchlist.fixture.yaml` through `SUPERTRENDS_WATCHLIST_SEED` (chart `watchlist.seed`), because the default seed lists real symbols the fixture provider does not know. The worker touches `/tmp/supertrends-worker.heartbeat` before each poll, and the Compose worker healthcheck is `supertrends healthcheck --heartbeat` (the image HEALTHCHECK probes HTTP, which the worker does not serve). On a non-session day, or a session day before the close (409 `session-not-complete`), the suite triggers the run for the last completed session. CI `kind-e2e` runs `make smoke` after `make helm-test`.
- **Alternatives rejected:** The token as a pytest option or command-line argument (visible in the process list and CI logs); a smoke-only inline executor in the API (a second run path, rejected by ADR-020); port-forwarding in the Makefile (the kind NodePort is already mapped to the host).
- **Consequences:** Stage at `replicaCount: 0` still runs one worker unless `worker.enabled=false` (the Sprint 8 profile work revisits this). The Compose token default is local-only and rejected in stage and prod by the settings validator.
- **Status:** Accepted pending owner confirmation.

### ADR-076: 60-session ribbon on every surface and the full chart overlay set (S4-T04, DESIGN 5.1, 6.1, 9)
- **Context:** ADR-072 fixed the ribbon at the last 10 daily Supertrend directions and the bar overlays at Supertrend, SMAs and the Ripster 5/12 and 34/50 clouds. DESIGN 5.1 (which owns presentation) says the ribbon is 60 cells on every pick card, watchlist row and the Ticker header, and DESIGN 6.1 and 9.2 need the other three Ripster clouds with state, Supertrend flip markers, MACD, RSI with divergence markers, an estimated buy and sell volume split, Fibonacci levels, and support and resistance with a strength word. Watchlist rows (DESIGN 9.3) and the Ticker header had no ribbon field.
- **Decision:** Spec Change Protocol option B (the presentation spec wins). `runs.overlays.RIBBON_LENGTH` is 60. `ribbon` (the same `U` and `D` string) is added to every ranking item and to the analysis payload, computed at read time like the Pick ribbon. `PgStore.ribbons(symbols, trade_date)` serves a whole page with one `bars_daily` query (at most 640 calendar days and 400 sessions per symbol for Supertrend warm-up), and the Pick ribbon uses it too. `GET /tickers/{symbol}/bars` overlays gain `supertrend_flips`, `ripster_c1`, `c4`, `c5`, a `state` on every cloud point, `macd`, `rsi`, `divergences`, `volume_flow`, `fibonacci`, `support` and `resistance` (shapes in section 6.1). Every indicator comes from `supertrends.indicators` with the periods of the active `config/scoring.yaml`; nothing is reimplemented. All overlay keys are always present, so the UI can toggle without key checks. Existing keys and fields keep their names and meaning (`ripster_c2` and `ripster_c3` only gain `state`). `volume_flow.quality` is `daily_estimate` in v1 because the intraday order flow path judges a whole window, not each bar.
- **Alternatives rejected:** Keeping 10 (contradicts DESIGN 5.1 and gives a stub ribbon); storing ribbons in `ticker_scores` (a schema change and a second source for a presentation value); computing each ranking ribbon with its own query (about 200 round trips per page); a separate overlays endpoint (two requests per chart with the same bars).
- **Consequences:** `scoring.version` is unchanged: no scoring rule, weight, threshold or stored snapshot changes, and no overlay feeds a score, rank or selection. Response size of the bars endpoint grows (about 12 more series); the per-request cost is about 14 ms of compute for 1260 bars, and a 200-ticker ranking page adds one query and about 0.4 ms of Supertrend math per ticker. Divergence markers are the same detector as scoring but listed for the whole range, so a chart may show markers that were no longer inside the 15-bar recency window on the day they were confirmed. Support, resistance and Fibonacci levels are as of the last bar in range, not per bar.
- **Status:** Accepted pending owner confirmation.

### ADR-080: UI design tokens, base components and their test tooling (S4-T01)
- **Context:** Sprint 4 builds every screen from one set of tokens and base components (DESIGN sections 2 to 4 and 8.1). TS-UI-001, TS-UI-002, TS-A11Y-003 and TS-A11Y-014 need component tests, keyboard interaction and an accessibility engine in vitest. jsdom does not lay out or paint, so axe cannot compute rendered color contrast there.
- **Decision:** `ui/src/styles/tokens.css` holds the DESIGN 2.3 color tokens for `:root[data-theme="dark"]` (also applied to `:root` with no attribute, so dark is the default) and `:root[data-theme="light"]`, plus the type, spacing and surface scales; `ui/src/styles/components.css` holds the base component styles, the focus ring and the `prefers-reduced-motion` rules. The theme is the `data-theme` attribute on `<html>`. `--on-accent` was added to DESIGN 2.3 for the primary button label. Base components live in `ui/src/components/` (Button, Card, Badge and BandBadge, ScoreDial, TrendRibbon, FactorBar, LevelList, DataQualityTag, Disclaimer, EmptyState, ErrorState, Skeleton, Glyph); pure helpers live in `ui/src/lib/` (`format`, `contrast`, `ribbon`, `bands`, `dial`, `quality`, `cssTokens`), and every rendered number goes through `lib/format.ts`. Buy and sell always carry a triangle shape and a word, the ribbon encodes direction by cell height, and the dial thirds carry a shape and a word, so no state depends on color alone. Token contrast is computed from `tokens.css` in a unit test (WCAG relative luminance); axe-core runs in vitest through `ui/src/test/axe.ts` with the color-contrast rule disabled, in both themes. Dev dependencies added, versions checked with `npm view` on 2026-11-29: `axe-core` ^4.14.1 (MPL-2.0) and `@testing-library/user-event` ^14.6.13 (MIT).
- **Alternatives rejected:** `vitest-axe` (0.1.0, unmaintained) and `jest-axe` (Jest matchers and types) in favor of a 20-line helper over `axe-core`; self-hosted Inter and JetBrains Mono through `@fontsource` packages, deferred because the fonts are OFL-1.1, which is not in the license allowlist (the font stacks fall back to system faces and no font is fetched from a CDN); a CSS-in-JS theme object (a runtime dependency and no plain CSS for the tests to parse).
- **Consequences:** A token change in DESIGN 2.3 without the same change in `tokens.css` fails TS-UI-002. Self-hosting the two faces needs an owner decision on adding OFL-1.1 to the allowlist. Rendered contrast in a real browser is checked by the Playwright axe runs (TS-A11Y-001, TS-A11Y-002).
- **Status:** Accepted pending owner confirmation.

### ADR-081: Ticker chart on TradingView Lightweight Charts behind a thin engine wrapper (S4-T04)
- **Context:** The Ticker screen (DESIGN 6.1, 9.2, FR-7xx, US-005) needs candles with the Supertrend, SMAs, five Ripster clouds, Fibonacci, support and resistance and invalidation levels, plus MACD, RSI and volume sub-panels, under the strict CSP of `api/security_headers.py` (`style-src 'self'`, no inline styles or scripts). jsdom has no canvas, so component tests cannot drive a real chart.
- **Decision:** `lightweight-charts` ^5.3.0 (Apache-2.0; its one dependency `fancy-canvas` 2.1.0 is MIT). API shape checked against the official v5.3 docs and the published type definitions on 2026-11-29: `createChart`, `chart.addSeries(Definition, options, paneIndex)`, `addCustomSeries`, `createSeriesMarkers`, `createPriceLine`, `setCrosshairPosition`, `subscribeCrosshairMove`, `panes()[i].setStretchFactor`. Three layers: `ui/src/lib/chart/overlays.ts` (toggle ids, names, defaults), `ui/src/lib/chart/model.ts` (pure mapping from the bars payload to series, markers, levels, the data table, the live cursor text and toggle hints; no library import), and `ui/src/lib/chart/engine.ts` (the only file that imports the library; `createPriceChart(host, palette)` returns `render`, `setCursor`, `zoom`, `pan`, `onHover`, `setPalette`, `dispose`). Component tests mock `createPriceChart`; `engine.test.ts` mocks the library module. Pane order: price (stretch 3), volume, MACD, RSI (stretch 1 each, only when toggled). The Supertrend is two line series (up and down) with whitespace gaps so a flip never draws a joining segment; flips are `arrowUp` and `arrowDown` markers on the candles (the library has no triangle shape). Ripster clouds are one custom series (`CloudView`) that fills a polygon per same-state run. Colors come from the CSS tokens on the chart host and refresh when `<html data-theme>` changes. The invalidation level comes from the published pick (`GET /recommendations?date=`), because the analysis payload carries none.
- **CSP:** `layout.attributionLogo` injects a `<style>` element, which `style-src 'self'` blocks; every other style the library sets goes through the CSSOM, which the CSP allows. The logo is disabled and the chart footer carries a visible "Charting by TradingView" link to https://www.tradingview.com/, which satisfies the library's attribution requirement. The package NOTICE text (Apache-2.0 section 4(d)) is "TradingView Lightweight Charts™ Copyright (с) 2025 TradingView, Inc. https://www.tradingview.com/"; `THIRD_PARTY_LICENSES.md` lists the package and its license, and carrying the NOTICE text into a shipped NOTICE file is a follow-up for the license generator. The mocked Playwright spec re-serves the document with the production CSP and fails on any CSP console violation. The CSP is unchanged.
- **Alternatives rejected:** Apache ECharts and Chart.js with a financial plugin (larger bundles, no native price scale and crosshair, and both draw through options objects that are harder to mock); hand-written SVG (no zoom, pan or crosshair without re-implementing a chart library); relaxing `style-src` for the attribution logo (weakens the policy for a logo the link replaces).
- **Consequences:** The main bundle grows by about 170 KB minified and passes Vite's 500 KB warning; splitting the Ticker route into a lazy chunk is a follow-up. Library upgrades are confined to `engine.ts` and `engine.test.ts`. Markers use arrows, not triangles (DESIGN 6.1 updated). No chart output feeds scoring, ranking or selection.
- **Status:** Accepted pending owner confirmation.

### ADR-090: Narrative provider, versioned prompts and the OpenAI-compatible request shape (S5-T01)
- **Context:** Sprint 5 adds the LLM narrative path (PRD 7.17, ARCHITECTURE 7.8, NFR-012) behind the Sprint 3 template. The endpoint is the OpenAI-compatible gateway in front of vLLM on Stoke.
- **Decision:** `narrative/provider.py` defines `NarrativeProvider` (`generate(evidence, *, temperature, timeout_s) -> NarrativeDraft`, `status()`), with `TemplateProvider` and `OpenAICompatibleProvider` (httpx, synchronous like the orchestrator). Request shape, checked against the official OpenAI Chat Completions reference and the vLLM OpenAI-compatible server docs on 2026-11-30: `POST {SUPERTRENDS_LLM_BASE_URL}/chat/completions`, JSON body `model`, `messages` (`system` then `user`), `max_tokens`, `temperature`; optional `Authorization: Bearer`; the answer is read from `choices[0].message.content`, tokens from `usage.prompt_tokens` and `usage.completion_tokens`, model from `model`. OpenAI marks `max_tokens` deprecated in favor of `max_completion_tokens` (and o-series models reject it); vLLM and the Stoke gateway accept `max_tokens`, so the spec field is kept, and a switch is a one-line change in `request_body` if the gateway changes. Prompts live in `narrative/prompts/<version>.system.txt` and `<version>.user.txt`; `PROMPT_VERSION` (`v1`) is stored with each narrative (`template-v1` for the template). The user prompt is `prompt.render_evidence`: a compact rendering of whitelisted evidence fields (labels, numbers, engine-written reasons, a ticker matching a strict pattern), so no provider-supplied string reaches the model. Token budget: estimate `ceil(chars / 3) + 4` per message (no tokenizer dependency, conservative), 900 prompt tokens, `max_tokens` 220; over budget drops reasons per factor (3, 2, 1, 0) and then raises `PromptOverBudget`, which the provider reports as `NarrativeProviderError("prompt")` for the fallback (S5-T02).
- **Alternatives rejected:** The `openai` SDK (a large dependency for one POST); tiktoken (model-specific, an extra dependency, and the gateway model's tokenizer differs anyway); rendering the whole evidence JSON (about 5.7 KB, over budget).
- **Consequences:** The estimate over-counts on purpose, so real usage is below budget. Prompt wording changes bump `PROMPT_VERSION` and add new files; old versions stay for recorded-response tests. No draft feeds scoring, ranking or selection.
- **Status:** Accepted pending owner confirmation.

### ADR-091: Narrative validation chain, retry, fallback and counters (S5-T02)
- **Context:** PRD 7.17 and TEST_PLAN section 8 require every LLM narrative to pass the numeric guard, a banned-phrase check and a length check, with one retry and a template fallback, and no narrative failure may fail a run (section 4.1).
- **Decision:** `narrative/validate.py` returns rejection codes (`plain:*`, `length:n`, `length:chars`, `banned:*`, `number:v`, `number_word:w`); `narrative/writer.py` `write_narrative` runs attempt 1 at temperature 0.3 and attempt 2 at 0.0, then stores the template narrative (`source: template`, the attempted model name and `attempts` kept, reasons in `narratives.rejection_reasons`). A timeout, HTTP or shape error, or any unexpected exception is a failed attempt; a prompt that cannot be built (over budget) skips the retry. Banned phrases are word-boundary regexes: guarantee, will, can't/cannot lose (straight and curly apostrophes), position size or sizing, option(s), leverage, shorting and short selling. Number words from one to one hundred directly before a unit noun (bars, sessions, days, weeks, points, percent, ATR) are checked against the evidence like digits. Whitespace in a draft is collapsed to single spaces before validation and storage. `runs.narrator.LlmNarrator` wraps the writer; `narrator_for(settings)` picks `TemplateNarrator` or `LlmNarrator` from `SUPERTRENDS_NARRATIVE_PROVIDER` and the CLI `run daily` and worker pass it in `RunDeps`. Counters: `NarrativeText.outcomes` lists `(source, result)` pairs and `publish` increments `supertrends_narrative_total{source,result}` for each inside the publish transaction: `llm` with `accepted`, `rejected`, `timeout` or `error` per attempt, `template` with `accepted` (template provider) or `fallback`. The earlier placeholder result `ok` is replaced by `accepted`.
- **Alternatives rejected:** Counting only the final outcome (hides retry rate and timeouts); failing the pick on a bad narrative (violates run safety); a validation score instead of hard checks (the numeric guard is binary by spec).
- **Consequences:** Worst case per pick is two timeouts (16 s at the default 8 s), so an unreachable endpoint on a 5-pick run costs at most 80 s before publishing; a long-term outage should switch the provider to `template`. The gauge `supertrends_narrative_tokens{kind}` (TS-NAR-013) is still deferred until the run-side metrics collector exists. No narrative or counter feeds scoring, ranking or selection (TS-NAR-032).
- **Status:** Accepted pending owner confirmation.

### ADR-095: Fundamentals inputs derived at score time from point-in-time rows (S5-T04)
- **Context:** Factor 11 (FR-314, FR-315) needs growth, margin, leverage and valuation-percentile inputs, `days_to_earnings`, and FR-115 requires that live scoring and backtests see only rows with `known_at` at or before the scoring date.
- **Decision:** No new table or migration. `data/fundamentals_store.py` reads `fundamentals` rows with `known_at` before the end of the scoring day (UTC) and `bars_daily` closes, and `scoring/fundamentals_inputs.py` (pure) derives the factor inputs: YoY against the quarter 365 days earlier (+/- 25 days), TTM over four quarters, EBITDA as the `ebitda` metric when present, else `operating_margin x revenue` (an approximation), and the valuation percentile over 3 years of daily closes where each day uses only quarters known that day (trailing P/E, or EV/Sales when TTM EPS is not positive; ADR-027; at least 60 samples). ETFs (`tickers.type = 'etf'`) get `{etf: true}` and score `missing`. `days_to_earnings` counts XNYS sessions after the run date up to the next stored earnings date, is stored in the fundamentals `factor_scores.evidence.context`, and never enters the score; it drives the event weight multiplier and the `event_risk` flag only. `earnings_calendar.known_at` is not filtered, because the date is a schedule, not a restated value.
- **Alternatives rejected:** a derived-inputs table (a second copy of point-in-time data that can drift); computing inside the factor (needs DB access in pure scoring code).
- **Consequences:** The weekly and day-after-earnings refresh schedule (TS-SCR-179) is not implemented here and is carried in GD-035. No LLM output reaches this path.
- **Status:** Accepted pending owner confirmation.

### ADR-096: Regime, market regime and threshold shifts are applied in the run (S5-T05)
- **Context:** The weights module and the regime table existed but the Sprint 3 run injected no regime, and no threshold shift or market regime existed (FR-317 to FR-322).
- **Decision:** `_score` classifies each ticker from its daily ADX (`runs.pipeline.ticker_regime`) and passes it as `FactorContext.regime`. `data/market_regime.py` computes the daily Supertrend direction of QQQ and SPY from stored bars (ingested on every run, so they need not be on the watchlist, and no snapshot is written for them), `scoring/thresholds.py` maps the pair to `risk_off`, `risk_on` or `neutral`, and the result is written to `runs.market_regime` and passed as `FactorContext.market_regime`. `score_ticker` adds the additive buy and sell threshold shifts (market regime plus the fundamentals score, none when fundamentals are `missing`) to `ScoreCard`, and appends each shift to `adjustments`, after the weight adjustments. `SelectionInput` carries the shifts, so selection and the stored `buy_threshold` and `sell_threshold` agree. The evidence document lists `adjustments` and takes `market_regime` from the card. Order of operations is unchanged: base, regime, event (fundamentals only), quality, drop missing, renormalize to 100.
- **Alternatives rejected:** a separate shift table (the shifts are derived, and the card already persists in `ticker_scores`); computing the market regime in the API (it must be fixed per run).
- **Consequences:** Runs now score with regime multipliers, so scores differ from Sprint 3 and 4 runs of the same data. `scoring.version` is unchanged here because `config/scoring.yaml` is unchanged (the rules were already in the PRD); the owner of S5-T07 decides on any bump. No LLM output reaches this path.
- **Owner decision (2026-12-02):** `scoring.version` stays 2 for v1.0.0. Version 2 is spec 1.1.0 as written, and #216 made the run apply rules that version already defined; the only runs scored without them are pre-release Sprint 3 and 4 dev, demo and fixture runs, and no production pick exists yet. The bump to 3 is planned for a later change, not v1.0.0 (owner checklist item 49). It changes only the integer and so the config hash: one line in `config/scoring.yaml` and a CHANGELOG entry under a "Scoring" heading; no golden or fixture file holds the hash.
- **Status:** Accepted (owner, 2026-12-02).

### ADR-097: Narrative evaluation runs the production writer over a recorded set (S5-T03)
- **Context:** FR-515 needs 30 evidence documents, a recorded-response CI test, and a live command that reports acceptance rate, mean tokens and latency. ARCHITECTURE first named a `scripts/narrative_eval.py` that wrote `docs/NARRATIVE_EVAL.md` directly.
- **Decision:** `supertrends.narrative.evaluation` runs each document through `write_narrative` (the same validate, retry and fallback path as the daily run), so the evaluation measures what users would see. It also re-checks every stored text with the numeric guard. The 30 documents are generated by `tests/narrative_eval/build_set.py` from synthetic bars through the real scoring pipeline. A `RecordingTransport` saves raw chat-completion responses (`--record`), and a `ReplayTransport` serves them in CI. Two sets are committed: `recorded/` (`llama3.2`, the acceptance path) and `recorded_weak/` (`qwen3:0.6b`, the rejection and fallback path), both recorded from local Ollama on 2026-11-30. The command prints JSON and does not edit docs; `docs/NARRATIVE_EVAL.md` records results by hand with the model and date.
- **Alternatives rejected:** hand-written fake responses (they test the fake, not a model); a script that rewrites the doc (a live run must not change tracked files).
- **Consequences:** The Stoke-model run (target >= 90 percent) needs the gateway and is an owner item. Recordings are regenerated when the prompt version changes. No LLM output reaches scoring, ranking or selection.
- **Status:** Accepted pending owner confirmation.

### ADR-100: Outcome tracker (S6-T01)
- **Context:** Section 4.5 and ADR-036 define entry fill and forward returns but leave open when the measurement runs relative to market data, what "closed" means, and how a split after the entry fill is reconciled with the stored `entry_price`.
- **Decision:** `trackrecord/outcomes.refresh_outcomes` runs after `publish` in `drive_run` (and is callable standalone). Its cut-off `as_of` is `last_completed_session(deps.now)`. An entry is filled only when the next session after `trade_date` is `<= as_of` and has a stored bar; `entry_price` and `entry_date` are written in one UPDATE (the trigger allows a single NULL-to-value change). An outcome for horizon h is inserted only when the exit session (entry session is session 1, via the XNYS calendar) is `<= as_of` and its bar is stored for both the pick and SPY. Inserts use `ON CONFLICT DO NOTHING`, so reruns are idempotent and an existing row is never replaced. `adjustment_factor` is `current adjusted open of the entry session / stored entry_price` (1.0 within 1e-9); the pick return is `close(exit) / (entry_price * factor) - 1`, so a split after the fill yields the economic return and the factor is recorded. SPY uses its own open on the entry session. Failures in this step are logged and never fail the run. The forward-return math is pure (`trackrecord/returns.py`) and shared with the backtest.
- **Alternatives rejected:** Deriving the factor from `corporate_actions` split rows (misses adjustments the provider applies without a stored row, and needs the fill time); computing outcomes at read time (the statistics API would repeat the work and the result could drift with later re-adjustments).
- **Consequences:** Outcomes for superseded runs are also computed (they are recommendations); the statistics service decides whether to filter them. A split-style factor also absorbs any other re-adjustment of the entry-session open (for example a dividend adjustment if a provider supplied one). A missing SPY or pick bar defers the outcome to a later run.
- **Status:** Accepted pending owner confirmation.

### ADR-101: Track-record statistics are computed on read by a pure module (S6-T02)
- **Context:** FR-603 to FR-608 define hit rate, mean and median excess, worst pick, sample size and the small-sample label, per side and horizon, overall and by band, filterable by date, side, band and config hash. ARCHITECTURE 4.5 step 3 says they are computed on read. The Track Record screen also needs every past pick with its outcome columns and an excess-return distribution. The 6.1 draft showed null statistics for an empty range while FR-606 and S6-T02 require zeros.
- **Decision:** `trackrecord/stats.py` is a pure module (no I/O) over `PickRecord` values; `trackrecord/queries.py` reads `recommendations` of currently published, non-superseded runs joined with `outcomes` (and the `backtests` schema for the backtest endpoints). `GET /api/v1/track-record` computes statistics and the distribution over every matching pick and returns one page of `picks` (`limit` 1..500, `offset`). A hit is excess > 0 for a buy and excess < 0 for a sell; exactly zero is a hit on neither side. The worst pick is the lowest excess for a buy and the highest excess for a sell. Mean and median are of the raw excess, not sign-flipped. Percent fields are in percent, `hit_rate` is a fraction. The small-sample threshold is `track_record.small_sample` from the active config. An empty group returns `n: 0`, zeros, `worst: null`, `small_sample: true`. Per-band rows exist only for bands that have picks of that side. The distribution uses fixed 1 percentage point bins from -10 to +10 with open-ended outer bins so the UI draws a stable axis. `GET /api/v1/backtests` and `GET /api/v1/backtests/{id}` read the `backtests` schema, reuse the same statistics code, and always carry `"hypothetical": true` and the label (ADR-029). Backtest pick ids are the synthetic `{backtest_id}:{date}:{side}:{rank}` because the backtest picks have no recommendation id.
- **Alternatives rejected:** a materialized statistics table (stale after each outcome insert, and the data is small); returning every pick unpaginated (grows without bound); sign-flipping sell excess in the mean (hides what the table shows per pick); null statistics for empty ranges (conflicts with FR-606).
- **Consequences:** Statistics always match the stored outcomes. Loading all matching picks per request is fine at the expected scale (a few picks per day); revisit with SQL aggregation if the table passes tens of thousands of picks. Test reference: pandas, added as a dev-only dependency (it was already locked as a transitive dependency of `exchange-calendars`, so `uv.lock` changes by one line).
- **Status:** Accepted pending owner confirmation.

### ADR-102: Backtest engine replays the live functions and checks itself for look-ahead (S6-T03)
- **Context:** Section 4.4 requires a backtest that uses the same indicator, factor, composite and selection functions as the daily run, point-in-time inputs, next-open entries, the track-record outcome definitions and a hypothetical label on everything, without touching the live tables. It must also be able to prove it has no look-ahead, and finish 2 years of 20 tickers in 3 minutes.
- **Decision:** `trackrecord/backtest.py` is a pure engine over in-memory bars; `trackrecord/backtest_store.py` loads bars and fundamentals, writes the `backtests` rows and renders the artifacts. There is no second scoring path: the engine calls `pipeline.classify_universe`, `compute_snapshot` (which truncates to the session itself), `direction_from_bundle` (extracted from `benchmark_direction` for the market regime), `pipeline.context_for` and `pipeline.closes_window_start` (extracted from the orchestrator, which now calls them too), `pipeline.score_one`, `selection.select` and `TemplateNarrator` for the stored evidence. Fundamentals come from `load_fundamentals_context` with `as_of` the session (a quarter counts when `known_at` is before the next day). Outcomes use `returns.forward_return`; statistics use `stats.compute_stats` over `PickRecord`s built from the backtest picks. Prior picks (`days_on_list`, the duplicate guard) are the engine's own earlier days, at most 30. No-look-ahead check: a sample of 12 sessions per run (first and last included) recomputes every symbol's snapshot from bars physically cut at the session and compares it with the snapshot computed with all later bars present; any difference raises `LookaheadError`, the run is stored `failed` with the reason in `error_detail`, no picks are written and the CLI exits 1. The snapshot function is injectable, which is how the tests inject a leaky one. Equity curve: each trade date's buys form a tranche, equal weight, entered at the next open and held to the close of session 5 (entry is session 1, ADR-036); a session's return is the mean over active tranches (0 with none); SPY is held from the first entry; both start at 100. `--out` is the JSON path, a directory, or absent (`./backtest-{id}.json`), with the Markdown beside it. The run never takes the advisory lock and writes only the `backtests` schema plus its `config_versions` row. The last SPY bar is the data end, so horizons that have not closed produce no outcome row. Runtime is one process: 20 tickers over 504 sessions took 91.6 s on the development machine (limit 180 s), so no worker pool was added.
- **Alternatives rejected:** Re-using `compute_and_store` and the run tables (would write `public`); recomputing every snapshot for the look-ahead check (doubles the cost for no extra signal over a sample); a process pool (not needed under the budget, and snapshots would have to be pickled).
- **Consequences:** The sampled check can miss a leak that only shows on an unsampled session; sampling is deterministic, so a leak in the indicator code is caught by the property tests of the indicator harness first. `days_to_earnings` ignores `EarningsCalendar.known_at`, as the live run does, so a backtest sees the earnings date as stored today (a limitation shared with live scoring). Entry prices are adjusted opens as stored now, so a later split is consistent across the window. The seeded demo runs a 10-session backtest so the demo matrix can check the endpoint.
- **Status:** Accepted pending owner confirmation.

### ADR-104: Run-side metrics, alerts, and dashboard (S6-T05)
- **Context:** ADR-023 decided that run-side counters live in `metric_counters` and that the API's `/metrics` exposes them through a custom collector, but only the run state and narrative counters existed. FR-907 and S6-T05 need the full metric set, a Grafana dashboard, and PrometheusRule alerts that pass `promtool check rules`.
- **Decision:**
  - `supertrends.api.collector.RunMetricsCollector` reads `metric_counters` and derives every gauge from the latest current published run (`published_at` set, `superseded_by` null), cached 10 s, with a 2 s statement timeout. It is registered on the same registry as the HTTP metrics.
  - Provider counters are incremented in `DbCallRecorder.record`, in the same transaction as the `provider_calls` row. `increment_counter` moved to `supertrends.data.counters` (re-exported by `runs.repo`) so `data` does not import `runs`.
  - `supertrends_publication_overdue` uses the XNYS calendar (`last_completed_session`) and `SUPERTRENDS_PUBLICATION_DEADLINE` in America/New_York. `supertrends_data_freshness_seconds` compares the newest stored `SPY` bar with that session.
  - Assets: `deploy/prometheus/supertrends.rules.yaml` (+ `promtool test rules` cases) and `deploy/dashboards/supertrends.json`, copied into the chart's `files/` and rendered behind `metrics.*` flags. A unit test fails if the copies drift.
  - Validation tooling is pinned and run through Docker: `prom/prometheus:v3.16.0` (promtool 3.16.0) and `grafana/grafana:13.3.2`. Versions checked against Docker Hub on 2026-11-30 (the `latest` tags resolved to these releases). `make obs-check` runs both; CI runs it in the `observability` job.
- **Alternatives rejected:** a Pushgateway or scraping job pods (ADR-023); a second copy of the rules written by hand in the template (drift); symlinks from the chart to `deploy/` (Helm packaging does not follow them reliably); enabling the ServiceMonitor in the kind profile (the Prometheus Operator CRDs are not installed there, so `helm install` would fail).
- **Consequences:** `timeout` is not distinguishable from `error` in provider calls, and `provider_rate_limited_total` counts HTTP 429 only (documented in ARCHITECTURE 11.5). With several API replicas every replica serves the same database values; the dashboard and alerts use `max by (...)`. The kind-cluster scrape check is done at sprint end; the ServiceMonitor is off there and Prometheus can scrape the Service directly.
- **Status:** Accepted.

### ADR-105: Retention evidence window and backup tooling (S6-T06)
- **Context:** FR-910 deletes intraday bars after 90 days but never rows referenced by a recommendation's evidence window; ADR-031 only named "any pick published in the last 10 sessions", which would protect nothing once 90 days have passed. FR-911 needs a `pg_dump` wrapper and a documented restore. The production image (`python:3.12-slim-bookworm`) has no PostgreSQL client, and Debian bookworm ships client 15 while the server is 17.
- **Decision:**
  - The evidence window of a recommendation for symbol S on trade date D is the 5-minute bars of S whose `ts` lies in the 10 regular XNYS sessions ending at D (from the open of the 10th session back, to the end of D UTC; PRD FR-218 flow window). It covers every recommendation ever published. `supertrends db prune` and the daily run (after publication, ADR-031) delete `bars_intraday` older than 90 days that are outside every window, and `provider_calls` older than 30 days. Daily bars, recommendations, factor scores, narratives, outcomes, and config versions are never touched. A prune failure in the daily run is logged and counted in `supertrends_retention_failed_total`; the run stays published.
  - `supertrends db backup --out PATH` runs `pg_dump --format=custom` with the connection in the libpq environment (`PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`, `PGDATABASE`), never on the command line, and writes a 0600 file. It does not log the URL. No `db restore` command is added: restore is `pg_restore` (ARCHITECTURE 10.24), which keeps the CLI contract unchanged.
  - The production image does not ship `pg_dump`. Adding the PGDG repository and client 17 would grow the image and the attack surface for an operator task. Backup runs where the client tools are installed (an operator machine or a `postgres:17` container); without them the command exits 1 with "pg_dump not found". Use a client at least as new as the server for `pg_dump`, and `pg_restore` of the same or a newer major version than the dump (a pg_dump 18 archive of a 17 server restores with pg_restore 18, not 15).
- **Alternatives rejected:** keeping only the last 10 sessions of picks (violates the acceptance criterion after 90 days); a `db restore` wrapper (spec change, little value over `pg_restore`); installing `postgresql-client-17` in the image.
- **Consequences:** Each pick keeps about 10 sessions x 78 bars for its symbol forever (a few hundred KB per year of picks). Retention joins `recommendations` and `bars_intraday` through a temporary table inside one transaction.
- **Status:** Accepted pending owner confirmation.


### ADR-106: Pi extension packages and API shape (S7-T03)
- **Context:** BUILD_PROMPT S7-T03 asks for an extension "built on `pi-agent-core`" and says to verify the package name and API at implementation time. Verified on 2026-12-01 with `npm view` and by reading the installed `.d.ts` files and docs.
- **Decision:**
  - The unscoped npm package `pi-agent-core` (0.0.1) is a name-reservation placeholder ("Placeholder package name reservation for pi-agent-core"); it is not used. The real packages are `@earendil-works/pi-agent-core` 1.7.0 (MIT; `AgentToolResult`, `AgentToolUpdateCallback`), `@earendil-works/pi-coding-agent` 1.7.0 (MIT; `ExtensionAPI`, `ToolDefinition`, `registerTool`, `registerCommand`, `sendMessage`), `@earendil-works/pi-ai` 1.7.0 (MIT), and TypeBox as the package `typebox` 1.x (installed 1.4.7), not `@sinclair/typebox`.
  - Extension shape (docs/extensions.md and docs/packages.md of pi-coding-agent 1.7.0): `export default function (pi: ExtensionAPI)`; `pi.registerTool({name, label, description, parameters, execute(toolCallId, params, signal, onUpdate, ctx)})` where `onUpdate` receives partial `{content, details}` results; `pi.registerCommand(name, {description, getArgumentCompletions, handler(args, ctx)})`. The package declares `"pi": {"extensions": ["./dist/index.js"]}` and the `pi-package` keyword; users run `pi install npm:@stokeai-supertrends/pi-extension`.
  - Pi bundles its core packages, so `@earendil-works/pi-agent-core`, `@earendil-works/pi-coding-agent`, and `typebox` are `peerDependencies` (`*`) and also dev dependencies for types and tests. The extension has no runtime dependencies of its own and imports only types from the Pi packages. String enums are plain JSON Schema (`Type.Unsafe` with `enum`), the same wire shape as `StringEnum` in `pi-ai`, so `pi-ai` is not imported.
  - The extension calls the HTTP API (`SUPERTRENDS_API_URL`, default `http://127.0.0.1:8080`; `SUPERTRENDS_API_TOKEN`). The token is sent only on writes (`POST /runs`, watchlist add and remove), is never logged, and never appears in errors. Tool errors are thrown with the RFC 9457 `title: detail`. `supertrends_run` converts a 409 `run-in-progress` problem into an `already_running` result and a 200 `market_closed` body into a result, and otherwise polls `GET /runs/{id}` every 2 s, emitting each state change through `onUpdate`. `supertrends_rank` pages the 200-row API limit to reach `top` (up to 300).
  - The slash command is a single `/supertrends today | analyze <ticker> | rank [top]`; output is sent with `pi.sendMessage` and ends with the API's disclaimer.
  - `integrations/pi/package-lock.json` is added to the dependency-license check (`scripts/gen-third-party-licenses.sh`); the four BlueOak-1.0.0 dev-only packages in the Pi tree (`glob`, `graceful-fs`, `minipass`, `path-scurry`) join the reviewed dev exceptions.
- **Alternatives rejected:** the placeholder `pi-agent-core`; a custom agent loop on `pi-agent-core` `Agent` (the coding-agent extension API is what Pi users load); bundling the Pi packages (Pi forbids it); importing `StringEnum` from `pi-ai` (an extra runtime peer for one line of schema).
- **Consequences:** The Pi packages moved from the `@mariozechner` scope to `@earendil-works` (verified on npm 2026-12-01, S9-T01; the old scope has no patched release for the npm audit advisories, GD-033). `integrations/pi/package.json` pins `cross-spawn` and `minimatch` through `overrides` so `npm audit --audit-level=high` is clean, and CI runs that audit on the package. The Pi packages change often; the versions above are the verified ones, and the type check and unit tests fail on a breaking change in `ToolDefinition` or `ExtensionAPI` when the dev dependencies are bumped. The tool schemas mirror ARCHITECTURE 6.3 by hand until the MCP server (S7-T01) can export them.
- **Status:** Accepted.

### ADR-107: The CLI and MCP reach the API through one HTTP-shaped client; `GET /status` from stored facts (S7-T01)
- **Context:** 6.2 says local mode "calls the service functions directly" and that `--json` validates against the API response schemas, and the S7 checklist requires `today --json` to match the API. The MCP tools (6.3) need the same payloads. Rebuilding each response from service calls in the CLI would duplicate the routes' assembly (picks, nearest miss, ribbon, disclaimer) and drift. `GET /api/v1/status` was specified (6.1) but not built, and the CLI `status`, MCP `supertrends_status` and the Pi extension all read it.
- **Decision:**
  - `supertrends.cli.client` returns an HTTP client for the mode. Local mode runs `create_app(settings)` in process with Starlette's `TestClient` (base URL `http://localhost`, which the Host allowlist accepts; logs to stderr; `raise_server_exceptions=False` so failures come back as problem details) and sends the configured `SUPERTRENDS_API_TOKEN`. Remote mode uses `httpx.Client` on `--api-url` and sends the bearer token from the environment when set. Read commands print the response body unchanged for `--json`.
  - One mapping from status and problem slug to exit code (`exit_code_for`, 6.2).
  - `watchlist`, `run daily` and the other write commands keep their direct local paths (no change in behavior) and gain remote branches in `supertrends.cli.remote`; remote `run daily` polls `GET /runs/{id}` every 2 s.
  - `GET /api/v1/status` is assembled by a pure `build_status(facts, settings, config, now)` from `PgStore.status_facts()` (latest run, active run, max daily bar date, last status and last 2xx time per provider in `provider_calls`). No live vendor or LLM probe, so no 60 s cache and no `unreachable` value yet (6.1 as built).
  - Dependency: `mcp>=2.3` (MCP Python SDK 2.3.0, PyPI, checked 2026-12-01) for S7-T02, which depends on `httpx2`; Starlette's `TestClient` is `httpx2`-based, so the client module types against a small protocol and treats both libraries' transport errors as `unreachable`.
- **Alternatives rejected:** CLI-side reassembly from service functions (duplicate logic, schema drift); always requiring a running server for the CLI (breaks local use and tests); live provider probes in `/status` (slow, spends vendor quota, needs secrets on every call).
- **Consequences:** Local read commands import FastAPI at call time (start-up of about 1 s); `--help` and the local-only commands stay lazy. The in-process app opens its own engine per command and disposes it. `capabilities` in `/status` is null until providers report them.
- **Status:** Accepted.

### ADR-108: MCP on the SDK's low-level server, stateless Streamable HTTP per request, schemas from response models (S7-T02)
- **Context:** 6.3 asks for seven tools with strict 2020-12 schemas over stdio and Streamable HTTP at `/mcp`, with results equal to the API. The MCP Python SDK 2.3.0 (PyPI, checked 2026-12-01) offers the high-level `MCPServer` (schemas inferred from Python signatures) and the low-level `mcp.server.lowlevel.Server` (handlers `on_list_tools`, `on_call_tool`, explicit `Tool` objects). Its `StreamableHTTPSessionManager` needs `run()` entered once per instance, normally from the app lifespan. The CLI's in-process `TestClient` and the unit tests do not run the lifespan.
- **Decision:**
  - Use the low-level `Server` with hand-written input schemas and output schemas generated from the API's pydantic response models (`strict()` adds `additionalProperties: false`, and `disclaimer` becomes a `const`), so schemas and payloads cannot drift.
  - Validate inputs with `jsonschema>=4.26` (4.26.0, checked 2026-12-01; now a runtime dependency, with `types-jsonschema` for mypy) and run the synchronous executor in a worker thread (`anyio.to_thread`).
  - HTTP: an ASGI route `/mcp` on the FastAPI app checks the bearer token with `hmac.compare_digest` (as `require_write_token`), then serves the POST with a new `StreamableHTTPSessionManager(stateless=True, json_response=True)` inside its own `run()`. No lifespan dependency, and no session state to share between replicas. Tools call the same app through one in-process `TestClient` per app.
  - stdio: `supertrends mcp` opens one client for the session (in process, or `--api-url` remote) and logs to stderr.
- **Alternatives rejected:** `MCPServer` decorators (schemas follow Python signatures, not the API models, and extras cannot be forbidden at every level); one stateful manager started in the lifespan (breaks in-process use and needs sticky sessions); calling service functions from tools (duplicates route assembly, see ADR-107).
- **Consequences:** Each MCP POST builds a small task group (cheap next to the database reads). Internal tool calls go through the observability middleware a second time, so each tool call logs two request lines with distinct request IDs. Write tools called over `/mcp` share one write rate-limit bucket (the in-process client address), not one per remote caller. Server-to-client requests (sampling, elicitation) are not available over HTTP, and no tool needs them.
- **Status:** Accepted.

### ADR-109: Harness configs for Goose, OpenCode, and Claude Code, validated by starting each stdio command (S7-T04)
- **Context:** S7-T04 ships config snippets for three agent harnesses and asks that each be validated by a script that starts the stdio server with that config's command line and lists the tools. Formats checked 2026-12-01: OpenCode at https://opencode.ai/docs/mcp-servers/ (`mcp.servers.<name>` with `type: local` and a `command` array plus `environment`, or `type: remote` with `url`, `headers`, `oauth`, `disabled`, and `{env:NAME}` substitution); Claude Code at https://code.claude.com/docs/en/mcp (`.mcp.json` `mcpServers.<name>` with `command`, `args`, `env`, or `type: http` with `url` and `headers`, and `${VAR}` / `${VAR:-default}` expansion); Goose from the `block/goose` repository docs (`documentation/docs/getting-started/using-extensions.md`) and source (`crates/oi-kit-agent/src/extension.rs`), because the docs site returned 404: `extensions.<key>` with `type: stdio`, `cmd`, `args`, `envs`, `enabled`, `timeout`, or `type: streamable_http` with `uri` and `headers`.
- **Decision:**
  - `integrations/goose/toolkit.yaml`, `integrations/opencode/opencode.json`, and `integrations/claude-code/mcp.json` each hold a local stdio entry (`supertrends mcp`) and an HTTP entry to `/mcp` with the token from an environment placeholder. Each README embeds its file verbatim.
  - `scripts/validate_harness_configs.py` (`make harness-validate`, and the unit test `tests/unit/test_harness_configs.py`) parses each file with that harness's field names, starts every stdio entry with its own command and environment through the MCP SDK client, and requires exactly the seven tools. HTTP entries must end in `/mcp` and use a `SUPERTRENDS_API_TOKEN` placeholder, never a literal token. A README whose snippet drifts from its file fails.
- **Alternatives rejected:** running the harnesses themselves in CI (three extra toolchains, and the configs are the contract under test); checking only that the files parse (would not prove the command line starts the server).
- **Consequences:** A format change in a harness needs the parser in the script updated with the file. Goose expands environment variables in some fields only; the Goose README says to paste the token when headers are not expanded.
- **Status:** Accepted.

### ADR-110: Harness smoke runs on the demo stack over HTTP and stdio (S7-T05)
- **Context:** S7-T05 asks for a CI job `harness-smoke-tests` on `staging` and release tags that starts the API with the fixture provider, runs an MCP client through all read tools, and asserts shape.
- **Decision:**
  - `.github/workflows/harness-smoke.yml` (push to `staging`, tags `v*`, and manual dispatch) runs `make demo` (the built image on the fixture provider with 60 seeded trading days), then `make harness-smoke` and `make harness-validate`.
  - `scripts/harness_smoke.py` connects twice: Streamable HTTP to `/mcp` with the bearer token (MCP SDK `streamable_http_client` with an `httpx2` client that carries the header), and stdio through `supertrends --api-url <url> mcp`. Each time it requires exactly the seven tools and calls `supertrends_recommend`, `supertrends_rank` (top 5), `supertrends_analyze` on the top-ranked ticker, `supertrends_watchlist` (`list`), `supertrends_status`, and `supertrends_track_record`. A result passes when it is not an error, its structured content validates against the tool's listed output schema, its text item holds the same JSON, and every `disclaimer` in it is the product one. Write tools are not called.
- **Alternatives rejected:** `make up` with an e2e-style run first (the demo already publishes runs and needs no token setup); HTTP only (the stdio path is what agent harnesses start).
- **Consequences:** The job needs a Docker build (about the cost of the `demo` job). Its result appears only after a push to `staging` or a tag, so the S7-T05 acceptance (`job green on staging`) waits for the owner's promotion.
- **Status:** Accepted.

### ADR-111: Chart values schema, cross-field checks, and the scoring override (S8-T01)
- **Context:** The chart must reject bad values at render time: unknown keys, secret literals, a bad cron, an invalid image digest, and a scoring override whose factor weights do not total 100. JSON Schema cannot sum map values.
- **Decision:**
  - `values.schema.json` (draft 7) closes every object with `additionalProperties: false` and types every key. Any key whose name contains password, passwd, token, apiKey, api_key, privateKey, or credential (any letter case) must be the empty string, in free-form maps too (`scoring.config`, probes, affinity). Label and annotation maps reject such key names. `dailyRun.schedule` must match a five-field cron expression or an `@` macro. `image.digest` matches `^(sha256:[a-f0-9]{64})?$`.
  - `scoring.config` is a complete scoring document in the shape of `config/scoring.yaml`, rendered to the ConfigMap `<release>-scoring` and mounted at `/etc/supertrends/scoring.yaml` in the API, worker, daily-run CronJob, and seed Job through `SUPERTRENDS_SCORING_CONFIG`, the variable the CLI and API already read. The weights live in its top-level `weights` map.
  - `templates/validate.yaml` calls the helper `st.validate`, which `fail`s with a message starting `stokeai-supertrends:` when the weights do not sum to 100 (the tolerance of `Weights._sum_to_100`), the bundled and external database are both on, External Secrets lacks a store or key, the ingress has no host, `minReplicas` exceeds `maxReplicas`, or `seed.enabled` is used with a vendor provider. The application still validates the full document at start.
  - `externalsecret.yaml` is a `pre-install` hook so the Secret exists before the migration hook on first install.
  - `make helm-lint` pipes every profile through `kubeconform -strict -summary` with the datree CRDs-catalog as a second schema location and `-ignore-missing-schemas`, renders every profile with an `image.digest`, and runs six schema negative cases. CI installs kubeconform v0.8.0 with a sha256 check (versions and checksum verified against the upstream release on 2026-12-01).
- **Alternatives rejected:** Validating weights only in the application (a bad override would install and then crash the pods); one schema regex per secret key name without a free-form walk (nested keys escape it); a `lookup` of the Secret (breaks `helm template`).
- **Consequences:** A weight change in an override needs the whole document, which is verbose but lets the application's own validation own every other rule. `helm-uninstall` leaves the bundled Postgres PVC until the namespace or kind cluster is deleted.
- **Status:** Accepted.

### ADR-112: The in-chart LLM mock is deferred (S8-T01)
- **Context:** Section 10.6 lists `llmMock.enabled`, `deployment-llm-mock.yaml`, and `service-llm-mock.yaml` for the kind profile. The codebase has no OpenAI-compatible mock server, and the narrative layer already falls back to templates when no gateway answers. Writing a server only for the chart would add code that is not under test elsewhere.
- **Decision:** The chart does not ship `llmMock` values or templates. `values-kind.yaml` uses `llm.narrativeProvider: template`. The NetworkPolicy keeps an LLM egress allowance (`networkPolicy.llmEgress`, `llmEgressPorts`) for a real gateway. A mock can be added later as its own task (an `supertrends-llm-mock` entry point plus the two templates) without changing the values schema contract. The kind profile also enables `seed.enabled`, so the first read after install has a published run.
- **Alternatives rejected:** A stub container with a shell or Python one-liner server (untested, runs as an unreviewed script in the image); a third-party mock image (adds an unpinned dependency).
- **Consequences:** The kind loop does not exercise the openai_compatible narrative path. That path is covered by the narrative unit tests and the Stoke deployment.
- **Status:** Accepted.

### ADR-113: Image publishing, scan gates and signing (S8-T03)
- **Context:** S8-T03 publishes the image to GHCR for every `staging` push and release tag, with a scan gate and a signature a consumer can verify.
- **Decision:**
  - `.github/workflows/release-images.yml` runs on push to `staging` (tag `sha-<7 char sha>`), tags `v*` (tags `<VERSION>` and the sha tag; the git tag must equal `v<VERSION>`), and manual dispatch (which only publishes from `staging` or a `v*` tag). Never `latest`. One job has `contents: read`, `packages: write` and `id-token: write`, and nothing wider. Concurrency is per ref and does not cancel a running publish.
  - Trivy runs twice. Gate 1 scans a local amd64 build before anything is pushed, so a finding leaves no package. Gate 2 scans the pushed digest for linux/amd64 and linux/arm64, because arm64 packages can differ. Cosign signs only after both pass, so a digest in the registry without a signature is never one that was accepted.
  - `make image-scan IMAGE_REF=<ref>` runs `trivy image --scanners vuln --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1`. `--ignore-unfixed` skips findings with no fixed version, since the build cannot act on them; fixed HIGH and CRITICAL findings fail. There is no ignore file.
  - The push uses `sbom: true` and `provenance: mode=max`. Cosign signs `ghcr.io/mohnishbasha/stokeai-supertrends@<digest>` keyless. The digest is a job output (`digest`) and in the job summary.
  - `make image-push` is the local equivalent (buildx push, then `cosign sign` by digest from `--metadata-file`). `make image-verify IMAGE_REF=<ref>` runs `cosign verify` with `--certificate-identity-regexp '^https://github.com/mohnishbasha/stokeai-trading-supertrends/.github/workflows/<SIGNER_WORKFLOW>@.*$'` and issuer `https://token.actions.githubusercontent.com`; `SIGNER_WORKFLOW` is `release-images.yml` by default and `release-chart.yml` for the chart.
  - TS-DEP-026: `tests/fixtures/seeded-cve/Dockerfile` pins `alpine:3.10` by digest (fixed CRITICAL CVE-2021-36159 in apk-tools). Workflow `seeded-cve-check.yml` builds it and requires `make image-scan` to fail and name a CVE. Run locally on 2026-12-01 with Trivy: exit 1, 1 CRITICAL.
  - Action versions and SHAs were checked against the GitHub API on 2026-12-01.
- **Alternatives rejected:** scanning only after push (leaves a vulnerable package in the registry); scanning only before push (misses arm64 differences); failing on unfixed findings (blocks releases with no possible fix); a `latest` tag (deployments use digests).
- **Consequences:** Two scans cost a few minutes. A new base image CVE with a fix blocks the next publish until the digest in the Dockerfile is refreshed. Signature verification (TS-DEP-027) needs a published artifact and stays manual.
- **Status:** Accepted.

### ADR-114: Chart publishing and version scheme (S8-T03)
- **Context:** Flux and the staging install consume the chart from `oci://ghcr.io/mohnishbasha/charts`. They need a version rule they can match.
- **Decision:**
  - `.github/workflows/release-chart.yml` has the same triggers as the image workflow and the same permissions. It runs `make helm-lint`, `make helm-package`, `make helm-push`, reads the digest from the `helm push` output, and signs `ghcr.io/mohnishbasha/charts/stokeai-supertrends@<digest>` with cosign keyless.
  - Version scheme: on `staging` the chart version is `<VERSION>-sha-<7 char sha>` and appVersion is `sha-<7 char sha>` (a SemVer pre-release, so it sorts below `<VERSION>`). On tag `v<VERSION>` both are `<VERSION>`. The `Chart.yaml` version is a development placeholder; the workflow overrides it with `helm package --version` and `--app-version` through `CHART_VERSION` and `APP_VERSION`.
  - Packages go to `dist/`. `make helm-push` logs to `dist/helm-push.log`.
- **Alternatives rejected:** a moving `staging` chart tag (not immutable); committing the version into `Chart.yaml` per merge (noise and merge conflicts).
- **Consequences:** The sha chart version contains the commit that was built, so a Flux semver range on `>=<VERSION>-0` selects staging builds. The chart's default image tag is overridden by appVersion or by digest in the Flux values.
- **Status:** Accepted.

### ADR-115: Flux manifests, overlays and validation (S8-T04)
- **Context:** Stoke deploys through Flux (ADR-012). S8-T04 ships `deploy/flux/` that the Stoke GitOps repository references or copies. CI must hold no cluster credentials, and the chart values schema allows only known keys.
- **Decision:**
  - API versions checked 2026-12-01 against flux2 v2.10.1: `source.toolkit.fluxcd.io/v1` (OCIRepository) and `helm.toolkit.fluxcd.io/v2` (HelmRelease). The Stoke Flux version stays unknown until owner checklist item 4; the README says to confirm the cluster serves both.
  - Base holds Namespace, OCIRepository with cosign keyless `verify` (issuer `^https://token.actions.githubusercontent.com$`, subject regex of `release-chart.yml` in this repository) and a HelmRelease with `chartRef`, install remediation retries, upgrade remediation `strategy: rollback`, `test.enable`, `rollback.cleanupOnFail`, and Stoke-profile values inline. A `chartRef` cannot select a values file in the chart, so the values are copied from `values-stoke.yaml` and use only schema keys.
  - Stage pins one exact `sha-` chart tag (placeholder `REPLACE_WITH_SHA_CHART_VERSION`) because `<VERSION>-sha-<7>` prereleases compare by the sha text, not by time, so a semver range cannot pick the newest. Prod pins an exact released semver and the image by digest. Promotion is a pull request.
  - No Secret is in git. The base expects owner-created `supertrends-secrets` and `supertrends-postgres`. An optional kustomize Component `components/external-secrets` renders two ExternalSecrets with placeholder store and remote keys. SOPS is described in the README only.
  - `make flux-validate` runs `scripts/flux-validate.sh`: `kustomize build` for both overlays and the component into `kubeconform -strict -summary` with the Kubernetes schemas and a commit-pinned datreeio CRDs-catalog (checked 2026-12-01). `.github/workflows/flux-validate.yml` runs it on pull requests that touch `deploy/flux/**` and on pushes to `develop` and `staging`, with kustomize 5.8.3 and kubeconform 0.8.0 installed by version and SHA-256.
  - The `unit-tests` job does not install kustomize. The manifest tests skip there (as `test_chart.py` skips without helm) and run in `flux-validate.yml`, where kustomize is pinned. This keeps one pinned install and avoids a network-dependent schema test in `unit-tests`.
- **Alternatives rejected:** `valuesFrom` a ConfigMap (more moving parts, drifts from the chart); a semver range for stage (picks the wrong sha); installing kustomize in `unit-tests` (second pinned copy to maintain).
- **Consequences:** Updating Flux or the chart values keys means updating the base values and the catalog commit. The datreeio catalog is third party, pinned by commit.
- **Status:** Accepted.

### ADR-116: Stoke profile and inventory handling (S8-T02)
- **Context:** The owner has not yet run `scripts/stoke-inventory.sh` (owner checklist item 4), so no cluster value is known. The repository is public, so the profile must hold no cluster identifiers.
- **Decision:**
  - `values-stoke.yaml` carries only generic settings: arm64 `nodeSelector`, small requests and limits for a shared node, CPU only, ServiceMonitor, PrometheusRule and dashboard on, NetworkPolicy on, ingress off (the host comes from the GitOps patch), bundled Postgres with an empty `storageClass` (cluster default). Cluster-specific values are `REPLACE_FROM_STOKE_INVENTORY` placeholders: LLM base URL and model, and the namespace selectors for ingress, metrics and LLM egress. The previous draft named a monitoring namespace; it is now a placeholder.
  - `private/stoke-values.yaml` (git-ignored) is the owner's patch template with one `REPLACE_` key per cluster-specific value and a comment naming the inventory row that resolves it; `private/README.md` describes the copy step into the GitOps repository. All keys stay unresolved until the inventory runs. Each is an owner checklist entry.
  - `scripts/stoke-inventory.sh` now ends its output with a "Where each row goes" list mapping each row to values keys. It stays read-only and keeps the 10-row table.
  - Classification from the expected table, to be confirmed by the inventory: REUSE for Kubernetes, Flux, the LLM gateway, kube-prometheus-stack, storage class, ingress or tailnet, secret management when present, and NetworkPolicy enforcement when enforced. NOT NEEDED for the Postgres operator and GPU Operator or KubeRay. No INSTALL item is planned, so no INSTALL ADR is needed. If the inventory reports INSTALL for a row, a new ADR must justify it.
  - Images in the Stoke render: the app image is built for `linux/amd64` and `linux/arm64` (Makefile `PLATFORMS`, `ci.yml` build step; the signed release workflow is S8-T03). The pinned Postgres digest is a manifest list. `docker buildx imagetools inspect postgres@sha256:40865bc8...b536` on 2026-12-01 listed `linux/386`, `linux/amd64`, `linux/arm/v7`, `linux/arm64/v8`, `linux/ppc64le`. TS-DEP-014 asserts the rendered image set equals these two references.
- **Consequences:** TS-DEP-190 to TS-DEP-194 cover the profile. The overlay test fills placeholders with dummies, so a schema regression in the overlay values fails CI before the owner patches them.
- **Status:** Accepted.

### ADR-117: Upgrade, rollback, and air-gap tests on kind (S8-T06)
- **Context:** No chart is published to GHCR yet, so "the previous chart version" cannot be pulled. The self-host profile needs an air-gap procedure that is exercised, not only written.
- **Decision:**
  - The previous version is the chart and image built from a git ref: the latest `sprint-*-complete` tag reachable from HEAD, or `PREV_REF`. `scripts/upgrade-rollback-test.sh` exports it with `git archive` into a temp directory (no change to the repo or its worktree list), builds the image as `prev-<sha>`, loads it into kind, installs the previous chart with its own kind profile, runs the smoke suite, upgrades to the current chart and image, checks that the migrate pre-upgrade hook Job reported Completed (the Job is deleted on success, its event stays) and records the alembic head, runs smoke, runs `helm rollback` to the previous revision, checks the old image is back and the schema head did not change, and runs smoke again. It refuses any context that is not `kind-*`. After v1.0.0 the job can switch to the OCI chart at the previous release.
  - Rolling back to a chart that has no ServiceAccount (the sprint-7 chart) fails with a plain merge: the Deployments keep `serviceAccountName`, Helm deletes the ServiceAccount, and the worker pods are refused. The script detects that the previous chart renders no ServiceAccount and uses `helm rollback --force-replace --server-side=false` for that bridge only (Helm 4 refuses force replace with server-side apply). Once both charts carry a ServiceAccount the rollback is a plain one, as Flux does it.
  - Air gap: `scripts/airgap-install-test.sh` creates its own cluster from `deploy/kind/cluster-airgap.yaml` (adds the containerd `certs.d` config path), starts `registry:2@sha256:a3d8aaa6...` (index digest checked 2026-12-01) on the kind network, and writes `certs.d/<registry>:5000/hosts.toml` on each node for plain HTTP. The app image is pushed with `docker push`, because it exists only in the local daemon. Postgres is copied with `oras copy` for the node platform only (the multi-platform index is several GB from Docker Hub; a first attempt at the full index ran over 40 minutes and was abandoned). The platform manifest has its own digest, so the install sets `postgres.image.digest` to it and the pin stays a digest. The chart goes up with `helm push --plain-http` and installs from `oci://localhost:<port>/charts` with `global.imageRegistry=<container name>:5000`. The test asserts every init and app container image starts with that registry, that no Pulling event names another registry, then runs `helm test` and the smoke suite. The nodes never get `kind load`.
  - CI: `kind-upgrade.yml`, jobs `upgrade-rollback` (checkout with `fetch-depth: 0`) and `airgap` (oras 1.4.0 with a SHA-256 check; setup-oras was not used so the tool path matches the other jobs). Actions use the same pinned SHAs as `ci.yml` (verified 2026-12-01).
- **Alternatives rejected:** `git worktree add` for the previous ref (writes to the repo's git metadata); skopeo (not installed on the dev machine, and oras is already in the toolchain); copying the full Postgres index (too slow, GB per run); `kind load` for the air-gap images (would not prove the registry path).
  - Readiness on rollback (ADR-133): the rolled-back pods must become Ready on the newer schema, so `/readyz` accepts a revision unknown to the older build. A previous ref built before ADR-133 cannot, and the script then asserts a safe stalled rollback instead.
- **Consequences:** Between sprint-7-complete and this commit no migration file differs, so the hook runs with nothing to apply and the alembic head is the same (`0002`); the test asserts the hook and the head, and begins to cover a real schema change when one lands. Local run on kind v0.30 (node v1.34.0, arm64): `make helm-upgrade-test` passed (smoke 12 passed 1 skipped on sprint-7-complete, 13 passed after upgrade, 13 passed after rollback; head 0002 throughout); `make airgap-test` passed in 3 minutes (helm test both suites Succeeded, pod images `supertrends-registry:5000/...` only, smoke 13 passed). The `--force-replace` bridge can go once the previous ref has a ServiceAccount.
- **Status:** Accepted.

### ADR-118: Stoke staging deploy without cluster access (S8-T05)
- **Context:** S8-T05 asks for the `supertrends-stage` overlay as a pull request to the Stoke GitOps repository, then health, `helm test`, smoke, a fixture run, a real-provider run, and a rollback drill on Stoke. The agent has no Stoke credentials and no access to the GitOps repository, and `scripts/stoke-inventory.sh` has not run (owner checklist item 4). No `staging` push has published a `sha-` chart yet, so the chart version and image digest are unknown.
- **Decision:**
  - `scripts/stoke_gitops_bundle.py` (`make stokeai-gitops-bundle CHART_VERSION= IMAGE_DIGEST= [PROVIDER=fixture|massive]`) writes a self-contained Kustomize directory to git-ignored `private/gitops/supertrends-stage/`: a copy of `deploy/flux/base`, a Kustomization with namespace `supertrends-stage`, a HelmRelease patch holding the `common` and `stage` sections of `private/stoke-values.yaml` (stage wins), the image digest and the provider, and an OCIRepository patch pinning the exact `sha-` chart. It refuses a release version, a malformed digest, and any output path inside the repository outside `private/`. It lists unresolved `REPLACE_` placeholders by name only (values are never printed), and `--strict` fails while any is left. It runs `kustomize build` on the output when kustomize is installed. The owner copies the directory into the GitOps repository and opens the pull request; that pull request is the S8-T05 pull request.
  - The first deploy uses `PROVIDER=fixture` (the image carries the fixture data), so health, `helm test`, smoke and a run can pass before the provider key exists. Re-running the bundle with `PROVIDER=massive` after the owner creates the API key Secret is the real-provider step.
  - `scripts/stoke-stage-verify.sh` (`make stokeai-stage-verify KUBE_CONTEXT= STAGE_URL= [ROLLBACK=1] [RUN=0]`) runs on the owner's machine: `flux reconcile` and waits for the HelmRelease and API Deployment, `helm test`, the smoke suite, `supertrends run daily` in remote mode for the last completed session, and, only with `ROLLBACK=1`, `flux suspend`, `helm rollback` to the previous revision, smoke, `flux resume` (resume runs even when the rollback or smoke fails; the drill needs two revisions). It refuses a missing context or URL and the production namespace, names the context on every `kubectl` and `helm` call, reads the write token from the `<release>-credentials` Secret into the environment only, and appends PASS or FAIL per step to `private/stoke-stage-record.md`.
- **Alternatives rejected:** committing a filled `supertrends-stage` overlay (cluster values in a public repository); a semver range for stage (ADR-115); making the rollback drill part of every verification (it changes the live release, so it is opt-in).
- **Consequences:** TS-DEP-200 to 214 cover the bundle and the verification script with stub `kubectl`, `helm`, `flux` and `uv`. TS-DEP-030 stays manual until the owner runs the steps in owner checklist item 7; the Sprint 8 checklist item for staging on Stoke is met only as "blocked on recorded owner actions".
- **Status:** Accepted.

### ADR-119: Performance NFRs measured in CI and locally; the Stoke measurement is owner-blocked (S9-T03)
- **Context:** NFR-001, NFR-003, NFR-004 and NFR-010 name the Stoke cluster or a 200 ticker, one year dataset. The agent has no route to Stoke (owner checklist items 4, 5, 7, 38), and CI has neither the cluster nor the real provider. S9-T03 must show each NFR met, or explain the gap and the plan. The backtest budget (TS-BKT-010, 180 s) had also been exceeded on shared runners (185 to 238 s).
- **Decision:**
  - Every NFR has a test that runs without Stoke, results and method in `docs/PERFORMANCE.md`. NFR-001 compute: TS-OPS-021 (about 3 s for 200 tickers x 3 years, budget 60 s). NFR-001 run: TS-OPS-028 local half, a 200 symbol fixture run on real Postgres in a subprocess (budget 600 s). NFR-003: TS-UI-039 Playwright test in the CI e2e job (budget 1.5 s). NFR-004: TS-API-029, 200 tickers x 252 published runs, p95 of 11 read endpoints in process (budget 200 ms). NFR-010: TS-OPS-027, peak RSS of the API probe (512 MiB) and of the run process (1.5 GiB). The integration perf tests run only with `SUPERTRENDS_IT_DATABASE_URL` and skip under coverage tracing, so they measure untraced time. They are plain `pytest` tests with the existing `integration` marker; no new marker was registered.
  - Regressions fixed rather than budgets moved: the track-record read (517 ms to 83 ms quiet) and the backtest replay (CPU 90.5 s to 58.3 s, output unchanged). The 180 s budget stays.
  - The Stoke half is owner-blocked. The owner runs `make stokeai-perf-verify KUBE_CONTEXT=<ctx> STAGE_URL=<url>` (`scripts/stoke-perf-verify.sh`, after `make stokeai-stage-verify` and a 200 symbol load) and copies the numbers into `docs/PERFORMANCE.md`. Thresholds: each read endpoint p95 at or under 200 ms over the stage URL (network included, so stricter than in process); a remote `supertrends run daily` at or under 600 s; highest sampled API pod at or under 512 Mi; highest sampled run job pod at or under 1536 Mi. The script refuses the production namespace and a missing context or URL, passes the token through the environment, names the context on every `kubectl` call, and writes `private/stoke-perf-record.md`. Its wiring is tested with stub `kubectl` and `uv` (TS-OPS-752 to 755).
- **Alternatives rejected:** raising the 180 s backtest budget (hides the regression); a `perf` pytest marker (the repo registers only `integration`, and the tests already need the database URL); measuring NFR-003 with a headless browser at local load 53 (no usable number); scraping `container_memory_working_set_bytes` from the script (needs Prometheus access that varies by cluster; `kubectl top` is the lowest common denominator, and the doc says to cross-check).
- **Consequences:** NFR-001 (Stoke wall time), NFR-003 on the tailnet and NFR-010 on the cluster stay `pending owner (owner checklist #38)` until the owner runs the script; the in-repo numbers have wide margins (run 119 s under load against 600 s, API 177 MiB against 512). The NFR-004 margin on the paginated rankings endpoint is the thinnest (144 ms quiet, 218 ms once at load 53). TS-OPS-030 adds `run_state` structured log events (run_id, state) to the orchestrator.
- **Status:** Accepted. Date 2026-12-01.

### ADR-130: One ingest rule for index symbols; seed symbols that cannot be stored (GD-005, GD-013)
- **Context:** The PRD (FR-009) says VIX is ingested when the provider offers it and exposed as market-regime evidence, while section 4.1 said VIX-style index symbols are not ingested. `watchlist.symbols_to_ingest` already keeps resolved, active, non-crypto items (VIX included, `scored = false`) and adds SPY and QQQ, but `ingest.default_symbols` carried a second, stricter copy of the rule. Separately, a seed symbol that fails the `tickers` symbol-format CHECK (for example `000660`) was only reported in the seed result and left no trace in the database.
- **Decision:** The PRD wins (it is the product-behavior source). `ingest.default_symbols` delegates to `watchlist.symbols_to_ingest`; index symbols are ingested and never scored or ranked, crypto is neither. A seed symbol that fails the symbol-format CHECK is recorded in the new table `watchlist_seed_unresolved` (migration 0003) as `resolution = 'unresolved'`, `reason = 'invalid_symbol_format'`, with the detail text; it is excluded from ingest and scoring and is never replaced by a similar symbol.
- **Alternatives rejected:** Dropping index symbols from ingest (loses the VIX regime evidence, contradicts FR-009); storing the invalid symbol in `tickers` (violates the CHECK); keeping two ingest rules (they drift).
- **Consequences:** Section 4.1 and section 5 updated. `SeedResult.unresolved` now includes invalid-format symbols. PRD A-60. Tests TS-WL-600, TS-WL-601, TS-ING-075.
- **Status:** Accepted.

### ADR-131: Earnings dates come from the fundamentals provider only (GD-012)
- **Context:** `EarningsCalendar` rows feed `days_to_earnings`, which drives the event-risk rules (FR-116, FR-3xx). Massive's REST API offers no earnings-calendar endpoint (checked against the vendor documentation on 2026-12-01), the fixture provider generates dates, and no other earnings source is approved.
- **Decision:** Earnings dates are read through `FundamentalsProvider.earnings_dates` and nothing else. A provider that cannot supply them raises `CapabilityNotSupported`; ingest keeps the stored fundamentals quarters, writes no earnings rows, and `days_to_earnings` stays null, so no event-risk adjustment fires. No scraped or unapproved source is added. Fixture runs carry earnings dates; real-provider runs carry them only if a future fundamentals adapter supplies them.
- **Alternatives rejected:** Scraping a public earnings calendar (terms of service, reliability); guessing dates from the quarterly cadence (a wrong event-risk flag is worse than none).
- **Consequences:** PRD A-61 states the limit. Test TS-ING-610. Choosing a real earnings source is a later ADR.
- **Status:** Accepted.

### ADR-132: Shared vendor adapter runtime (GD-008)
- **Context:** The token bucket, response cache and `provider_calls` recording lived inside the Massive client; the alternate provider (Alpaca) had only retry and backoff, so a run could exceed its vendor rate limit.
- **Decision:** `data/providers/adapter_base.py` holds `AdapterRuntime` (`TokenBucket`, a cache keyed by endpoint and sorted non-secret params, and call recording). `MassiveClient` and `AlternateProvider` both subclass it; every HTTP attempt takes a token and is recorded, and a cache hit makes no HTTP call. Status probes bypass the cache.
- **Alternatives rejected:** A copy per adapter (drifts); an httpx transport wrapper (the cache and recording need the endpoint template, not the URL).
- **Consequences:** Section 7.7 updated. `SUPERTRENDS_PROVIDER_RATE_PER_MIN` applies to both vendors. Tests TS-ING-600 to TS-ING-604.
- **Status:** Accepted.

### ADR-133: Forward-compatible readiness and migrate; a safe rollback check for older refs (Sprint 9 release gates)
- **Context:** Migration 0003 (ADR-130) was the first schema change since the upgrade and rollback test began (ADR-117). The test installs sprint-8-complete (head 0002), upgrades to HEAD (0003), and runs `helm rollback`, which keeps the newer schema. The old `/readyz` returned 503 `migrations_behind` whenever the database revision differed from its own head, so the rolled-back pods never became Ready and `kind-upgrade / upgrade-rollback` failed on every pull request (`Pending termination: 1`). Section 5.4 promises expand and contract, so the old code can serve on the newer schema; readiness contradicted that. Reverting a release with `helm upgrade` (the GitOps revert path) would also run the older image's migrate hook, and alembic fails on a revision it does not know.
- **Decision:**
  - `db.classify_revision` compares the database revision with this build: `head` (equal to the bundled head), `behind` (none, or a revision id in the bundled graph below head), `ahead` (an exact id the bundled graph does not contain, meaning a newer release migrated further). `/readyz` is 200 for `head` and `ahead` (`"migrations": "ahead"`, warning log `schema_ahead` with both revisions), 503 `migrations_behind` for `behind`, 503 `database_unreachable` as before. `supertrends db migrate` to `head` on an `ahead` schema changes nothing, logs `schema_ahead`, and exits 0, so the older chart's migrate hook passes. No other code gates on the revision (worker and runs do not check it).
  - Releases built before this ADR (sprint-8-complete and older) keep the strict check and cannot change. `scripts/upgrade-rollback-test.sh` detects that from the previous tree (no `schema_ahead` in `src/supertrends/api/app.py`). When the previous ref is strict and the alembic head changed, it asserts the safe outcome instead of a full rollback: `helm rollback` without `--wait`, the Deployment template carries the old image, an old pod passes its startup probe (`/healthz`) and does not restart, its own `/readyz` is 503 `migrations_behind`, a current pod is still Ready (`maxUnavailable: 0`, so the rollout stalls with the current pods serving), smoke passes through the Service, and the schema head is unchanged. It prints a note naming this ADR. Otherwise the full readiness path runs as before. The current tree carries the marker, so once a release after this ADR becomes the previous ref the full path returns.
- **Alternatives rejected:** pinning the previous ref past sprint-8-complete (the tag is the published baseline; skipping it hides the real gap); a down migration on rollback (section 5.4 forbids downgrades in production); dropping the readiness migration check (a pod on a schema it does not know is behind would serve against missing tables); treating any non-head revision as ready (an image newer than the schema must wait for its migrate hook).
- **Consequences:** Rolling back from a release after this ADR to one after this ADR works end to end. Rolling back to sprint-8-complete or older across a migration leaves the rollout stalled with the newer pods serving; the operator rolls forward or reverts again. Tests TS-API-900 to 903, TS-ING-900 to 902, TS-DEP-901. The same change set logs cosign into GHCR in `release-chart.yml` before signing (`docker/login-action`, the pin used by `release-images.yml`; cosign reads the Docker credential config, not Helm's), TS-DEP-900.
- **Status:** Accepted. Date 2026-12-02.

### ADR-134: Spark staging on one node with Helm, served by every Stoke gateway (2026-12-07 to 2026-12-08)
- **Context:** The Stoke GitOps path (ADR-118) waits on owner items 4, 5, 7 and 38. The owner asked for staging on the Spark cluster now, through make targets. The tailnet entry point (100.122.161.14) spreads `*.openstoke.com` across the `stoke-gw` Gateways on bundle1-1, bundle2-1 and bundle3-1, and each cluster has its own Gateway and services; Cilium ClusterMesh links them.
- **Decision:**
  - `make stokeai-deploy-spark` (TS-DEP-967) installs the chart with Helm into `supertrends-stage` on one node (default `stoke-bundle1-1`): `values-stoke.yaml`, `deploy/spark/values.yaml`, and `deploy/spark/values-alpaca.yaml` unless `PROVIDER=fixture`. Market data comes from Alpaca with the paper key pair from OpenBao (TS-DEP-970, ADR-032 deployment note).
  - `make stokeai-deploy-routes` (TS-DEP-969, TS-DEP-971) applies the HTTPRoute and the Gateway NetworkPolicy on the home node, marks `svc/supertrends` as a shared global service, and on every other bundle applies a selector-less `shared: "false"` Service of the same name and the same HTTPRoute. Cilium sends that traffic to the home node's pods. This is the pattern the other single-node apps on the clusters already use.
- **Alternatives rejected:** pinning the host at the entry point (owner-only, outside the repository, and it breaks again when a bundle is added); running a replica on every bundle (three Postgres instances, three schedulers); forwarding to bundle1-1's Gateway address (a second TLS hop and a hard-coded cluster IP).
- **Consequences:** Removing staging means deleting the namespace on every bundle. The cross-cluster hop adds a little latency, well inside NFR-004. GitOps staging (ADR-118) and production (S9-T07) are unchanged.
- **Status:** Accepted.

### ADR-135: Production on one Spark node with Helm, from the signed release (2026-12-10)
- **Context:** v1.0.0 is published and signed (chart `1.0.0`, image index `sha256:d5c91041…20e8ae`). S9-T07 planned production through the Stoke GitOps repository (ADR-118), which still waits on owner items 4, 5, 7 and 38. The owner asked to use a make target for now, like Spark staging (ADR-134).
- **Decision:**
  - `make stokeai-deploy-prod CHART_VERSION=<x.y.z> CONFIRM_PRODUCTION=supertrends` runs `scripts/deploy-spark.sh` in release mode, in namespace `supertrends` on one node (default `stoke-bundle1-1`). In release mode the chart comes from `helm pull` of the published OCI chart, and the image is the digest of the release tag. Both pass `cosign verify` against the `release-images.yml` / `release-chart.yml` identity at `refs/tags/v<x.y.z>` before anything is installed. Production never takes a git ref or an unsigned artifact. The values are the staging stack (`values-stoke.yaml`, `deploy/spark/values.yaml`, `values-alpaca.yaml`) plus `deploy/spark/values-prod.yaml`, which sets the production host and a larger Postgres volume. Helm test and smoke run as on staging.
  - `make stokeai-deploy-prod-routes CONFIRM_PRODUCTION=supertrends` publishes `supertrends.openstoke.com` on every Stoke gateway with the ADR-134 pattern.
  - Without `CONFIRM_PRODUCTION=supertrends`, or with a version that is not a plain release (`x.y.z`), both scripts refuse the production namespace.
- **Alternatives rejected:** waiting for the GitOps path (owner-blocked, with no date); reusing staging's REF mode for production (a git ref is not the signed artifact the release published); a second cluster for production (no other cluster has the platform services).
- **Consequences:** Staging and production share bundle1-1, and each has its own Postgres. Promoting is `make stokeai-deploy-prod CHART_VERSION=<next>`, and rolling back is the same command with the previous version (the expand and contract rule, ADR-133, keeps that safe). When the GitOps path opens, `deploy/flux/overlays/prod` takes over and this target retires. Test TS-DEP-976.
- **Status:** Accepted.

### ADR-136: Opt-in Alpaca paper trading, Trades page, and risk guide (2026-12-10)
- **Context:** On 2026-12-10 the owner asked three things: make the Settings "API access" section clearly not about Alpaca, show the Alpaca setup, and track trades. The owner chose "paper orders, opt-in" over a read-only tracker. Super Trends had a hard boundary of no brokerage integration (PRD FR-918). The Alpaca market data provider (`alternate`, ADR-032) already reads bars from `data.alpaca.markets` with a paper account key, but never calls a trading host.
- **Vendor shapes verified 2026-12-10** against the official docs: `POST /v2/orders` with `order_class: "oto"` and `stop_loss.stop_price` (https://docs.alpaca.markets/reference/postorder); OTO and bracket rules: `time_in_force` must be `day` or `gtc`, advanced orders need whole shares, and the stop must be at least $0.01 from the base price (https://docs.alpaca.markets/docs/orders-at-alpaca); `GET /v2/orders/{id}?nested=true` and `GET /v2/orders:by_client_order_id` (https://docs.alpaca.markets/reference/getorderbyclientorderid); `DELETE /v2/orders/{id}` returns 204, or 422 when no longer cancelable; `GET /v2/positions` (https://docs.alpaca.markets/reference/getallopenpositions) and `GET /v2/account` (https://docs.alpaca.markets/us/reference/getaccount-1.md) return numbers as strings; GTC orders auto-cancel after 90 days; the paper host is `https://paper-api.alpaca.markets` (https://docs.alpaca.markets/docs/paper-trading, https://docs.alpaca.markets/us/llms.txt).
- **Decision:**
  - **Paper only, by construction.** `supertrends.trading.alpaca.PAPER_BASE_URL = "https://paper-api.alpaca.markets"` is a constant with no setting. The client is plain httpx through `AdapterRuntime` (no alpaca-py), `follow_redirects=False`, and an event hook that raises `LiveEndpointRefused` before any request to another host. Tests prove `api.alpaca.markets` and any other host are refused.
  - **Off by default.** Nothing is sent unless `SUPERTRENDS_TRADING_ENABLED=true` and a separate paper key pair (`SUPERTRENDS_ALPACA_TRADING_KEY_ID`, `SUPERTRENDS_ALPACA_TRADING_SECRET_KEY`, both `SecretStr`) is set. Keys come only from env or a Kubernetes Secret (Helm `trading.existingSecret`, loaded by app pods only while enabled). They never pass through the UI, the API, the database, or logs. Staging stays disabled.
  - **Orders come only from published picks.** `PaperTrader.on_published` runs as a post-publication step of the daily run, after outcome tracking and before retention. It reads `recommendations` rows and their deterministic evidence (`evidence.invalidation.level`) plus the latest daily bar (close, ATR14). It never reads narratives or any LLM output, and a test checks the trading package imports no narrative or LLM module. A trading failure is recorded as an event and never fails the run.
  - **Idempotent.** `client_order_id = st-{YYYYMMDD}-{SYMBOL}-{side}-{role}`, unique in `paper_orders` together with (trade date, symbol, side). Before submitting, the trader looks the id up at Alpaca and adopts an existing order. The API exposes it as `client_ref`.
  - **Entry.** One GTC OTO order: a limit buy at last close + `max_gap_atr` (1.5) × ATR14 (the gap guard) with a stop-loss leg at the catastrophic stop, invalidation − `catastrophic_stop_atr` (1.0) × ATR14. An entry still unfilled at the next run is cancelled. Sizing defaults to risk: floor(0.5 % of equity ÷ (entry − stop)), capped at 10 % of equity; `notional` sizing is the alternative. Caps: 10 open positions, 3 new buys per run, no pyramiding. Short entries are off (`allow_short: false`).
  - **Exits, checked each daily run after the close.** `invalidated` (a daily close through the Supertrend line, or a direction flip; market exit at the next open; intraday wicks do not count), `stop` (the OTO stop leg filled), `sell_signal` (a published sell pick on a held long), `time` (5 held sessions), `manual` (`supertrends trades close --all --yes`).
  - **Drawdown breaker.** Equity is recorded each run; a drop of more than 15 % from the peak since the last reset blocks new entries until `supertrends trades reset-breaker --yes`. Exits still run.
  - **Kill switch.** Turning trading off stops all new orders, exits, and cancels; positions are left alone until the owner runs the close command. Sync stays a read.
  - **Key from OpenBao on Spark (2026-12-12).** The chart value `trading.externalSecret` syncs the pair from a secret manager into `<release>-paper-trading` (an ExternalSecret like `providers.alternateSecret`, rendered only while trading is enabled). `make stokeai-deploy-spark TRADING=1` layers `deploy/spark/values-trading.yaml`, which reads `ALPACA_PAPER_API_KEY` and `ALPACA_PAPER_API_SECRET` from `stoke/applications/supertrends`. The owner chose to reuse the paper pair that feeds market data instead of a separate one: both are paper-only, and revoking the pair stops both. `TRADING_SECRET=<name>` still takes a separate, hand-made Secret.
  - **Approved choices and limits** (owner, 2026-12-10): trading rules live in settings and Helm `trading.*`, not in `config/scoring.yaml`, because they are paper account rules, not scoring rules, and must not change the scoring hash; the entry is GTC OTO and cancelled at the next run if unfilled (a day entry would make the stop leg a day order too); the time exit applies even when the ticker is still a buy; and **gaps fill at the open**, so a stop does not protect against an overnight gap.
  - **Storage.** Migration `0004_paper_trading` adds `paper_orders` (one row per paper trade, mutable status) and `paper_order_events` (append-only with `supertrends_reject_mutation()`). TS-SEC-014's "no account or position columns" rule is scoped to exclude these two tables, because the paper account's sizing and P&L are records of simulated trades, not the user's personal financial data (FR-918).
  - **Journal, active trades, and market hours (2026-12-12, S10-T05).** The owner asked for a journal of every executed trade, a page of active trades, exits included in each run's executions, and trading in market hours only. Both views are derived from `paper_orders` and `paper_order_events` (`trading/journal.py`); no migration. The daily run's exit step and the Active trades page call one pure function, `trading.rules.exit_reason` (time, then invalidated, then a sell signal from the latest published run), so the page shows exactly what the next run sends; TS-TRD-085 checks parity. Held positions are not injected into the published picks, which stay unsized and the same for every reader. Every order body carries `extended_hours: false` (a `Literal[False]` field, so `true` cannot be built). Alpaca docs checked 2026-12-12 (docs.alpaca.markets, "Create an order" and "Orders at Alpaca"): `extended_hours` defaults to false, true is allowed only for limit day or gtc orders, OTO and bracket orders need it false or omitted, and "orders not eligible for extended hours submitted after 4:00pm ET will be queued up for release the next trading day". The docs imply, without saying it outright, that GTC and stop legs execute only in regular hours; the journal therefore checks each fill and exit time against the XNYS session (`data.calendar.in_regular_hours`) and flags any outside it. Tests TS-TRD-081 to TS-TRD-090, TS-UI-940 to TS-UI-942.
  - **Optional stop raise (2026-12-12, S10-T06, FR-1526).** Off by default (`trading.trailStop`). The owner asked whether stops should be used on active trades; the decision is to keep the wide catastrophic stop at the broker and, when the option is on, ratchet it once per daily run to the Supertrend line beyond by `catastrophic_stop_atr` x ATR14 (`rules.raised_stop`: trend still the trade's way, at least one tick tighter, beyond the last close). A stop at the line itself was rejected: exits are close-based, and an intraday stop at the line would turn wicks into exits. Alpaca docs checked 2026-12-12 (docs.alpaca.markets, "Orders at Alpaca" and "Replace an order"): `PATCH /v2/orders/{order_id}` returns a new order with a new id, an order in `accepted`, `pending_new`, `pending_cancel` or `pending_replace` cannot be replaced, and "OTO: Like bracket orders, order replacement is not supported yet". So the run cancels the OTO stop leg, polls until Alpaca reports a final status (`AlpacaPaperClient.cancel_and_wait`, five polls), and sends a standalone GTC stop order (`type: stop`, `extended_hours: false`) with client id `st-{trade date}-{symbol}-{side}-stop-{run date}`; a retried run adopts it. If the old stop filled first, nothing is sent and sync closes the trade as `stop`. A refused new stop is resent at the previous level (`-restore`); if that also fails the order's `stop_alpaca_id` is cleared and an `error` event with reason `unprotected` is written. Each move is a `stop_submitted` event (`stop_price`, `previous_stop`, `reason`); `paper_orders.stop_price` keeps the planned stop, so risk and R multiple do not change. No migration (the event kind already existed). Live trading remains out of scope and is an owner-only future decision (OWNER_CHECKLIST item 61). Tests TS-TRD-091 to TS-TRD-098, TS-UI-943.
  - **Surfaces.** Read-only `GET /api/v1/trades`, `/trades/summary`, `/trading/status` (gate, breaker, rules, `key_configured`; never a key). CLI `supertrends trades list|status|sync|close --all --yes|reset-breaker --yes` (local only). No MCP tool: the tool count stays seven and agents never trade. UI: a Trades page after Track record; Settings renames its credential to "Super Trends API token" and adds an Alpaca section with no inputs; a risk guide `docs/RISK_AND_TRADING.md` is mirrored at `/guide/risk-and-trades` and linked as "How risk and paper trades work". The header nav link is labelled "Guide" with the accessible name "Guide: How risk and paper trades work": the visible text must start the accessible name (WCAG 2.5.3, axe `label-content-name-mismatch`).
  - **Ticker name and exchange (2026-12-12, S10-T07, FR-1527).** Display-only reference data. **Vendor shapes verified 2026-12-12:** Alpaca `GET /v2/assets/{symbol}` returns `name` and `exchange` (enum AMEX, ARCA, BATS, NYSE, NASDAQ, NYSEARCA, OTC, and others), 404 for an unknown symbol (https://docs.alpaca.markets/reference/get-v2-assets-symbol_or_asset_id); the Massive ticker overview returns `results.name` and `results.primary_exchange` as an ISO MIC such as XNAS (https://massive.com/docs/rest/stocks/tickers/ticker-overview). `supertrends.data.identity.exchange_label` maps both to one label. After ingest the run calls `fill_identity` with the Alpaca source (`AlpacaIdentity`, paper host, read only) when a paper key is configured: only tickers with an empty name or exchange, at most 200 per run, never overwriting, errors logged as `identity_fill_failed` and skipped. Migration `0005_ticker_exchange` adds the nullable `tickers.exchange` column.
- **Alternatives rejected:** a read-only trade tracker fed by manual entry (asks the user for holdings, which FR-918 forbids); alpaca-py (a large dependency that can reach the live host); a configurable base URL (one typo away from live trading); keys entered in Settings (would put brokerage keys in the browser and the database); trading rules in `scoring.yaml` (would change the scoring hash and mix account policy with signal policy); bracket orders with a take-profit (the product has no profit target; exits are rule-based).
- **Consequences:** The "no brokerage" boundary becomes "no live brokerage, opt-in paper only"; PRD sections 1, 5, 8.11, 12, and 14, DISCLAIMER, TERMS, PRIVACY, and SECURITY say so. Outbound traffic gains `paper-api.alpaca.markets`, only when enabled. Paper fills are simulated and ignore real slippage and liquidity; the summary always shows n and "small sample" below 20 and compares the paper win rate with the track record. Tests TS-TRD-001 to TS-TRD-073, TS-UI-930 to TS-UI-935.
### ADR-137: LiteLLM as the MCP gateway and narrative gateway on Spark (2026-12-10)
- **Context:** The owner asked to enable the MCP server and, when LiteLLM is available, to register the server with LiteLLM's MCP gateway and use LiteLLM's endpoint. The MCP server already runs: Streamable HTTP at `POST /mcp` on the API behind the bearer token (ADR-109), and stdio through `supertrends mcp`. LiteLLM 1.100.0 runs on the same cluster (namespace `default`, Service `litellm:4000`, hosts `llm.openstoke.com` and `llm.tail8a84f6.ts.net`) and keeps its models and MCP servers in its database (`store_model_in_db`). Narratives use an OpenAI-compatible client (ADR-008) and run on templates on staging.
- **Decision:**
  - **Registration.** `make stokeai-register-litellm` (`scripts/register-litellm.sh`) lists `GET /v1/mcp/server` on the proxy and creates (`POST /v1/mcp/server`) or updates (`PUT /v1/mcp/server`, with the `server_id`) one server: `server_name` and `alias` `supertrends_stage` (`supertrends_prod` in production), `transport` `http`, `url` the in-cluster Service URL `http://supertrends.<ns>.svc.cluster.local:8080/mcp`, and `static_headers` `{"Authorization": "Bearer <Super Trends API token>"}`, so LiteLLM presents the token upstream and its clients never see it. It then calls `tools/list` at `<LiteLLM>/<alias>/mcp` and expects the seven tools, each prefixed `<alias>-`. Both secrets (the LiteLLM admin key from `litellm-master-key`, the API token from `supertrends-credentials`) are read at run time and go to curl on stdin as a config file: never argv, log or output. `DRY_RUN=1` prints the plan.
  - **MCP URL.** In-cluster, not the public host. The chart already adds `supertrends.<ns>.svc.cluster.local` (and shorter forms) to the API's allowed Hosts (`st.allowedHosts`), so the Host header LiteLLM sends passes the 421 check. LiteLLM and the API are on the same node and cluster, so no tailnet hop or gateway is involved. `https://supertrends-stage.openstoke.com/mcp` is not used because the host is tailnet-only and a LiteLLM pod may not resolve or reach it. The namespace NetworkPolicy would drop LiteLLM's traffic, so `deploy/spark/values-litellm.yaml` adds the `app=litellm` pods in `default` to `networkPolicy.ingressFrom`. `MCP_URL` overrides the URL.
  - **Narrative key (2026-12-12).** `make stokeai-litellm-key LLM_MODEL=<model>` (`scripts/litellm-key.sh`) creates a LiteLLM virtual key limited to one model with `POST /key/generate` (`models`, `key_alias`, `metadata`; response `key`; https://docs.litellm.ai/docs/proxy/virtual_keys, checked 2026-12-12), proves it with a one-token chat call, and stores it in `supertrends-litellm`; `make stokeai-litellm-models` lists `/v1/models`. Staging narratives use `qwen38-flash-next`.
  - **Narratives.** `deploy/spark/values-litellm.yaml` (layered by `make stokeai-deploy-spark LITELLM=1 LLM_MODEL=<model>`) sets `llm.narrativeProvider=openai_compatible`, `llm.baseUrl=http://litellm.default.svc.cluster.local:4000/v1`, allows egress to the LiteLLM pods on 4000 (`networkPolicy.llmEgress`), and reads the key from the Secret `supertrends-litellm` through a new chart value `llm.apiKeySecret` (a `secretKeyRef` on `SUPERTRENDS_LLM_API_KEY`, on every app pod). There is no default model: the owner picks one registered in LiteLLM. The key is a LiteLLM virtual key, never the master key. The layer is off unless `LITELLM=1`, so default staging keeps template narratives. LLM output remains narrative text behind the numeric guard and never reaches scoring, ranking or selection.
  - **Thinking off (2026-12-12, S10-T10).** On staging every narrative fell back to the template with `error:empty completion`. Probes from the app pod through LiteLLM with the real evidence prompt showed `qwen38-flash-next` returning `finish_reason: length`, empty content and `reasoning_tokens` equal to the cap (220, and still empty at 1,500). `chat_template_kwargs: {"enable_thinking": false}` gave `finish_reason: stop`, about 530 characters and 0 reasoning tokens; a top-level `enable_thinking`, a `/no_think` suffix did not help, and `reasoning_effort` and `thinking` were refused by LiteLLM (400 `UnsupportedParamsError`). `llm.disableThinking` (`SUPERTRENDS_LLM_DISABLE_THINKING`, off by default, on in `values-litellm.yaml`) adds that field to narrative and review requests. Token caps, prompts and the guard are unchanged. `chat_template_kwargs` is a vLLM chat-completions extra parameter that LiteLLM passes through to an OpenAI-compatible backend; checked live on 2026-12-12 rather than from docs.
  - **MCP only (2026-12-11).** `make stokeai-deploy-spark LITELLM=mcp` layers `deploy/spark/values-litellm-mcp.yaml`, which carries only the `networkPolicy.ingressFrom` peer for the LiteLLM pods. The MCP gateway works without choosing a model or creating the narrative key Secret, and narratives stay on templates. The admin key's Secret field defaults to `master-key`, the field the cluster's `litellm-master-key` Secret uses.
- **Verified against official docs on 2026-12-10** (LiteLLM 1.100 line):
  - https://docs.litellm.ai/docs/mcp: management API `POST /v1/mcp/server` (add), `PUT /v1/mcp/server` (update), `GET /v1/mcp/server` (list); the transport defaults to `sse` there, so `transport` is set explicitly to `http`; `config.yaml` fields `url`, `transport`, `auth_type`, `auth_value`, `static_headers`, `extra_headers`; clients reach one server at `<proxy>/<alias>/mcp` (or `<proxy>/mcp/` with an `x-mcp-servers` header), with the LiteLLM key in `x-litellm-api-key: Bearer <key>` and per-server upstream credentials in `x-mcp-<alias>-<header>`; `tools/list` is the JSON-RPC body `{"jsonrpc":"2.0","id":1,"method":"tools/list"}`; tool names are prefixed `<server>-`.
  - https://docs.litellm.ai/docs/mcp_public_internet: example `POST /v1/mcp/server` body with `server_name`, `url`, `transport: "http"`.
  - LiteLLM source (`litellm/proxy/_types.py` `NewMCPServerRequest` and `UpdateMCPServerRequest`, `litellm/types/mcp.py`, main branch, read 2026-12-10): fields `server_id`, `server_name`, `alias`, `url`, `transport` (`sse`, `http`, `stdio`), `auth_type`, `credentials` (`auth_value`), `static_headers`, `extra_headers`, `mcp_access_groups`, `allow_all_keys`, `available_on_public_internet`. `static_headers` is used here rather than `auth_type` plus `credentials.auth_value`, so the body does not depend on the `auth_type` enum. The API reference page (litellm-api.up.railway.app) did not answer, so the exact response shape of the create call is not relied on: the script reads only `server_id`, `server_name` and `alias` from the list and checks the result through `tools/list`.
  - **Not verified live:** the target was not run (the agent does not call the LiteLLM admin API). If `tools/list` through LiteLLM fails, the script says so with the likely causes; an `Accept` header and the `x-litellm-api-key` header are sent, and an SSE-framed reply is parsed.
- **Alternatives rejected:** the public host as the MCP URL (tailnet only, and one more hop); a chart-managed Job that registers the server (it needs the admin key in the release namespace); putting the API token in `auth_type` plus `credentials` (more enum dependence); a LiteLLM master key as the narrative key (too much power for a narrative call); a default model (a guess that may not exist in LiteLLM).
- **Consequences:** Clients can use one LiteLLM URL and virtual key (access controlled and logged by LiteLLM) instead of the Super Trends token; the Super Trends token is stored inside LiteLLM's database, so rotate it by rerunning the target after changing the Secret. Harness examples keep the direct entries (the validator requires an API-token placeholder); the LiteLLM connection is documented beside them. Tests TS-DEP-980 to TS-DEP-984.
- **Status:** Accepted.

---

### ADR-138: Advisory model reviews of picks, runs and the scoring config (2026-12-12)
- **Context:** The owner asked whether the configured language model (Qwen `qwen38-flash-next` through LiteLLM on staging) could review the scoring and analysis, and approved three uses: a per-pick review, a run review, and suggested `config/scoring.yaml` changes the owner applies by hand. The engine must stay deterministic and reproducible (ADR-008): LLM output may never feed scoring, ranking, selection, narratives or orders.
- **Decision:**
  - A new package `supertrends.review` runs after publish through a `PublishedReviewer` protocol on `RunDeps` (the orchestrator does not import it), between paper trading and retention. Any failure is logged and the run stays published. Off by default: `SUPERTRENDS_MODEL_REVIEW` (Helm `llm.review`, on in `deploy/spark/values-litellm.yaml`), and it also needs the `openai_compatible` narrative provider settings.
  - **Pick review:** input is the pick's evidence document (the narrative input). Output JSON: `stance` (`supports`, `mixed`, `questions`), `summary` (3 sentences max), `concerns` (3 max). **Run review:** input is the published picks and run counts, engine values only. **Scoring review:** at most every 7 days and only with 20 or more measured picks; input is the measured statistics and the tunable values; output is at most 3 suggestions `{path, suggested, reason}` where `path` is in a fixed allowlist (factor weights 0 to 40, display thresholds, minimum confidence, buy and sell caps 0 to 10) and the value is within its bounds.
  - Every text field goes through the narrative guard (`narrative.validate.guard_problems`): numbers must come from the input, advice words are refused. A failed answer is retried once, then stored as `rejected`. All results, accepted or not, are appended to `model_reviews` (migration 0006) with model, prompt version (`review-v1`), tokens and latency.
  - Read surfaces serve accepted rows only, with the advisory notice and the disclaimer: `GET /api/v1/reviews/runs/{run_id}`, `/reviews/tickers/{symbol}`, `/reviews/scoring`; the ticker page, the Runs detail panel and the Track record page; CLI `supertrends review run|scoring [--json]` (exit 3 when reviews are off).
  - Nothing writes `config/scoring.yaml`. Adopting a suggestion is a normal PR that bumps `scoring.version`, judged by the backtest and the track record.
  - Gateway shape: the same OpenAI-compatible `POST /v1/chat/completions` the narrative client uses (ADR-008, ADR-137; LiteLLM docs checked 2026-12-12), with `response_format` not relied on: the reply must hold one JSON object (code fences are stripped).
- **Alternatives rejected:** feeding review stances into confidence (breaks determinism and the no-LLM-in-scoring rule); auto-applying scoring suggestions or opening PRs from the server (the owner wants to apply by hand, and the server must not write config); reviewing before publish (would delay or gate picks on a model).
- **Consequences:** One extra model call per pick and one per run when enabled (at most 6 calls a day at the default caps of 3 buys and 2 sells, 12 if every answer is retried), plus one weekly scoring call. Tests TS-REV-001 to TS-REV-050, including an import check that engine packages never import `supertrends.review` and a check that review code writes no files.
- **Status:** Accepted.

## 4. Data Flows

Each flow lists its trigger, its steps in order, the tables read and written, and its failure behavior. Formulas referenced here are defined in `docs/PRD.md` (Signal Engine Specification).

### ADR-139: Auto-merge of chore and Dependabot pull requests (2026-12-13)
- **Context:** Promotion and closeout `chore:` pull requests and Dependabot bumps waited for the owner to click merge after every check was green, and piled up (ten Dependabot pull requests on 2026-12-13). Branch protection on develop and staging requires `ci / lint-and-typecheck`, `ci / unit-tests` and `cla`, with no review, and requires branches to be up to date (`strict`). The repository allows auto-merge. The agent is not allowed to run `gh pr merge`.
- **Decision:** `.github/workflows/automerge.yml` (pull request events) and `.github/workflows/automerge-sweep.yml` (push, schedule, by hand) run `scripts/automerge.sh`.
  - **Eligible:** into develop or staging, not a draft, no `no-automerge` label, and either opened by the repository owner with a `chore:` or `chore(scope):` title, or opened by Dependabot with a single `Bump X from A to B` title where the first number of the version does not change. Major and grouped Dependabot updates wait for a person.
  - **pr job** (`automerge.yml`, `pull_request`, never `pull_request_target`, built-in token only because a `pull_request` workflow must not reference secrets, TS-SEC-032): checks out the base commit, so a pull request cannot change its own rules, and runs `gh pr merge --auto --merge` for an eligible pull request or `--disable-auto` otherwise. The title reaches the script only through an environment variable and is matched, never evaluated. GitHub merges once the required checks pass. Staging pull requests are left to the sweep.
  - **sweep job** (`automerge-sweep.yml`) (push to develop or staging, every 20 minutes, by hand): turns auto-merge on for open eligible pull requests, including ones opened before the workflow. Because of the `strict` rule, it also brings one eligible pull request that is behind its base up to date (`@dependabot rebase` for Dependabot, `gh pr update-branch` for the owner), only when no other eligible one is still running checks, so each merge does not rerun the checks on every other pull request.
  - Always a merge commit: promotions must keep history (squash-merged promotions conflict on the next one).
- **Token:** a merge or push made with `GITHUB_TOKEN` does not start other workflows. A promotion merged that way would never run `release-images`, and a branch updated that way would never run the required checks. Staging pull requests and branch updates therefore need the `AUTOMERGE_TOKEN` secret (a fine-grained token for this repository, Contents and Pull requests read and write) and are skipped with a message without it. With the secret, the sweep turns auto-merge that the pr job enabled with `GITHUB_TOKEN` off and on again with the secret, so the merge starts the push workflows. Without it, develop merges still happen with `GITHUB_TOKEN`, without the post-merge `ci` run and the push-triggered sweep (the schedule still runs it). The sweep never runs on Dependabot events, so the secret is only needed for Actions.
- **Alternatives rejected:** a bot that merges directly once checks pass (reimplements branch protection); `pull_request_target` (forbidden by section 9); `dependabot/fetch-metadata` for the update type (another third-party action; the title carries the versions); updating every behind pull request at once (reruns the checks on all of them after each merge); auto-merge for feature and fix pull requests (the owner still looks at those); main (needs the owner's approval and stays manual).
- **Consequences:** Chore and Dependabot pull requests merge without a click, one after another. Branch protection still decides. Turn it off for one pull request with the `no-automerge` label. A Dependabot version scheme where the first number is always 0 (for example 0.165 to 0.166) counts as minor and is merged when the checks pass.
- **Status:** Accepted.

### ADR-140: Bar continuity and provider switches (2026-12-13)
- **Context:** On staging, FXI ranked second as a Buy at 75.5 while TradingView showed it below a bearish Supertrend near 32.4. The stored daily bars for FXI, SPY and QQQ were 757 synthetic fixture bars (FXI averaging 21.12) from 2023-12-01 to 2026-12-08, followed by three Alpaca bars from 2026-12-09 (FXI near 31.2). The fixture provider makes up a series named FXI that collides with the real ETF. Ingest is incremental, so after the switch to Alpaca it only appended new sessions, and the 48 percent overnight jump read as a fresh Supertrend flip with RSI 89. SPY and QQQ drive the market regime, so every ticker's score was affected.
- **Decision:**
  - **Provider switch:** when the stored daily bars for a ticker carry a provider other than the current one, ingest deletes them (and the old provider's intraday bars) and fetches the whole history from the current provider, logging `provider_refetch`.
  - **New quality status `inconsistent`** (`data/quality.py`, `history_problem`): more than one provider in the last 60 daily bars (the gap window), or a session in the last 20 whose open is more than 50 percent away from the prior close with no split recorded on that date. It ranks after `stale` and before `degraded`. The ticker is excluded with reason `inconsistent` and listed in the run summary.
  - **Benchmarks:** if SPY or QQQ is `inconsistent`, the run fails with `benchmark_unavailable` and the detail names the symbol and problem, instead of publishing on a broken regime.
- **Alternatives rejected:** a data migration that deletes fixture rows (only fixes the rows already there, not the next switch); trusting provider adjustments alone (the bug is in our stored mix, not the vendor's data); a tighter jump threshold (real gap moves of 20 to 40 percent happen on earnings, so 50 percent with no split keeps false exclusions rare); and silently refetching benchmarks in the run (the switch refetch already does this on the next ingest).
- **Consequences:** On the next staging ingest, FXI, SPY and QQQ are refetched from Alpaca and scored on one series. A ticker that really moves more than 50 percent overnight without a split sits out for 20 sessions; the run summary shows why. Scoring rules are unchanged, so `scoring.version` is not bumped.
- **Status:** Accepted.

### ADR-141: Super Trends API token from OpenBao (2026-12-13)
- **Context:** The chart generated `SUPERTRENDS_API_TOKEN` into `supertrends-credentials` at install and kept it across upgrades. The owner wants the token kept in OpenBao, where the Alpaca keys already are, so it survives a rebuilt namespace and has one managed record. Two hand-kept copies would drift after a rotation.
- **Decision:** Chart value `secrets.apiTokenSecret` (off by default) renders an ExternalSecret (pre-install and pre-upgrade hook, `creationPolicy: Orphan`, like the Alpaca ones) into `<release>-api-token` with the one key `SUPERTRENDS_API_TOKEN`. App pods load it in `envFrom` right after the credentials Secret, and for a key in both the later source wins, so it replaces the generated token without changing that Secret. Pods wait for the Secret, so a missing property fails the rollout instead of starting with another token. `deploy/spark/values-api-token.yaml` turns it on for Spark with the property `SUPERTRENDS_API_TOKEN` at `stoke/applications/supertrends`. `values-prod.yaml` reads `SUPERTRENDS_PROD_API_TOKEN` instead, so staging and production never share a token. `scripts/deploy-spark.sh` layers it by default (`API_TOKEN=openbao`) and stops in the resolve step when the chart has no `secrets.apiTokenSecret`; `API_TOKEN=generated` keeps the chart's token. The smoke step, `register-litellm.sh`, `stoke-stage-verify.sh` and `stoke-perf-verify.sh` read `<release>-api-token` when it exists.
- **Alternatives rejected:** writing the OpenBao value into `supertrends-credentials` (a pre-install hook Secret the chart never rewrites, and it also holds the database password); the whole `externalSecrets` block (needs every key, including the database URL, in OpenBao); GitHub Actions secrets (no workflow uses the token).
- **Consequences:** After the first deploy with this, the token in OpenBao is the one the API accepts, and the old generated token stops working: re-enter it in Settings and run `make stokeai-register-litellm` so LiteLLM's MCP upstream sends the new one. A rotation is a `bao kv patch`, a forced sync, a restart and a LiteLLM registration. Production needs `SUPERTRENDS_PROD_API_TOKEN` in OpenBao before its first deploy with this chart.
- **Status:** Accepted.

### ADR-142: Ticker Signals tab, display only (2026-12-13)
- **Context:** The owner wants a Signals view per ticker: unusual volume, volatility squeeze, a stretched check (CSCO was bought at RSI 82 with reward to risk 0.09), relative strength, earnings, score history and a price path simulation, plus a list of social prompts. A social or X data source is not wanted, and the product's rule is that no text model touches scoring.
- **Decision:** A new pure package `supertrends.signals` computes eight widgets from data already stored (daily bars, SPY bars, published runs and factor rows, the earnings calendar when a provider fills it). `GET /api/v1/tickers/{symbol}/signals` returns them in one envelope (id, title, status, headline, metrics, series, notes, `guide_anchor`, `hypothetical`) with the disclaimer. The ticker page gets tabs, Overview (unchanged, default) and Signals (`?tab=signals`), and each widget is a card with a one-line headline and status chip that expands to numbers, a small chart and a link to its section of `/guide/signals`, which mirrors `docs/SIGNALS.md` (a test keeps them equal). Signals are display only: no module in scoring, ranking, selection or runs imports `supertrends.signals`, `scoring.version` is not bumped, and no text model is used. The price path is a bootstrap of the last year of log returns with a fixed seed and is labeled hypothetical. Relative strength compares with SPY only, because no sector or industry is stored; the widget says so. No MCP tool in this change.
- **Alternatives rejected:** feeding the stretched flags into the score (a scoring change needs its own backtest and a version bump); a social data provider or X data (cost, terms, and the owner said no); a model-written headline (the numeric guard exists because model text drifts; templates are enough here); a sector ETF mapping (needs data we do not hold); computing signals in the browser (duplicate formulas, and the bars are already on the server).
- **Consequences:** One extra read per opened Signals tab, nothing at run time. Earnings shows "not available from the current provider" until a provider supplies a calendar. Changing a threshold means editing `signals/widgets.py`, `docs/SIGNALS.md` and `ui/src/lib/signals.ts` together; tests fail if the doc and page differ.

### ADR-143: Entry-gate and exit-rule backtest (2026-12-13)
- **Context:** Live Buy picks often arrive late and stretched: the Supertrend flipped weeks ago and the close sits 2 to 4 ATR above the line, so reward to risk to the nearest resistance is poor (CSCO at 0.09). Before any live rule changes, the owner wants evidence: would a fresh-flip entry, a no-chase entry, or a managed exit have done better than today's picks held to invalidation? The recommendations API also returned `supertrend.distance_atr: null` for every pick, because `_pick()` did not pass the stored evidence value through; that is fixed here.
- **Decision:** A pure research module `trackrecord/rules_backtest.py` replays the buy picks of the existing replay engine (`backtest.replay`, the same candidate set and scoring as the live run) under a grid of entry gates (E0 baseline, E1 fresh flip, E2 no chase with a pullback window, E12 both) and exit rules (X0 close below the line, X1 ratchet with break-even and a partial, X2 X1 with a chandelier trail, X3 X1 plus a 34/50 cloud exit), the full cross product by default. Decisions use the signal or session close; fills are the next session's open; costs are zero like the replay backtest (`cost_bps_per_side` for stress tests). Indicators come from `supertrends.indicators` with the scoring config's periods. `check_lookahead` re-derives sampled per-bar features from bars cut at the session and raises the replay engine's `LookaheadError` on any difference (ADR-102). Parameters live in `config/backtest_rules.yaml` (version and hash recorded in every result), outside the scoring config and its hash. Outputs: `supertrends backtest-rules --from --to [--variants]` writes JSON, Markdown and CSV (`--fixture` runs on the synthetic fixture universe without a database); the database mode stores the comparison in `backtests.backtest_runs.summary.rule_variants` (no migration), and `GET /api/v1/backtests/{id}/rules` and the Track record Backtest tab (C-69) read it. Every surface is labelled hypothetical and carries the disclaimer.
- **Alternatives rejected:** changing live entry or exit rules first (no evidence yet, and it would need a `scoring.version` bump); simulating inside the paper-trading engine (it trades only published picks, live, and cannot replay history); intraday stop fills (the replay has daily bars only, and next-open fills match the existing backtest).
- **Consequences:** Nothing in scoring, ranking, selection, picks, paper trading or `scoring.version` changes; the engine packages do not import this module. One position per symbol per variant keeps a symbol's repeated daily picks from stacking. On the fixture universe E1 almost never fires because the fixture's buy picks are 14 to 59 bars past the flip, which supports the "late and stretched" finding but leaves the fresh-flip variants with too few trades to judge; a run on real history is an owner item. Fixture mode has no fundamentals and no 5-minute bars, so those factors score as missing there.
- **Status:** Accepted.
- **Addendum 2026-12-14 (S10-T19):** four entry filters and one exit join the grid, still research only: ET (top-ranked buy of the day), EM (SPY daily Supertrend up), EW (weekly Supertrend up, built from the daily bars up to the signal close so the current week is partial and nothing later is read), EE (earnings within 5 trading days, from the replay's own point-in-time `days_to_earnings`, unknown dates pass), EA (all four), and X4 (X2 with the partial at 1.5R). Gate names avoid the letter X because a variant name splits on it. `config/backtest_rules.yaml` moves to version 2. On staging's year of picks (2025-12-11 to 2026-12-11) EM was the only filter that raised the win rate without lowering the return; EW skipped nothing, and EE could not be judged because staging has no earnings dates known during that window.

### 4.1 Daily run (scheduled)

Trigger: CronJob at 17:30 America/New_York, Monday to Friday, `supertrends run daily` with no `--date`.

```
CronJob pod                     PostgreSQL                         Providers / LLM
-----------                     ----------                         ---------------
resolve trade date (ADR-022)
  not a session -> log "market closed", exit 0 (no row)
  session not closed + 30 min -> exit 3
pg_try_advisory_lock ---------> lock held for the run
reap abandoned runs (ADR-021) -> UPDATE runs SET state=failed
INSERT runs(state=queued) ----> partial unique index guards concurrency
transition ingesting ---------> run_transitions
  incremental ingest -----------------------------------------------> grouped daily bars (1 call/date)
                                                                     per-ticker backfill, splits,
                                                                     dividends, 5-min bars, financials,
                                                                     earnings dates
  upsert bars, actions, -------> bars_daily, bars_intraday, corporate_actions,
  fundamentals (known_at)        fundamentals, earnings_calendar, provider_calls
  new split -> full refetch of that ticker's adjusted history
  data-quality pass: ok | degraded | stale | insufficient_history
transition computing
  indicators on daily + weekly (resampled in memory, ADR-033) + intraday
  -------------------------------> indicator_snapshots
transition scoring
  12 factors, ticker regime, market regime, weight multipliers,
  event and fundamentals adjustments, renormalize, composite,
  display, band, confidence
  -------------------------------> factor_scores, ticker_scores (scored and excluded rows)
transition selecting
  candidates, ranking, tie-breakers, correlation guard (60 d, 0.9),
  max 3 buys / 2 sells, also qualified, nearest misses
  evidence documents, days_on_list (ADR-034)
transition narrating
  per pick: LLM with numeric guard (8 s timeout, one retry at T=0) ----> LLM gateway
            or template fallback
publish (one transaction, section 8)
  -------------------------------> recommendations, narratives, runs.published_at,
                                   runs.superseded_by on the prior published run, metric_counters
post-publication (failures logged, never fail the run)
  outcome tracking (4.5) --------> recommendations.entry_price (once), outcomes
  paper trading (opt-in, ADR-136) -> paper_orders, paper_order_events ----> paper-api.alpaca.markets
  model reviews (opt-in, ADR-138) --> model_reviews <---- LLM gateway (advisory, read by API only)
  retention (ADR-031) -----------> DELETE old bars_intraday, provider_calls
release advisory lock, exit 0
```

Fundamentals schedule (FR-115, TS-SCR-179): `ingest_plan.fundamentals_due` runs inside every ingest, so the CronJob run and worker-queued runs share it. Fundamentals refresh on first load, on the first session of each ISO week, and on the session after a stored earnings date; other sessions skip the vendor call.

Exclusions: tickers with quality `stale` or `insufficient_history` get a `ticker_scores` row with `status = 'excluded'` and `exclusion_reason`, are not scored, and are listed in `runs.summary.excluded`. Tickers below the liquidity floor are scored (they appear in rankings) but are never candidates. VIX-style index symbols are ingested as regime evidence but never scored, ranked or picked (`scored = false`, FR-009, ADR-130); crypto entries from the seed are neither ingested nor scored.

Failure: any unhandled error in states `ingesting` through `narrating` moves the run to `failed` with `error_code` and `error_detail`; nothing from that run is visible as published; the previous published run remains latest. Narrative failures never fail the run (fallback to template). Provider rate limits wait inside the token bucket; persistent provider failure for a ticker degrades or excludes that ticker; failure of the benchmark data (SPY or QQQ) fails the run with `error_code = 'benchmark_unavailable'`, because market regime and outcomes depend on it.

### 4.2 Manual run

Trigger: `POST /api/v1/runs` (token), MCP `supertrends_run` (token), `supertrends run daily --api-url ...` (remote), or `supertrends run daily [--date]` (local).

1. Validate the date (ADR-022). Market closed returns 200 with `state: "market_closed"`.
2. Remote paths: the API inserts `runs(state='queued', trigger='api'|'mcp'|'cli')`. A unique violation on the active-run index returns 409 `run-in-progress` with the active `run_id`. Otherwise 202 with `run_id`, `state: "queued"`, and `Location: /api/v1/runs/{id}`.
3. The worker polls every `SUPERTRENDS_WORKER_POLL_SECONDS`, claims the oldest queued row with `SELECT ... FOR UPDATE SKIP LOCKED` inside a short transaction after acquiring the advisory lock, and runs the same orchestrator as 4.1 from `ingesting` onward.
4. Clients follow progress by polling `GET /api/v1/runs/{id}` (the UI polls every 2 s; the Pi extension streams `onUpdate` from the same polling). The response includes the transition list.
5. Local CLI mode runs inline in the CLI process and prints one line per transition.

Rerun for a date that already has a published run: a new run row is created; on success it is published and the previous run gets `superseded_by = new_run_id`; on failure the previous run stays published. Both rows remain.

### 4.3 UI read

1. Browser loads `/` from the API pod (static `ui/dist`, `index.html` with `Cache-Control: no-cache`, hashed assets with `max-age=31536000, immutable`).
2. The Today screen calls `GET /api/v1/recommendations/latest` and `GET /api/v1/status` through the generated typed client (TanStack Query).
3. The API resolves "latest" as the run with the greatest `trade_date` among runs where `published_at IS NOT NULL AND superseded_by IS NULL`, then reads `recommendations`, `narratives`, `ticker_scores` (also qualified, nearest miss, excluded), and `config_versions`. No score is recomputed; payloads are rendered from stored evidence.
4. Ticker screen: `GET /tickers/{symbol}/analysis?date=` (from `ticker_scores`, `factor_scores`, `indicator_snapshots`) and `GET /tickers/{symbol}/bars` (from `bars_daily` plus overlay series computed by the indicator registry on stored bars up to `to`; overlays are presentation only and never feed a score).
5. Date browsing uses `?date=`; when the date has no published run the API returns 404 `no-published-run` and the UI shows the nearest published dates.

### 4.4 Backtest

Trigger: `supertrends backtest --from --to --config` (CLI only, local mode).

1. Validate the config; compute its `config_hash`; insert into `config_versions` if new.
2. Insert `backtests.backtest_runs(state='running')`.
3. For each session t in range: load bars with `date <= t`, fundamentals with `known_at <= t` (end of session t), earnings calendar as known at t; run the same indicator, factor, composite, and selection functions as live runs; narratives are not generated (the template evidence is stored). Picks go to `backtests.picks`.
4. Entries at the open of t+1; forward returns at 1, 5, 10, 20 sessions for the pick and SPY into `backtests.outcomes`.
5. Equity curve "equal weight the daily buys, hold 5 days" versus SPY into `backtests.equity_curve`.
6. Mark the backtest `completed` (or `failed`), write JSON and a Markdown summary to `--out` (default `./backtest-{id}.json` and `.md`). Every artifact and payload carries `hypothetical: true` and the disclaimer.

Isolation: the backtest never writes to `public.runs`, `public.recommendations`, or `public.outcomes`, and does not take the run advisory lock (it can run alongside a daily run).

Implementation (S6-T03, ADR-102): `trackrecord/backtest.py` is the pure engine (`replay`, `measure_outcomes`, `build_equity_curve`) and `trackrecord/backtest_store.py` reads stored bars and fundamentals, writes the `backtests` rows and renders the JSON and Markdown artifacts (`supertrends backtest --from --to [--config] [--out] [--symbols]`). It calls the live code: `runs.pipeline` (`classify_universe`, `context_for`, `score_one`, `closes_window_start`), `scoring.snapshot.compute_snapshot`, `data.market_regime.direction_from_bundle`, `selection.select`, `TemplateNarrator` for the stored evidence, `load_fundamentals_context` for point-in-time fundamentals, `trackrecord.returns` for entries and outcomes and `trackrecord.stats.compute_stats` for the statistics. The no-look-ahead check recomputes sampled (symbol, session) snapshots from bars cut at the session and compares them with the snapshot computed with all later bars present; a difference fails the run (`state='failed'`, `error_detail` says look-ahead, no picks are written). The only write outside the `backtests` schema is the `config_versions` row the run references. The seeded demo also runs a 10-session backtest (section 10, Demo mode).

### 4.5 Outcome measurement

Runs as the post-publication step of every successful daily run (and is also callable through `supertrends track-record --refresh` in local mode).

1. Entry prices: for every recommendation with `entry_price IS NULL` whose next session after `trade_date` has a stored daily bar, set `entry_price` to that session's adjusted open. The trigger allows this single update from NULL to a value.
2. For each recommendation with an entry price and each horizon h in {1, 5, 10, 20}: if no outcome row exists and exit session h has closed and has a stored bar, compute `pick_return = close(exit) / entry_price - 1` with adjusted prices, where the entry session counts as session 1 and the exit session is session h (ADR-036), the same for SPY over the same sessions (SPY entry at the same open), and `excess_return = pick_return - benchmark_return`. Insert one `outcomes` row. Splits between entry and exit are handled because all bars are adjusted, and adjusted history is refetched on a new split.
3. Statistics (`GET /api/v1/track-record`) are computed on read from `recommendations` joined with `outcomes`: hit rate (buy hit when excess > 0, sell hit when excess < 0), mean and median excess, worst pick, sample size, `small_sample` when n < 20; per side, per horizon, overall and by band, filterable by config hash.

Implementation (S6-T01, ADR-100): `trackrecord/returns.py` holds the pure math (`window_return`, `forward_return`, `exit_session`, `next_session`) that the backtest reuses; `trackrecord/outcomes.py` holds `fill_entry_prices`, `compute_outcomes` and `refresh_outcomes`. The orchestrator calls `refresh_outcomes` after `publish`, wrapped so any error is logged and never fails the run. The cut-off `as_of` is the last completed session (at `RunDeps.now`), so no outcome exists before its exit session has closed. Outcome inserts use `ON CONFLICT DO NOTHING` on `(recommendation_id, horizon_days)`.

Entry price adjustment note: `entry_price` is stored as the adjusted open known at fill time. If a later split re-adjusts history, outcome computation uses the stored bar series consistently adjusted at computation time and rescales `entry_price` by the cumulative split factor between fill and computation, recorded in the outcome row (`adjustment_factor`).

---

## 5. Database Schema

PostgreSQL 17. Schema `public` for the live system and schema `backtests` for hypothetical results (ADR-029). Names are snake_case. All timestamps are `timestamptz` (UTC); trade dates are `date`. Prices are `double precision` (adjusted values are derived floats; exact decimal storage brings no benefit for computed indicators), volumes are `bigint`. IDs for runs, recommendations, and backtests are ULIDs stored as `text` with a `CHECK (length(id) = 26)`.

### 5.1 Live tables

#### `tickers`
| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `symbol` | `text` | no | | PK. `CHECK (symbol ~ '^[A-Z][A-Z0-9.\-]{0,9}$')` |
| `name` | `text` | yes | | from provider reference data; never placed in an LLM prompt |
| `exchange` | `text` | yes | | display label of the primary listing exchange, e.g. "NYSE Arca" (migration 0005, FR-1527); display only |
| `type` | `text` | no | `'stock'` | `CHECK (type IN ('stock','etf','index','crypto'))` |
| `active` | `boolean` | no | `true` | |
| `is_benchmark` | `boolean` | no | `false` | true for SPY, QQQ |
| `resolution` | `text` | no | `'resolved'` | `CHECK (resolution IN ('resolved','unresolved','needs_review'))` |
| `resolution_reason` | `text` | yes | | |
| `avg_dollar_volume_20d` | `double precision` | yes | | updated each run |
| `created_at` | `timestamptz` | no | `now()` | |
| `updated_at` | `timestamptz` | no | `now()` | |

#### `watchlists`
| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | `integer` | no | identity | PK |
| `name` | `text` | no | `'default'` | `UNIQUE` |
| `is_default` | `boolean` | no | `true` | partial unique index `WHERE is_default` |
| `created_at` | `timestamptz` | no | `now()` | |

#### `watchlist_items`
| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `watchlist_id` | `integer` | no | | FK `watchlists(id)` ON DELETE CASCADE |
| `symbol` | `text` | no | | FK `tickers(symbol)` |
| `added_at` | `timestamptz` | no | `now()` | |
| `source` | `text` | no | `'user'` | `CHECK (source IN ('seed','user','api','cli','mcp'))` |
| `scored` | `boolean` | no | `true` | false for index symbols such as VIX |

PK (`watchlist_id`, `symbol`). The 300-item cap is enforced in the service (422) and by a constraint trigger that counts rows per watchlist.

#### `watchlist_groups`
| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | `integer` | no | identity | PK |
| `watchlist_id` | `integer` | no | | FK `watchlists(id)` ON DELETE CASCADE |
| `slug` | `text` | no | | `CHECK (slug ~ '^[a-z0-9][a-z0-9-]{0,47}$')` |
| `name` | `text` | no | | display name, max 64 chars |
| `position` | `integer` | no | `0` | display order |

`UNIQUE (watchlist_id, slug)`.

#### `watchlist_group_members`
| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `group_id` | `integer` | no | | FK `watchlist_groups(id)` ON DELETE CASCADE |
| `watchlist_id` | `integer` | no | | part of FK to items |
| `symbol` | `text` | no | | FK (`watchlist_id`, `symbol`) to `watchlist_items` ON DELETE CASCADE |

PK (`group_id`, `symbol`). Index on (`watchlist_id`, `symbol`).

#### `watchlist_seed_unresolved`
| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `watchlist_id` | `integer` | no | | FK `watchlists(id)` ON DELETE CASCADE |
| `symbol` | `text` | no | | seed symbol that cannot be stored in `tickers` (fails the symbol-format CHECK) |
| `resolution` | `text` | no | `'unresolved'` | CHECK = `unresolved` |
| `reason` | `text` | no | `'invalid_symbol_format'` | CHECK = `invalid_symbol_format` |
| `detail` | `text` | yes | | seed note for the symbol |
| `created_at` | `timestamptz` | no | `now()` | |

PK (`watchlist_id`, `symbol`). Added by migration 0003 (ADR-130, GD-005). Such a symbol is excluded and never substituted.

#### `bars_daily`
| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `symbol` | `text` | no | | FK `tickers(symbol)` |
| `date` | `date` | no | | session date |
| `open`, `high`, `low`, `close` | `double precision` | no | | split and dividend adjusted per provider capability `adjusted` |
| `volume` | `bigint` | no | | `CHECK (volume >= 0)` |
| `vwap` | `double precision` | yes | | when provided |
| `adjusted_at` | `timestamptz` | no | `now()` | last adjustment refetch |
| `provider` | `text` | no | | registry name |

PK (`symbol`, `date`). Index `ix_bars_daily_date` on (`date`). `CHECK (high >= low)`.

#### `bars_intraday`
| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `symbol` | `text` | no | | FK `tickers(symbol)` |
| `ts` | `timestamptz` | no | | bar start, 5-minute bars |
| `open`, `high`, `low`, `close` | `double precision` | no | | |
| `volume` | `bigint` | no | | |
| `provider` | `text` | no | | |

PK (`symbol`, `ts`). Index on (`ts`) for retention. 90-day retention (ADR-031).

#### `corporate_actions`
| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `symbol` | `text` | no | | FK `tickers(symbol)` |
| `ex_date` | `date` | no | | |
| `kind` | `text` | no | | `CHECK (kind IN ('split','dividend'))` |
| `ratio` | `double precision` | yes | | split to/from ratio |
| `amount` | `double precision` | yes | | cash dividend |
| `first_seen_at` | `timestamptz` | no | `now()` | a new split row triggers a full refetch |

PK (`symbol`, `ex_date`, `kind`).

#### `fundamentals`
| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `symbol` | `text` | no | | FK `tickers(symbol)` |
| `period_end` | `date` | no | | fiscal quarter end |
| `known_at` | `timestamptz` | no | | filing or provider availability time; point-in-time key |
| `metrics` | `jsonb` | no | | revenue, eps, gross margin, operating margin, fcf, net debt, shares, estimates when available |
| `provider` | `text` | no | | |

PK (`symbol`, `period_end`, `known_at`). Index on (`symbol`, `known_at`).

#### `earnings_calendar`
| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `symbol` | `text` | no | | FK `tickers(symbol)` |
| `date` | `date` | no | | |
| `confirmed` | `boolean` | no | `false` | |
| `known_at` | `timestamptz` | no | `now()` | |

PK (`symbol`, `date`).

#### `config_versions`
| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `hash` | `text` | no | | PK, `sha256:<64 hex>` |
| `version` | `integer` | no | | `scoring.version` |
| `document` | `jsonb` | no | | full validated document |
| `first_seen_at` | `timestamptz` | no | `now()` | |

Insert-only (no updates; enforced by the append-only trigger).

#### `runs`
| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | `text` | no | | PK, ULID |
| `trade_date` | `date` | no | | |
| `state` | `text` | no | `'queued'` | `CHECK (state IN ('queued','ingesting','computing','scoring','selecting','narrating','published','failed'))` |
| `trigger` | `text` | no | | `CHECK (trigger IN ('schedule','api','mcp','cli','demo'))` |
| `config_hash` | `text` | no | | FK `config_versions(hash)` |
| `code_version` | `text` | no | | `VERSION (commit)` |
| `market_regime` | `text` | yes | | `risk_on`, `risk_off`, `neutral` |
| `created_at` | `timestamptz` | no | `now()` | |
| `started_at` | `timestamptz` | yes | | first non-queued transition |
| `finished_at` | `timestamptz` | yes | | published or failed |
| `published_at` | `timestamptz` | yes | | set only in the publication transaction |
| `superseded_by` | `text` | yes | | FK `runs(id)` |
| `error_code` | `text` | yes | | `abandoned`, `not_picked_up`, `benchmark_unavailable`, `provider_unavailable`, `internal` |
| `error_detail` | `text` | yes | | secret-free message, max 2000 chars |
| `summary` | `jsonb` | no | `'{}'` | counts, exclusions, narrative sources, durations |

Indexes: `ix_runs_trade_date_published_at` on (`trade_date`, `published_at`); `ux_runs_one_active` UNIQUE on (`(1)`) `WHERE state NOT IN ('published','failed')` (ADR-021); `ux_runs_one_current_per_date` UNIQUE on (`trade_date`) `WHERE published_at IS NOT NULL AND superseded_by IS NULL`. `CHECK ((state = 'published') = (published_at IS NOT NULL))`. Update rules: a trigger allows only forward state transitions (section 8) and allows `superseded_by` to be set once, from NULL, on a published run.

#### `run_transitions`
| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `run_id` | `text` | no | | FK `runs(id)` |
| `seq` | `integer` | no | | 1, 2, 3, ... |
| `from_state` | `text` | yes | | NULL for the initial `queued` |
| `to_state` | `text` | no | | |
| `at` | `timestamptz` | no | `now()` | |
| `detail` | `jsonb` | no | `'{}'` | counts at the transition |

PK (`run_id`, `seq`). Append-only.

#### `indicator_snapshots`
| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `run_id` | `text` | no | | FK `runs(id)` |
| `symbol` | `text` | no | | FK `tickers(symbol)` |
| `values` | `jsonb` | no | | values at bar t for every registered indicator, daily and weekly |

PK (`run_id`, `symbol`). Append-only. The trade date and config hash are those of the `runs` row (the document repeats them as `as_of` and `config_hash`). `values` is the canonical snapshot of ADR-057: `daily`, `weekly`, `levels`, `fib`, `divergences`, `flow`. A write of an equal document for an existing key is skipped; a different one raises (no UPDATE ever).

#### `ticker_scores`
| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `run_id` | `text` | no | | FK `runs(id)` |
| `symbol` | `text` | no | | FK `tickers(symbol)` |
| `status` | `text` | no | | `CHECK (status IN ('scored','excluded'))` |
| `exclusion_reason` | `text` | yes | | `stale`, `insufficient_history`, `no_data`, `unresolved`; required when excluded |
| `data_quality` | `text` | no | | `ok`, `degraded`, `stale`, `insufficient_history` |
| `composite` | `double precision` | yes | | -100..100, NULL when excluded |
| `display_score` | `numeric(4,1)` | yes | | 0..100 |
| `band` | `text` | yes | | six bands |
| `confidence` | `double precision` | yes | | 0..100, full precision (ADR-030) |
| `regime` | `text` | yes | | `trending`, `ranging`, `transitional` |
| `st_dir_d`, `st_dir_w` | `smallint` | yes | | -1 or 1 |
| `bars_since_flip` | `integer` | yes | | |
| `st_line` | `double precision` | yes | | |
| `buy_threshold`, `sell_threshold` | `numeric(4,1)` | yes | | after adjustments |
| `candidate` | `text` | yes | | `buy`, `sell`, or NULL |
| `rank_overall` | `integer` | yes | | by display descending |
| `weights` | `jsonb` | yes | | base and final weight per factor |
| `adjustments` | `jsonb` | no | `'[]'` | adjustments that fired |
| `flags` | `jsonb` | no | `'[]'` | `event_risk`, `low_liquidity`, ... |
| `avg_dollar_volume_20d` | `double precision` | yes | | |
| `rel_volume` | `double precision` | yes | | tie-breaker input |

PK (`run_id`, `symbol`). Index on (`symbol`, `run_id`). `CHECK (status = 'scored' OR exclusion_reason IS NOT NULL)`. Append-only.

#### `factor_scores`
| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `run_id` | `text` | no | | FK `runs(id)` |
| `symbol` | `text` | no | | |
| `factor_id` | `text` | no | | one of the 12 factor IDs |
| `score` | `double precision` | yes | | `CHECK (score BETWEEN -100 AND 100)`; NULL when quality is missing |
| `weight` | `double precision` | no | | final weight after renormalization, 0..100 |
| `contribution` | `double precision` | no | | `weight * score / 100` |
| `quality` | `text` | no | | `ok`, `degraded`, `missing`, `daily_estimate` |
| `evidence` | `jsonb` | no | | reasons and inputs |

PK (`run_id`, `symbol`, `factor_id`). FK (`run_id`, `symbol`) to `ticker_scores`. Index `ix_factor_scores_symbol_run` on (`symbol`, `run_id`). Append-only.

#### `recommendations`
| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | `text` | no | | PK, ULID |
| `run_id` | `text` | no | | FK `runs(id)` |
| `symbol` | `text` | no | | FK `tickers(symbol)` |
| `trade_date` | `date` | no | | denormalized from the run |
| `side` | `text` | no | | `CHECK (side IN ('buy','sell'))` |
| `rank` | `smallint` | no | | `CHECK (rank >= 1)` |
| `display_score` | `numeric(4,1)` | no | | |
| `confidence` | `double precision` | no | | |
| `band` | `text` | no | | |
| `evidence` | `jsonb` | no | | the evidence document (validated against the committed JSON schema): the section 7.17 shape plus required `expected_1d_move` (`atr14`) and flow quality |
| `entry_price` | `double precision` | yes | | filled once |
| `entry_date` | `date` | yes | | filled once with `entry_price` |
| `created_at` | `timestamptz` | no | `now()` | |

`UNIQUE (run_id, side, rank)` (also the required index `ix_recommendations_run_side_rank`). `UNIQUE (run_id, symbol)`. Index on (`symbol`, `trade_date`). Append-only except `entry_price` and `entry_date`, which may change once from NULL to a value.

#### `narratives`
| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `recommendation_id` | `text` | no | | PK, FK `recommendations(id)` |
| `text` | `text` | no | | plain text, max 1200 chars |
| `source` | `text` | no | | `CHECK (source IN ('llm','template'))` |
| `model` | `text` | yes | | model name for `llm` |
| `prompt_version` | `text` | no | | e.g. `narrative-v1` |
| `tokens_in`, `tokens_out` | `integer` | yes | | |
| `attempts` | `smallint` | no | `1` | 1 or 2 LLM attempts |
| `rejection_reasons` | `jsonb` | no | `'[]'` | `numeric_guard`, `banned_phrase`, `length`, `timeout`, `error` |

Append-only.

#### `outcomes`
| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `recommendation_id` | `text` | no | | FK `recommendations(id)` |
| `horizon_days` | `smallint` | no | | `CHECK (horizon_days IN (1,5,10,20))` |
| `exit_date` | `date` | no | | |
| `pick_return` | `double precision` | no | | renamed from seed `return` (ADR-018) |
| `benchmark_return` | `double precision` | no | | SPY over the same window |
| `excess_return` | `double precision` | no | | |
| `adjustment_factor` | `double precision` | no | `1.0` | split rescale of entry price |
| `computed_at` | `timestamptz` | no | `now()` | |

PK (`recommendation_id`, `horizon_days`). Append-only.

#### `provider_calls`
| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | `bigint` | no | identity | PK |
| `run_id` | `text` | yes | | FK `runs(id)` ON DELETE SET NULL |
| `provider` | `text` | no | | registry name |
| `endpoint` | `text` | no | | path template only, never a URL with a key |
| `params` | `jsonb` | no | `'{}'` | non-secret params |
| `status` | `text` | no | | HTTP status code or `timeout`, `error` |
| `duration_ms` | `integer` | no | | |
| `cache_hit` | `boolean` | no | `false` | |
| `ts` | `timestamptz` | no | `now()` | |

Index on (`ts`), on (`provider`, `ts`). 30-day retention.

#### `metric_counters`
| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `name` | `text` | no | | metric name |
| `labels` | `jsonb` | no | `'{}'` | canonical sorted label set |
| `value` | `double precision` | no | `0` | monotonic |
| `updated_at` | `timestamptz` | no | `now()` | |

PK (`name`, `labels`). Updated with `INSERT ... ON CONFLICT DO UPDATE SET value = value + EXCLUDED.value`. Never pruned (ADR-023).

#### `paper_orders` (ADR-136, migration 0004)
One row per paper trade: the entry from a published pick and, once closed, its exit. Mutable status; every change is also an event.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | `bigint` identity | no | | PK |
| `run_id` | `text` | no | | FK `runs` |
| `recommendation_id` | `text` | yes | | FK `recommendations` |
| `trade_date` | `date` | no | | trade date of the run |
| `symbol` | `text` | no | | |
| `side` | `text` | no | | `buy`, `sell` |
| `status` | `text` | no | | `skipped`, `pending`, `submitted`, `filled`, `closing`, `closed`, `canceled`, `rejected`, `error` |
| `skip_reason` | `text` | yes | | for example `already_held`, `max_open_positions`, `drawdown_breaker` |
| `shares`, `notional_usd` | `integer`, `double precision` | no | | `notional_usd > 0` |
| `reference_price`, `limit_price`, `stop_price`, `invalidation_level`, `atr` | `double precision` | yes | | entry inputs from the pick evidence and the latest daily bar |
| `client_order_id` | `text` | no | | unique; `st-{YYYYMMDD}-{SYMBOL}-{side}-{role}` |
| `alpaca_order_id`, `alpaca_status`, `stop_alpaca_id`, `exit_alpaca_id` | `text` | yes | | Alpaca references |
| `submitted_at`, `filled_at`, `exit_at` | `timestamptz` | yes | | |
| `filled_shares`, `filled_avg_price`, `exit_price`, `realized_pl`, `last_price`, `unrealized_pl` | `double precision` | yes | | from sync |
| `exit_due_date` | `date` | yes | | time exit date |
| `exit_reason` | `text` | yes | | `invalidated`, `stop`, `sell_signal`, `time`, `manual` |
| `error` | `text` | yes | | short code, never a key |
| `created_at`, `updated_at` | `timestamptz` | no | `now()` | |

Unique (`client_order_id`), unique (`trade_date`, `symbol`, `side`). Index on (`trade_date`).

#### `paper_order_events` (ADR-136, migration 0004)
| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | `bigint` identity | no | | PK |
| `paper_order_id` | `bigint` | yes | | FK `paper_orders`; NULL for account-wide events (equity, breaker, sync errors) |
| `kind` | `text` | no | | `intent`, `skipped`, `submitted`, `status`, `fill`, `stop_submitted`, `exit_submitted`, `closed`, `error`, `sync`, `equity`, `breaker_tripped`, `breaker_reset` |
| `detail` | `jsonb` | no | `'{}'` | numbers and enumerated labels only |
| `at` | `timestamptz` | no | `now()` | |

Append-only (5.3). Index on (`paper_order_id`, `at`) and (`kind`, `at`).

#### `model_reviews` (ADR-138, migration 0006)
| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | `bigint` identity | no | | PK |
| `kind` | `text` | no | | `pick`, `run`, `scoring` (CHECK) |
| `run_id` | `text` | yes | | FK `runs`; NULL for scoring reviews |
| `recommendation_id` | `text` | yes | | FK `recommendations`; set for pick reviews |
| `symbol` | `text` | yes | | pick reviews |
| `trade_date` | `date` | yes | | |
| `config_hash` | `text` | yes | | scoring config the review read |
| `status` | `text` | no | | `accepted`, `rejected`, `error`, `skipped` (CHECK); only `accepted` rows are served |
| `model` | `text` | yes | | model name the gateway reported |
| `prompt_version` | `text` | no | | e.g. `review-v1` |
| `body` | `jsonb` | no | `'{}'` | the accepted review (stance, summary, concerns, or suggestions); empty unless accepted |
| `rejection_reasons` | `jsonb` | no | `'[]'` | guard and shape problems, labels only |
| `tokens_in`, `tokens_out` | `integer` | yes | | |
| `latency_ms` | `double precision` | yes | | |
| `created_at` | `timestamptz` | no | `now()` | |

Append-only (5.3). Index on (`kind`, `run_id`) and (`symbol`). Advisory only: nothing in scoring, ranking, selection, narratives or paper trading reads this table.

### 5.2 `backtests` schema

| Table | Columns (type, null) | Keys and notes |
|---|---|---|
| `backtests.backtest_runs` | `id text` no; `from_date date` no; `to_date date` no; `config_hash text` no FK `public.config_versions`; `code_version text` no; `state text` no (`running`, `completed`, `failed`); `created_at timestamptz` no default `now()`; `finished_at timestamptz` yes; `tickers integer` no; `summary jsonb` no default `'{}'`; `error_detail text` yes | PK `id`. `hypothetical` is implicit for every row and always emitted as true |
| `backtests.picks` | `backtest_id text` no FK; `trade_date date` no; `symbol text` no; `side text` no; `rank smallint` no; `display_score numeric(4,1)` no; `confidence double precision` no; `band text` no; `evidence jsonb` no; `entry_price double precision` yes; `entry_date date` yes | PK (`backtest_id`, `trade_date`, `side`, `rank`) |
| `backtests.outcomes` | `backtest_id text` no; `trade_date date` no; `side text` no; `rank smallint` no; `horizon_days smallint` no; `pick_return`, `benchmark_return`, `excess_return double precision` no | PK (`backtest_id`, `trade_date`, `side`, `rank`, `horizon_days`), FK to `backtests.picks` |
| `backtests.equity_curve` | `backtest_id text` no; `date date` no; `strategy_equity double precision` no; `benchmark_equity double precision` no | PK (`backtest_id`, `date`) |

Backtest tables are deletable with `supertrends backtest --delete ID` (they are hypothetical and not part of the published record).

### 5.3 Append-only rules

A single trigger function `supertrends_reject_mutation()` raises `append_only_violation` (SQLSTATE `P0001`, message names the table) on `UPDATE` or `DELETE`. It is attached `BEFORE UPDATE OR DELETE` to: `config_versions`, `run_transitions`, `indicator_snapshots`, `ticker_scores`, `factor_scores`, `narratives`, `outcomes`, `paper_order_events` (ADR-136), `model_reviews` (ADR-138).

`recommendations` uses `supertrends_recommendations_guard()`: DELETE always rejected; UPDATE allowed only when every column other than `entry_price` and `entry_date` is unchanged and `OLD.entry_price IS NULL AND NEW.entry_price IS NOT NULL`.

`runs` uses `supertrends_runs_guard()`: DELETE rejected; state may only move forward along section 8 edges; `published_at` may only be set together with `state = 'published'`; a run in a terminal state is immutable except `superseded_by` set once from NULL.

Retention deletes (`bars_intraday`, `provider_calls`) are on tables without the trigger. No migration may drop or weaken these triggers without an ADR.

### 5.4 Migrations

- Alembic, revisions in `migrations/versions/`, one revision per schema change, named `NNNN_short_description.py` with a sequential prefix.
- `supertrends db migrate` runs `alembic upgrade head` under the advisory lock `hashtext('supertrends.migrate')` so concurrent migration Jobs serialize.
- Expand and contract: a revision released in version N must leave the schema usable by version N-1 (add nullable columns or columns with defaults, add tables, backfill in a later release; drop or rename only one release after the code stopped using it). This makes `helm rollback` safe without a down migration.
- `downgrade` is implemented for every revision and tested (`upgrade head` then `downgrade base` on an empty database in CI), but production rollback never runs downgrades.
- `/readyz` returns 503 while the database revision is missing or a known revision below the head bundled in the image. A revision the image does not know means a newer release migrated further (a rollback keeps the newer schema); expand and contract keeps it usable, so `/readyz` is ready and logs `schema_ahead`, and `db migrate` to head does nothing (ADR-133).
- Triggers and the `backtests` schema are created in migrations, not by SQLAlchemy `create_all`.

---

## 6. API Contract

### 6.0 Common rules (all surfaces)

- **Disclaimer.** Every HTTP payload, CLI output (text and `--json`), and MCP result that carries a pick, a score, a ranking, an analysis, or track-record or backtest statistics includes the field `"disclaimer"` with the exact text below (ADR-030). In text CLI output it is printed as the last paragraph.

  > Super Trends output is general market analysis generated by an algorithm from technical and fundamental data. It is not investment advice, not a recommendation tailored to you, and not an offer to buy or sell any security. The algorithm can be and often is wrong. Past and backtested performance does not predict future results. You are responsible for your own decisions.

- **Hypothetical label.** Every backtest payload carries `"hypothetical": true` and a `"label": "Backtest (hypothetical)"`.
- **Rounding.** Scores, weights, contributions, and returns presented at 1 decimal (returns as percent with 2 decimals in `*_pct` fields); `confidence` as an integer (ADR-030).
- **Validation.** `symbol` path and body values are uppercased, then must match `^[A-Z][A-Z0-9.\-]{0,9}$`. `date` values are `YYYY-MM-DD`, must be an XNYS session, and must not be after the last completed session. Unknown query parameters are rejected with 422. Request bodies reject additional properties.
- **IDs.** Run, recommendation, and backtest IDs are 26-character ULIDs.
- **Content type.** `application/json; charset=utf-8`; errors use `application/problem+json`.
- **Request ID.** Every response carries `X-Request-ID` (echoed if the client sent a valid one, else generated); it appears in logs and problem bodies.

### 6.1 HTTP endpoints

Base URL: the instance origin (canonical `https://supertrends.openstoke.com` on Stoke, `http://127.0.0.1:8080` locally). JSON API under `/api/v1`. The OpenAPI 3.1 document is generated by `supertrends config export-openapi` into `docs/openapi.json` and diffed in CI; it must agree with this section.

**Authentication.** Read endpoints: none (protected by the network boundary and the Host allowlist). Write endpoints: `Authorization: Bearer <SUPERTRENDS_API_TOKEN>`, compared with `hmac.compare_digest`. Missing or wrong token: 401 `unauthorized` with `WWW-Authenticate: Bearer`. Writes are rate-limited per client IP to `SUPERTRENDS_WRITE_RATE_PER_MIN` (default 30) with a token bucket; excess returns 429 `rate-limited` with `Retry-After`.

**Errors (RFC 9457).** Body:

```json
{
  "type": "urn:supertrends:problem:run-in-progress",
  "title": "A run is already in progress",
  "status": 409,
  "detail": "Run 01JCX4... for 2026-11-13 is in state scoring.",
  "instance": "/api/v1/runs",
  "request_id": "6f1c2a7e9b8d4c55",
  "errors": [{"loc": ["body", "date"], "msg": "not a trading date"}]
}
```

`errors` is present only for 422. `detail` never contains a secret, a stack trace, or provider response bodies. Problem slugs:

| Status | Slug | When |
|---|---|---|
| 400 | `bad-request` | malformed JSON |
| 401 | `unauthorized` | missing or invalid bearer token on a write |
| 404 | `not-found` | unknown route, run, backtest, config hash |
| 404 | `no-published-run` | no published run for the requested date, or none yet |
| 404 | `ticker-not-found` | symbol not on the watchlist and not a benchmark |
| 405 | `method-not-allowed` | |
| 409 | `run-in-progress` | an active run exists; `detail` names it and the body adds `active_run_id` |
| 409 | `session-not-complete` | default date is a session not yet closed plus 30 minutes |
| 409 | `already-exists` | watchlist symbol or group slug exists |
| 421 | `misdirected-request` | `Host` not in the allowlist (ADR-024) |
| 422 | `validation-error` | invalid parameter or body |
| 422 | `not-a-trading-date` | date is not an XNYS session |
| 422 | `date-in-future` | date after the last completed session |
| 422 | `watchlist-full` | the 301st item |
| 422 | `symbol-unresolved` | provider reference data cannot resolve the symbol |
| 429 | `rate-limited` | write rate exceeded |
| 500 | `internal` | unhandled error (logged with request ID) |
| 503 | `not-ready` | database unreachable or migrations not at head |

Shared JSON objects (used below):

```json
// Pick (buys[], sells[]); also the item shape of also_qualified[] with "duplicates" added
{
  "rank": 1, "ticker": "ORCL", "display_score": 78.4, "band": "Buy", "confidence": 71,
  "supertrend": {"dir_d": 1, "dir_w": 1, "bars_since_flip": 3, "line": 212.4},
  "regime": "trending", "flags": [], "days_on_list": 1,
  "invalidation": {"level": 212.4, "rule": "daily close below the Supertrend line"},
  "expected_1d_move": 4.1,
  "top_factors": [{"id": "supertrend", "contribution": 23.4}, {"id": "macd", "contribution": 9.1}],
  "narrative": {"text": "...", "source": "llm", "model": "..."},
  "ribbon": "UUUUDDDUUU",
  "recommendation_id": "01JCX...",
  "entry_price": null,
  "name": "Oracle Corporation", "event_risk": true, "days_to_earnings": 2, "earnings_date": "2026-11-17"
}

// Pick: `name` is the company or fund name, `event_risk` mirrors the event_risk flag,
// `days_to_earnings` the trading-day distance the run scored with, `earnings_date` the next
// stored earnings date on or after the trade date; each null when unknown (S9, GD-024).

// AlsoQualified
{"ticker": "VOO", "side": "buy", "display_score": 77.9, "confidence": 70, "duplicates": "SPY", "correlation": 0.99}

// NearestMiss (per side, present only when that side has fewer picks than the max)
{"ticker": "XYZ", "display_score": 37.2, "reason": "score above the sell threshold of 35"}

// Excluded
{"ticker": "ABC", "reason": "stale"}
```

`expected_1d_move` is `atr14` in price units (Factor 8, "shown on every card"); it is always present on a Pick, never null, and is also stored in the pick's evidence document. `ribbon` is the last 60 daily Supertrend directions oldest first (`U` up, `D` down; shorter when the ticker has less history, empty with no bars; ADR-076). The same string is on every ranking item and on the analysis payload. `top_factors` has the 3 largest absolute contributions. `flags` values: `event_risk`, `weekly_disagrees`, `high_volatility`, `degraded_data`, `daily_estimate_flow`.

---

#### GET `/healthz`
Auth: none. Host check exempt. Liveness only (no database access).
Response 200:
```json
{"status": "ok", "version": "1.0.0", "commit": "abc1234"}
```

#### GET `/readyz`
Auth: none. Host check exempt.
Response 200 `{"status": "ready", "migrations": "head"}`, or `"migrations": "ahead"` when the database is at a revision newer than this build (ADR-133). Response 503 (problem `not-ready`) with `reason` `database_unreachable` or `migrations_behind`.

#### GET `/metrics`
Auth: none (cluster-internal; NetworkPolicy limits callers to the monitoring namespace). Host check exempt. Response 200 Prometheus text format 0.0.4 (section 11).

#### GET `/api/v1/recommendations/latest`
Auth: none. Returns the latest current published run (section 4.3).
Response 200:
```json
{
  "date": "2026-11-13",
  "run_id": "01JCX...",
  "published_at": "2026-11-13T22:34:10Z",
  "market_regime": "risk_on",
  "config": {"version": 1, "hash": "sha256:..."},
  "buys": [ /* Pick, max selection.max_buys */ ],
  "sells": [ /* Pick, max selection.max_sells */ ],
  "also_qualified": [ /* AlsoQualified */ ],
  "nearest_miss": {"buy": null, "sell": {"ticker": "XYZ", "display_score": 37.2, "reason": "score above the sell threshold of 35"}},
  "excluded": [{"ticker": "ABC", "reason": "stale"}],
  "summary": {"tickers_total": 200, "tickers_scored": 196, "tickers_excluded": 4, "narrative_llm": 4, "narrative_template": 1},
  "superseded_runs": [],
  "disclaimer": "Super Trends output is general market analysis ..."
}
```
Errors: 404 `no-published-run` (fresh install).

#### GET `/api/v1/recommendations?date=YYYY-MM-DD`
Auth: none. `date` required. Same response as `latest` for the current published run of that date; `superseded_runs` lists earlier published run IDs for the date with their `published_at`. Errors: 404 `no-published-run`, 422 `validation-error`, `not-a-trading-date`, `date-in-future`.

#### GET `/api/v1/rankings?date=&limit=&offset=&group=`
Auth: none. `date` optional (default latest published run date); `limit` 1..300 default 50; `offset` >= 0 default 0; `group` optional group slug.
Response 200:
```json
{
  "date": "2026-11-13", "run_id": "01JCX...", "config": {"version": 1, "hash": "sha256:..."},
  "total": 196, "limit": 50, "offset": 0,
  "items": [
    {"rank": 1, "ticker": "ORCL", "display_score": 78.4, "band": "Buy", "confidence": 71,
     "composite": 56.8, "regime": "trending", "st_dir_d": 1, "st_dir_w": 1, "bars_since_flip": 3,
     "candidate": "buy", "picked": "buy", "flags": [], "groups": ["ai-infra"],
     "ribbon": "UUUUDDDUUU", "name": "Oracle Corporation", "relative_volume": 1.23,
     "data_quality": "ok"}
  ],
  "excluded": [{"ticker": "ABC", "reason": "stale"}],
  "disclaimer": "..."
}
```
`picked` is `buy`, `sell`, `also_qualified`, or null. `name`, `relative_volume` (session volume over its 20-day average, 2 places) and `data_quality` are null when unknown (S9, GD-024). `ribbon` is the last 60 daily Supertrend directions (`U` or `D`, oldest first, empty without stored bars), computed at read time from one batched bars query for the page (ADR-076); the example is truncated. Errors: 404 `no-published-run`, 404 `not-found` (group), 422.

#### GET `/api/v1/tickers/{symbol}/analysis?date=`
Auth: none. `date` optional (default latest published run date).
Response 200:
```json
{
  "ticker": "ORCL", "name": "Oracle Corp", "date": "2026-11-13", "run_id": "01JCX...",
  "status": "scored", "data_quality": "ok",
  "display_score": 78.4, "composite": 56.8, "band": "Buy", "confidence": 71,
  "regime": "trending", "market_regime": "risk_on",
  "supertrend": {"dir_d": 1, "dir_w": 1, "bars_since_flip": 3, "line": 212.4, "distance_atr": 1.2},
  "ripster": {"bias": 1, "stack": 1, "bars_since_stack_flip": 12, "c2_dir": 1, "c3_dir": 1, "c3_top": 210.8, "c3_bot": 206.3, "dir_w": 1},
  "thresholds": {"buy": 65.0, "sell": 30.0},
  "candidate": "buy", "picked": {"side": "buy", "rank": 1, "recommendation_id": "01JCX..."},
  "factors": [
    {"id": "supertrend", "score": 100.0, "base_weight": 20.0, "weight": 23.4, "contribution": 23.4,
     "quality": "ok", "reasons": ["Daily Supertrend flipped up 3 bars ago", "Weekly Supertrend agrees"]}
  ],
  "adjustments": ["trending regime"],
  "flags": [],
  "levels": {"support": [215.1, 208.7], "resistance": [229.5, 236.0], "fib": {"61.8": 214.2}, "cloud_34_50": [206.3, 210.8], "next_target": 236.0},
  "invalidation": {"level": 212.4, "rule": "daily close below the Supertrend line"},
  "expected_1d_move": 4.1,
  "event_risk": false, "days_to_earnings": 12,
  "fundamentals": {"score": 42.0, "quality": "ok", "items": [{"name": "revenue_growth_score", "value": 12.0, "unit": "points", "reason": "Revenue growth YoY 12.0%"}]},
  "order_flow": {"label": "estimated order flow", "quality": "intraday_estimate"},
  "narrative": {"text": "...", "source": "template", "model": null},
  "ribbon": "UUUUDDDUUU",
  "config": {"version": 1, "hash": "sha256:..."},
  "disclaimer": "..."
}
```
`ribbon` is the same 60-character string as on a Pick (ADR-076); it is present for scored, excluded and `not_in_run` tickers (empty string without stored bars). For an excluded ticker: `status: "excluded"`, `exclusion_reason`, and score fields null. `narrative` is present only for picks. `event_risk` is true when the stored flags carry `event_risk` (FR-319); `days_to_earnings` is the trading-day countdown stored with the fundamentals factor evidence (S5-T04), null when no date is known; `fundamentals` is the stored factor as scored (null for an excluded or `not_in_run` ticker) and its `items` are the stored evidence items. All three are read from stored rows, never recomputed (S5-T06). Errors: 404 `ticker-not-found`, 404 `no-published-run`, 422.

#### GET `/api/v1/tickers/{symbol}/bars?tf=1d&from=&to=`
Auth: none. `tf` is `1d` (default), `1w`, or `5m`; `from`, `to` dates (default: last 252 sessions ending at the latest stored bar; max span 1260 sessions for `1d`/`1w`, 30 sessions for `5m`).
Response 200 (arrays truncated to one element; every overlay key is always present and is an empty list when there is nothing to draw, including when the ticker has no bars):
```json
{
  "ticker": "ORCL", "tf": "1d", "from": "2025-11-13", "to": "2026-11-13",
  "bars": [{"t": "2026-11-13", "o": 220.1, "h": 224.0, "l": 219.2, "c": 223.5, "v": 9123000}],
  "overlays": {
    "supertrend": [{"t": "2026-11-13", "value": 212.4, "dir": 1}],
    "supertrend_flips": [{"t": "2026-11-10", "dir": 1, "value": 211.9}],
    "sma_20": [{"t": "2026-11-13", "value": 218.0}], "sma_50": [], "sma_200": [],
    "ripster_c1": [{"t": "2026-11-13", "top": 222.4, "bot": 221.9, "dir": 1, "state": "bullish"}],
    "ripster_c2": [{"t": "2026-11-13", "top": 221.9, "bot": 220.4, "dir": 1, "state": "bullish"}],
    "ripster_c3": [{"t": "2026-11-13", "top": 210.8, "bot": 206.3, "dir": 1, "state": "bullish"}],
    "ripster_c4": [{"t": "2026-11-13", "top": 205.1, "bot": 203.9, "dir": 1, "state": "bullish"}],
    "ripster_c5": [{"t": "2026-11-13", "top": 196.0, "bot": 194.2, "dir": -1, "state": "bearish"}],
    "macd": [{"t": "2026-11-13", "line": 2.1, "signal": 1.7, "hist": 0.4}],
    "rsi": [{"t": "2026-11-13", "value": 61.3}],
    "divergences": [{"t": "2026-10-28", "kind": "bearish", "type": "regular", "indicator": "rsi", "confirmed_t": "2026-11-04"}],
    "volume_flow": [{"t": "2026-11-13", "buy": 5400000.0, "sell": 3723000.0, "quality": "daily_estimate", "label": "estimated"}],
    "fibonacci": [{"ratio": 0.618, "price": 214.2, "kind": "retracement"}, {"ratio": 1.272, "price": 241.5, "kind": "extension"}],
    "support": [{"price": 215.1, "strength": 2.71, "strength_label": "strong", "touches": 3, "kind": "cluster"}],
    "resistance": [{"price": 229.5, "strength": 0.8, "strength_label": "weak", "touches": 1, "kind": "high52"}]
  }
}
```
Overlay contract (ADR-076; DESIGN 6.1 and 9.2 own what is drawn):

| Key | Element | Notes |
|---|---|---|
| `supertrend` | `{t, value, dir}` | `dir` 1 up, -1 down; price-unit line value |
| `supertrend_flips` | `{t, dir, value}` | Each bar where `dir` differs from the previous point; `dir` is the new direction |
| `sma_<n>` | `{t, value}` | One key per `sma.periods` of the active config (20, 50, 200) |
| `ripster_c1` to `ripster_c5` | `{t, top, bot, dir, state}` | Cloud pairs from `ripster.clouds`: c1 8/9, c2 5/12, c3 34/50, c4 72/89, c5 180/200. `state` is `bullish` when `dir` is 1, else `bearish` |
| `macd` | `{t, line, signal, hist}` | `macd.fast`, `slow`, `signal` periods; points start once all three exist |
| `rsi` | `{t, value}` | RSI with `mean_reversion.rsi_length` (14); the UI draws the 30 and 70 reference lines |
| `divergences` | `{t, kind, type, indicator, confirmed_t}` | `kind` `bullish` or `bearish`; `type` `regular` or `hidden`; `indicator` `rsi` or `macd_hist`; `t` is the date of the later pivot (where to draw), `confirmed_t` the first date the divergence was knowable (pivot width bars later, never after the last bar). Pivot width, window and recency come from `divergence.*` (weekly width for `tf=1w`) |
| `volume_flow` | `{t, buy, sell, quality, label}` | Estimated split with `buy + sell == volume`. `label` is always `estimated`; `quality` is `daily_estimate` (the close-location split on daily bars). Intraday-quality flow stays in the analysis snapshot |
| `fibonacci` | `{ratio, price, kind}` | No `t`. Levels of the latest completed ZigZag leg as of the last bar in range: retracements 0.236, 0.382, 0.5, 0.618, 0.786 and extensions 1.272, 1.618; empty when no leg is confirmed |
| `support`, `resistance` | `{price, strength, strength_label, touches, kind}` | No `t`. As of the last bar in range, nearest first. `strength` is the sum of recency weights of the touches (0.3 to 1 per touch); `strength_label` is `strong` at 2.5 or more, `moderate` at 1.5 or more, else `weak`; `kind` is `cluster`, `high52` or `low52` |

`from` and `to` limit the time series points (`t` between them); levels are computed as of the last bar on or before `to`. Overlays are computed over all stored history up to `to` so indicators are warmed up, never past it (no look-ahead), then cut to the range. For `tf=1w` the weekly series is used for every overlay. For `tf=5m` every key is present and empty. Overlay values are NaN-free (warm-up points omitted). The overlays are presentation only and never feed a score. No disclaimer (no pick or score). Errors: 404 `ticker-not-found`, 422.

#### GET `/api/v1/tickers/{symbol}/history?from=&to=&limit=`
Auth: none. `limit` 1..500 default 120 (most recent first).
Response 200:
```json
{
  "ticker": "ORCL",
  "scores": [{"date": "2026-11-13", "run_id": "01JCX...", "display_score": 78.4, "band": "Buy", "confidence": 71, "regime": "trending", "status": "scored"}],
  "picks": [{"date": "2026-11-13", "side": "buy", "rank": 1, "recommendation_id": "01JCX...", "entry_price": null, "outcomes": {"1": null, "5": null, "10": null, "20": null}}],
  "disclaimer": "..."
}
```
Only current published runs are included (superseded reruns never appear). `scores` includes excluded days (`status: "excluded"`, null score, band and confidence). `confidence` is an integer 0 to 100. Each `outcomes` horizon is `null` until measured, then `{"pick_pct", "benchmark_pct", "excess_pct"}` in percent (the same object as `/track-record`). `limit` applies to `scores` and to `picks` separately; `from`/`to` are inclusive trade dates (`from` after `to` is 422). Unknown parameters are 422. Errors: 404 `ticker-not-found`, 422.

#### GET `/api/v1/watchlist`
Auth: none.
Response 200:
```json
{
  "id": 1, "name": "default", "count": 200, "max": 300,
  "groups": [{"slug": "ai-infra", "name": "AI Infra", "position": 0, "symbols": ["NVDA", "ORCL"]}],
  "items": [{"symbol": "ORCL", "name": "Oracle Corp", "type": "stock", "scored": true, "resolution": "resolved", "resolution_reason": null, "added_at": "2026-11-01T12:00:00Z", "groups": ["ai-infra"]}],
  "benchmarks": ["SPY", "QQQ"]
}
```

#### POST `/api/v1/watchlist/items`
Auth: token. Body `{"symbol": "ORCL", "groups": ["ai-infra"]}` (`groups` optional, existing slugs).
Response 201 with the item object and `Location: /api/v1/watchlist`. Errors: 401, 409 `already-exists`, 422 `validation-error`, `watchlist-full`, `symbol-unresolved`, 429.

#### DELETE `/api/v1/watchlist/items/{symbol}`
Auth: token. Removes the item and its memberships; history is kept. Removing SPY or QQQ removes them from the watchlist only (they stay ingested as benchmarks). Response 204. Errors: 401, 404 `not-found`, 429.

#### PUT `/api/v1/watchlist/items/{symbol}/groups` (ADR-025)
Auth: token. Body `{"groups": ["ai-infra", "megacap"]}` replaces the item's memberships (empty list allowed). Response 200 item object. Errors: 401, 404, 422 (unknown slug), 429.

#### POST `/api/v1/watchlist/groups` (ADR-025)
Auth: token. Body `{"slug": "ai-infra", "name": "AI Infra", "position": 0}`. Response 201 group object. Errors: 401, 409 `already-exists`, 422, 429.

#### DELETE `/api/v1/watchlist/groups/{slug}` (ADR-025)
Auth: token. Deletes the group and memberships, never the items. Response 204. Errors: 401, 404, 429.

#### POST `/api/v1/watchlist/seed` (S9, GD-023)
Auth: token. No body. Fills an empty default watchlist from the configured seed (`SUPERTRENDS_WATCHLIST_SEED`), creating missing seed groups, or creates the default watchlist when none exists. Response 200 watchlist object (as `GET /api/v1/watchlist`). Errors: 401, 409 `already-exists` (a ticker remains; owner edits are never undone), 422 (query parameter), 429.

#### GET `/api/v1/runs?limit=&before=`
Auth: none. `limit` 1..200 default 30; `before` optional run ID cursor.
Response 200:
```json
{
  "items": [{"id": "01JCX...", "trade_date": "2026-11-13", "state": "published", "trigger": "schedule",
             "created_at": "...", "started_at": "...", "finished_at": "...", "published_at": "...",
             "superseded_by": null, "config_hash": "sha256:...", "duration_seconds": 312.4,
             "error_code": null, "picks": {"buy": 3, "sell": 1}}],
  "next_before": "01JCW..."
}
```

#### GET `/api/v1/runs/{id}`
Auth: none.
Response 200: the list item fields plus
```json
{
  "transitions": [{"seq": 1, "from": null, "to": "queued", "at": "..."}, {"seq": 2, "from": "queued", "to": "ingesting", "at": "..."}],
  "summary": {"tickers_total": 200, "tickers_scored": 196, "excluded": [{"ticker": "ABC", "reason": "stale"}],
              "narrative": {"llm": 4, "template": 1}, "provider_calls": 214, "rate_limit_waits_seconds": 0.0},
  "error_detail": null,
  "code_version": "1.0.0 (abc1234)"
}
```
No disclaimer (no picks). Errors: 404 `not-found`.

#### POST `/api/v1/runs`
Auth: token. Body `{"date": "2026-11-13"}` (optional; `{}` allowed).
Responses: 202 `{"run_id": "01JCX...", "state": "queued", "trade_date": "2026-11-13"}` with `Location`; 200 `{"run_id": null, "state": "market_closed", "trade_date": "2026-11-14"}` (ADR-022). Errors: 401, 409 `run-in-progress` (body includes `active_run_id`), 409 `session-not-complete`, 422 `not-a-trading-date` / `date-in-future`, 429.

#### GET `/api/v1/track-record?from=&to=&side=&band=&config=&limit=&offset=` (ADR-101)
Auth: none. `from`/`to` dates on `trade_date` (inclusive, default all; `from` after `to` is 422); `side` `buy` | `sell` (default both); `band` one of `Strong Buy`, `Buy`, `Neutral, leaning up`, `Neutral, leaning down`, `Sell`, `Strong Sell`; `config` a config hash (`sha256:` plus 64 hex), matched against the hash of the run that published the pick; `limit` 1..500 default 100 and `offset` >= 0 page only `picks`. Unknown parameters are 422.
Only picks of currently published runs count (a superseded run's picks are excluded). Statistics and `distributions` cover every pick that matches the filters, never only the page. Percent values are percent (`0.41` is 0.41 percent); `hit_rate` is a fraction.
Response 200:
```json
{
  "filters": {"from": null, "to": null, "side": null, "band": null, "config": null},
  "benchmark": "SPY",
  "stats": [
    {"side": "buy", "horizon_days": 5, "band": null, "n": 42, "small_sample": false,
     "hit_rate": 0.548, "mean_excess_pct": 0.41, "median_excess_pct": 0.22,
     "worst": {"ticker": "XYZ", "date": "2026-10-02", "excess_pct": -9.81, "recommendation_id": "01J..."}}
  ],
  "distributions": [{"side": "buy", "horizon_days": 5,
                     "bins": [{"from_pct": null, "to_pct": -10.0, "count": 1}, {"from_pct": -10.0, "to_pct": -9.0, "count": 0}]}],
  "picks": [{"recommendation_id": "01J...", "date": "2026-10-02", "ticker": "XYZ", "side": "buy", "rank": 1, "band": "Buy",
             "display_score": 71.2, "confidence": 58, "config_hash": "sha256:...", "entry_price": 51.2, "entry_date": "2026-10-05",
             "outcomes": {"1": {"pick_pct": -1.2, "benchmark_pct": 0.1, "excess_pct": -1.3}, "5": null, "10": null, "20": null}}],
  "picks_total": 84, "limit": 100, "offset": 0,
  "disclaimer": "..."
}
```
`stats` holds, for each requested side and each horizon 1, 5, 10, 20, one overall row (`band` null) followed by one row per band that has picks of that side (sorted by band name). Every row carries `n`, and `small_sample` is true when `n` is below `track_record.small_sample` (20). A buy is a hit when `excess` > 0, a sell when `excess` < 0, and exactly 0 is a hit on neither side. `mean_excess_pct` and `median_excess_pct` are the raw excess (pick minus SPY), not sign-flipped for sells. `worst` is the lowest excess for a buy and the highest excess for a sell, null when `n` is 0. `distributions` has one entry per requested side and horizon with 22 fixed bins `[from_pct, to_pct)` of 1 percentage point from -10 to +10 plus open-ended bins (null edge) below and above; they count the same samples as `n`. `picks` is newest first (trade date descending, then side, then rank), includes picks whose outcomes are not yet measured (`null` per horizon), and holds losers and winners alike. Empty ranges return 200 with `n: 0`, `hit_rate`, `mean_excess_pct` and `median_excess_pct` of 0, `worst: null`, `small_sample: true`, and `picks: []`. Errors: 422.

#### GET `/api/v1/backtests?limit=` (ADR-025)
Auth: none. `limit` 1..100 default 20. Response 200 `{"items": [{"id", "from_date", "to_date", "config_hash", "state", "created_at", "finished_at", "tickers"}], "hypothetical": true, "label": "Backtest (hypothetical)", "disclaimer": "..."}`.

#### GET `/api/v1/backtests/{id}` (ADR-025)
Auth: none. Response 200 `{"id", "from_date", "to_date", "config": {"version", "hash"}, "state", "stats": [ /* same shape as track-record stats */ ], "equity_curve": [{"date", "strategy", "benchmark"}], "picks_count": 0, "hypothetical": true, "label": "Backtest (hypothetical)", "disclaimer": "..."}`. Errors: 404.

#### GET `/api/v1/backtests/{id}/rules` (ADR-143)
Auth: none. Response 200 `{"id", "from_date", "to_date", "signals", "rules_version", "rules_hash", "variants": [{"variant", "entry", "exit", "entry_rule", "exit_rule", "baseline", "trades", "win_rate", "avg_r", "expectancy_pct", "profit_factor", "total_return_pct", "cagr_pct", "max_drawdown_pct", "avg_hold_sessions", "stopped_at_loss_pct", "mfe_captured", "avg_entry_distance_atr", "open_at_end", "deferred_fills", "skipped": {"reason": n}}], "hypothetical": true, "label": "Entry and exit rules backtest (hypothetical)", "disclaimer": "..."}`. A backtest stored without a rules comparison returns `variants: []` and `signals: 0`. `win_rate` and `mfe_captured` are fractions; the other `_pct` fields are percent. Errors: 404.

#### GET `/api/v1/config/scoring`
Auth: none. Response 200 `{"version": 1, "hash": "sha256:...", "document": { /* validated scoring.yaml as JSON */ }, "loaded_at": "..."}`.

#### GET `/api/v1/config/scoring/{hash}` (ADR-025)
Auth: none. `hash` is `sha256:<64 hex>`. Response 200 `{"version", "hash", "document", "first_seen_at"}`. Errors: 404 (`config-not-found`), 422. Implemented in S5-T07 over `config_versions` (`PgStore.config_version`).

#### GET `/api/v1/status`
Auth: none.
Response 200:
```json
{
  "version": "1.0.0", "commit": "abc1234", "env": "prod",
  "license": {"notice": "Copyright Serverless Ventures LLC. Noncommercial use only.", "spdx": "PolyForm-Noncommercial-1.0.0", "source_url": "https://github.com/mohnishbasha/stokeai-trading-supertrends"},
  "demo": false,
  "latest_run": {"id": "01JCX...", "trade_date": "2026-11-13", "state": "published", "published_at": "..."},
  "active_run": null,
  "last_completed_session": "2026-11-13",
  "data_freshness": {"latest_bar_date": "2026-11-13", "stale_tickers": 0, "seconds_since_session_close": 6010},
  "providers": {"market": {"name": "massive", "status": "ok", "last_success_at": "2026-11-13T22:31:02Z", "capabilities": {"intraday": true, "trades": false, "adjusted": true}},
                "fundamentals": {"name": "massive", "status": "ok", "last_success_at": "2026-11-13T22:31:40Z"}},
  "llm": {"provider": "openai_compatible", "model": "...", "status": "ok", "last_success_at": "2026-11-13T22:33:58Z", "template_fallback_last_run": 0.2},
  "scoring": {"version": 1, "hash": "sha256:..."},
  "next_scheduled_run": "2026-11-16T17:30:00-05:00"
}
```
Field semantics used by clients for freshness and stale detection (docs/DESIGN.md StaleBanner and ProviderStatus read exactly these names):
- `latest_run`: the most recent run in any state (`id`, `trade_date`, `state`, `published_at`, null until published); `state: "failed"` drives the `run_failed` banner. null on a fresh install.
- `active_run`: null, or `{"id", "trade_date", "state"}` for the run currently queued or executing (`state` is the current step, for example `scoring`); drives the `run_in_progress` banner.
- `last_completed_session`: the latest XNYS session that closed at least 30 minutes ago. A page payload whose `date` (or `trade_date`) is earlier than this value is stale (`behind` banner).
- `data_freshness.latest_bar_date`: the latest stored daily bar date across scored tickers; `data_freshness.stale_tickers`: tickers with data quality `stale` in the latest run; `data_freshness.seconds_since_session_close`: seconds since `last_completed_session` closed.
- `providers.market.status`, `providers.fundamentals.status`, `llm.status`: health (values below); `last_success_at`: timestamp of the last successful call, null if none recorded; `llm.template_fallback_last_run`: share of picks in the latest run whose narrative fell back to the template (0..1), null if no run.

Provider and LLM `status` values: `ok`, `degraded`, `unconfigured`, `unreachable`. Status checks are cached for 60 s and never send secrets in the response. No disclaimer (no pick).

As built (S7-T01, `supertrends.api.routes.status`): health is derived from stored facts only, so no request reaches a vendor or the LLM and no cache is needed. Market and fundamentals: `fixture` is `ok`; a vendor without its key is `unconfigured`; a vendor whose most recent `provider_calls` row is not 2xx is `degraded`; otherwise `ok`. `last_success_at` is the newest 2xx `provider_calls.ts` of that provider. `capabilities` is null. LLM: `template` is `unconfigured` (`model` null); `openai_compatible` is `degraded` when `template_fallback_last_run` is at least 0.5, otherwise `ok`; `last_success_at` is the latest published run's `published_at` when it used the LLM at least once. `unreachable` is reserved for a future live probe and is not produced. `next_scheduled_run` is the next firing of `SUPERTRENDS_RUN_CRON` in America/New_York. `PgStore.status_facts()` supplies the facts.

#### GET `/api/v1/trades?run_date=&status=&symbol=&limit=&offset=` (ADR-136)
Auth: none. Response 200 `{"filters": {"run_date", "status", "symbol"}, "items": [PaperTrade], "total", "limit", "offset", "paper_notice", "disclaimer"}`. `PaperTrade` carries the pick link (`run_id`, `recommendation_id`, `trade_date`, `symbol`, `side`), `status`, `skip_reason`, `client_ref` (the deterministic `client_order_id`), shares, entry inputs (`reference_price`, `limit_price`, `stop_price`, `invalidation_level`, `atr`), fills, `exit_reason`, `exit_price`, `realized_pl`, `last_price`, `unrealized_pl`. `limit` 1 to 200 (default 50). Newest trade date first.

#### GET `/api/v1/trades/active` (ADR-136, FR-1523)
Auth: none. Response 200 `{"as_of", "items": [ActiveTrade], "paper_notice", "disclaimer"}`. `ActiveTrade` is a `PaperTrade` plus `exit_signal` (`time`, `invalidated`, `stop`, `sell_signal`, `manual`, or null), `exit_sent`, `last_close`, `supertrend_line`, `sessions_held`, `stop_distance_pct`, `line_distance_pct`, `current_stop` (the resting stop: planned, or raised by FR-1526). `exit_signal` comes from the same function the daily run uses.

#### GET `/api/v1/trades/journal?symbol=&outcome=&limit=&offset=` (ADR-136, FR-1522)
Auth: none. Response 200 `{"filters": {"symbol", "outcome"}, "items": [JournalEntry], "total", "limit", "offset", "paper_notice", "disclaimer"}`. Only trades that filled. `JournalEntry` has `order` (a `PaperTrade`), the pick (`pick_rank`, `pick_score`, `pick_confidence`, `pick_band`), `risk_per_share`, `initial_risk_usd`, `slippage`, `r_multiple`, `return_pct`, `sessions_held`, `current_stop`, `fill_in_regular_hours`, `exit_in_regular_hours`, and `events` (`kind`, `at`, `detail` with allowlisted keys only). `outcome` is `open` or `closed`. Newest fill first.

#### GET `/api/v1/trades/summary` (ADR-136)
Auth: none. Response 200 `{"stats": {"n", "small_sample", "realized_pl", "win_rate", "avg_win", "avg_loss", "expectancy", "max_drawdown", "wins", "losses"}, "unrealized_pl", "open_positions", "exits_by_reason": {"time": 2}, "track_record": {"horizon_days": 5, "n", "hit_rate", "small_sample"}, "paper_notice", "disclaimer"}`. `small_sample` is n below the track record's `small_sample_n` (20).

#### GET `/api/v1/trading/status` (ADR-136)
Auth: none. Response 200 `{"gate": "off"|"key_missing"|"on", "enabled", "key_configured", "paper_only": true, "base_url": "https://paper-api.alpaca.markets", "rules": {...}, "breaker": {"tripped", "peak_equity", "equity", "drawdown_pct", "limit_pct"}, "last_sync_at", "last_error", "last_error_at", "paper_notice", "disclaimer"}`. Never returns a key. No trading path has a write method: orders are placed only by the daily run and closed only by the CLI.

#### GET `/api/v1/demo` (S4-T09)
Auth: none. Only in demo mode (`SUPERTRENDS_DEMO=1`); otherwise 204 No Content (not a 404, which the browser would log as a console error on every page). Response 200:
```json
{"banner": "DEMO DATA: synthetic prices, not real markets", "checked_at": "2026-11-16T22:00:00Z",
 "functions": [{"function": "Ingest and data quality flags", "sprint": 3, "screen": "/runs", "status": "PASS", "detail": "excluded: FXZ (no_data)"}]}
```
One item per demo-matrix row (section 10) in matrix order; `status` is `PASS`, `FAIL`, or `SKIP`; `screen` is the UI route that shows the function (`/ticker/{first checked ticker}` for ticker rows). The checks are read-only GETs the app sends to itself over loopback (`http://127.0.0.1:<bind port>` with the first allowed host); the result is cached for 30 s. No disclaimer (no pick).

#### POST `/mcp`
Auth: token for every request on HTTP (read and write tools alike, per the security guidelines). MCP streamable HTTP transport in stateless JSON-response mode. `GET /mcp` and `DELETE /mcp` return 405. Unauthenticated calls return 401 before any MCP processing. Tools in section 6.3.

#### Static UI routes
- GET `/assets/{file}`: hashed bundle files, `Cache-Control: public, max-age=31536000, immutable`; 404 problem if missing.
- GET `/{path}` (any path whose first segment is not `api`, `mcp`, `assets`, `healthz`, `readyz`, `metrics`, `docs`, `redoc`, or `openapi.json`, and whose last segment has no file extension, or which lies under the client route prefix `/ticker/`, where symbols such as `BRK.B` contain a dot): a file from `ui/dist` when one matches, else `index.html` with 200 (SPA fallback, so `/ticker/NVDA`, `/date/2026-11-27`, and `/watchlist` survive a refresh). `index.html` and other non-asset files carry `Cache-Control: no-cache`. Outside `/ticker/`, a missing file with an extension (`/missing.png`) is a 404 problem, not `index.html`. Non-GET methods are 405. Implemented by `supertrends.api.ui.SpaStaticFiles` mounted last, so every API route wins.
- Security headers on every response, including probe, error, and 421 responses (`supertrends.api.security_headers.SecurityHeadersMiddleware`, outermost): `Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Cross-Origin-Opener-Policy: same-origin`, `Permissions-Policy: camera=(), microphone=(), geolocation=()`. UI constraints that follow: no inline script, no inline `<style>`, no `style=` attributes in markup (styles set through the CSSOM are allowed), no external fonts, images, or APIs. HSTS is added by the ingress where TLS terminates.

Endpoint count: 19 from Appendix C, 6 added by ADR-025, 1 added by S4-T09 (`GET /api/v1/demo`), 3 added by ADR-136 (trades, trades summary, trading status), 2 static routes: 31 operations. `/mcp` (6.3, S7-T02) sits outside `/api/v1`, is excluded from the OpenAPI document, and is not counted here.

### 6.2 CLI commands

Program: `supertrends` (Typer), entry point `supertrends.cli.app:main`. Every command has `--help`. Output is human-readable text by default; commands marked `--json` print exactly one JSON document to stdout that validates against the corresponding API response schema (the same pydantic model). Logs go to stderr as JSON lines; stdout carries only results.

**Global options** (before the command): `--version` (prints `supertrends {VERSION} ({commit})` and the line `Copyright Serverless Ventures LLC. Noncommercial use only. {SUPERTRENDS_SOURCE_URL}`, exit 0), `--api-url URL` (remote mode; env `SUPERTRENDS_API_URL`), `--log-level LEVEL` (env `SUPERTRENDS_LOG_LEVEL`), `--config PATH` (scoring config, env `SUPERTRENDS_SCORING_CONFIG`).

**Modes.** Local mode (no `--api-url`): talks to Postgres through `SUPERTRENDS_DATABASE_URL`. The read commands (`today`, `analyze`, `rank`, `status`, `track-record`, `config show --json`) and the MCP tools run the API app in process (`supertrends.cli.client`, Starlette `TestClient` on `http://localhost` with the configured token), so their `--json` output is the API body (ADR-107); `watchlist`, `run daily`, `ingest`, `backtest` and the `db` commands call the service functions directly. Remote mode (`--api-url`): calls the HTTP API (`supertrends.cli.client`, `supertrends.cli.remote`); every request sends `Authorization: Bearer $SUPERTRENDS_API_TOKEN` when the variable is set, and the API requires it for writes. Commands marked "local only" exit 2 with a message in remote mode.

API errors map to exit codes in one place (`supertrends.cli.client.exit_code_for`): problem slugs `no-published-run`, `session-not-complete`, `not-ready`, `run-in-progress` and any 503 are 3; 400 and 422 are 2; every other non-2xx, including 401 and a 404 for a ticker, is 1; a transport failure (`unreachable`) is 1. The problem `slug: detail` goes to stderr.

**Exit codes** (all commands):

| Code | Meaning |
|---|---|
| 0 | success (including "market closed" and "already running for the same date") |
| 1 | error: unhandled failure, run failed, API 5xx, authentication failure |
| 2 | usage: invalid flag, argument, symbol, or date; command not available in this mode |
| 3 | not ready: database unreachable or migrations behind, no published run yet, session not complete, API not ready, active run for a different date |

| Command | Flags and arguments | Mode | Output | Notes |
|---|---|---|---|---|
| `today` | `[--date D] [--json]` | both | cards: rank, ticker, score, band, confidence, Supertrend state, invalidation, expected 1-day move, narrative; also qualified; nearest miss; disclaimer | exit 3 if no published run |
| `analyze TICKER` | `[--date D] [--json]` | both | factor table (score, weight, contribution, quality, reasons), levels, regime, adjustments, disclaimer | exit 2 invalid symbol; exit 1 on 404 with message |
| `rank` | `[--date D] [--top N] [--group SLUG] [--json]` | both | ranked table; `--top` default 20, max 300 | pages `GET /rankings` by 200; `--json` is one `RankingsResponse` with `limit` = N |
| `watchlist list` | `[--json]` | both | groups and items | |
| `watchlist add SYMBOL` | `[--group SLUG]...` | both | confirmation | remote mode needs the token |
| `watchlist remove SYMBOL` | | both | confirmation | remote mode needs the token |
| `run daily` | `[--date D] [--json] [--no-wait]` | both | local: one line per state transition, then the summary; remote: enqueues, then polls `GET /runs/{id}` every 2 s and prints transitions unless `--no-wait` | exit 0 published, market closed, or already running for the same date; exit 1 failed; exit 3 session not complete or active run for another date |
| `worker` | `[--poll-seconds N] [--once]` | local only | logs; `--once` prints `published <id>`, `failed <id>` or `idle` | ADR-020, ADR-075; `--once` processes at most one queued run then exits (tests) |
| `ingest` | `[--date D] [--symbols A,B] [--full]` | local only | per-ticker summary and data-quality counts | idempotent; `--full` refetches full adjusted history |
| `backtest` | `--from D --to D [--config PATH] [--out PREFIX] [--json]` ; `--list` ; `--delete ID` | local only | statistics table, equity summary, "Backtest (hypothetical)" header, disclaimer; files `PREFIX.json` and `PREFIX.md` | |
| `track-record` | `[--from D] [--to D] [--side buy|sell] [--band B] [--config HASH] [--refresh] [--json]` | both (`--refresh` local only) | stats table with sample sizes and "small sample" labels, disclaimer | `--refresh` runs outcome measurement (4.5) |
| `status` | `[--json]` | both | version, license notice, latest run, freshness, provider and LLM health | exit 3 if not ready: no run published yet (`latest_run` null or unpublished) or the API returns 503 |
| `serve` | `[--bind HOST:PORT] [--workers N]` | local only | logs | default bind `SUPERTRENDS_BIND`; runs uvicorn with the app factory; serves UI from `SUPERTRENDS_UI_DIR` |
| `mcp` | | both | MCP over stdio | local mode uses the database; remote mode proxies to the HTTP API with the token |
| `healthcheck` | `--url URL [--timeout S]` or `--heartbeat FILE [--max-age S]` | n/a | `ok` or reason | GET `{url}/readyz`, or the heartbeat file age (default 900 s, ADR-075); exit 0 ready, 3 not ready or stale, 1 unreachable or no heartbeat; default timeout 3 s; used by Compose health checks |
| `db migrate` | `[--revision REV]` | local only | revision applied | advisory-locked (5.4) |
| `db backup` | `--out PATH` | local only | file path and size | wraps `pg_dump --format=custom`; file mode 0600 |
| `db prune` | `[--dry-run]` | local only | rows deleted per table | ADR-031 |
| `config show` | `[--path P] [--json]` | both | active scoring config, version, hash | `--json` and remote mode print `GET /config/scoring`; local text mode reads the file (`--path`) |
| `config validate` | `[PATH]` | n/a | `valid sha256:...` or errors | exit 2 on invalid (weights not summing to 100, unknown factor ID, missing factor) |
| `config export-openapi` | `[--out PATH]` | n/a | OpenAPI 3.1 JSON to stdout or file | used by `make openapi` |
| `config export-schema` | `[--out DIR]` | n/a | JSON schemas: evidence document, scoring config, MCP tool schemas | committed under `docs/schemas/` and diffed in CI |
| `trades list` | `[--run-date D] [--status S] [--limit N] [--json]` | local only | paper trades table, paper notice, disclaimer | ADR-136 |
| `trades status` | `[--json]` | local only | gate, key configured (yes or no, never the key), breaker, rules | ADR-136 |
| `trades sync` | | local only | orders and positions read from the Alpaca paper account | sends no order while disabled; exit 3 when no paper key pair is set |
| `trades close --all` | `--yes` | local only | every Super Trends paper position closed and its open orders cancelled | exit 2 without `--yes`; exit reason `manual` |
| `trades reset-breaker` | `--yes` | local only | breaker cleared; current equity becomes the new peak | exit 2 without `--yes` |

CLI command count: 28 (counting each subcommand of `watchlist`, `db`, `config`, and `trades` separately).

Text output for picks always ends with the disclaimer paragraph. Colors are optional (`NO_COLOR` respected); buy and sell are labeled with words and arrows, never color alone.

### 6.3 MCP tools

Server name `supertrends`, version = product version. Transports: stdio (`supertrends mcp`) and streamable HTTP at `/mcp` (token). Every tool `inputSchema` and `outputSchema` is JSON Schema 2020-12 with `"additionalProperties": false` at every object level. Results are returned as `structuredContent` plus a single text content item holding the same JSON. Every tool description ends with: "Informational market analysis only. Super Trends places no trades and gives no personalized advice."

Shared definitions: `date` = `{"type": "string", "pattern": "^\\d{4}-\\d{2}-\\d{2}$"}`; `ticker` = `{"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9.\\-]{0,9}$"}` (uppercased server-side); `disclaimer` = `{"type": "string", "const": "<disclaimer text>"}`.

| Tool | Input schema | Output schema | Auth on HTTP |
|---|---|---|---|
| `supertrends_recommend` | `{"date"?: date}` | `RecommendationsResponse` (6.1 `recommendations/latest`), includes `disclaimer` | token (transport) |
| `supertrends_analyze` | `{"ticker": ticker, "date"?: date}` required `ticker` | `AnalysisResponse` (6.1 analysis), includes `disclaimer` | token |
| `supertrends_rank` | `{"date"?: date, "top"?: integer 1..300 default 20}` | `RankingsResponse` with `limit = top`, includes `disclaimer` | token |
| `supertrends_watchlist` | `{"action": "list"|"add"|"remove", "ticker"?: ticker, "groups"?: [slug]}`; `ticker` required when action is add or remove (`if/then` in schema) | `{"action", "ok": boolean, "watchlist": WatchlistResponse}` | token; add and remove are write operations and also require the token on stdio when the stdio server runs in remote mode |
| `supertrends_status` | `{}` | `StatusResponse` | token |
| `supertrends_track_record` | `{"from"?: date, "to"?: date, "side"?: "buy"|"sell"}` | `TrackRecordResponse`, includes `disclaimer` | token |
| `supertrends_run` | `{"date"?: date}` | `{"run_id": string|null, "state": "queued"|"market_closed"|"already_running", "trade_date": date, "active_run_id"?: string}` (an active run is reported as `already_running`, not as an error) | token (write) |

Error semantics: validation failures and domain errors (no published run, ticker not found, session not complete) return a tool result with `isError: true` and a text item holding the RFC 9457 problem JSON. Missing token on HTTP returns HTTP 401 before MCP processing. On stdio in local mode, write tools are allowed without a token (the caller already has database access); in remote mode the token from `SUPERTRENDS_API_TOKEN` is forwarded.

Tool count: 7.

As built (S7-T02, ADR-108): `src/supertrends/mcp/tools.py` holds the seven specs and one executor; `src/supertrends/mcp/server.py` serves them with the SDK's low-level `Server`. Tool calls go through the HTTP-shaped client of ADR-107, so every result is the REST body of the matching route (`supertrends_rank` pages `GET /rankings` and returns the first `top` rows with `limit = top`; `supertrends_track_record` asks for 100 picks). Inputs are checked with `jsonschema` (Draft 2020-12) before any API call; a failure is an `isError` result holding a 422 `validation-error` problem. API problems pass through unchanged as `isError` results; successful results carry `structuredContent` and one text item with the same JSON. Output schemas are generated from the response models: every object that lists `properties` has `"additionalProperties": false`, and free-form maps the API documents as open (`levels`, `snapshot`, the scoring `document`) keep their value schema. The watchlist `if` condition is exempt, because a condition that forbids extras would never match. `supertrends_run` reports `trade_date: null` for `market_closed` when no date was given. Tools are annotated read-only and idempotent except `supertrends_watchlist` and `supertrends_run`. Over HTTP, `/mcp` accepts only POST (other methods return 405 problem+json with `Allow: POST`). A missing or wrong bearer token returns 401 problem+json before the SDK sees the request. Each POST is served by a fresh stateless `StreamableHTTPSessionManager` with JSON responses and no session IDs. The SDK's DNS-rebinding check is off because the app's Host allowlist (section 9) already applies, and tools call the same app in process. On stdio in local mode, the in-process app gets a one-off token when `SUPERTRENDS_API_TOKEN` is empty. `supertrends config export-schema --mcp` writes the tool list to `docs/schemas/mcp-tools.json` (also run by `make openapi`; a test keeps it current).

---

## 7. Provider Interfaces

All provider code lives in `src/supertrends/data/providers/` (market and fundamentals) and `src/supertrends/narrative/` (narrative). Protocols use `typing.Protocol`; result types are frozen pydantic v2 models or frozen dataclasses. Providers are synchronous from the orchestrator's point of view (internally they may use `httpx.Client`); ingestion parallelism is bounded by the rate limiter, not by threads.

### 7.1 Types (`data/providers/base.py`)

```python
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal, Protocol, Sequence

@dataclass(frozen=True)
class ProviderCapabilities:
    intraday: bool          # 5-minute bars available on this plan
    trades: bool            # tick trades available (reserved for tick-rule flow, ADR-010)
    adjusted: bool          # bars are split and dividend adjusted by the vendor
    grouped_daily: bool     # whole-market daily bars in one call
    reference: bool         # symbol resolution and names

@dataclass(frozen=True)
class Bar:
    symbol: str
    ts: datetime            # session date at 00:00 America/New_York for daily, bar start (UTC) for intraday
    open: float
    high: float
    low: float
    close: float
    volume: int
    vwap: float | None = None

@dataclass(frozen=True)
class CorporateAction:
    symbol: str
    ex_date: date
    kind: Literal["split", "dividend"]
    ratio: float | None     # split: new shares per old share
    amount: float | None    # dividend cash amount

@dataclass(frozen=True)
class SymbolInfo:
    symbol: str
    name: str | None
    type: Literal["stock", "etf", "index", "crypto"]
    active: bool

@dataclass(frozen=True)
class QuarterlyFinancials:
    symbol: str
    period_end: date
    known_at: datetime      # point-in-time availability (filing date or vendor timestamp)
    metrics: dict[str, float | None]   # revenue, eps_diluted, gross_margin, operating_margin, fcf, net_debt, shares

@dataclass(frozen=True)
class ForwardEstimate:
    symbol: str
    as_of: datetime
    eps_next_12m: float | None
    revenue_next_12m: float | None

@dataclass(frozen=True)
class EarningsDate:
    symbol: str
    date: date
    confirmed: bool

ProviderHealth = Literal["ok", "degraded", "unconfigured", "unreachable"]

@dataclass(frozen=True)
class ProviderStatus:
    name: str
    health: ProviderHealth
    detail: str | None      # never contains a secret
```

### 7.2 Protocols

```python
class MarketDataProvider(Protocol):
    name: str
    capabilities: ProviderCapabilities

    def daily_bars(self, symbol: str, start: date, end: date) -> Sequence[Bar]: ...
    def grouped_daily(self, session: date) -> Sequence[Bar]: ...                 # requires capabilities.grouped_daily
    def intraday_bars(self, symbol: str, start: date, end: date,
                      minutes: Literal[5] = 5) -> Sequence[Bar]: ...             # requires capabilities.intraday
    def corporate_actions(self, symbol: str, start: date, end: date) -> Sequence[CorporateAction]: ...
    def resolve_symbol(self, symbol: str) -> SymbolInfo | None: ...              # None when unknown
    def trades(self, symbol: str, session: date) -> Sequence[object]: ...        # requires capabilities.trades; unused in v1
    def status(self) -> ProviderStatus: ...

class FundamentalsProvider(Protocol):
    name: str
    supports_forward_estimates: bool

    def quarterly_financials(self, symbol: str, since: date) -> Sequence[QuarterlyFinancials]: ...
    def forward_estimates(self, symbol: str) -> Sequence[ForwardEstimate]: ...   # [] or CapabilityNotSupported
    def earnings_dates(self, symbol: str, start: date, end: date) -> Sequence[EarningsDate]: ...
    def status(self) -> ProviderStatus: ...
```

Return contracts: sequences are sorted by time ascending, contain no duplicates, and contain only bars within [start, end] inclusive. Empty results are valid (holidays, new listings). Values are validated by the adapter (`high >= max(open, close)`, `low <= min(open, close)`, `volume >= 0`); a violating row raises `ProviderDataError`. Calling a method whose capability flag is false raises `CapabilityNotSupported` without network I/O.

### 7.3 Error semantics (`errors.py`)

| Exception | Raised when | Orchestrator behavior |
|---|---|---|
| `ProviderUnconfigured` | no API key, or the vendor rejects the key (401/403) | fatal at run start for the market provider (`error_code = provider_unavailable`); startup still succeeds and status shows `unconfigured` |
| `ProviderRateLimited(retry_after: float | None)` | 429 after the retry budget is spent | counted in `supertrends_provider_rate_limited_total`; the ticker is retried later in the same run once; then treated as `ProviderUnavailable` for that ticker |
| `ProviderUnavailable` | 5xx, timeout, connection error after retries | the ticker keeps its stored bars; quality becomes `stale` if the latest session is missing; benchmark failure fails the run |
| `ProviderDataError` | malformed or invalid payload | the ticker is excluded with reason `no_data`; logged with endpoint template and request ID |
| `CapabilityNotSupported` | method needs a capability the plan lacks | caller falls back (flow uses daily estimate; valuation uses trailing P/E, ADR-027) |

All derive from `ProviderError(SuperTrendsError)`. Messages never include the key, the full URL with query, or response bodies longer than 200 characters.

Retries: `tenacity` with exponential backoff and full jitter (base 1 s, cap 30 s, max 5 attempts) on 429 and 5xx and transport errors; `Retry-After` honored when present. Timeouts: connect 5 s, read 30 s.

Rate limiting: a process-wide token bucket of `SUPERTRENDS_PROVIDER_RATE_PER_MIN` calls per minute per provider. Waiting time is recorded in the run summary (`rate_limit_waits_seconds`) and excluded from NFR-001.

Caching: responses are cached in memory per run by (endpoint template, params) so repeated reads in one run do not spend calls.

Recording: every outbound call writes a `provider_calls` row (provider, endpoint template, non-secret params, status, duration, cache hit, run ID).

### 7.4 Registry (`data/providers/registry.py`)

```python
MARKET_PROVIDERS: dict[str, Callable[[Settings], MarketDataProvider]] = {
    "fixture": FixtureProvider.from_settings,
    "massive": MassiveProvider.from_settings,
    "alternate": AlternateProvider.from_settings,      # ADR-032
}
FUNDAMENTALS_PROVIDERS: dict[str, Callable[[Settings], FundamentalsProvider]] = {
    "fixture": FixtureFundamentals.from_settings,
    "massive": MassiveFundamentals.from_settings,
}
def market_provider(settings: Settings) -> MarketDataProvider: ...
def fundamentals_provider(settings: Settings) -> FundamentalsProvider: ...
```

The tables hold lazy `"module:attribute"` targets (or registered factories via `register_market_provider` and `register_fundamentals_provider`) so each adapter module is imported only when selected and the S1-T03, S1-T04, and S1-T05 adapters plug in independently; a name whose module does not exist yet raises `ConfigError` ("has no implementation yet"). The market and fundamentals providers are chosen independently and may come from different vendors. An unknown name raises `ConfigError("SUPERTRENDS_MARKET_PROVIDER='x' is not one of: fixture, massive, alternate")` at startup. `SUPERTRENDS_DEMO=1` with a non-fixture market provider is a startup error.

### 7.5 Fixture provider (`data/providers/fixture.py`)

- Deterministic synthetic generator: seeded geometric Brownian motion with regime switches, overnight gaps, one 4:1 split, and volume patterns. Seed `SUPERTRENDS_FIXTURE_SEED` (default `20261114`); calendar anchored at `SUPERTRENDS_FIXTURE_END_DATE` (default last completed session) per ADR-028.
- Universe: 12 synthetic tickers (`FXA` to `FXL`, type `stock` or `etf`) plus `SPY` and `QQQ` stand-ins. By construction: at least one trending, one ranging, one reversing ticker; for demo mode, a latest session with 3 buys and 2 sells, one fresh flip, one divergence, one Fibonacci hold, one breakout, one `event_risk` pick (earnings in 3 sessions), one excluded (stale) ticker, and a correlated pair that exercises the correlation guard.
- History: 3 years of daily bars and 30 sessions of 5-minute bars. Capabilities: all true except `trades`.
- Fundamentals: synthetic quarterly financials with `known_at` 30 days after period end; earnings dates; ETFs return no financials (quality `missing`).
- Any symbol outside the universe resolves to `None` (watchlist add returns `symbol-unresolved`), except that the permissive mode `SUPERTRENDS_FIXTURE_PERMISSIVE=1` (tests) accepts any regex-valid symbol and generates bars for it from a hash of the symbol.
- No network I/O, ever; still writes `provider_calls` rows with provider `fixture` so metrics and the run summary are exercised.

### 7.6 Massive adapter (`data/providers/massive.py`)

Massive was formerly Polygon.io. Endpoint paths below follow the vendor's documented REST layout at the time of writing and must be verified against current vendor documentation at implementation time (S1-T04); the adapter keeps every path in one table so a change is one edit.

| Method | Endpoint (relative to `SUPERTRENDS_MASSIVE_BASE_URL`) | Notes |
|---|---|---|
| `grouped_daily(session)` | `GET /v2/aggs/grouped/locale/us/market/stocks/{date}?adjusted=true` | one call per session for the whole market; used for daily updates |
| `daily_bars(symbol, start, end)` | `GET /v2/aggs/ticker/{symbol}/range/1/day/{start}/{end}?adjusted=true&sort=asc&limit=50000` | backfill and split refetch |
| `intraday_bars(symbol, start, end)` | `GET /v2/aggs/ticker/{symbol}/range/5/minute/{start}/{end}?adjusted=true&sort=asc&limit=50000` | likely needs a paid plan for 200 symbols (owner checklist) |
| `corporate_actions` | `GET /v3/reference/splits?ticker={symbol}`, `GET /v3/reference/dividends?ticker={symbol}` | paginated via `next_url` (host is checked to equal the configured base URL host before following) |
| `resolve_symbol` | `GET /v3/reference/tickers/{symbol}` | name and type |
| `quarterly_financials` | vendor financials endpoint (verify current path) | `known_at` from filing date |
| `earnings_dates` | vendor earnings or events endpoint if available on the plan, else `CapabilityNotSupported` | |

- Authentication: `Authorization: Bearer <SUPERTRENDS_MASSIVE_API_KEY>` only (ADR-035).
- Base URL default `https://api.massive.com`; the legacy host `https://api.polygon.io` is accepted. Base URL comes only from settings (SSRF rule); pagination URLs from responses are followed only when their scheme and host match the configured base URL.
- Rate: default 5 calls per minute (free tier); set `SUPERTRENDS_PROVIDER_RATE_PER_MIN` to the purchased plan.
- Bars timestamps from the vendor (epoch milliseconds) are converted to session dates in America/New_York.
- Tests use recorded, scrubbed, synthetic-valued fixtures in `tests/fixtures/providers/massive/`; no test calls the network.

### 7.7 Alternate provider (`data/providers/alternate.py`)

Implements `MarketDataProvider` for Alpaca Market Data (chosen over Tiingo, ADR-032, verified 2026-11-15). Header auth only, with the key pair in `SUPERTRENDS_ALTERNATE_API_KEY` as `KEY_ID:SECRET`; retry on 429, 5xx, and transport errors per 7.3. Daily bars are adjusted; intraday is 5-minute regular-session bars; `grouped_daily` and `trades` raise `CapabilityNotSupported`. Tested by the shared contract suite (`tests/contract/provider_contract.py`) against recorded fixtures in `tests/fixtures/providers/alpaca/`. The rate-limit token bucket, response cache, and `provider_calls` recording come from the shared `AdapterRuntime` in `data/providers/adapter_base.py`, the same one Massive uses (ADR-132): every attempt takes a token and is recorded, and a cache hit makes no HTTP call.

### 7.8 Narrative provider (`narrative/`)

```python
@dataclass(frozen=True)
class NarrativeDraft:
    text: str
    model: str | None
    tokens_in: int | None
    tokens_out: int | None
    prompt_version: str   # `v1`... for LLM drafts, `template-v1` for the template

class NarrativeProvider(Protocol):
    name: Literal["template", "openai_compatible"]
    def generate(self, evidence: EvidenceDocument, *, temperature: float, timeout_s: float) -> NarrativeDraft: ...
    def status(self) -> ProviderStatus: ...

def write_narrative(evidence: EvidenceDocument, provider: NarrativeProvider, settings: Settings) -> Narrative:
    """Attempt 1 at temperature 0.3, attempt 2 at 0.0, then template. Never raises."""
```

- `openai_compatible`: `POST {SUPERTRENDS_LLM_BASE_URL}/chat/completions` with `model`, `messages` (versioned system prompt from `narrative/prompts/` plus compact evidence rendering, ADR-090), `max_tokens = 220`, `temperature`. Optional `Authorization: Bearer <SUPERTRENDS_LLM_API_KEY>`. Timeout `SUPERTRENDS_LLM_TIMEOUT_SECONDS` (default 8).
- Prompt budget: the rendered prompt must be at most 900 tokens (counted with a fixed tokenizer approximation in code, tested in CI on the fixture set); if over budget, lower-ranked factor reasons are dropped from the rendering until it fits.
- Validation chain on every draft: plain text only (no Markdown links, no HTML), 3 to 5 sentences, max 1200 characters, banned phrases ("guaranteed", "will", "can't lose", position size, options, leverage terms), numeric guard (every number in the text matches an evidence value within rounding to the displayed precision). Rejection reasons are recorded in `narratives.rejection_reasons`.
- `template`: deterministic, built from the evidence document in the required order (Supertrend state and the Ripster 34/50 cloud bias, two largest positive contributions, largest opposing factor, invalidation level); always passes the numeric guard (tested).
- Errors and timeouts never propagate; `write_narrative` always returns a `Narrative`.

---

## 8. Run State Machine and Atomic Publication

### 8.1 States and transitions

```
                 +---------+
   insert ------>| queued  |-----------------------------+
                 +----+----+                             |
                      | claimed by executor (lock held)  |
                      v                                  |
                 +-----------+                           |
                 | ingesting |------------------------+  |
                 +-----+-----+                        |  |
                       v                              |  |
                 +-----------+                        |  |
                 | computing |----------------------+ |  |
                 +-----+-----+                      | |  |
                       v                            | |  |
                 +-----------+                      | |  |
                 |  scoring  |--------------------+ | |  |
                 +-----+-----+                    | | |  |
                       v                          v v v  v
                 +-----------+               +-----------+
                 | selecting |-------------->|  failed   | (terminal)
                 +-----+-----+               +-----------+
                       v                          ^
                 +-----------+                    |
                 | narrating |--------------------+  (publication transaction error)
                 +-----+-----+
                       v
                 +-----------+
                 | published | (terminal)
                 +-----------+
```

Allowed edges: `queued -> ingesting`, `ingesting -> computing`, `computing -> scoring`, `scoring -> selecting`, `selecting -> narrating`, `narrating -> published`, and any non-terminal state `-> failed`. No other edge exists; the `runs` trigger rejects others. Every transition inserts a `run_transitions` row in the same transaction as the `runs.state` update, and increments `supertrends_run_state_total{state}` in `metric_counters`.

| State | Work | Writes |
|---|---|---|
| `queued` | waiting for an executor | `runs` |
| `ingesting` | incremental ingest, corporate actions, fundamentals, earnings, data-quality pass | bars, actions, fundamentals, calendar, `provider_calls` |
| `computing` | indicators daily, weekly, intraday | `indicator_snapshots` |
| `scoring` | factors, regimes, weights, composite, display, band, confidence; exclusions | `ticker_scores`, `factor_scores` |
| `selecting` | candidates, ranking, correlation guard, also qualified, nearest misses, `days_on_list` | in memory, plus `runs.summary` |
| `narrating` | evidence document and narrative per pick (ADR-069), engine output only | in memory |
| `published` | publication transaction committed | `recommendations`, `narratives`, `runs` |
| `failed` | `error_code`, `error_detail` set | `runs` |

Rows written in `ingesting` through `scoring` belong to the run (`run_id`) but are invisible to readers until the run is published, because every read path joins through a current published run. Bars and fundamentals are shared data and are visible immediately; they are facts, not output.

### 8.2 Atomic publication

One database transaction, `SERIALIZABLE` isolation, retried up to 3 times on serialization failure:

1. `SELECT ... FROM runs WHERE id = :run_id FOR UPDATE`; assert `state = 'narrating'`.
2. `INSERT` all `recommendations` (with evidence documents) and their `narratives`.
3. Find the current published run for `trade_date` (`published_at IS NOT NULL AND superseded_by IS NULL`), lock it, set its `superseded_by = :run_id`.
4. `UPDATE runs SET state = 'published', published_at = now(), finished_at = now(), summary = :summary WHERE id = :run_id`; insert the `run_transitions` row.
5. Increment `metric_counters` for `run_state_total{state="published"}` and narrative counters.
6. `COMMIT`.

If any step fails, the transaction rolls back, the run moves to `failed` in a new transaction with `error_code = 'internal'`, and the previously published run is unchanged. The partial unique index `ux_runs_one_current_per_date` guarantees at most one current run per date even under a race.

### 8.3 Concurrency and recovery

- At most one active run (partial unique index `ux_runs_one_active`) and one executing process (advisory lock), per ADR-021.
- Reaping: executors reap abandoned non-queued runs on start; queued runs older than `SUPERTRENDS_QUEUED_RUN_TIMEOUT_SECONDS` are failed with `not_picked_up`. The API also reaps stale queued rows when handling `POST /api/v1/runs`, so a missing worker cannot block triggers forever.
- A killed process (SIGKILL, OOM) leaves its run in a non-terminal state with no recommendations; the previous published run stays latest, and the next executor that takes the lock fails the orphan as `abandoned` (ADR-068).
- Process signals: on SIGTERM the executor finishes the current database statement, moves the run to `failed` with `error_code = 'internal'` and detail `terminated`, releases the lock, and exits 1. The CronJob `activeDeadlineSeconds` is 3600.
- Determinism: the same bars and config hash produce byte-identical `factor_scores`, `ticker_scores`, and selection (NFR-002); no clock or randomness reaches the engine; the run's "as of" is the trade date.

---

## 9. Security Model and Trust Boundaries

### 9.1 Trust boundaries

```
 [Owner devices] --(tailnet / private ingress, TLS)--> [Ingress or tailnet proxy]
        TB1: network boundary. Reads open inside; writes need the bearer token.
 [Ingress] --> [API pod]   Host allowlist (421), CSP, input validation, write rate limit
        TB2: API process. Untrusted: every request field, every header.
 [API pod, Worker, CronJob] --> [PostgreSQL]   password from Secret, in-namespace only (NetworkPolicy)
        TB3: data store. Trusted, but append-only triggers protect published history from code bugs.
 [Worker, CronJob] --443--> [Market data / fundamentals vendor]
        TB4: vendor responses are untrusted data: schema-validated, numeric-validated, names never reach the LLM.
 [Worker, CronJob] --> [LLM gateway]
        TB5: LLM output is untrusted text: validated, numeric-guarded, length-limited, rendered as plain text.
 [MCP clients] --stdio--> [supertrends mcp]   local process trust (same user)
 [MCP clients] --HTTP /mcp + token--> [API pod]
```

### 9.2 Threats and controls

| Threat | Control |
|---|---|
| Unauthorized writes (runs, watchlist) | Bearer token from a Kubernetes Secret, constant-time compare, write rate limit per client IP (also on unauthorized `/mcp` calls), 401 without detail |
| DNS rebinding or misrouted traffic | `SUPERTRENDS_ALLOWED_HOSTS` check (421), with probe exemptions only for `/healthz`, `/readyz`, `/metrics` (ADR-024) |
| XSS through narrative or names | LLM output and provider strings rendered as text nodes only; strict CSP with no inline script or style; no Markdown rendering |
| Prompt injection | Provider strings (names, descriptions, news) never enter the prompt; prompt contains only numbers and enumerated labels |
| Fabricated numbers in narrative | Numeric guard, banned phrases, sentence count; template fallback |
| SSRF | LLM and provider base URLs only from settings; pagination URLs must match the configured host; no URL parameters on any endpoint |
| Secret leakage | `SecretStr` settings, structlog redaction processor (unit-tested), `provider_calls` stores path templates only, header auth (ADR-035), problem details never echo upstream bodies, gitleaks in CI |
| Tampering with published history | Append-only triggers; publication is one transaction; reruns supersede without editing |
| Injection through parameters | Symbol regex, trading-date validation, bounded pagination, SQLAlchemy bound parameters only (no string SQL) |
| Supply chain | Locked installs, pip-audit, npm audit, Trivy, Dependabot, digest-pinned base images, Actions pinned by SHA, cosign keyless signing, SBOM and provenance, Flux signature verification, license allowlist |
| Container escape and lateral movement | UID 10001, read-only root FS, all capabilities dropped, no privilege escalation, `seccompProfile: RuntimeDefault`, `automountServiceAccountToken: false`, default-deny NetworkPolicy |
| Data exfiltration and telemetry | Egress only to provider hosts on 443, the LLM gateway, Postgres, DNS; egress-blocked integration test |
| Regulatory misuse | Disclaimer on every pick-bearing payload; no holdings, sizes, strikes, leverage, or orders; private deployment by default; owner checklist item to consult a securities lawyer before sharing |

### 9.3 Secrets

| Secret | Env var | Source on Kubernetes | Consumers |
|---|---|---|---|
| Database URL / password | `SUPERTRENDS_DATABASE_URL` | `existingSecret` key `database-url` (or bundled Postgres secret) | API, worker, CronJob, migrate Job |
| API bearer token | `SUPERTRENDS_API_TOKEN` | `existingSecret` key `api-token` | API |
| Market data key | `SUPERTRENDS_MASSIVE_API_KEY` | `existingSecret` key `massive-api-key` | worker, CronJob, API (status check only) |
| Fundamentals key (when a different vendor) | `SUPERTRENDS_FUNDAMENTALS_API_KEY` | `existingSecret` key `fundamentals-api-key` | worker, CronJob |
| LLM key (if the gateway needs one) | `SUPERTRENDS_LLM_API_KEY` | `existingSecret` key `llm-api-key` | worker, CronJob |

Secret values never appear in values files, ConfigMaps, logs, metrics, API responses, the run summary, or `provider_calls`. `.env.example` lists names with empty values.

### 9.4 Network policy

Default deny for all pods in the release. Allowed: ingress to the API on 8080 from the ingress controller or tailnet proxy namespace (`networkPolicy.ingressFrom`) and from Prometheus (`networkPolicy.metricsFrom`); egress from API, worker, CronJob, and migrate Job to Postgres 5432 (in-release or `externalDatabase` CIDR), to kube-dns 53 UDP/TCP, to the LLM gateway (`networkPolicy.llmEgress` namespace and pod selector), and to `networkPolicy.providerEgressCIDRs` on 443 (default `0.0.0.0/0` on 443 because vendor IPs are not stable; tighten with an egress gateway if available). Postgres accepts ingress only from release pods.

---

## 10. Build and Deployment

This section mirrors the Build and Deployment, Versioning, Environment Model, and Dependency Versions sections of `BUILD_PROMPT.md` in full. Subsections 10.1 to 10.23 are carried over verbatim except for the deltas listed in 10.0 (the repository-name substitutions of ADR-017 are applied in place; the other deltas are additive and listed here rather than edited into the copied text, except the chart tree, which shows the added templates). `docs/DEPLOYMENT.md` (Sprint 8) is produced from this section.

### 10.0 Deltas from BUILD_PROMPT (each backed by an ADR)

| Delta | Where | ADR |
|---|---|---|
| GitHub repository references (OCI `source` label, cosign identity regexps, Flux `matchOIDCIdentity.subject`, `git clone` URL, `SUPERTRENDS_SOURCE_URL`) use `mohnishbasha/stokeai-trading-supertrends`. Image, chart, package, CLI, chart directory, and namespaces keep `stokeai-supertrends` / `supertrends`. | Makefile `image-verify`, Path 1, Dockerfile label, Path 3 verify, Flux `OCIRepository` | ADR-017 |
| Worker Deployment for manual runs: chart template `deployment-worker.yaml`, values key `worker`, Compose service `worker` in `docker-compose.local.yml`, `docker-compose.demo.yml`, `docker-compose.prod.yml`, and `docker-compose.dev.yml` (dev runs it on the host with `uv run supertrends worker`). Stage at `replicaCount: 0` also runs zero workers. | chart tree, values, Compose | ADR-020 |
| Chart appends the in-cluster Service DNS names to `SUPERTRENDS_ALLOWED_HOSTS`; probes and `/metrics` are exempt from the Host check. | `_helpers.tpl`, `deployment-api.yaml` | ADR-024 |
| Values keys named in the profile table but missing from the seed values are defined: `seed` (post-install Job `job-seed.yaml`, kind only), `global.imageRegistry` (air-gap). | values, chart tree | ADR-020 (worker), this section |
| Secret keys: the chart reads the `existingSecret` keys exactly as named in the seed values and owner commands (`SUPERTRENDS_API_TOKEN`, `SUPERTRENDS_MASSIVE_API_KEY`, `SUPERTRENDS_LLM_API_KEY`, `SUPERTRENDS_DATABASE_URL`, optional `SUPERTRENDS_FUNDAMENTALS_API_KEY`) via `envFrom`. Section 9.3 lists logical key names; the env var names are authoritative. | `deployment-*.yaml`, `cronjob-daily-run.yaml` | none (clarification) |
| Make target `narrative-eval` (S5-T03): `uv run python -m supertrends.narrative.evaluation $(NARRATIVE_EVAL_ARGS)`, needs `SUPERTRENDS_LLM_BASE_URL` and `SUPERTRENDS_LLM_MODEL`; prints a JSON report (`--record DIR` saves raw responses, `--texts` includes the narratives); results are copied into `docs/NARRATIVE_EVAL.md` by hand (ADR-097). | Makefile | none (named by S5-T03) |
| Make target `harness-validate` (S7-T04): `uv run python scripts/validate_harness_configs.py` starts each Goose, OpenCode, and Claude Code stdio config and lists the MCP tools. The Claude Code example is `integrations/claude-code/mcp.json` (copied to `.mcp.json` by the user) so it does not configure this repository. | Makefile, `integrations/` | ADR-109 |
| Make target `harness-smoke` (S7-T05): `uv run python scripts/harness_smoke.py --base-url http://localhost:$(DEMO_PORT)` runs an MCP client through every read tool against the running demo, over HTTP and stdio. | Makefile | ADR-110 |
| Retention runs after each daily run (no extra CronJob). | none | ADR-031 |
| Metrics from the CronJob and worker are persisted to Postgres and exposed by the API, so ServiceMonitor targets only the API Service. | `servicemonitor.yaml` | ADR-023 |
| Root `Makefile` adds `export IMAGE VERSION` so Compose can substitute `${IMAGE}:${VERSION}`. | Makefile | none (needed for Compose) |
| The local Compose host port is `${SUPERTRENDS_HOST_PORT:-8080}`, still bound to 127.0.0.1, so a machine where 8080 is taken can run `make up` and `make smoke` (set `SMOKE_BASE_URL` to match). | `docker-compose.local.yml` | none (default unchanged) |
| Until Sprint 1 adds Alembic, the Dockerfile build stage copies `README.md`, `src/`, and `config/` and runs `uv sync --locked --no-dev --no-editable`; base images are pinned by digest. | Dockerfile | none (staged delivery) |
| The required jobs carry the display names `ci / lint-and-typecheck` and `ci / unit-tests`, which are the check contexts branch protection requires. | `ci.yml` | none (alignment) |
| Ruff excludes `*.md`: ruff 0.17 formats Python code blocks inside Markdown, and the spec documents are not reformatted by tools. | `pyproject.toml` | none (tooling) |
| Ingestion (S1-T06): `ingest()` returns per-ticker data quality (`ok`, `stale`, `degraded`, `insufficient_history`) and the daily run stores it in `ticker_scores.data_quality`; weekly resample is in memory in `data/resample.py` (ADR-033); fundamentals refresh when empty, on the first session of the ISO week, after an earnings date, or with `--full`; the default universe is the resolved watchlist plus SPY and QQQ (TODO(#17)); `data/call_recorder.py` uses the same `CallRecord` shape as the Massive recorder; per-ticker daily bars are used (grouped daily is S1-T04). | `data/ingest.py`, `data/quality.py`, `data/resample.py` | none (implementation detail) |
| CLA check and signer workflows. | `cla.yml`, `cla-sign.yml` | ADR-051 |
| Massive adapter endpoint paths follow the 2026-11-15 vendor docs where they differ from section 7.6 (`/stocks/v1/splits`, `/stocks/v1/dividends`, `/stocks/financials/v1/income-statements`); no earnings endpoint, so `earnings_dates` is `CapabilityNotSupported`; retries are hand-rolled instead of `tenacity`. | `data/providers/massive.py` (`ENDPOINTS`) | ADR-009 |
| Network is blocked for tests: `pytest-socket` (MIT) with `--disable-socket --allow-unix-socket --allow-hosts=127.0.0.1,localhost,::1` in pytest `addopts`, so unit and integration tests reach only loopback (local Postgres) and a stray outbound call fails the test. | `pyproject.toml` | none (Sprint 1 checklist) |
| Dev-only npm license exceptions in the license script. | `scripts/gen_third_party_licenses.py` | ADR-052 |
| Watchlist item objects add a nullable `resolution_reason` (PRD FR-007 requires the reason on the Watchlist screen). The seed symbol `000660` fails the `tickers.symbol` format CHECK, so it is reported by the seed loader but cannot be stored; it stays in `docs/OWNER_CHECKLIST.md` row 13. Watchlist routes render problem+json through a route class until S1-T08 adds app-wide handlers. | `api/routes/watchlist.py`, `data/watchlist.py` | none (S1-T07) |

Additional values (merged into the seed `values.yaml` in 10.6):

```yaml
global:
  imageRegistry: ""        # air-gap: prefix for every image (app, postgres, llm mock)

worker:
  enabled: true            # replicas follow replicaCount capped at 1 (0 when replicaCount is 0)
  pollSeconds: 5
  queuedRunTimeoutSeconds: 600
  resources:
    requests: { cpu: 50m, memory: 192Mi }
    limits: { cpu: "2", memory: 1536Mi }

seed:
  enabled: false           # kind profile only: post-install Job runs fixture ingest and one run
```

Additional chart templates: `deployment-worker.yaml`, `job-seed.yaml` (post-install hook, when `seed.enabled`). As built (S8-T01), the llm mock (`llmMock`, `deployment-llm-mock.yaml`, `service-llm-mock.yaml`, `supertrends-llm-mock`) is deferred: ADR-112.

As built in Sprint 8 (S8-T07): `docs/DEPLOYMENT.md` is the operator guide produced from this section. It has eleven parts: local build, local deploy, images, chart, kind loop, Stoke through Flux, secrets, upgrades, rollback, backup and restore, and troubleshooting (provider rate limits, stale data, LLM gateway down, CronJob time zone), with a verification command for every step. Each command in its `bash` blocks is either run by a CI workflow as written (a `make` target a workflow invokes, or the same text in a workflow), annotated `# ci: <path>` with the workflow, test, or script that runs it in CI, or marked `# owner, cluster only`. `tests/unit/test_deployment_doc.py` enforces this, together with the required sections, the ordered kind sequence (`make setup`, `image`, `kind-up`, `kind-load`, `helm-install`, `helm-test`, `smoke`, `kind-down`, matching the `ci / kind-e2e` job), the owner-only marking of every `kubectl`, `helm`, and `flux` command against Stoke, and the absence of digests, addresses, and secret values. When a command, target, or workflow in this section changes, update the guide in the same pull request.

### 10.1 Overview
This section is mandatory and explicit. `docs/ARCHITECTURE.md` must mirror it, and Sprint 8 produces `docs/DEPLOYMENT.md` from it. The root `Makefile` is the only documented way to build and deploy.

Super Trends is a CPU-only product. There are no GPU requests, no NVIDIA device plugin dependencies, and no model storage. It reaches an LLM over HTTP through the gateway Stoke already runs. Everything GPU-related in the general deployment template is intentionally dropped.

Super Trends is a server product with a web UI, not a desktop app. "Local binary" for Super Trends means the `supertrends` CLI installed from the built wheel.
### 10.2 Single entry point: root Makefile

Create this in Sprint 0 (S0-T03). Targets not yet implementable print a notice and exit 0 until their sprint.

As built Sprint 9 (S9-T05): every target in the Makefile is implemented. `make dev` runs `scripts/dev.sh` (section 10.4) and `make dev-down` removes its Postgres container and volume.

```makefile
SHELL := /bin/bash
GH_OWNER ?= mohnishbasha
VERSION  := $(shell tr -d '[:space:]' < VERSION)
COMMIT   := $(shell git rev-parse --short HEAD 2>/dev/null || echo unknown)
CREATED  := $(shell date -u +%Y-%m-%dT%H:%M:%SZ)
IMAGE    ?= ghcr.io/$(GH_OWNER)/stokeai-supertrends
CHART    := deploy/helm/stokeai-supertrends
CHART_REPO ?= oci://ghcr.io/$(GH_OWNER)/charts
KIND_CLUSTER ?= supertrends
NAMESPACE ?= supertrends
PROFILE  ?= kind
SMOKE_BASE_URL ?= http://localhost:8080
PLATFORMS ?= linux/amd64,linux/arm64
BUILD_ARGS := --build-arg VERSION=$(VERSION) --build-arg COMMIT=$(COMMIT) --build-arg CREATED=$(CREATED)

.DEFAULT_GOAL := help
.PHONY: help setup build build-release check test coverage dev up down smoke demo demo-verify demo-down run-daily openapi \
        version-sync image image-multiarch image-push image-scan image-verify \
        helm-lint helm-package helm-push kind-up kind-load helm-install helm-test helm-uninstall kind-down

help: ## Show this help
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-18s %s\n", $$1, $$2}'

setup: ## Check prerequisites and install dependencies
	@./scripts/check-prereqs.sh
	uv sync --locked
	npm --prefix ui ci

build: ## Build the UI and the Python wheel
	npm --prefix ui run build
	uv build --wheel

build-release: ## Reproducible release build (locked, clean)
	rm -rf dist ui/dist
	npm --prefix ui ci && npm --prefix ui run build
	uv sync --locked --no-dev && uv build --wheel

check: ## Lint, format check, type-check (Python and TypeScript)
	uv run ruff check . && uv run ruff format --check . && uv run mypy --strict src
	npm --prefix ui run lint && npm --prefix ui run type-check
	./scripts/check-versions.sh

test: ## Unit tests
	uv run pytest tests/unit -q
	npm --prefix ui run test -- --run

coverage: ## Coverage with thresholds
	uv run pytest tests/unit tests/integration --cov=src/supertrends --cov-report=term --cov-report=xml
	npm --prefix ui run test -- --run --coverage
	uv run python scripts/check_coverage.py .coverage-thresholds.toml

dev: ## Native dev: Postgres in Compose, API and UI on the host with reload
	docker compose -f deploy/compose/docker-compose.dev.yml up -d postgres llm-mock
	uv run supertrends db migrate
	( uv run uvicorn supertrends.api.app:create_app --factory --reload --port 8080 & \
	  npm --prefix ui run dev ; kill %1 )

up: ## Run the built image with Compose
	docker compose -f deploy/compose/docker-compose.local.yml up -d --wait

down: ## Stop Compose and remove volumes
	docker compose -f deploy/compose/docker-compose.local.yml down -v

smoke: ## Smoke suite against SMOKE_BASE_URL
	SMOKE_BASE_URL=$(SMOKE_BASE_URL) uv run pytest tests/smoke -q

demo: image ## Local demo: full product on synthetic data, no keys needed
	SUPERTRENDS_DEMO=1 docker compose -f deploy/compose/docker-compose.demo.yml up -d --wait
	@echo "Demo ready: http://localhost:8080   tour: http://localhost:8080/demo   (make demo-verify to check every function)"

demo-verify: ## Check every product function against the running demo, write demo-report/
	SMOKE_BASE_URL=http://localhost:8080 uv run python scripts/demo_verify.py --report demo-report

demo-down: ## Stop the demo and remove its data
	docker compose -f deploy/compose/docker-compose.demo.yml down -v

run-daily: ## Trigger the daily run locally
	uv run supertrends run daily

openapi: ## Regenerate docs/openapi.json and the UI client
	uv run supertrends config export-openapi > docs/openapi.json
	npm --prefix ui run gen:api

version-sync: ## Write VERSION into the checked files
	./scripts/version-sync.sh

image: ## Build the image for the local architecture
	docker buildx build $(BUILD_ARGS) -t $(IMAGE):$(VERSION) -t $(IMAGE):sha-$(COMMIT) --load .

image-multiarch: ## Build for linux/amd64 and linux/arm64 (no push)
	docker buildx build $(BUILD_ARGS) --platform $(PLATFORMS) -t $(IMAGE):$(VERSION) .

image-push: ## Build multi-arch, push, sign, attach SBOM and provenance
	docker buildx build $(BUILD_ARGS) --platform $(PLATFORMS) \
	  --sbom=true --provenance=mode=max \
	  -t $(IMAGE):$(VERSION) -t $(IMAGE):sha-$(COMMIT) --push .
	cosign sign --yes $(IMAGE)@$$(docker buildx imagetools inspect $(IMAGE):$(VERSION) --format '{{json .Manifest.Digest}}' | tr -d '"')

image-scan: ## Vulnerability scan, fails on HIGH or CRITICAL
	trivy image --exit-code 1 --severity HIGH,CRITICAL --ignore-unfixed $(IMAGE):$(VERSION)

image-verify: ## Verify the image signature
	cosign verify $(IMAGE):$(VERSION) \
	  --certificate-identity-regexp '^https://github.com/$(GH_OWNER)/stokeai-trading-supertrends/' \
	  --certificate-oidc-issuer https://token.actions.githubusercontent.com

helm-lint: ## Lint and template every profile
	@for p in kind stoke selfhost hosted; do \
	  helm lint $(CHART) -f $(CHART)/values-$$p.yaml || exit 1; \
	  helm template supertrends $(CHART) -f $(CHART)/values-$$p.yaml > /dev/null || exit 1; \
	done

helm-package: ## Package the chart at the current version
	helm package $(CHART) --version $(VERSION) --app-version $(VERSION) -d dist/charts

helm-push: helm-package ## Push the chart to the OCI registry
	helm push dist/charts/stokeai-supertrends-$(VERSION).tgz $(CHART_REPO)

kind-up: ## Create the local kind cluster
	kind create cluster --name $(KIND_CLUSTER) --config deploy/kind/cluster.yaml

kind-load: ## Load the local image into kind
	kind load docker-image $(IMAGE):$(VERSION) --name $(KIND_CLUSTER)

helm-install: ## Install or upgrade the chart with PROFILE (default kind)
	helm upgrade --install supertrends $(CHART) -n $(NAMESPACE) --create-namespace \
	  -f $(CHART)/values-$(PROFILE).yaml \
	  --set image.repository=$(IMAGE) --set image.tag=$(VERSION) \
	  --atomic --wait --timeout 5m

helm-test: ## Run Helm tests
	helm test supertrends -n $(NAMESPACE) --logs

helm-uninstall: ## Uninstall the release
	helm uninstall supertrends -n $(NAMESPACE)

kind-down: ## Delete the kind cluster
	kind delete cluster --name $(KIND_CLUSTER)
```

### 10.3 Path 1: Local build

Prerequisites, checked by `scripts/check-prereqs.sh` (called from `make setup`; prints what is missing and how to install it):

| Tool | Minimum | Used for |
|---|---|---|
| Python | 3.12 | backend |
| uv | 0.5 | Python env and lock |
| Node.js | 22 LTS | UI build |
| Docker with buildx | 27 | images, Compose |
| make, jq, git | any recent | tooling |
| kind, kubectl, helm | kind 0.24, kubectl 1.31, helm 3.16 | cluster paths |
| cosign, trivy | current | release paths only |

Verify the latest stable versions at implementation time and pin what you use in `docs/ARCHITECTURE.md`.

```bash
git clone git@github.com:mohnishbasha/stokeai-trading-supertrends.git && cd stokeai-trading-supertrends
make setup
make build
```

Build outputs:

| Output | Path | Built by |
|---|---|---|
| Python wheel (includes the CLI) | `dist/supertrends-{VERSION}-py3-none-any.whl` | `uv build --wheel` |
| UI bundle | `ui/dist/` | `npm --prefix ui run build` |
| Container image | `ghcr.io/mohnishbasha/stokeai-supertrends:{VERSION}` | `make image` |
| Helm chart package | `dist/stokeai-supertrends-{VERSION}.tgz` | `make helm-package` |
| Pi extension | `integrations/pi/dist/` | `npm --prefix integrations/pi run build` |

Rules: a clean clone must build with `make setup && make build`, and CI proves it on every PR. Release builds use `make build-release` (locked dependencies, pinned toolchain through `.python-version` and `.nvmrc`). The CLI and `/healthz` report version and commit.

Verification:

```bash
uv run supertrends --version          # supertrends 0.1.0 (abc1234)
make check && make test
```

### 10.4 Path 2: Local deploy

**Native run for development**

```bash
make dev                         # Postgres in Compose; LLM mock, API (reload) on :8080 and UI on :5173 on the host
uv run supertrends ingest              # fixture provider by default
uv run supertrends run daily
curl -fsS localhost:8080/api/v1/recommendations/latest | jq '.buys[].ticker, .sells[].ticker'
uv run supertrends today
```

As built Sprint 9 (S9-T05): `scripts/dev.sh` starts Postgres from `deploy/compose/docker-compose.dev.yml` (bound to 127.0.0.1, port `DEV_PG_PORT`, default 55432), runs `supertrends db migrate`, then starts the LLM mock, the API with `--reload` on 127.0.0.1 (`DEV_API_PORT`, default 8080) and the Vite dev server, which proxies `/api` to `SUPERTRENDS_DEV_API_URL`. Fixture providers are used and no key is needed. Ctrl-C stops the host processes; `make dev-down` removes the database.

**Native install of the release CLI**

```bash
make build-release
uv tool install dist/supertrends-*.whl
supertrends --version
SUPERTRENDS_DATABASE_URL=postgresql+psycopg://... supertrends db migrate
supertrends serve --bind 127.0.0.1:8080 &
supertrends healthcheck --url http://127.0.0.1:8080     # exit 0 when ready
```

Provided: `deploy/systemd/supertrends.service` `deploy/systemd/supertrends-daily.service` (oneshot, `supertrends run daily`), and `deploy/systemd/supertrends-daily.timer` (17:30 America/New_York, weekdays) for a single-host install without Kubernetes, with `scripts/install.sh` that installs the wheel into `/opt/supertrends`, writes an environment file with mode 0600, and enables the units. The units are hardened (`NoNewPrivileges`, `ProtectSystem=strict`, empty capability set, and more), hold no secrets (they read `/etc/supertrends/supertrends.env`), and the API unit runs `db migrate` before `serve`. The install script is idempotent, never overwrites the env file, and has `--uninstall`. Tests: `tests/unit/test_systemd_units.py` (TS-DEP-037).

**Compose run from the built image**

```bash
make image
make up                          # app + Postgres from deploy/compose/docker-compose.local.yml
make smoke                       # same suite as kind and Stoke
make down
```

**Demo mode (local run to see and verify the product)**

```bash
make demo           # builds the image, starts everything, seeds data, prints the URL
make demo-verify    # one PASS / FAIL line per function, plus demo-report/index.html with screenshots
make demo-down
```

Demo mode exists so the owner can look at the product and confirm it works without API keys, a cluster, or real market data. Requirements:
- `deploy/compose/docker-compose.demo.yml`: the app, Postgres, and the LLM mock, with `SUPERTRENDS_DEMO=1`, the fixture provider, and a one-shot seed service.
- The seed loads the synthetic dataset, then replays the last 60 trading days through the real run orchestrator, so the Today screen, date browsing, rankings, and the Track Record all have data. The synthetic tickers are constructed so the latest run has 3 buys and 2 sells, one ticker in each regime, a fresh Supertrend flip, a divergence, a Fibonacci hold, a breakout, an `event_risk` pick, and one excluded ticker.
- Every screen shows the banner "DEMO DATA: synthetic prices, not real markets". Demo mode cannot be enabled together with a real provider.
- The `/demo` tour lists each function, links to where it is shown, and displays its status.
- `scripts/demo_verify.py` checks the demo matrix below through the API, the CLI, MCP, and (from Sprint 4) the UI with Playwright, prints a table, writes `demo-report/index.html` with one screenshot per screen, and exits non-zero on any FAIL.
- `make demo` followed by `make demo-verify` runs in CI on every PR from Sprint 3 on.

Demo matrix (extend it in the same PR as any new function):

| Function | Verified by | Added in |
|---|---|---|
| Ingest and data quality flags | API status, excluded ticker shown with reason | 3 |
| All 12 factors scored, contributions sum to the composite | analysis endpoint for 3 tickers | 3 (fundamentals and regimes in 5) |
| Top 3 buys and top 2 sells, duplicate guard | latest recommendations | 3 |
| Supertrend line, direction, flip age | bars endpoint and chart overlay | 3, chart in 4 |
| Today, Ticker, Watchlist, Runs, Settings screens | Playwright screenshots | 4 |
| Narrative with numeric guard and template fallback | one LLM-mock narrative, one forced fallback | 5 |
| Dynamic weights and event risk | a trending and a ranging ticker, an earnings-window pick | 5 |
| Track record and backtest | statistics for the 60 replayed days | 6 |
| CLI and MCP parity with the API | `supertrends today --json`, MCP tool calls | 7 |
| Watchlist groups and add / remove | API round trip and UI | 3, UI in 4 |
| Replayed history (60 trading days) | `GET /api/v1/runs` pages: 60 published trading days | 3 |

As built in Sprint 3 (S3-T13): the seed service runs `supertrends demo seed [--days 60]`, which seeds the watchlist from `config/watchlist.demo.yaml` (the fixture universe plus `FXZ`, a symbol without fixture bars, which every run excludes with reason `no_data`), then replays the sessions ending at `SUPERTRENDS_FIXTURE_END_DATE` (default: the last completed session) with trigger `demo`. It refuses to run without `SUPERTRENDS_DEMO=1`, skips dates that already have a published run, and exits 1 on a failed run. The app and the worker start after the seed completes; the API listens on `DEMO_PORT` (default 8090), so `make up` and `make demo` can run side by side. `scripts/demo_verify.py` checks each matrix row added so far and prints SKIP with the sprint for the others. The LLM mock joins with the narrative LLM layer (Sprint 5). The fixture universe does not yet give 3 buys and 2 sells by construction (GATE_DEBT GD-021).

As built in Sprint 4 (S4-T09): the matrix and its checks live in `supertrends.demo.matrix` (each row also names the UI route that shows it), and `scripts/demo_verify.py` is a thin CLI over it. `GET /api/v1/demo` (section 6.1) runs the same checks read-only (`verify(..., mutate=False)`: the watchlist row lists groups and symbols instead of the add / remove round trip) over loopback to the app itself and caches the result for 30 s; it answers 204 No Content when `SUPERTRENDS_DEMO` is off (the UI also treats a 404 as off). The UI calls it once per session (`useDemo`, `ui/src/lib/api/demo.ts`): in demo mode the AppShell shows the sticky `DemoBanner` (a region landmark named "Demo mode") above the header on every route and adds a "Demo" nav link; the `/demo` route (`ui/src/routes/Demo.tsx`) shows the matrix with a status shape and word per row, a link to each screen, and the sprint, and is the not-found screen outside demo mode. `make demo-verify` then runs the demo Playwright config (`ui/playwright.demo.config.ts`, spec `ui/tests/e2e/demo/screens.spec.ts`, no web server, `DEMO_BASE_URL`) through `supertrends.demo.report`: one full-page screenshot per screen (Today, Ticker, Watchlist, Track record, Runs, Settings, Demo tour) into `demo-report/screens/`, each asserted to show the banner and its h1 with no loading skeleton left; the screens row is PASS only when all 7 pass, and `index.html` embeds the screenshots with relative paths. `--no-ui` skips Playwright (the screens row stays SKIP). The CI demo job installs Node, the UI dependencies, and the Chromium browser before `make demo-verify`.

As built in Sprint 5 (sprint end): the narrative and dynamic-weights rows have checks. The narrative row requires every pick of the latest run to carry a narrative with source `llm` or `template` (a template names no model), and runs the numeric guard (`check_numbers`) over its text against the pick and its analysis without the narrative, so every number must come from the published values. The weights row requires the factor weights of each checked ticker to sum to 100, a known regime, the run's market regime on every analysis with its threshold shift listed in `adjustments` (`risk-on market` or `risk-off market`), buy above sell threshold, and a boolean `event_risk` that names `days_to_earnings` when set. The demo seed still runs the template provider, and its fixture tickers are all trending with no earnings dates, so the spec'd cases (one LLM-mock narrative, one forced fallback, a ranging ticker, an earnings-window pick) are carried in GATE_DEBT GD-026.

As built in Sprint 6 (S6-T03): the "Track record and backtest" row has a check (`check_track_record`). It requires `GET /api/v1/track-record` to return overall statistics with `n` above 0 for some horizon (the outcome refresh after each published replay day filled them), a sample size on every row and the disclaimer, and `GET /api/v1/backtests` to list a completed run with `hypothetical: true` whose detail is also hypothetical. `supertrends demo seed` therefore ends with a backtest over the last 10 replayed sessions (skipped when a completed backtest exists, so a restarted seed adds none; a failed backtest exits 1).

As built in Sprint 7: the "CLI and MCP parity with the API" row has a check (`check_parity`). It runs the CLI's own request path (`supertrends.cli.client.call`, which `supertrends today --json` prints in remote mode) and requires the body to equal `GET /api/v1/recommendations/latest`; then it posts stateless JSON-RPC to `POST /mcp` with the token: `tools/list` must list 7 tools, and the `structuredContent` of `supertrends_recommend` and of `supertrends_analyze` for the first checked ticker must equal the REST bodies. Only read-only tools are called. The `mutate=False` mode of `GET /api/v1/demo` holds no token, and `/mcp` needs one, so the tour runs the CLI half only and says so in the row detail; `make demo-verify` runs both halves.

As built in Sprint 9 (GATE_DEBT GD-020, GD-021, GD-025, GD-026): the latest demo run holds every matrix case by construction. `FixtureUniverse.demo_symbols()` adds five demo-only profiles outside `symbols()`, so the 14 golden symbols and their hashes are untouched: DBA, DEH (earnings 2 sessions out, so `event_risk`) and DMF (a range that breaks out on the last session) are the 3 buys, the ETFs DFJ and DAB are the 2 sells. They sit in the `demo-cases` group of `config/watchlist.demo.yaml`. The fixture values depend only on the seed and the session index counted back from the end date, so the latest run is the same for any end date. With the 12 fixture tickers the run also shows the three regimes, a fresh flip, a regular divergence, a Fibonacci hold and FXZ excluded. `docker-compose.demo.yml` runs `llm-mock` (`supertrends llm-mock`, `supertrends.narrative.mock_server`, same image, no key, no published port): an OpenAI-compatible endpoint whose 3-sentence answer uses only numbers from the rendered evidence, so it passes the validation chain. `SUPERTRENDS_LLM_MOCK_FAIL=DAB` makes DAB fall back to the template with no model named. The checks now require each case: exactly 3 buys and 2 sells, the three factor cases, a flip within 5 bars, at least one LLM and one template narrative, all three regimes and an event-risk pick inside the window (TS-DEP-033, TS-DEP-036, TS-DEP-650, TS-NAR-650). The CI e2e stack seeds the same watchlist (`SUPERTRENDS_WATCHLIST_SEED` overrides `docker-compose.local.yml`), so the US-001 stack story asserts the exact picks. `POST /api/v1/watchlist/seed` (token) fills an empty watchlist from the seed for the UI "Seed default list"; it returns 409 when a ticker remains.

`docker-compose.local.yml`: the app image (read-only root filesystem, non-root, health check using `supertrends healthcheck`), Postgres with a named volume and health check, a one-shot `migrate` service, a one-shot `seed` service (fixture ingest and one run), and an LLM mock. `docker-compose.prod.yml`: pinned image digests, resource limits, no published database port, an internal network, and secrets from an env file outside the repository.

### 10.5 Path 3: Containerization using OCI

One deployable, one multi-stage Dockerfile. The same image runs the API (`supertrends serve`), the daily job (`supertrends run daily`), migrations (`supertrends db migrate`), and the stdio MCP server (`supertrends mcp`).

Dockerfile shape (pin every `FROM` by digest when you write it):

```dockerfile
# syntax=docker/dockerfile:1

# ---- stage 1: UI dependencies and build ----
FROM --platform=$BUILDPLATFORM node:22-bookworm-slim AS ui
WORKDIR /ui
COPY ui/package.json ui/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci
COPY ui/ ./
RUN npm run build

# ---- stage 2: Python dependencies (cached layer) ----
FROM python:3.12-slim-bookworm AS deps
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /app
COPY pyproject.toml uv.lock VERSION ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-install-project

# ---- stage 3: build and install the project ----
FROM deps AS build
COPY src/ ./src/
COPY config/ ./config/
COPY alembic.ini ./
COPY migrations/ ./migrations/
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev

# ---- stage 4: minimal runtime ----
FROM python:3.12-slim-bookworm AS runtime
ARG VERSION=0.0.0
ARG COMMIT=unknown
ARG CREATED=unknown
LABEL org.opencontainers.image.title="Super Trends Market Agent" \
      org.opencontainers.image.description="Supertrend market agent: daily top buys and sells with justification" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${COMMIT}" \
      org.opencontainers.image.created="${CREATED}" \
      org.opencontainers.image.source="https://github.com/mohnishbasha/stokeai-trading-supertrends" \
      org.opencontainers.image.vendor="Serverless Ventures LLC" \
      org.opencontainers.image.licenses="PolyForm-Noncommercial-1.0.0"
RUN groupadd -g 10001 supertrends && useradd -u 10001 -g 10001 -M -s /usr/sbin/nologin supertrends
ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    SUPERTRENDS_VERSION=${VERSION} SUPERTRENDS_COMMIT=${COMMIT} SUPERTRENDS_UI_DIR=/app/ui
WORKDIR /app
COPY --from=build /opt/venv /opt/venv
COPY --from=build /app/src /app/src
COPY --from=build /app/config /app/config
COPY --from=build /app/alembic.ini /app/alembic.ini
COPY --from=build /app/migrations /app/migrations
COPY --from=ui /ui/dist /app/ui
USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
  CMD ["supertrends", "healthcheck", "--url", "http://127.0.0.1:8080"]
ENTRYPOINT ["supertrends"]
CMD ["serve", "--bind", "0.0.0.0:8080"]
```

Requirements:
- OCI image format, multi-arch `linux/amd64` and `linux/arm64` through buildx. ARM64 is the production architecture (DGX Spark). Confirm that every wheel in `uv.lock` has an `aarch64` build (numpy, pandas, psycopg binary); if one does not, build it in the `deps` stage and record it in an ADR. CI runs the unit test suite inside the ARM64 image under QEMU at least on `staging`.
- Replace `ghcr.io/astral-sh/uv:latest` and both base images with digest-pinned references. Evaluate a distroless or Chainguard Python runtime; adopt it if numpy and pandas run on it for both architectures, otherwise keep slim and record why.
- Non-root, read-only root filesystem (the app writes only to `/tmp`, mounted as `emptyDir`), a health check that needs no shell (exec form of the CLI).
- Standard `org.opencontainers.image.*` labels wired to `VERSION` and the commit, as above.
- Tagging: immutable `{VERSION}` on release, `sha-{short}` on every merge to `staging`, never `latest`. Deployments reference the digest.
- Registry: GHCR.
- Signing and supply chain: cosign keyless, SBOM (SPDX) and SLSA provenance attached by buildx, Trivy failing on high or critical.
- Non-image OCI artifacts: the Helm chart is pushed with `helm push` to `oci://ghcr.io/mohnishbasha/charts`. Super Trends ships no models or large assets, so `oras` is used only in the air-gap mirror procedure.

Commands:

```bash
make image                 # local arch, loaded into Docker
make image-multiarch       # both arches, proves the build
make image-scan IMAGE_REF=<ref>   # trivy, fixed HIGH and CRITICAL fail
make image-push            # CI only: build, push, SBOM, provenance, cosign sign
make image-verify          # what a consumer runs:
cosign verify ghcr.io/mohnishbasha/stokeai-supertrends:1.0.0 \
  --certificate-identity-regexp '^https://github.com/mohnishbasha/stokeai-trading-supertrends/' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

### 10.6 Path 4: Helm chart for a Kubernetes cluster

Chart tree:

```
deploy/helm/stokeai-supertrends/
  Chart.yaml
  values.yaml
  values.schema.json
  values-kind.yaml          # local kind, bundled Postgres, fixture provider, template narratives (LLM mock deferred, ADR-112)
  values-stoke.yaml         # existing k3s ARM64 cluster on DGX Spark (stage and prod)
  values-selfhost.yaml      # any single cluster, bundled Postgres, template narratives by default
  values-hosted.yaml        # AWS: external Postgres, ALB ingress, External Secrets
  templates/
    _helpers.tpl
    configmap-scoring.yaml
    deployment-api.yaml
    deployment-worker.yaml        # manual-run worker (ADR-020)
    service.yaml
    cronjob-daily-run.yaml
    job-migrate.yaml              # pre-install, pre-upgrade hook
    job-seed.yaml                 # post-install hook when seed.enabled (kind)
    statefulset-postgres.yaml     # when postgres.enabled
    service-postgres.yaml
    ingress.yaml
    hpa.yaml
    pdb.yaml
    networkpolicy.yaml
    serviceaccount.yaml
    servicemonitor.yaml
    prometheusrule.yaml
    configmap-dashboard.yaml
    externalsecret.yaml           # when externalSecrets.enabled
    NOTES.txt
    tests/
      test-health.yaml
      test-api.yaml
```

Seed `values.yaml` (no secret values in any committed file):

```yaml
image:
  repository: ghcr.io/mohnishbasha/stokeai-supertrends
  tag: ""            # defaults to .Chart.AppVersion
  digest: ""         # when set, wins over tag
  pullPolicy: IfNotPresent
imagePullSecrets: []

replicaCount: 1
env: prod

api:
  port: 8080
  resources:
    requests: { cpu: 100m, memory: 256Mi }
    limits: { cpu: "1", memory: 512Mi }
  terminationGracePeriodSeconds: 30

dailyRun:
  enabled: true
  schedule: "30 17 * * 1-5"
  timeZone: America/New_York
  suspend: false
  activeDeadlineSeconds: 3600
  backoffLimit: 1
  resources:
    requests: { cpu: 500m, memory: 512Mi }
    limits: { cpu: "2", memory: 1536Mi }

providers:
  market: massive          # fixture | massive | alternate
  fundamentals: massive
  massiveBaseUrl: https://api.massive.com
  ratePerMinute: 5

llm:
  narrativeProvider: openai_compatible   # template | openai_compatible
  baseUrl: ""              # set per profile; empty means template narratives
  model: ""
  timeoutSeconds: 8

secrets:
  existingSecret: supertrends-secrets   # keys: SUPERTRENDS_API_TOKEN, SUPERTRENDS_MASSIVE_API_KEY, SUPERTRENDS_LLM_API_KEY, SUPERTRENDS_DATABASE_URL
externalSecrets:
  enabled: false
  secretStoreRef: { name: "", kind: ClusterSecretStore }

postgres:
  enabled: true            # bundled single-instance Postgres
  image: { repository: postgres, tag: "17", digest: "" }
  storage: { size: 10Gi, storageClass: "" }
  resources:
    requests: { cpu: 100m, memory: 256Mi }
    limits: { cpu: "1", memory: 1Gi }
  existingSecret: supertrends-postgres   # key: POSTGRES_PASSWORD
externalDatabase:
  enabled: false           # when true, SUPERTRENDS_DATABASE_URL comes from secrets.existingSecret

scoring:
  config: {}               # empty means the default config baked into the image; otherwise rendered to a ConfigMap

ingress:
  enabled: false
  className: ""
  host: ""                 # Stoke profile: supertrends.openstoke.com (stage: supertrends-stage.openstoke.com)
  annotations: {}
  tls: []

autoscaling:
  enabled: false
  minReplicas: 1
  maxReplicas: 3
  targetCPUUtilizationPercentage: 70

pdb:
  enabled: false
  minAvailable: 1

networkPolicy:
  enabled: true
  ingressFrom: []          # namespace and pod selectors allowed to reach the API
  llmEgress: []            # selectors for the LLM gateway
  providerEgressCIDRs: ["0.0.0.0/0"]   # 443 only; narrow where the CNI supports FQDN policy

metrics:
  serviceMonitor: { enabled: false, labels: {} }
  prometheusRule: { enabled: false, labels: {} }
  dashboard: { enabled: false, labels: { grafana_dashboard: "1" } }

nodeSelector: {}
tolerations: []
affinity: {}

podSecurityContext:
  runAsNonRoot: true
  runAsUser: 10001
  runAsGroup: 10001
  fsGroup: 10001
  seccompProfile: { type: RuntimeDefault }
securityContext:
  allowPrivilegeEscalation: false
  readOnlyRootFilesystem: true
  capabilities: { drop: ["ALL"] }
```

Chart rules:
- `Chart.yaml` `version` and `appVersion` equal `VERSION` (checked by `check-versions.sh`).
- `values.schema.json` validates every key, rejects unknown keys, rejects any key named `password`, `token`, or `apiKey` that carries a literal value, and validates the cron expression format.
- API Deployment: `RollingUpdate` with `maxUnavailable: 0`, `maxSurge: 1`; startup, readiness (`/readyz`), and liveness (`/healthz`) probes; `preStop` sleep of 5 seconds and SIGTERM handling so in-flight requests finish; `/tmp` as `emptyDir`.
- The daily run is a CronJob with `concurrencyPolicy: Forbid`, `timeZone`, `startingDeadlineSeconds: 3600`, and history limits. Because the run is a CronJob, the API is stateless and can scale horizontally.
- Migration Job runs as a `pre-install,pre-upgrade` hook with `hook-delete-policy: before-hook-creation,hook-succeeded`. Migrations are backward compatible for one version so rollback works; readiness and the migrate hook accept a schema newer than the image (ADR-133).
- Bundled Postgres is a single-replica StatefulSet with a PVC. With `externalDatabase.enabled` it is not rendered.
- PodDisruptionBudget and HPA are rendered only when enabled and only make sense with more than one replica; the hosted profile enables both.
- NetworkPolicy default deny with the allowances listed in Security Guidelines.
- Helm tests: `test-health` (calls `/readyz`), `test-api` (calls `/api/v1/recommendations/latest` and accepts 200 or a well-formed 404 "no run yet").

Profiles:

| Profile | Database | Provider | LLM | Exposure | Notes |
|---|---|---|---|---|---|
| `values-kind.yaml` | bundled | fixture | template narratives (in-chart mock deferred, ADR-112) | NodePort 30080 | CI and local loop; seeds fixture sessions with a post-install Job (`seed.enabled`) |
| `values-stoke.yaml` | bundled on `local-path` (or the class found in the inventory) | massive | Stoke gateway | `supertrends.openstoke.com` (stage: `supertrends-stage.openstoke.com`) through the tailnet service or the existing ingress found in the inventory; reachable only privately | `nodeSelector: {kubernetes.io/arch: arm64}`, ServiceMonitor and dashboard on, no GPU |
| `values-selfhost.yaml` | bundled | massive | template (LLM optional) | ingress off by default | air-gap friendly: `global.imageRegistry` override |
| `values-hosted.yaml` | external (AWS RDS Postgres) | massive | any OpenAI-compatible endpoint | ALB ingress with TLS | External Secrets from AWS Secrets Manager, HPA 2 to 3, PDB on, amd64 or arm64 (Graviton) |

As built (S8-T02, ADR-116): `values-stoke.yaml` holds only generic settings and `REPLACE_FROM_STOKE_INVENTORY` placeholders (LLM URL and model, namespace selectors). The hostnames in the table above are the intended values; they are set only in the Stoke GitOps patch (template: git-ignored `private/stoke-values.yaml`), never in this repository. Ingress is off in the profile. The inventory output ends with a "Where each row goes" list that maps rows to values keys. No INSTALL item is planned.

**Stoke profile and inventory.** Stoke already runs a platform. Super Trends reuses it and installs nothing cluster-wide. `scripts/stoke-inventory.sh` (read-only) writes `private/STOKE_INVENTORY.md` (git-ignored) with one row per dependency:

| Component | Expected on Stoke | Super Trends needs | Expected class |
|---|---|---|---|
| Kubernetes (k3s, ARM64) | yes | a namespace | REUSE |
| Flux v2 (source, helm, kustomize controllers) | yes | OCIRepository, HelmRelease, Kustomization | REUSE |
| LLM gateway in front of vLLM (AIBrix) | yes | an OpenAI-compatible base URL and a model name | REUSE |
| kube-prometheus-stack | yes | ServiceMonitor, PrometheusRule, dashboard ConfigMap | REUSE |
| Storage class | k3s `local-path` or other | a 10Gi PVC for Postgres | REUSE |
| Ingress or tailnet exposure | Traefik (k3s default) and Tailscale | one HTTP route, private | REUSE |
| Secret management (SOPS or External Secrets) | find out | 2 Secrets per namespace | REUSE if present, else plain Secrets created by the owner |
| NetworkPolicy enforcement | depends on CNI | default deny plus allowances | REUSE if enforced, else document the gap |
| Postgres operator | probably none | none: the bundled StatefulSet is enough | NOT NEEDED |
| GPU Operator, KubeRay | yes | nothing | NOT NEEDED |

The script records the gateway's in-cluster service URL and the served model names (from the gateway's `/v1/models`) so `values-stoke.yaml` can be filled without guessing. If a model must be chosen, prefer a small instruct model already served; Super Trends's narrative task is short and structured. Record the choice and the measured acceptance rate in `docs/NARRATIVE_EVAL.md`. Do not deploy a model for Super Trends.

Local cluster loop:

```bash
make kind-up
make image
make kind-load
make helm-install                 # PROFILE=kind
make helm-test
kubectl -n supertrends port-forward svc/supertrends 8080:8080 &
make smoke
make helm-uninstall && make kind-down
```

Remote install from the OCI chart (any cluster, without Flux):

```bash
helm upgrade --install supertrends oci://ghcr.io/mohnishbasha/charts/stokeai-supertrends \
  --version 1.0.0 -n supertrends --create-namespace \
  -f values-stoke.yaml \
  --set image.digest=sha256:<digest-from-release> \
  --atomic --wait --timeout 10m
helm test supertrends -n supertrends --logs
helm history supertrends -n supertrends
helm rollback supertrends <revision> -n supertrends --wait
```

Secrets the owner creates once per namespace (values never enter git):

```bash
kubectl -n supertrends create secret generic supertrends-postgres --from-literal=POSTGRES_PASSWORD="$(openssl rand -hex 24)"
kubectl -n supertrends create secret generic supertrends-secrets \
  --from-literal=SUPERTRENDS_API_TOKEN="$(openssl rand -hex 32)" \
  --from-literal=SUPERTRENDS_MASSIVE_API_KEY="<key>" \
  --from-literal=SUPERTRENDS_LLM_API_KEY="" \
  --from-literal=SUPERTRENDS_DATABASE_URL="postgresql+psycopg://supertrends:<same password>@supertrends-postgres:5432/supertrends"
```

**Stoke through Flux (the production path).** Stoke uses Flux for GitOps. Super Trends ships manifests that the Stoke GitOps repository references:

```
deploy/flux/
  base/
    namespace.yaml
    ocirepository.yaml      # chart source, cosign-verified
    helmrelease.yaml
    kustomization.yaml
  overlays/
    stage/                  # namespace supertrends-stage, sha- chart or prerelease, replicas may be 0
      kustomization.yaml
      patch-helmrelease.yaml
      patch-ocirepository.yaml   # as built: pins one sha- chart tag
    prod/                   # namespace supertrends, released chart version, image by digest
      kustomization.yaml
      patch-helmrelease.yaml
      patch-ocirepository.yaml   # as built: pins the released semver
  components/
    external-secrets/       # as built: optional ExternalSecret objects, no values
```

As built (S8-T04, ADR-115): the chart tag lives in `patch-ocirepository.yaml` in each overlay, and `deploy/flux/README.md` lists every placeholder and the promotion and rollback commands.

Shape of the two key objects (confirm API versions against the Flux version found in the inventory):

```yaml
apiVersion: source.toolkit.fluxcd.io/v1
kind: OCIRepository
metadata:
  name: stokeai-supertrends
  namespace: supertrends
spec:
  interval: 10m
  url: oci://ghcr.io/mohnishbasha/charts/stokeai-supertrends
  ref:
    semver: "1.x"
  verify:
    provider: cosign
    matchOIDCIdentity:
      - issuer: "^https://token.actions.githubusercontent.com$"
        subject: "^https://github.com/mohnishbasha/stokeai-trading-supertrends/.*$"
---
apiVersion: helm.toolkit.fluxcd.io/v2
kind: HelmRelease
metadata:
  name: supertrends
  namespace: supertrends
spec:
  interval: 10m
  chartRef:
    kind: OCIRepository
    name: stokeai-supertrends
  install:
    remediation: { retries: 2 }
  upgrade:
    remediation: { retries: 2, strategy: rollback }
  test:
    enable: true
  rollback:
    cleanupOnFail: true
  values:
    env: prod
    image:
      digest: sha256:REPLACE_WITH_RELEASE_DIGEST
    nodeSelector:
      kubernetes.io/arch: arm64
    llm:
      baseUrl: REPLACE_FROM_STOKE_INVENTORY
      model: REPLACE_FROM_STOKE_INVENTORY
    metrics:
      serviceMonitor: { enabled: true }
      prometheusRule: { enabled: true }
      dashboard: { enabled: true }
```

The GHCR image and chart packages are public, so no pull secret is needed; after the first publish, record in the owner checklist that the package visibility must be set to public. The manifests in this public repository keep the `REPLACE_` placeholders; real cluster values are patched in the Stoke GitOps repository. Promotion is a pull request to the Stoke GitOps repository that changes the chart version and image digest in the overlay. Rollback is reverting that pull request, or in an emergency:

```bash
flux suspend helmrelease supertrends -n supertrends
helm rollback supertrends <revision> -n supertrends --wait
# fix forward in git, then
flux resume helmrelease supertrends -n supertrends
```

Chart verification in CI:
- `helm lint` and `helm template` for every profile (`make helm-lint`), output validated with `kubeconform`.
- Schema negative tests: a values file with a literal secret, an invalid cron, and an unknown key must each fail.
- `kind-e2e`: kind install with the kind profile, post-install seed and run, Helm tests, smoke suite.
- Upgrade and rollback test (`make helm-upgrade-test`, workflow `kind-upgrade`, ADR-117): chart and image built from the previous git ref (default: the latest `sprint-*-complete` tag; `PREV_REF` overrides; once v1.0.0 is published the job can pull `oci://ghcr.io/mohnishbasha/charts/stokeai-supertrends` at the previous release instead) to the current chart, smoke, `helm rollback`, smoke. Rollback keeps the newer schema, so the last smoke run is old code on the new schema. When the previous ref predates forward-compatible readiness and a migration changed, the test asserts a safe stalled rollback instead (ADR-133).
- `kustomize build` and schema validation for both Flux overlays.

Air-gapped install (self-host profile): mirror the image and chart into a private registry with `oras copy` or `skopeo copy --all`, set `global.imageRegistry` and the chart URL, and use the `fixture` or an internally reachable provider. `DEPLOYMENT.md` carries the exact commands. As built (S8-T06, ADR-117): `make airgap-test` starts `registry:2` (pinned by digest) on the kind network, mirrors the app image with `docker push` and Postgres with `oras copy` (the manifest for the node platform; the install overrides `postgres.image.digest` with that digest), pushes the chart with `helm push --plain-http`, installs from the OCI chart with `global.imageRegistry=<registry as the nodes see it>`, asserts every pod image comes from the local registry, and runs Helm tests and smoke. `deploy/kind/cluster-airgap.yaml` and `deploy/kind/README-airgap.md` hold the node setup.

### 10.7 CI and CD pipeline map

| Workflow | Trigger | What it does |
|---|---|---|
| `ci.yml` | PR and push to `develop`, `staging`, `main` | lint, type-check, unit, coverage thresholds (Postgres service, so integration tests count), integration (Postgres service), e2e (Playwright on Compose: `make image`, `make up`, `make e2e`; the global setup publishes a run for the last completed session, failure screenshots upload as `e2e-results`), image build for both architectures, `helm-lint`, version and changelog checks, gitleaks, audits |
| `kind-e2e.yml` | PR touching `src/`, `deploy/`, `Dockerfile`; push to `staging` | kind install, Helm tests, smoke suite, upgrade and rollback test |
| `release-images.yml` | push to `staging` (sha tag), tag `v*` (version tag, must equal `VERSION`), manual dispatch from `staging` or a tag | as built S8-T03 (ADR-113): amd64 build and Trivy before push, multi-arch push with `sbom: true` and `provenance: mode=max`, Trivy again on the pushed digest per platform, cosign keyless sign by digest, digest as job output and in the summary; per-ref concurrency without cancel |
| `release-chart.yml` | same as above | as built S8-T03 (ADR-114): `make helm-lint`, `make helm-package`, `make helm-push` to `oci://ghcr.io/mohnishbasha/charts`, cosign keyless sign by digest; chart version `<VERSION>-sha-<7 char sha>` on `staging`, `<VERSION>` on a tag |
| `seeded-cve-check.yml` | PR touching the release image workflow, `Dockerfile`, `Makefile` or `tests/fixtures/seeded-cve/`; manual dispatch | builds the seeded vulnerable fixture and requires `make image-scan` to exit non-zero (TS-DEP-026, ADR-113) |
| `release.yml` | tag `v*` | version check, full suite, calls the two workflows above, creates the GitHub Release |
| `harness-smoke.yml` | push to `staging`, tag `v*` | MCP client against the API with fixture data (as built S7-T05: job `harness-smoke-tests` runs `make demo`, `make harness-smoke`, and `make harness-validate`; ADR-110) |
| `flux-validate.yml` | PR touching `deploy/flux/**`, push to `develop` and `staging` | `kustomize build`, schema validation (as built S8-T04: `make flux-validate` runs `kubeconform -strict -summary` against Kubernetes and Flux CRD schemas, then the Flux manifest unit tests; kustomize and kubeconform pinned by SHA-256; ADR-115) |
| `kind-upgrade.yml` | PR touching `src/`, `migrations/`, `deploy/helm/`, `deploy/kind/`, `Dockerfile`, the two scripts; push to `staging` | jobs `upgrade-rollback` (`make helm-upgrade-test`, full git history for the tag) and `airgap` (`make airgap-test`, oras pinned by SHA-256); ADR-117 |
| `nightly.yml` | schedule | full suite inside the ARM64 image under QEMU, dependency audit, determinism hash check |

Deployment to Stoke is pull-based through Flux. CI never holds cluster credentials.

As built (Spark, ADR-134): `make stokeai-deploy-spark` installs staging on one Spark node with Helm and Alpaca market data, and `make stokeai-deploy-routes` publishes it at `https://supertrends-stage.openstoke.com` on every Stoke gateway (tailnet only). LiteLLM (ADR-137): `make stokeai-register-litellm` registers the MCP server with the LiteLLM gateway on the cluster, and `make stokeai-deploy-spark LITELLM=1 LLM_MODEL=<model>` sends narratives through the same proxy (`LITELLM=mcp` only admits LiteLLM to `/mcp`).

As built (S8-T05, ADR-118): `make stokeai-gitops-bundle` writes the ready-to-copy `supertrends-stage` overlay to git-ignored `private/gitops/supertrends-stage/`, and the owner opens the GitOps pull request from it. After Flux reconciles, `make stokeai-stage-verify KUBE_CONTEXT=<context> STAGE_URL=https://<stage host>` runs health, `helm test`, smoke and a run, and `ROLLBACK=1` adds the suspend, rollback, smoke, resume drill. Both are owner, cluster only.

### 10.8 Which sprint delivers which part

| Sprint | Build and deployment deliverable |
|---|---|
| 0 | Makefile, prerequisites script, Dockerfile skeleton, Compose, CI building both architectures, inventory script |
| 1 | Compose with Postgres and migrations, smoke suite skeleton |
| 3 | Real image, minimal chart, kind loop, `kind-e2e` in CI, CronJob, full smoke suite |
| 3 to 9 | Demo mode (`make demo`, `make demo-verify`), extended every sprint |
| 4 to 7 | Every sprint checklist: image builds, chart installs on kind, smoke suite passes against it |
| 6 | ServiceMonitor, PrometheusRule, dashboard |
| 8 | Complete chart and schema, four profiles, signed `sha-` images and OCI chart, Flux overlays, staging on Stoke, upgrade and rollback test, air-gap notes, `docs/DEPLOYMENT.md` |
| 9 | Signed multi-arch `1.0.0` image and chart, production on Stoke by digest |


### 10.9 Semantic versioning

`MAJOR.MINOR.PATCH`. MAJOR: breaking change to the HTTP API, MCP tool schemas, CLI flags, database schema without an automatic migration, or the meaning of a score. MINOR: new capability, backward compatible. PATCH: fixes only. Pre-1.0 versions are `0.{sprint}.{patch}` and carry no compatibility promise.

The scoring config has its own integer `scoring.version`. Any change to weights, thresholds, or formulas bumps it and is called out in the changelog under a "Scoring" heading, because it changes what the picks mean.

### 10.10 Version source of truth

The root `VERSION` file (one line, no `v` prefix). Everything else derives from it or is checked against it:

| File | Field | How |
|---|---|---|
| `pyproject.toml` | `project.version` | dynamic, read from `VERSION` by the build backend |
| `ui/package.json` | `version` | checked |
| `integrations/pi/package.json` | `version` | checked |
| `deploy/helm/stokeai-supertrends/Chart.yaml` | `version` and `appVersion` | checked |
| Container labels | `org.opencontainers.image.version` | build arg from `VERSION` |
| `supertrends --version`, `/healthz` | version, commit | read at build time |

### 10.11 scripts/check-versions.sh

```bash
#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
CANONICAL="$(tr -d '[:space:]' < VERSION)"
if ! [[ "$CANONICAL" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.]+)?$ ]]; then
  echo "x VERSION is not semver: '$CANONICAL'"; exit 1
fi
check() {
  local actual="$1" file="$2"
  if [[ "$actual" != "$CANONICAL" ]]; then
    echo "x Version mismatch in $file: expected $CANONICAL, got $actual"
    exit 1
  fi
  echo "ok $file: $CANONICAL"
}
check "$(jq -r .version ui/package.json)" "ui/package.json"
check "$(jq -r .version integrations/pi/package.json)" "integrations/pi/package.json"
check "$(awk '/^version:/{print $2}' deploy/helm/stokeai-supertrends/Chart.yaml | tr -d '"')" "Chart.yaml version"
check "$(awk '/^appVersion:/{print $2}' deploy/helm/stokeai-supertrends/Chart.yaml | tr -d '"')" "Chart.yaml appVersion"
echo "All versions consistent: $CANONICAL"
```

Runs in CI on every PR to `staging` and `main`. Files that do not exist yet in early sprints are skipped with a guard you add, and the guard is removed in the sprint that creates the file. As built Sprint 9: every file exists, so `scripts/check-versions.sh` has no guards left.

### 10.12 Version bump process

1. On a branch off `develop`: edit `VERSION`, then run `make version-sync` (writes the checked files).
2. Move the `[Unreleased]` changelog entries under a new `## [X.Y.Z] - YYYY-MM-DD` heading and leave an empty `[Unreleased]`.
3. Run `scripts/check-versions.sh` and `make check`.
4. Commit as `chore: release X.Y.Z`, open the PR.

### 10.13 Changelog protocol

`CHANGELOG.md` follows Keep a Changelog. `[Unreleased]` is always present. Every PR that changes behavior adds a line under Added, Changed, Deprecated, Removed, Fixed, Security, or Scoring. CI fails a PR labeled `type:feature` or `type:bug` that does not touch `CHANGELOG.md`.

### 10.14 scripts/extract-changelog.sh

```bash
#!/usr/bin/env bash
set -euo pipefail
VERSION="${1:?Usage: $0 <version>}"
awk "/^## \\[${VERSION}\\]/{found=1; next} found && /^## \\[/{exit} found{print}" CHANGELOG.md
```

### 10.15 Git tagging strategy

- Releases: annotated tags on `main`: `git tag -a vX.Y.Z -m "Super Trends vX.Y.Z"`.
- Sprints: lightweight tags on `staging`: `sprint-N-complete`. The runner depends on these.
- Never move or delete a pushed tag.

### 10.16 Release workflow (CI)

```
tag vX.Y.Z pushed
  -> check-versions (tag must equal VERSION)
  -> full test suite
  -> build images linux/amd64 + linux/arm64 (buildx)
  -> Trivy scan (fail on HIGH, CRITICAL)
  -> push ghcr.io/mohnishbasha/stokeai-supertrends:X.Y.Z and :sha-<short>
  -> cosign sign (keyless), attach SBOM (SPDX) and SLSA provenance
  -> helm package (version X.Y.Z, appVersion X.Y.Z), helm push to oci://ghcr.io/mohnishbasha/charts, cosign sign
  -> create GitHub Release, body from scripts/extract-changelog.sh, attach SBOM and image digests
```

### 10.17 Release checklist

Pre-release
- [ ] Final Gate green (all sprint checklists checked, `docs/GATE_DEBT.md` empty); no open `priority:p0` or `priority:p1` issues in the milestone
- [ ] `scripts/check-versions.sh` passes; changelog section written
- [ ] Security review complete

Staging validation
- [ ] `sha-` image and chart deployed to `supertrends-stage` on Stoke by digest
- [ ] Helm tests and smoke suite pass on staging
- [ ] One full real-provider run reviewed by the owner

Release
- [ ] PR `staging` to `main` approved by the owner and merged
- [ ] Annotated tag pushed; release workflow green
- [ ] `cosign verify` succeeds for the image and the chart
- [ ] Production overlay updated to the new chart version and image digest

### 10.18 Post-release actions

- Back-merge `main` into `develop`.
- Bump `VERSION` on `develop` to the next patch with a `-dev` suffix.
- Confirm the first scheduled production run published.
- Close the milestone; open the next one.
- Record the release in `docs/RETROSPECTIVES.md`.

### 10.19 Environment Model

| Environment | Where | Data provider | LLM | Purpose |
|---|---|---|---|---|
| dev | Host or Compose | fixture (default) or real | mock or any OpenAI-compatible endpoint | Daily development |
| ci | GitHub Actions, kind | fixture | mock | Tests, chart install |
| stage | Stoke, namespace `supertrends-stage` | real | Stoke gateway | Pre-release validation |
| prod | Stoke, namespace `supertrends` | real | Stoke gateway | The owner's daily use |

On Stoke, stage and prod are two namespaces on the same cluster. Super Trends is CPU-only and small, so this costs no GPU capacity. Stage scales to zero replicas outside release weeks (`replicaCount: 0`, CronJob suspended).

### 10.20 Environment variables

| Name | dev | stage | prod | Notes |
|---|---|---|---|---|
| `SUPERTRENDS_ENV` | `dev` | `stage` | `prod` | |
| `SUPERTRENDS_DATABASE_URL` | `postgresql+psycopg://supertrends:supertrends@localhost:5432/supertrends` | from Secret | from Secret | |
| `SUPERTRENDS_MARKET_PROVIDER` | `fixture` | `massive` | `massive` | `fixture`, `massive`, or the alternate |
| `SUPERTRENDS_FUNDAMENTALS_PROVIDER` | `fixture` | `massive` | `massive` | may differ from the market provider |
| `SUPERTRENDS_MASSIVE_API_KEY` | empty | from Secret | from Secret | |
| `SUPERTRENDS_MASSIVE_BASE_URL` | `https://api.massive.com` | same | same | legacy host also works |
| `SUPERTRENDS_PROVIDER_RATE_PER_MIN` | `5` | per plan | per plan | match the purchased plan |
| `SUPERTRENDS_LLM_BASE_URL` | `http://localhost:8089/v1` (mock) | gateway URL from inventory | same | OpenAI-compatible |
| `SUPERTRENDS_LLM_MODEL` | `mock` | model served on Stoke | same | |
| `SUPERTRENDS_LLM_API_KEY` | empty | from Secret if required | same | |
| `SUPERTRENDS_NARRATIVE_PROVIDER` | `template` | `openai_compatible` | `openai_compatible` | falls back to template |
| `SUPERTRENDS_API_TOKEN` | `dev-token` | from Secret | from Secret | write endpoints |
| `SUPERTRENDS_SCORING_CONFIG` | `config/scoring.yaml` | mounted ConfigMap | mounted ConfigMap | |
| `SUPERTRENDS_RUN_CRON` | n/a | `30 17 * * 1-5` | `30 17 * * 1-5` | America/New_York |
| `SUPERTRENDS_LOG_LEVEL` | `debug` | `info` | `info` | |
| `SUPERTRENDS_SOURCE_URL` | repo URL | repo URL at commit | repo URL at commit | license and source link shown in the UI |
| `SUPERTRENDS_ALLOWED_HOSTS` | `localhost` | `supertrends-stage.openstoke.com` | `supertrends.openstoke.com` | Host header allowlist |
| `SUPERTRENDS_BIND` | `127.0.0.1:8080` | `0.0.0.0:8080` | `0.0.0.0:8080` | |


Verify the latest stable version of each at implementation time, pin exact versions in the lock files, and record them in `docs/ARCHITECTURE.md`. The constraints below are floors, not targets.

### 10.21 Dependency versions: Python (pyproject.toml)

| Package | Constraint | Purpose |
|---|---|---|
| python | `>=3.12,<3.13` | runtime |
| fastapi | `>=0.115` | HTTP API |
| uvicorn[standard] | `>=0.32` | ASGI server |
| pydantic, pydantic-settings | `>=2.9` | models and settings |
| sqlalchemy | `>=2.0.36` | ORM and queries |
| alembic | `>=1.14` | migrations |
| psycopg[binary] | `>=3.2` | Postgres driver |
| numpy | `>=2.1` | numeric core |
| pandas | `>=2.2` | bar frames, resampling |
| exchange-calendars | `>=4.5` | trading calendar |
| httpx | `>=0.27` | provider and LLM clients |
| tenacity | `>=9.0` | retries |
| typer | `>=0.13` | CLI |
| structlog | `>=24.4` | logging |
| prometheus-client | `>=0.21` | metrics |
| mcp | current stable | MCP server SDK |
| pyyaml | `>=6.0` | config |
| dev: pytest, pytest-cov, pytest-asyncio, hypothesis, respx, ruff, mypy, pip-audit, testcontainers | current stable | tests and tooling |

Do not add a technical-analysis library (TA-Lib, pandas-ta) as a runtime dependency. The indicators are implemented in-house so the formulas match the specification and TradingView exactly, and so the ARM64 image has no native build surprises. A TA library may be used in tests only, as an independent cross-check.

### 10.22 Dependency versions: TypeScript (ui/package.json)

| Package | Constraint | Purpose |
|---|---|---|
| react, react-dom | `^19` | UI |
| vite | `^6` | build |
| typescript | `^5.6` | language |
| react-router | `^7` | routing |
| @tanstack/react-query | `^5` | server state |
| zustand | `^5` | UI state |
| lightweight-charts | `^5` | financial charts (Apache-2.0, by TradingView) |
| openapi-typescript, openapi-fetch | current stable | generated API client |
| vitest, @testing-library/react, @axe-core/playwright, @playwright/test, eslint | current stable | tests and lint |

`integrations/pi`: `pi-agent-core` and `@sinclair/typebox`, current stable; confirm package names at implementation time.

### 10.23 Dependency versions: Infrastructure

| Component | Version |
|---|---|
| PostgreSQL | 17 |
| Helm | 3.16 or later |
| kind node image | match the Stoke k3s minor version found in the inventory |
| Flux | the version running on Stoke |


### 10.24 Backup and restore

Backup: `supertrends db backup --out PATH` (custom-format `pg_dump`, file mode 0600; ADR-105). The connection comes from `SUPERTRENDS_DATABASE_URL` and is passed to `pg_dump` through `PG*` environment variables, never argv. The image does not contain `pg_dump`; run the command from a host or a `postgres:17` container that has it (or the operator workstation). Use `pg_dump` and `pg_restore` of version 17 or newer; a 15 client cannot dump a 17 server.

Restore into an empty database (the server version must be the same major or newer):

```bash
createdb -h HOST -U USER supertrends_restored
PGPASSWORD=... pg_restore --no-owner --exit-on-error -h HOST -U USER -d supertrends_restored backup.dump
SUPERTRENDS_DATABASE_URL=postgresql+psycopg://USER:...@HOST/supertrends_restored supertrends db migrate   # prints the revision; no-op at head
```

Restore over a live database only after stopping the API, worker, and CronJob; add `--clean --if-exists` to replace existing objects. The append-only triggers are part of the dump and are restored with it. The integration test `it_backup_pg_dump_restore_roundtrip_preserves_recommendations` exercises this path. Retention (ADR-031, ADR-105) runs after each daily run and as `supertrends db prune [--dry-run]`.

---

## 11. Observability

### 11.1 Metrics

All metrics are exposed at `GET /metrics` on the API (port 8080). Run-side metrics come from Postgres through a custom collector (ADR-023); HTTP metrics are in-process. No label carries a ticker, a run ID, a user value, or a secret. "Source" says where the value comes from.

| Metric | Type | Labels | Source | Meaning |
|---|---|---|---|---|
| `supertrends_run_duration_seconds` | gauge | none | DB: last finished run | `finished_at - started_at` of the most recent published or failed run |
| `supertrends_run_state_total` | counter | `state` (8 values) | DB `metric_counters` | state transitions entered |
| `supertrends_tickers_scored` | gauge | none | DB: latest published run | tickers with `status = 'scored'` |
| `supertrends_tickers_excluded` | gauge | `reason` (`stale`, `insufficient_history`, `no_data`, `unresolved`) | DB: latest published run | excluded tickers by reason |
| `supertrends_data_freshness_seconds` | gauge | none | DB | seconds between the close of the last completed session and now if the latest stored benchmark bar is older than that session, else 0 |
| `supertrends_provider_requests_total` | counter | `provider`, `status` (`2xx`, `4xx`, `429`, `5xx`, `timeout`, `error`, `cache`) | DB `metric_counters` | outbound provider calls |
| `supertrends_provider_rate_limited_total` | counter | `provider` | DB `metric_counters` | 429 responses and local token-bucket waits that exceeded 1 s |
| `supertrends_narrative_total` | counter | `source` (`llm`, `template`), `result` (`accepted`, `rejected`, `timeout`, `error`, `fallback`) | DB `metric_counters` | narrative attempts and outcomes |
| `supertrends_narrative_tokens` | gauge | `kind` (`prompt`, `completion`) | DB: latest published run | max per-pick tokens in the latest run (budget 900 / 220) |
| `supertrends_picks_published` | gauge | `side` (`buy`, `sell`) | DB: latest published run | picks in the latest published run |
| `supertrends_run_narrative_fallback_ratio` | gauge | none | DB: latest published run | real fallbacks divided by picks (0 when no picks): a template narrative stored after a failed LLM attempt (it carries rejection reasons); the `template` provider is never a fallback, so a template-only install reports 0 |
| `supertrends_last_published_run_timestamp_seconds` | gauge | none | DB | `published_at` of the latest current run, Unix seconds |
| `supertrends_publication_overdue` | gauge | none | DB plus calendar | 1 when the last completed session has no published run and the time in America/New_York is past `SUPERTRENDS_PUBLICATION_DEADLINE` (default `19:00`) on that session's date or later, else 0 |
| `supertrends_build_info` | gauge (always 1) | `version`, `commit` | process | build identity |
| `supertrends_http_requests_total` | counter | `method`, `route` (route template), `status` | process | HTTP requests |
| `supertrends_http_request_duration_seconds` | histogram | `method`, `route` | process | buckets 0.005 to 2.5 s |

The collector runs at most one set of database queries per scrape, cached for 10 s, with a 2 s statement timeout; a database error yields `supertrends_collector_errors_total` (counter, no labels) and omits the database-sourced series rather than failing the scrape.

### 11.2 Logs

JSON lines on stdout via structlog. Required fields on every line: `ts` (RFC 3339 UTC), `level`, `event` (snake_case message key), `logger`, `version`, `env`. Context fields when applicable: `request_id`, `method`, `route`, `status`, `duration_ms` (HTTP); `run_id`, `trade_date`, `state`, `trigger` (runs); `symbol` (per-ticker events, allowed in logs, never in metric labels); `provider`, `endpoint` (template), `attempt`, `retry_after` (providers); `narrative_source`, `tokens_in`, `tokens_out`, `rejection_reason` (narratives); `error_code`, `exc_type` (errors; stack traces only at `debug`). The redaction processor removes values of keys matching `(?i)(token|api[_-]?key|password|secret|authorization|database_url)` and masks bearer strings in any value; a unit test asserts no configured secret appears in captured logs. Levels: `debug` dev, `info` stage and prod.

Key events: `run_transition`, `run_published`, `run_failed`, `ticker_excluded`, `provider_call`, `provider_rate_limited`, `narrative_rejected`, `narrative_fallback`, `split_detected_refetch`, `retention_pruned`, `http_request`, `auth_failed`, `host_rejected`.

### 11.3 Dashboard

`deploy/dashboards/supertrends.json` (Grafana, schema version current at implementation, datasource as a variable `${DS_PROMETHEUS}`), shipped as a ConfigMap with label `grafana_dashboard: "1"` when `metrics.dashboard.enabled`. Rows and panels:

1. **Today:** last published time, publication overdue (stat, red at 1), picks published by side, tickers scored and excluded, data freshness.
2. **Runs:** run duration (time series), run state transitions rate by state, failed runs in 7 days.
3. **Providers:** request rate by provider and status, error ratio, rate-limited total.
4. **Narrative:** narrative results by source and result, fallback ratio, prompt and completion tokens versus budget lines (900, 220).
5. **API:** request rate by route and status, p50 / p95 latency (NFR-004 target line at 200 ms), build info.

Series sourced from the database use `max by (...)` so several API replicas do not double count.

### 11.4 Alerts (`prometheusrule.yaml`)

| Alert | Expression (shape) | For | Severity |
|---|---|---|---|
| `SuperTrendsNoPublishedRun` | `max(supertrends_publication_overdue) == 1` | 5m | warning |
| `SuperTrendsDataStale` | `max(supertrends_data_freshness_seconds) > 0` and `max(supertrends_publication_overdue) == 1` | 15m | warning |
| `SuperTrendsProviderErrorRate` | `sum(rate(supertrends_provider_requests_total{status=~"5xx|timeout|error|429"}[15m])) / sum(rate(supertrends_provider_requests_total{status!="cache"}[15m])) > 0.2` | 15m | warning |
| `SuperTrendsNarrativeFallbackHigh` | `max(supertrends_run_narrative_fallback_ratio) > 0.5` | 0m | info |
| `SuperTrendsRunFailed` | `max(increase(supertrends_run_state_total{state="failed"}[1h])) > 0` | 0m | warning |
| `SuperTrendsMetricsCollectorErrors` | `increase(supertrends_collector_errors_total[15m]) > 0` | 15m | info |

The provider error-rate alert uses counters, which are monotonic across pods because they are stored in Postgres. Rules are checked by `promtool check rules` and `promtool test rules` in CI (`make obs-check`). Alerts carry `summary` and `runbook_url` annotations pointing to sections of `docs/RUNBOOK.md`.

### 11.5 As built (S6-T05, ADR-104)

- **Collector:** `supertrends.api.collector.RunMetricsCollector` is registered on the API's per-app registry, so `GET /metrics` serves the HTTP series and the run-side series together. The runs (CronJob or worker) only write Postgres: `metric_counters` (run state, narrative, and provider counters) and the run tables the gauges are derived from. Provider counters are incremented by `DbCallRecorder` in the same transaction as the `provider_calls` row (`supertrends.data.counters`). Rows whose name or label set is not in the collector's allow-list are ignored.
- **Statuses:** `timeout` is never emitted (a transport error cannot be told from a timeout in `CallRecord`); it is reported as `error`. `supertrends_provider_rate_limited_total` counts HTTP 429 responses only; local token-bucket waits are not counted.
- **Failure and cache:** one query set per scrape, cached 10 s (failures are cached too, so a dead database costs one attempt per 10 s), `SET LOCAL statement_timeout = 2000`. A failure increments `supertrends_collector_errors_total` and omits database-sourced series. The `other` value of `supertrends_tickers_excluded{reason}` covers any exclusion reason outside the four listed.
- **Assets:** rules in `deploy/prometheus/supertrends.rules.yaml` with `promtool test rules` cases in `supertrends.rules.test.yaml`; dashboard in `deploy/dashboards/supertrends.json` (uid `supertrends-overview`, datasource variable `DS_PROMETHEUS`). The chart carries byte-identical copies in `files/` (Helm cannot read outside the chart; a unit test enforces equality) and renders them into a PrometheusRule, a ServiceMonitor, and a dashboard ConfigMap behind `metrics.prometheusRule.enabled`, `metrics.serviceMonitor.enabled`, and `metrics.dashboard.enabled` (all false by default, including the kind profile, which has no Prometheus Operator CRDs).
- **Validation:** `make obs-check` (`scripts/check-observability.sh`) runs `promtool check rules` and `promtool test rules` in `prom/prometheus:v3.16.0` and imports the dashboard into `grafana/grafana:13.3.2` through `POST /api/dashboards/db`. CI runs it in the `observability` job.

---

## 12. Repository Structure

Seeded from BUILD_PROMPT Appendix B. The top-level directory is the clone of `mohnishbasha/stokeai-trading-supertrends` (ADR-017). Items marked `(+)` are added by this document's ADRs or contracts.

```
stokeai-trading-supertrends/
  BUILD_PROMPT.md
  VERSION
  Makefile
  Dockerfile
  pyproject.toml
  uv.lock
  alembic.ini
  README.md  CHANGELOG.md  LICENSE  COPYRIGHT  COMMERCIAL.md  CLA.md  DISCLAIMER.md  THIRD_PARTY_LICENSES.md
  CONTRIBUTING.md  CODE_OF_CONDUCT.md  SECURITY.md
  private/                                            # git-ignored: Stoke inventory and cluster values
  AGENTS.md  CLAUDE.md  SKILLS.md  SOUL.md
  .gitignore  .python-version  .nvmrc  .coverage-thresholds.toml  .env.example
  runner.mk  run-supertrends.sh  run-supertrends-status.sh        # operator files, do not edit
  .agent/skills/
    run-tests/      SKILL.md  run.sh
    check-types/    SKILL.md  run.sh
    daily-brief/    SKILL.md  run.sh
  .github/
    workflows/      ci.yml  kind-e2e.yml  release.yml  release-images.yml  release-chart.yml
                    harness-smoke.yml  flux-validate.yml  nightly.yml
    ISSUE_TEMPLATE/ task.md  bug_report.md
    pull_request_template.md  dependabot.yml
  config/
    scoring.yaml
    watchlist.seed.yaml
  docs/
    PRD.md  ARCHITECTURE.md  DESIGN.md  SPRINT_PLAN.md  TEST_PLAN.md
    RETROSPECTIVES.md  OWNER_CHECKLIST.md  GATE_DEBT.md  DEPLOYMENT.md
    USER_GUIDE.md  RUNBOOK.md  SECURITY_REVIEW.md  PERFORMANCE.md  NARRATIVE_EVAL.md
    openapi.json
    schemas/        evidence.schema.json  scoring.schema.json  mcp-tools.schema.json   (+)
    adr/
  migrations/
    env.py  script.py.mako  versions/                                   (+ layout)
  src/supertrends/
    __init__.py  version.py  settings.py  errors.py  logging.py
    indicators/     primitives.py  supertrend.py  ripster_clouds.py  trend.py  momentum.py  divergence.py
                    meanrev.py  volatility.py  fibonacci.py  levels.py  volume.py  flow.py  registry.py
    scoring/        factor.py  factors/ (one module per factor)  regime.py  weights.py
                    composite.py  confidence.py  config.py
    selection/      candidates.py  ranking.py  correlation.py
    narrative/      evidence.py  template.py  llm.py  guard.py  prompts/
                    mock_server.py  (+ supertrends-llm-mock, dev and kind only)
    data/           models.py  repo.py  ingest.py  calendar.py  quality.py  retention.py (+)
                    providers/  base.py  fixture.py  massive.py  alternate.py  registry.py
    runs/           orchestrator.py  state.py  publish.py  worker.py (+)  reaper.py (+)
    trackrecord/    returns.py (pure forward-return math)  outcomes.py  stats.py  backtest.py
    api/            app.py  deps.py  routes/  schemas.py  security.py  static.py
                    services.py (+ shared service functions, section 2)  problems.py (+)
    mcp/            server.py  tools.py
    cli/            main.py  commands/
    observability/  metrics.py  collector.py (+ ADR-023)
  ui/
    package.json  vite.config.ts  tsconfig.json  index.html
    src/  main.tsx  routes/  components/  store/  lib/  api/ (generated)  styles/tokens.css
    tests/  e2e/
  integrations/
    pi/  goose/  opencode/  claude-code/
  deploy/
    compose/   docker-compose.dev.yml  docker-compose.local.yml  docker-compose.prod.yml
               docker-compose.demo.yml (+ named in Path 2)
    helm/stokeai-supertrends/
    flux/      base/  overlays/stage/  overlays/prod/  components/external-secrets/
    kind/      cluster.yaml
    systemd/   supertrends.service  supertrends-daily.service  supertrends-daily.timer
    dashboards/ supertrends.json
  scripts/
    check-prereqs.sh  check-versions.sh  version-sync.sh  extract-changelog.sh
    check_coverage.py  gen-third-party-licenses.sh  stoke-inventory.sh  validate-fixtures.sh  install.sh
    demo_verify.py (+ named in Path 2)  check_scoring_version.py (+ S5-T07)
  tests/
    unit/  integration/  smoke/  regression/  golden/  narrative_eval/  fixtures/
    contract/ (+ provider contract suites and API contract tests)
```

Rules: `private/`, `logs/`, `.env`, `demo-report/`, `dist/`, and `ui/dist/` are git-ignored. Every source file carries the SPDX and copyright header. Import boundaries from section 2 are enforced by an import-linter contract in `pyproject.toml`.

---

## 13. Configuration

Three layers: the scoring config (`config/scoring.yaml`, versioned and hashed), environment settings (`SUPERTRENDS_*`, pydantic-settings), and Helm values (section 10.6) that render settings and the scoring ConfigMap.

### 13.1 `config/scoring.yaml` (spec 1.1.0, verbatim from BUILD_PROMPT Appendix E with `scoring.version` 2)

```yaml
scoring:
  version: 2
min_history_bars: 250
liquidity:
  min_avg_dollar_volume_20d: 20000000
supertrend:
  atr_length: 10
  factor: 3.0
  fresh_flip_bars: 5
  stretch_atr: 4.0
sma:
  periods: [20, 50, 200]
  slope_bars: 5
  cross_lookback: 10
macd:
  fast: 12
  slow: 26
  signal: 9
  cross_lookback: 3
  weekly_disagree_multiplier: 0.75
divergence:
  pivot_width_daily: 5
  pivot_width_weekly: 3
  window_bars: 60
  recency_bars: 15
  points: { rsi: 40, macd_hist: 35, obv: 25 }
  hidden_multiplier: 0.5
  weekly_confirm_multiplier: 1.25
mean_reversion:
  window: 20
  z_cap: 2.5
  rsi_length: 14
  rsi_low: 30
  rsi_high: 70
fibonacci:
  lookback_bars: 120
  min_reversal_pct: 0.08
  min_reversal_atr: 3.0
  near_atr: 0.5
levels:
  lookback_bars: 250
  pivot_width: 5
  cluster_atr: 0.5
  breakout_rel_volume: 1.5
volatility:
  atr_length: 14
  bb_length: 20
  bb_mult: 2.0
  squeeze_rank: 15
  expansion_rank: 85
  extreme_atr_rank: 90
volume:
  osc_short: 5
  osc_long: 10
  obv_slope_bars: 20
flow:
  intraday_timeframe: 5m
  window_sessions: 10
  min_sessions_for_intraday: 8
  cmf_length: 20
  daily_estimate_weight_multiplier: 0.6
fundamentals:
  stale_days: 120
  stale_weight_multiplier: 0.5
ripster:
  source: hl2
  ma_type: ema
  clouds:
    c1: [8, 9]
    c2: [5, 12]
    c3: [34, 50]
    c4: [72, 89]
    c5: [180, 200]
  points: { bias: 30, trend: 20, stack: 20, mid: 10, long: 10, pullback: 10 }
  pullback_lookback_bars: 3
  confidence_stack_conflict_penalty: 10
  selection_bias_gate: true
weights:
  supertrend: 20
  sma: 7
  macd: 8
  divergence: 9
  mean_reversion: 7
  fibonacci: 5
  levels: 7
  volatility: 4
  volume_osc: 6
  flow: 9
  fundamentals: 8
  ripster: 10
regime:
  adx_length: 14
  trending_min: 25
  ranging_max: 20
  multipliers:
    trending:     { supertrend: 1.25, sma: 1.20, macd: 1.10, divergence: 0.90, mean_reversion: 0.50, fibonacci: 1.00, levels: 0.90, ripster: 1.20 }
    ranging:      { supertrend: 0.70, sma: 0.70, macd: 0.90, divergence: 1.20, mean_reversion: 1.60, fibonacci: 1.10, levels: 1.40, ripster: 0.70 }
    transitional: {}
events:
  earnings_window_days: 5
  earnings_fundamentals_multiplier: 1.5
thresholds:
  buy_display_min: 65
  sell_display_max: 35
  min_confidence: 50
  weak_fundamentals_score: -40
  strong_fundamentals_score: 40
  fundamentals_threshold_shift: 5
  market_regime_threshold_shift: 5
selection:
  max_buys: 3
  max_sells: 2
  correlation_window: 60
  correlation_max: 0.9
benchmarks: [SPY, QQQ]
track_record:
  horizons_days: [1, 5, 10, 20]
  small_sample: 20
```

### 13.2 Scoring config schema rules

The pydantic model `scoring.config.ScoringConfig` (exported as `docs/schemas/scoring.schema.json` by `supertrends config export-schema`) validates the document. Rules:

- Unknown keys at any level are rejected (`extra = "forbid"`). Every key in the seed is required; there are no silent defaults in code for values that the file defines (exception: omitted regime multipliers, below).
- `scoring.version` is an integer >= 1. The seed is 2: spec 1.1.0 added the `ripster` block and weight and changed the other weights (Spec Change Protocol, option B; S3-T01).
- `ripster` (Factor 12) is strict: `source` is `hl2`, `ma_type` is `ema`; `clouds.c1` to `c5` are `[short, long]` pairs of positive integers with short < long (8/9, 5/12, 34/50, 72/89, 180/200); `points` has `bias`, `trend`, `stack`, `mid`, `long`, `pullback` (numbers >= 0, summing to 100 in the seed); `pullback_lookback_bars` is an integer >= 1 (the window includes the as-of bar); `confidence_stack_conflict_penalty` is a number >= 0; `selection_bias_gate` is a boolean.
- `weights` has exactly the twelve factor IDs `supertrend`, `sma`, `macd`, `divergence`, `mean_reversion`, `fibonacci`, `levels`, `volatility`, `volume_osc`, `flow`, `fundamentals`, `ripster`; each weight is a number >= 0; the sum must equal 100 (tolerance 1e-9). Every weight key maps to a registered factor and every registered factor has a weight (S3-T01).
- `regime.multipliers` has exactly the three regimes `trending`, `ranging`, `transitional`; each maps a subset of the twelve factor IDs to a multiplier > 0. A factor omitted from a regime has multiplier 1.00, which matches the specification table (the seed lists only the cells that differ from 1.00, and `transitional: {}`). This is the one documented default; it is applied by the model, so it is part of the validated document and of the hash (ADR-037).
- Periods and lengths are positive integers; `regime.ranging_max <= regime.trending_min`; `thresholds.sell_display_max < thresholds.buy_display_min`; display thresholds are within 0..100; `min_confidence` within 0..100; `selection.max_buys` and `max_sells` are integers 0..10; `correlation_max` within (0, 1]; `track_record.horizons_days` is a non-empty ascending list of positive integers.
- `benchmarks` contains SPY and QQQ (the market regime rule is defined on both).
- `supertrends config validate [PATH]` prints `valid sha256:<hash>` or the list of errors and exits 2. The API and jobs refuse to start with an invalid config.

### 13.3 `config_hash`

```
config_hash = "sha256:" + sha256( canonical_json( validated_document ) ).hexdigest()
canonical_json = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
```

- Computed over the validated document after parsing YAML (comments, key order, and formatting do not change the hash), with numbers normalized by the pydantic model (`3` and `3.0` for a float field hash the same). `scoring.version` is part of the document and therefore of the hash (ADR-026).
- Each distinct hash is inserted into `config_versions` with the full document the first time it is used by a run or backtest.
- Every run, factor result (through `runs.config_hash`), recommendation evidence document, and backtest records the hash.
- CI check `scripts/check_scoring_version.py`: if the hash of `config/scoring.yaml` on the PR differs from `develop` and `scoring.version` did not increase, the check fails (S5-T07). The script compares the validated `config_hash` of the working tree with `origin/develop` (`--base-ref`), exits 1 on failure, and runs in `ci / lint-and-typecheck`. Golden factor fixture changes without a version bump also fail (ADR-026).
- The active config source: `SUPERTRENDS_SCORING_CONFIG` path; on Kubernetes the chart renders `scoring.config` values into a ConfigMap mounted read-only at `/etc/supertrends/scoring.yaml` when non-empty, else the image default `/app/config/scoring.yaml` is used.

### 13.4 Environment settings

Settings model: `supertrends.settings.Settings` (pydantic-settings), prefix `SUPERTRENDS_`, `.env` loaded only when `SUPERTRENDS_ENV=dev`. Secrets are `SecretStr`. Invalid values fail startup with a message naming the variable.

| Variable | Type | Default | Used by | Notes |
|---|---|---|---|---|
| `SUPERTRENDS_ENV` | `dev`, `ci`, `stage`, `prod` | `dev` | all | |
| `SUPERTRENDS_DATABASE_URL` | secret URL | dev URL in 10.20 | all | `postgresql+psycopg://...` |
| `SUPERTRENDS_MARKET_PROVIDER` | `fixture`, `massive`, `alternate` | `fixture` | jobs, status | |
| `SUPERTRENDS_FUNDAMENTALS_PROVIDER` | `fixture`, `massive` (+ vendor added in S5) | `fixture` | jobs | may differ from market provider |
| `SUPERTRENDS_MASSIVE_API_KEY` | secret | empty | jobs, status | empty means `unconfigured` |
| `SUPERTRENDS_MASSIVE_BASE_URL` | URL | `https://api.massive.com` | jobs | legacy `https://api.polygon.io` accepted |
| `SUPERTRENDS_FUNDAMENTALS_API_KEY` | secret | empty | jobs | only when the fundamentals vendor differs (+) |
| `SUPERTRENDS_ALTERNATE_API_KEY`, `SUPERTRENDS_ALTERNATE_BASE_URL` | secret, URL | empty | jobs | added with S1-T05 (ADR-032) (+) |
| `SUPERTRENDS_PROVIDER_RATE_PER_MIN` | int > 0 | `5` | jobs | per provider |
| `SUPERTRENDS_NARRATIVE_PROVIDER` | `template`, `openai_compatible` | `template` | jobs | |
| `SUPERTRENDS_LLM_BASE_URL` | URL | `http://localhost:8089/v1` | jobs, status | configuration only (SSRF rule) |
| `SUPERTRENDS_LLM_MODEL` | string | `mock` | jobs | |
| `SUPERTRENDS_LLM_API_KEY` | secret | empty | jobs | |
| `SUPERTRENDS_LLM_TIMEOUT_SECONDS` | float > 0 | `8` | jobs | (+) |
| `SUPERTRENDS_API_TOKEN` | secret | `dev-token` in dev only; required in stage and prod | API, CLI remote | startup fails in stage and prod if empty or equal to `dev-token` |
| `SUPERTRENDS_API_URL` | URL | empty | CLI, MCP stdio | remote mode (+) |
| `SUPERTRENDS_SCORING_CONFIG` | path | `config/scoring.yaml` | all | |
| `SUPERTRENDS_RUN_CRON` | cron | `30 17 * * 1-5` | chart, status (`next_scheduled_run`) | America/New_York |
| `SUPERTRENDS_PUBLICATION_DEADLINE` | `HH:MM` | `19:00` | metrics | America/New_York (+) |
| `SUPERTRENDS_WORKER_POLL_SECONDS` | int > 0 | `5` | worker | (+) |
| `SUPERTRENDS_QUEUED_RUN_TIMEOUT_SECONDS` | int > 0 | `600` | worker, API | (+) |
| `SUPERTRENDS_WRITE_RATE_PER_MIN` | int > 0 | `30` | API | (+) |
| `SUPERTRENDS_LOG_LEVEL` | `debug`, `info`, `warning`, `error` | `debug` dev, `info` otherwise | all | |
| `SUPERTRENDS_SOURCE_URL` | URL | `https://github.com/mohnishbasha/stokeai-trading-supertrends` | API, CLI, UI | license link (ADR-017) |
| `SUPERTRENDS_ALLOWED_HOSTS` | comma list | `localhost,127.0.0.1` | API | chart appends Service names (ADR-024) |
| `SUPERTRENDS_BIND` | `HOST:PORT` | `127.0.0.1:8080` | `serve` | `0.0.0.0:8080` in containers |
| `SUPERTRENDS_UI_DIR` | path | `/app/ui/dist` in image, `ui/dist` otherwise | API | (+) |
| `SUPERTRENDS_DEMO` | bool | `0` | all | demo banner; requires fixture provider (+) |
| `SUPERTRENDS_FIXTURE_SEED` | int | `20261114` | fixture provider | ADR-028 (+) |
| `SUPERTRENDS_FIXTURE_END_DATE` | date | last completed session | fixture provider | ADR-028 (+) |
| `SUPERTRENDS_FIXTURE_PERMISSIVE` | bool | `0` | fixture provider | tests only (+) |
| `SUPERTRENDS_VERSION`, `SUPERTRENDS_COMMIT` | string | set by the image build args | version | (+) |

`(+)` marks variables added by this document beyond the BUILD_PROMPT environment table. `.env.example` lists every variable with an empty value or the dev default.

### 13.5 Helm values to settings mapping

| Values key | Setting |
|---|---|
| `env` | `SUPERTRENDS_ENV` |
| `providers.market`, `providers.fundamentals` | `SUPERTRENDS_MARKET_PROVIDER`, `SUPERTRENDS_FUNDAMENTALS_PROVIDER` |
| `providers.massiveBaseUrl`, `providers.ratePerMinute` | `SUPERTRENDS_MASSIVE_BASE_URL`, `SUPERTRENDS_PROVIDER_RATE_PER_MIN` |
| `llm.narrativeProvider`, `llm.baseUrl`, `llm.model`, `llm.timeoutSeconds` | `SUPERTRENDS_NARRATIVE_PROVIDER` (forced to `template` when `baseUrl` is empty), `SUPERTRENDS_LLM_BASE_URL`, `SUPERTRENDS_LLM_MODEL`, `SUPERTRENDS_LLM_TIMEOUT_SECONDS` |
| `secrets.existingSecret` | `envFrom` for the secret variables |
| `dailyRun.schedule`, `dailyRun.timeZone` | CronJob spec and `SUPERTRENDS_RUN_CRON` |
| `worker.pollSeconds`, `worker.queuedRunTimeoutSeconds` | `SUPERTRENDS_WORKER_POLL_SECONDS`, `SUPERTRENDS_QUEUED_RUN_TIMEOUT_SECONDS` |
| `ingress.host` | added to `SUPERTRENDS_ALLOWED_HOSTS` |
| `scoring.config` | ConfigMap and `SUPERTRENDS_SCORING_CONFIG=/etc/supertrends/scoring.yaml` |
| `.Chart.AppVersion`, image build | `SUPERTRENDS_VERSION`, `SUPERTRENDS_COMMIT` (image env) |

---

End of document.
