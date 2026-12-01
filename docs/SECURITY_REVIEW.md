<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
Copyright 2026 Serverless Ventures LLC
-->

# Security review (S9-T01)

Date: 2026-12-01. Scope: the "Security Guidelines" section of `BUILD_PROMPT.md`, GitHub issue #76, gate debt GD-033.
Reviewed commit base: `develop` at 49cca73 plus the S9-T01 branch.

Every item below has evidence: a test name (run by `make test`), a CI job, a file, or a command result. Test files named
`tests/unit/test_security_review.py` and `tests/unit/test_security_secrets_walk.py` were added by this review.
Scenario IDs refer to `docs/TEST_PLAN.md` section 10.17.

## 1. Result

| Gate | Result |
|---|---|
| High or critical findings in project code and dependencies | 0 open |
| Accepted medium findings | 1 (KSV-0125), rationale in section 3 |
| Accepted unfixed base-image findings (Debian 12.15, no vendor fix) | 96 high or critical, rationale in section 3 |
| Gaps found and fixed by this review | write rate limit specified but not enforced (section 4) |
| Owner-only items | section 5 |

### Scan summary

| Tool | Command | Result |
|---|---|---|
| pip-audit 2.10.1 | `uv export --no-dev --locked` then `pip-audit -r` | 0 known vulnerabilities |
| npm audit (ui) | `npm audit --audit-level=high --prefix ui` | 0 vulnerabilities |
| npm audit (integrations/pi) | `npm audit --audit-level=high --prefix integrations/pi` | before: 10 (8 high, 2 moderate); after: 0 (GD-033, section 4) |
| gitleaks 8.30.1 | `gitleaks git` over the full history | 333 commits scanned, 0 leaks |
| Trivy 0.76.2 config | `trivy config deploy/helm --severity HIGH,CRITICAL` | 0 high or critical; 1 medium (KSV-0125) |
| Trivy image, gate | `make image` then `trivy image --ignore-unfixed --severity HIGH,CRITICAL` (ADR in ARCHITECTURE, release gate) | 0 findings |
| Trivy image, unfiltered | same without `--ignore-unfixed` | 96 high or critical (94 high, 2 critical), all in the Debian 12.15 base with no fixed version; 5 medium with fixes available |

## 2. Guideline walk

### Compliance posture

| Item | Evidence |
|---|---|
| Disclaimer on every screen, API payload, CLI output, MCP result with a pick | TS-SEC-010 `unit_security_disclaimer_text_identical_to_disclaimer_md_everywhere`; TS-SEC-011 `contract_security_disclaimer_present_on_api_cli_mcp_and_ui_pick_surfaces` (API routes, CLI reads, MCP output schemas, every UI route renders `<Disclaimer`) |
| No holdings, account size, risk tolerance, goals stored; no position sizes, strikes, leverage, order instructions output | TS-SEC-012 `unit_security_no_output_field_for_position_size_options_leverage_or_orders` (OpenAPI, MCP schemas, pydantic models); TS-SEC-014 `unit_security_app_never_stores_holdings_account_size_or_risk_tolerance_fields` (every table and column) |
| No brokerage integration or credentials | TS-SEC-013 `unit_security_no_brokerage_dependency_or_credential_setting_in_codebase` (uv.lock, both npm lock files, Settings fields, `.env.example`) |
| Source public, instance and picks private; default deployment private | Default Service is ClusterIP and no public LoadBalancer (TS-SEC-028); owner checklist item 10 (securities lawyer before sharing) and item 1 (DNS and access path) |
| Market data vendor terms | Owner checklist (vendor plan permits intended use); data shown only to the owner by default (no auth-free public route, section 3 of `docs/ARCHITECTURE.md`) |

### Public repository rules

| Item | Evidence |
|---|---|
| Never commit secrets, kubeconfigs, tailnet names, inventory, run output | gitleaks full history 0 leaks (TS-SEC-015, also `ci / lint-and-typecheck`); TS-SEC-024 `unit_security_repo_has_no_committed_published_picks_or_run_output`; `private/` and `logs/` are in `.gitignore`; `tests/unit/test_chart_stoke.py` asserts no cluster identifiers in the Stoke profile |
| OWNER_CHECKLIST is generic | Reviewed: no values or cluster identifiers; item 38 points to git-ignored `private/` |
| Published picks not committed | TS-SEC-024 |
| `pull_request` only, fork PRs without secrets or package write | TS-SEC-032 `it_security_workflow_permissions_minimal_per_job_fork_prs_no_secrets` (no `pull_request_target`, read-only top-level permissions, no secrets or `packages: write` in PR workflows, release workflows never on `pull_request`). Fork PR approval is a repo setting: owner checklist item 6 |
| Secret scanning with push protection, Dependabot alerts, private vulnerability reporting; gitleaks in CI | `.github/dependabot.yml` and gitleaks in `ci.yml` are in the repo. The three GitHub-side settings cannot be set or verified from a branch: owner checklist item 6 |
| Recorded fixtures synthetic or scrubbed | TS-SEC-023 `unit_security_recorded_fixtures_contain_no_real_vendor_prices_or_keys`; `scripts/validate-fixtures.sh` |
| README, DISCLAIMER, UI state own-analysis and own-license | `README.md`, `DISCLAIMER.md`, `ui/src/components/Disclaimer.tsx` (reviewed) |
| CLA | `.github/workflows/cla.yml`, `cla-sign.yml`, `scripts/cla.py`; `tests/unit/test_cla.py`. TS-SEC-019 manual test from a second account is owner-only (checklist 19); check required on branches is item 18 |
| License notice in UI footer, `--version`, `/api/v1/status` | TS-SEC-035 `unit_security_license_notice_shown_in_footer_version_output_and_status_endpoint` |
| SPDX headers on every source file | `scripts/check-spdx.sh` (CI and `make check`); TS-SEC-018 |
| Permissive dependency licenses | `scripts/gen_third_party_licenses.py` allowlist (TS-SEC-017); 684 dependencies pass. One reviewed dev exception added: `fast-sha256` (Unlicense, public domain, dev only, pulled by the Pi dev toolchain) |
| Wording: source-available, free for noncommercial use | TS-SEC-020 `unit_security_docs_and_package_metadata_never_say_open_source`; GitHub topics are a repo setting (owner checklist item 6 covers repo settings review) |
| No em dash or hype words; no certainty language | TS-SEC-021, TS-SEC-022 |

### Application security

| Item | Evidence |
|---|---|
| Write endpoints need bearer token, constant-time compare, rate limit | TS-SEC-007 `unit_security_token_compare_uses_constant_time_function`; write rate limit added by this review (section 4): TS-SEC-033 / TS-API-025 `contract_api_write_endpoints_rate_limited_returns_429`, `contract_api_mcp_unauthorized_attempts_are_rate_limited`, TS-SEC-801 |
| Canonical host and allowlist, probe exemptions | TS-SEC-027 `test_api_host_allowlist_rejects_foreign_host_with_421` (`tests/unit/test_api_observability.py`) |
| Binds 0.0.0.0, exposed only via tailnet or ingress; no public LoadBalancer | TS-SEC-028 `it_security_default_profiles_have_no_public_loadbalancer_service` (all five profiles; kind uses a NodePort mapped to localhost only) |
| Strict CSP, nosniff, Referrer-Policy, frame-ancestors none, no inline script or style | TS-SEC-038, TS-SEC-039, TS-SEC-040 (existing) |
| Input validation on every parameter | TS-SEC-008 `unit_security_input_validation_symbol_regex_dates_pagination_bounds` |
| LLM output is untrusted text | TS-SEC-034 `it_security_llm_prompt_and_provider_strings_excluded_from_prompt_no_injection_path`; narrative guard and validator tests in `tests/unit/narrative/`; UI renders text nodes only |
| Prompt injection: provider strings never in prompt | TS-SEC-034 (prompt module reads no provider name, news, or description attribute) |
| SSRF: base URLs from configuration only | TS-SEC-009 `unit_security_llm_and_provider_base_urls_from_config_only` (no URL-like request parameter in OpenAPI; narrative and provider code has no request framework import and no `os.environ` read in serving paths) |

### Secrets

| Item | Evidence |
|---|---|
| Secrets only from environment sourced from Kubernetes Secrets | TS-SEC-029 `it_security_secrets_only_via_existing_secret_env_not_values_files` (all workloads use `envFrom.secretRef` of the existing Secret; no literal secret env; values files hold no key shape) |
| `.env` ignored; `.env.example` names with empty values | TS-SEC-030 `it_security_env_example_lists_names_with_empty_values_and_env_files_ignored`. Note: key variables are empty; `SUPERTRENDS_API_TOKEN=dev-token` and the local Postgres DSN keep documented development defaults, which settings reject in stage and prod. Accepted, see section 3 |
| gitleaks on every PR | `ci.yml` (`fetch-depth: 0`, `gitleaks git`); TS-SEC-015 |
| Redaction in logs and `provider_calls` | TS-SEC-003 (provider key tests in `test_provider_massive.py` and `test_provider_alternate.py`), TS-SEC-004 (processor), TS-SEC-005 `contract_security_no_api_response_contains_secret_value` (every OpenAPI route plus probes, errors, MCP, with seeded secrets, checks bodies, headers, and logs), TS-SEC-006 and TS-SEC-800 (`/metrics` after traffic, Settings repr and dump, committed templates) |

Observation: the scrubber redacts any value equal to the default DB password `supertrends`, so a logger name can show as
`[REDACTED].api` in a development environment. Cosmetic, development only, no change made.

### Dependency and supply chain

| Item | Evidence |
|---|---|
| Locks committed; `--locked` and `npm ci` installs | `Makefile` `setup`, `ci.yml`, `Dockerfile` (`uv sync --locked`, `npm ci`) |
| pip-audit, npm audit, Trivy in CI; Dependabot weekly | `ci.yml` (now also the Pi audit, GD-033); `release-images.yml`; `.github/dependabot.yml`; TS-SEC-016 |
| Digest-pinned bases; cosign; SBOM and provenance; Flux verifies signature | TS-SEC-031 `it_security_base_images_pinned_by_digest_and_actions_pinned_by_sha`; `release-images.yml`, `release-chart.yml` (TS-DEP-027 is the verify scenario); `deploy/flux/base/ocirepository.yaml` (`verify.provider: cosign`) |
| Actions pinned by SHA, minimal `permissions:` | TS-SEC-031, TS-SEC-032 |

### Container and cluster

| Item | Evidence |
|---|---|
| UID 10001, read-only root, caps dropped, no privilege escalation, seccomp | `tests/unit/test_chart.py` TS-DEP-104 (existing) |
| NetworkPolicy default deny with documented allow rules | TS-SEC-025 `it_security_networkpolicy_default_deny_with_only_documented_allow_rules` (deny both ways; internet egress only on TCP 443 for provider hosts). Enforcement depends on the CNI: TS-SEC-026 is owner-only |
| `automountServiceAccountToken: false` | `tests/unit/test_chart.py` TS-DEP-104 |
| Requests and limits on every container | `tests/unit/test_chart_stoke.py` TS-DEP-190 |

Note on `0.0.0.0/0` on TCP 443: provider and LLM hosts are named by DNS, so a CIDR allow is the only portable rule.
Operators with fixed addresses can narrow it in values; the default stays portable.

### Privacy and network

| Item | Evidence |
|---|---|
| Zero telemetry; outbound only to configured providers | TS-SEC-001 `it_security_no_outbound_connection_except_configured_provider_and_llm_mocks` (records every connect while serving the API and CLI, fails on non-loopback); TS-SEC-037 (unit suite runs with sockets blocked); TS-SEC-002 `it_security_no_third_party_telemetry_in_ui_bundle_or_api` (no analytics hosts, CSP `connect-src 'self'`; the only external URL in the UI is the TradingView attribution link, which is never fetched) |
| In-cluster LLM gateway on Stoke | Stoke profile values (`values-stoke.yaml`), `tests/unit/test_chart_stoke.py` |

## 3. Accepted findings and rationale

1. KSV-0125 (medium, "image registry not trusted"): the chart defaults to `ghcr.io`, the project's own registry.
   Images are signed by cosign and verified by Flux. Accepted.
2. Unfixed Debian 12.15 base findings (96 high or critical unfiltered, for example CVE-2025-7458 in libsqlite3-0 and
   CVE-2023-45853 in zlib1g, marked will_not_fix upstream). The runtime image is a digest-pinned slim base with no package
   manager use at runtime, a non-root user, read-only root filesystem, and no shell access exposed. No fixed version exists to
   install. The release gate (`make image-scan`, `release-images.yml`, `seeded-cve-check.yml`) uses `--ignore-unfixed` and
   fails on any fixable high or critical finding, per the ADR in `docs/ARCHITECTURE.md`. Dependabot raises the base digest
   when a patched image appears. This reading of "zero high or critical open" counts only findings with an available fix.
   The owner may reject that reading, in which case the only options are a different base image or waiting for Debian fixes.
3. `.env.example` development defaults (`dev-token`, local Postgres DSN password): never used in stage or prod, where
   settings refuse the default token. Accepted for a working local `make up`.
4. `0.0.0.0/0` egress on TCP 443 in NetworkPolicy: see note in section 2.

## 4. Findings fixed by this review

- Write rate limit (PRD FR-805, ARCHITECTURE section 6.1 and 9) was specified but not enforced. Added
  `src/supertrends/api/ratelimit.py` (thread-safe token bucket), applied in `require_write_token` and in the `/mcp`
  unauthorized path. Limit `SUPERTRENDS_WRITE_RATE_PER_MIN` (default 30), 429 problem JSON with `Retry-After`. The bucket is
  per process, not per client IP, because behind an ingress the peer address is the proxy and `X-Forwarded-For` is
  client-controlled; ARCHITECTURE was corrected to say so. With several replicas the effective limit is the per-replica limit
  times the replica count. Tests: `tests/unit/test_api_write_rate_limit.py`.
- GD-033 (Pi package audit): 10 npm audit findings (8 high, 2 moderate) in `integrations/pi`. The `@mariozechner` packages
  have no patched release; the upstream moved to `@earendil-works`. The package now uses `@earendil-works/pi-agent-core` and
  `pi-coding-agent` ^1.7.0 (dev; peer `*`) with `overrides` for `cross-spawn` and `minimatch`. `npm audit` reports 0
  vulnerabilities; 51 package tests, lint, type check, and build pass. `ci / lint-and-typecheck` now runs
  `npm audit --audit-level=high --prefix integrations/pi`. Package scope verified on npm 2026-12-01.

## 5. Owner-only items

- TS-SEC-019 (checklist 19): open a fork PR from a second account with no CLA signature and confirm the `cla` check fails.
- TS-SEC-026: on the Stoke cluster, from a test pod in the namespace, attempt a connection the policy must block and confirm it
  fails (depends on the CNI). Record the result in the owner checklist when done.
- GitHub settings (checklist 6, 18): secret scanning with push protection, Dependabot alerts, private vulnerability
  reporting, fork PR approval, repo topics wording, and the `cla` required check.
- TS-DEP-027: `cosign verify` of the first published image and chart.
- Securities lawyer review before sharing access (checklist 10) and vendor data plan terms.

## 6. Manual verification performed (TS-SEC-036)

On 2026-12-01 the review author walked every subsection of "Security Guidelines" in `BUILD_PROMPT.md` against section 2:
each bullet has an evidence row, and each named test was run and passes in this branch.
