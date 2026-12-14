#!/usr/bin/env bash
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
#
# Measure NFR-001, NFR-004 and NFR-010 on the Stoke staging release (S9-T03, ADR-119). Owner,
# cluster only: the agent has no route to Stoke. Run it after `make stokeai-stage-verify` passes.
#
# Steps:
#   1. latency  p95 of the read endpoints over SMOKE_BASE_URL, budget P95_MS (NFR-004, 200)
#   2. run      `supertrends run daily` in remote mode, wall time against RUN_BUDGET_S (NFR-001,
#               600), while pod memory is sampled every 5 s with `kubectl top`
#   3. memory   highest sampled API pod under API_MIB (NFR-010, 512), highest other pod of the
#               release (the run job) under RUN_MIB (NFR-010, 1536)
# Each step appends PASS or FAIL and the number to RECORD_FILE (default
# private/stoke-perf-record.md). Copy the numbers into docs/PERFORMANCE.md; owner checklist 38.
#
# Inputs (environment): KUBE_CONTEXT and SMOKE_BASE_URL are required; NAMESPACE (supertrends-stage;
# production is refused), RELEASE (supertrends), P95_MS, RUN_BUDGET_S, API_MIB, RUN_MIB.
# The data should be the NFR-004 shape (200 tickers, a year of runs), which is the real provider's
# universe after a backfill (owner checklist 5).
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${REPO}"

KUBE_CONTEXT="${KUBE_CONTEXT:-}"
SMOKE_BASE_URL="${SMOKE_BASE_URL:-}"
NAMESPACE="${NAMESPACE:-supertrends-stage}"
RELEASE="${RELEASE:-supertrends}"
P95_MS="${P95_MS:-200}"
RUN_BUDGET_S="${RUN_BUDGET_S:-600}"
API_MIB="${API_MIB:-512}"
RUN_MIB="${RUN_MIB:-1536}"
RECORD_FILE="${RECORD_FILE:-${REPO}/private/stoke-perf-record.md}"

die() { echo "stoke-perf-verify: $*" >&2; exit 2; }
[ -n "${KUBE_CONTEXT}" ] || die "set KUBE_CONTEXT to the Stoke context (kubectl config get-contexts)"
[ -n "${SMOKE_BASE_URL}" ] || die "set SMOKE_BASE_URL to the stage URL"
[ "${NAMESPACE}" != "supertrends" ] || die "refusing the production namespace; this script is for staging"

kc() { kubectl --context "${KUBE_CONTEXT}" -n "${NAMESPACE}" "$@"; }
mkdir -p "$(dirname "${RECORD_FILE}")"
{
  printf '\n## Stoke staging performance %s\n\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  printf -- '- namespace: %s, url: %s\n' "${NAMESPACE}" "${SMOKE_BASE_URL}"
} >> "${RECORD_FILE}"
record() { printf -- '- %s: %s\n' "$1" "$2" >> "${RECORD_FILE}"; }

# The token synced from OpenBao (ADR-141) when there is one, else the chart-generated one.
encoded="$(kc get secret "${RELEASE}-api-token" -o 'jsonpath={.data.SUPERTRENDS_API_TOKEN}' 2>/dev/null || true)"
[ -n "${encoded}" ] || encoded="$(kc get secret "${RELEASE}-credentials" -o 'jsonpath={.data.SUPERTRENDS_API_TOKEN}')"
SUPERTRENDS_API_TOKEN="$(printf %s "${encoded}" | { base64 -d 2>/dev/null || base64 -D; })"
export SUPERTRENDS_API_TOKEN

status=0
if uv run python scripts/stoke_perf.py --url "${SMOKE_BASE_URL}" --budget-ms "${P95_MS}" | tee -a "${RECORD_FILE}"; then
  record "latency (NFR-004, p95 <= ${P95_MS} ms)" PASS
else
  record "latency (NFR-004, p95 <= ${P95_MS} ms)" FAIL; status=1
fi

SAMPLES="$(mktemp)"
trap 'kill "${SAMPLER:-0}" 2>/dev/null || true; rm -f "${SAMPLES}"' EXIT
( while true; do kc top pods --no-headers >> "${SAMPLES}" 2>/dev/null || true; sleep 5; done ) &
SAMPLER=$!

day="$(uv run python -c 'from supertrends.data.calendar import last_completed_session; print(last_completed_session())')"
started="$(date +%s)"
run_ok=1
uv run supertrends --api-url "${SMOKE_BASE_URL}" run daily --date "${day}" || run_ok=0
elapsed=$(( $(date +%s) - started ))
kc top pods --no-headers >> "${SAMPLES}" 2>/dev/null || true
kill "${SAMPLER}" 2>/dev/null || true

if [ "${run_ok}" = 1 ] && [ "${elapsed}" -le "${RUN_BUDGET_S}" ]; then
  record "run (NFR-001, ${elapsed} s <= ${RUN_BUDGET_S} s)" PASS
else
  record "run (NFR-001, ${elapsed} s, budget ${RUN_BUDGET_S} s, run ok=${run_ok})" FAIL; status=1
fi

# kubectl top columns: name cpu memory (Mi). Peak is the highest sample per group.
peak() { awk -v pat="$1" -v inv="$2" '$1 ~ pat { if (inv == "1") next; v=$3; sub(/Mi$/, "", v); if (v+0 > m) m=v+0 } END { print m+0 }' "${SAMPLES}"; }
api_peak="$(peak "^${RELEASE}-api-" 0)"
other_peak="$(awk -v api="^${RELEASE}-api-" -v rel="^${RELEASE}-" '$1 ~ rel && $1 !~ api && $1 !~ /postgres/ { v=$3; sub(/Mi$/, "", v); if (v+0 > m) m=v+0 } END { print m+0 }' "${SAMPLES}")"
if [ "${api_peak}" -le "${API_MIB}" ]; then record "api memory (NFR-010, ${api_peak} Mi <= ${API_MIB} Mi)" PASS; else record "api memory (NFR-010, ${api_peak} Mi > ${API_MIB} Mi)" FAIL; status=1; fi
if [ "${other_peak}" -le "${RUN_MIB}" ]; then record "run job memory (NFR-010, ${other_peak} Mi <= ${RUN_MIB} Mi)" PASS; else record "run job memory (NFR-010, ${other_peak} Mi > ${RUN_MIB} Mi)" FAIL; status=1; fi

[ "${status}" -eq 0 ] || { echo "stoke-perf-verify: a budget was missed; see ${RECORD_FILE}" >&2; exit 1; }
printf 'stoke-perf-verify: all budgets met; record appended to %s\n' "${RECORD_FILE}"
