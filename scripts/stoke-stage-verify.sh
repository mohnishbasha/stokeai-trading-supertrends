#!/usr/bin/env bash
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
#
# Verify the Super Trends staging release on Stoke after Flux reconciles it (S8-T05, TS-DEP-030,
# ADR-118). Owner, cluster only: the agent has no route to Stoke.
#
# Steps, in order:
#   1. health     flux reconcile, then wait for the HelmRelease and the API Deployment
#   2. helm test  the chart's test pods
#   3. smoke      tests/smoke against SMOKE_BASE_URL
#   4. run        `supertrends run daily` in remote mode for the last completed session, followed
#                 to the end (RUN=0 skips it). The provider is whatever the HelmRelease sets:
#                 fixture on the first deploy, massive once the API key Secret exists.
#   5. rollback   only with ROLLBACK=1: flux suspend, helm rollback to the previous revision,
#                 smoke, flux resume. Resume runs even when a step fails.
# Each step appends PASS or FAIL to RECORD_FILE (default private/stoke-stage-record.md) for the
# Sprint 8 record. The write token is read from the generated Secret into the environment only.
#
# Inputs (environment):
#   KUBE_CONTEXT    required, the Stoke kubeconfig context; every kubectl and helm call names it
#   SMOKE_BASE_URL  required, the stage URL (https://<stage host>)
#   NAMESPACE       default supertrends-stage; the production namespace is refused
#   RELEASE         default supertrends
#   RUN             default 1; ROLLBACK default 0; TIMEOUT default 10m
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${REPO}"

KUBE_CONTEXT="${KUBE_CONTEXT:-}"
SMOKE_BASE_URL="${SMOKE_BASE_URL:-}"
NAMESPACE="${NAMESPACE:-supertrends-stage}"
RELEASE="${RELEASE:-supertrends}"
RUN="${RUN:-1}"
ROLLBACK="${ROLLBACK:-0}"
TIMEOUT="${TIMEOUT:-10m}"
RECORD_FILE="${RECORD_FILE:-${REPO}/private/stoke-stage-record.md}"

die() { echo "stoke-stage-verify: $*" >&2; exit 2; }
[ -n "${KUBE_CONTEXT}" ] || die "set KUBE_CONTEXT to the Stoke context (kubectl config get-contexts)"
[ -n "${SMOKE_BASE_URL}" ] || die "set SMOKE_BASE_URL to the stage URL"
[ "${NAMESPACE}" != "supertrends" ] || die "refusing the production namespace; this script is for staging"

kc() { kubectl --context "${KUBE_CONTEXT}" -n "${NAMESPACE}" "$@"; }
hm() { helm --kube-context "${KUBE_CONTEXT}" -n "${NAMESPACE}" "$@"; }
fx() { flux "$@" -n "${NAMESPACE}" --context "${KUBE_CONTEXT}"; }

mkdir -p "$(dirname "${RECORD_FILE}")"
{
  printf '\n## Stoke staging verification %s\n\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  printf -- '- context: %s, namespace: %s, url: %s\n' "${KUBE_CONTEXT}" "${NAMESPACE}" "${SMOKE_BASE_URL}"
} >> "${RECORD_FILE}"

record() { printf -- '- %s: %s\n' "$1" "$2" >> "${RECORD_FILE}"; }
step() {
  local name="$1"; shift
  printf '\n== %s\n' "${name}"
  if "$@"; then record "${name}" PASS; else record "${name}" FAIL; return 1; fi
}

# The chart-generated Secret (kind) or, on Stoke, the owner's existingSecret (DEPLOYMENT.md section 7).
token() {
  local s encoded
  for s in ${TOKEN_SECRET:-"${RELEASE}-api-token" "${RELEASE}-credentials" supertrends-secrets}; do
    encoded="$(kc get secret "${s}" -o 'jsonpath={.data.SUPERTRENDS_API_TOKEN}' 2>/dev/null || true)"
    if [ -n "${encoded}" ]; then
      printf %s "${encoded}" | { base64 -d 2>/dev/null || base64 -D; }
      return 0
    fi
  done
  echo "stoke-stage-verify: no Secret with SUPERTRENDS_API_TOKEN in ${NAMESPACE}" >&2
  return 1
}
SUPERTRENDS_API_TOKEN="$(token)"
export SUPERTRENDS_API_TOKEN

# Steps run as `if` conditions, where set -e is off, so each chains its commands with &&.
health() {
  fx reconcile helmrelease "${RELEASE}" --with-source \
    && kc wait "helmrelease/${RELEASE}" --for=condition=Ready --timeout="${TIMEOUT}" \
    && kc rollout status "deployment/${RELEASE}-api" --timeout="${TIMEOUT}"
}
helm_test() { hm test "${RELEASE}" --timeout "${TIMEOUT}"; }
smoke() { SMOKE_BASE_URL="${SMOKE_BASE_URL}" uv run pytest tests/smoke -q -p no:cacheprovider; }
pipeline_run() {
  local day
  day="$(uv run python -c 'from supertrends.data.calendar import last_completed_session; print(last_completed_session())')" \
    && uv run supertrends --api-url "${SMOKE_BASE_URL}" run daily --date "${day}"
}

rollback_drill() {
  local revisions previous status=0
  revisions="$(hm history "${RELEASE}" --max 2 -o table 2>/dev/null | awk '$1 ~ /^[0-9]+$/ {print $1}')" || return 1
  if [ "$(printf '%s\n' "${revisions}" | grep -c .)" -lt 2 ]; then
    echo "only one Helm revision; deploy a second sha- chart before the rollback drill" >&2
    return 1
  fi
  previous="$(printf '%s\n' "${revisions}" | head -1)"
  fx suspend helmrelease "${RELEASE}" || return 1
  hm rollback "${RELEASE}" "${previous}" --wait --timeout "${TIMEOUT}" || status=1
  if [ "${status}" -eq 0 ]; then smoke || status=1; fi
  fx resume helmrelease "${RELEASE}" || status=1
  hm history "${RELEASE}" --max 3 || true
  return "${status}"
}

step "health" health
step "helm test" helm_test
step "smoke" smoke
if [ "${RUN}" = "1" ]; then step "run" pipeline_run; fi
if [ "${ROLLBACK}" = "1" ]; then step "rollback (suspend, helm rollback, smoke, resume)" rollback_drill; fi
printf '\nstoke-stage-verify: all steps passed; record appended to %s\n' "${RECORD_FILE}"
