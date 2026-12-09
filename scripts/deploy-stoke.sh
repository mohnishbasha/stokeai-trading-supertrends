#!/usr/bin/env bash
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
#
# `make stokeai-deploy`: Stoke staging in one command (TS-DEP-966, ADR-118, docs/DEPLOYMENT.md
# section 6). Owner, cluster only: the agent has no route to Stoke.
#
# Steps, in order. Each is skipped when its result already exists, so a rerun resumes:
#   1. inventory  scripts/stoke-inventory.sh against the named context only (skipped when
#                 private/STOKE_INVENTORY.md exists)
#   2. secrets    supertrends-postgres and supertrends-secrets in NAMESPACE, generated values,
#                 created only when missing; values go through 0600 env files, never argv or logs
#   3. release    CHART_VERSION and IMAGE_DIGEST: given, or the latest `staging` build
#   4. bundle     scripts/stoke_gitops_bundle.py --strict into private/gitops/supertrends-stage
#   5. gitops     copy the bundle into a scratch worktree of GITOPS_DIR, push a branch, open the
#                 pull request, wait for its merge (skipped when the default branch has it)
#   6. flux       reconcile, then wait for the HelmRelease to appear
#   7. verify     scripts/stoke-stage-verify.sh (health, helm test, smoke, a daily run)
# Step output goes to LOG_FILE (git-ignored private/); the terminal shows one line per step.
#
# Inputs (environment):
#   KUBE_CONTEXT, STAGE_URL, GITOPS_DIR   required (GITOPS_DIR: a clone of the Stoke GitOps repo)
#   GITOPS_PATH       default supertrends-stage, the overlay path inside the GitOps repository
#   NAMESPACE         default supertrends-stage; the production namespace is refused
#   CHART_VERSION, IMAGE_DIGEST, PROVIDER (fixture|massive, default fixture), IMAGE
#   SUPERTRENDS_MASSIVE_API_KEY, SUPERTRENDS_LLM_API_KEY   optional, used only when creating the Secret
#   MERGE_TIMEOUT     seconds to wait for the GitOps merge, default 3600; POLL_INTERVAL default 30
#   RUN, ROLLBACK, TIMEOUT   passed to stoke-stage-verify
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${REPO}"

KUBE_CONTEXT="${KUBE_CONTEXT:-}"
STAGE_URL="${STAGE_URL:-}"
GITOPS_DIR="${GITOPS_DIR:-}"
GITOPS_PATH="${GITOPS_PATH:-supertrends-stage}"
NAMESPACE="${NAMESPACE:-supertrends-stage}"
RELEASE="${RELEASE:-supertrends}"
CHART_VERSION="${CHART_VERSION:-}"
IMAGE_DIGEST="${IMAGE_DIGEST:-}"
PROVIDER="${PROVIDER:-fixture}"
IMAGE="${IMAGE:-ghcr.io/mohnishbasha/stokeai-supertrends}"
VALUES_FILE="${VALUES_FILE:-${REPO}/private/stoke-values.yaml}"
INVENTORY_FILE="${INVENTORY_FILE:-${REPO}/private/STOKE_INVENTORY.md}"
BUNDLE_DIR="${BUNDLE_DIR:-${REPO}/private/gitops/supertrends-stage}"
LOG_FILE="${LOG_FILE:-${REPO}/private/deploy-stoke.log}"
MERGE_TIMEOUT="${MERGE_TIMEOUT:-3600}"
POLL_INTERVAL="${POLL_INTERVAL:-30}"
TIMEOUT="${TIMEOUT:-10m}"
FLUX_KUSTOMIZATION="${FLUX_KUSTOMIZATION:-flux-system}"

die() { echo "deploy-stoke: $*" >&2; exit 2; }
[ -n "${KUBE_CONTEXT}" ] || die "set KUBE_CONTEXT to the Stoke context (kubectl config get-contexts)"
[ -n "${STAGE_URL}" ] || die "set STAGE_URL to the stage URL (https://<stage host>)"
[ -n "${GITOPS_DIR}" ] || die "set GITOPS_DIR to your clone of the Stoke GitOps repository"
[ "${NAMESPACE}" != "supertrends" ] || die "refusing the production namespace; this is staging only"
git -C "${GITOPS_DIR}" rev-parse --git-dir > /dev/null 2>&1 || die "GITOPS_DIR is not a git clone: ${GITOPS_DIR}"
[ -f "${VALUES_FILE}" ] \
  || die "fill in ${VALUES_FILE} first (template and field guide: private/README.md), then rerun"

TMP="$(mktemp -d)"
chmod 700 "${TMP}"
cleanup() {
  if [ -d "${TMP}/gitops" ]; then git -C "${GITOPS_DIR}" worktree remove --force "${TMP}/gitops" 2> /dev/null || true; fi
  rm -rf "${TMP}"
}
trap cleanup EXIT

mkdir -p "$(dirname "${LOG_FILE}")"
printf '\n# deploy-stoke %s context=%s namespace=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "${KUBE_CONTEXT}" "${NAMESPACE}" >> "${LOG_FILE}"
exec 3>&1 4>&2  # the terminal; step output goes to the log

kc() { kubectl --context "${KUBE_CONTEXT}" -n "${NAMESPACE}" "$@"; }
b64d() { base64 -d 2> /dev/null || base64 -D; }
say() { printf '    %s\n' "$*" >&3; }

STEPS=7
N=0
# Runs a step in a subshell so set -e applies inside it, with its output in the log.
step() {
  local name="$1" rc
  N=$((N + 1))
  printf '==> [%d/%d] %s\n' "${N}" "${STEPS}" "${name}" >&3
  printf '\n## %s\n' "${name}" >> "${LOG_FILE}"
  set +e
  (set -e; "$2") >> "${LOG_FILE}" 2>&1
  rc=$?
  set -e
  if [ "${rc}" -ne 0 ]; then
    {
      echo "deploy-stoke: step '${name}' failed (exit ${rc}); full output in ${LOG_FILE}"
      tail -n 20 "${LOG_FILE}"
    } >&2
    exit 1
  fi
}

inventory() {
  if [ -f "${INVENTORY_FILE}" ]; then say "kept ${INVENTORY_FILE}"; return 0; fi
  # A kubeconfig holding only the named context, so the inventory never reads another cluster.
  kubectl config view --minify --flatten --context "${KUBE_CONTEXT}" > "${TMP}/kubeconfig"
  chmod 600 "${TMP}/kubeconfig"
  KUBECONFIG="${TMP}/kubeconfig" scripts/stoke-inventory.sh "${INVENTORY_FILE}"
  say "wrote ${INVENTORY_FILE}"
}

secrets() {
  local pw
  kc get namespace "${NAMESPACE}" > /dev/null 2>&1 || kc create namespace "${NAMESPACE}"
  if kc get secret supertrends-postgres > /dev/null 2>&1; then
    say "kept Secret supertrends-postgres"
    pw=""
  else
    pw="$(openssl rand -hex 24)"
    printf 'POSTGRES_PASSWORD=%s\n' "${pw}" > "${TMP}/pg.env"
    kc create secret generic supertrends-postgres --from-env-file="${TMP}/pg.env"
    say "created Secret supertrends-postgres"
  fi
  if kc get secret supertrends-secrets > /dev/null 2>&1; then
    say "kept Secret supertrends-secrets"
    return 0
  fi
  if [ -z "${pw}" ]; then
    pw="$(kc get secret supertrends-postgres -o 'jsonpath={.data.POSTGRES_PASSWORD}' | b64d)"
  fi
  {
    printf 'SUPERTRENDS_API_TOKEN=%s\n' "$(openssl rand -hex 32)"
    printf 'SUPERTRENDS_MASSIVE_API_KEY=%s\n' "${SUPERTRENDS_MASSIVE_API_KEY:-}"
    printf 'SUPERTRENDS_LLM_API_KEY=%s\n' "${SUPERTRENDS_LLM_API_KEY:-}"
    printf 'SUPERTRENDS_DATABASE_URL=postgresql+psycopg://supertrends:%s@supertrends-postgres:5432/supertrends\n' "${pw}"
  } > "${TMP}/app.env"
  kc create secret generic supertrends-secrets --from-env-file="${TMP}/app.env"
  say "created Secret supertrends-secrets"
}

# Writes the resolved CHART_VERSION and IMAGE_DIGEST for the later steps (they run in subshells).
release() {
  local version="${CHART_VERSION}" digest="${IMAGE_DIGEST}" sha tag
  if [ -z "${version}" ]; then
    sha="${STAGING_SHA:-}"
    if [ -z "${sha}" ]; then
      git fetch -q origin staging
      sha="$(git rev-parse --short=7 origin/staging)"
    fi
    version="$(tr -d '[:space:]' < VERSION)-sha-${sha}"
  fi
  if [ -z "${digest}" ]; then
    case "${version}" in *-sha-*) tag="sha-${version##*-sha-}" ;; *) tag="${version}" ;; esac
    digest="$(docker buildx imagetools inspect "${IMAGE}:${tag}" --format '{{json .Manifest}}' \
      | grep -o '"digest": *"sha256:[0-9a-f]*"' | head -1 | grep -o 'sha256:[0-9a-f]*')"
  fi
  [[ "${digest}" =~ ^sha256:[0-9a-f]{64}$ ]] || { echo "no image digest for ${version}" >&2; return 1; }
  printf 'CHART_VERSION=%s\nIMAGE_DIGEST=%s\n' "${version}" "${digest}" > "${TMP}/release.env"
  say "chart ${version}, image ${digest}"
}

bundle() {
  uv run python scripts/stoke_gitops_bundle.py --chart-version "${CHART_VERSION}" --digest "${IMAGE_DIGEST}" \
    --values "${VALUES_FILE}" --provider "${PROVIDER}" --out "${BUNDLE_DIR}" --strict
  say "wrote ${BUNDLE_DIR} (provider ${PROVIDER})"
}

gitops() {
  local wt="${TMP}/gitops" branch="deploy/supertrends-stage-${CHART_VERSION}" base url state
  git -C "${GITOPS_DIR}" fetch -q origin
  base="$(git -C "${GITOPS_DIR}" symbolic-ref --short refs/remotes/origin/HEAD 2> /dev/null || echo origin/main)"
  base="${base#origin/}"
  # A scratch worktree, so the owner's checkout and branch stay as they are.
  git -C "${GITOPS_DIR}" worktree add -q --detach "${wt}" "origin/${base}"
  rm -rf "${wt:?}/${GITOPS_PATH}"
  mkdir -p "$(dirname "${wt}/${GITOPS_PATH}")"
  cp -R "${BUNDLE_DIR}" "${wt}/${GITOPS_PATH}"
  git -C "${wt}" add -A -- "${GITOPS_PATH}"
  if git -C "${wt}" diff --cached --quiet; then
    say "bundle already on ${base} at ${GITOPS_PATH}; no pull request needed"
    return 0
  fi
  git -C "${wt}" switch -q -C "${branch}"
  git -C "${wt}" commit -q -m "feat(supertrends-stage): Super Trends chart ${CHART_VERSION}"
  git -C "${wt}" push -q --force-with-lease origin "${branch}"
  url="$(cd "${wt}" && gh pr list --head "${branch}" --state open --json url -q '.[0].url')"
  if [ -z "${url}" ]; then
    url="$(cd "${wt}" && gh pr create --base "${base}" --head "${branch}" \
      --title "feat(supertrends-stage): Super Trends chart ${CHART_VERSION}" \
      --body "Stage overlay from \`make stokeai-deploy\`: chart ${CHART_VERSION}, image ${IMAGE_DIGEST}, provider ${PROVIDER}.")"
  fi
  say "GitOps pull request: ${url}"
  say "waiting for it to be merged (up to ${MERGE_TIMEOUT}s; rerun make stokeai-deploy to resume)"
  local start="${SECONDS}"
  while :; do
    state="$(cd "${wt}" && gh pr view "${branch}" --json state -q .state)"
    case "${state}" in
      MERGED) say "merged"; return 0 ;;
      CLOSED) echo "deploy-stoke: the GitOps pull request was closed without a merge: ${url}" >&4; return 1 ;;
    esac
    if [ $((SECONDS - start)) -ge "${MERGE_TIMEOUT}" ]; then
      echo "deploy-stoke: not merged after ${MERGE_TIMEOUT}s: ${url}; merge it, then rerun" >&4
      return 1
    fi
    sleep "${POLL_INTERVAL}"
  done
}

flux_sync() {
  flux reconcile kustomization "${FLUX_KUSTOMIZATION}" --with-source -n flux-system --context "${KUBE_CONTEXT}" || true
  local start="${SECONDS}" limit="${TIMEOUT%m}"
  limit=$((limit * 60))
  until kc get "helmrelease/${RELEASE}" > /dev/null 2>&1; do
    if [ $((SECONDS - start)) -ge "${limit}" ]; then
      echo "HelmRelease ${RELEASE} not in ${NAMESPACE} after ${TIMEOUT}; does the cluster's Flux Kustomization include ${GITOPS_PATH}?" >&2
      return 1
    fi
    sleep "${POLL_INTERVAL}"
  done
  say "HelmRelease ${RELEASE} present"
}

verify() {
  KUBE_CONTEXT="${KUBE_CONTEXT}" SMOKE_BASE_URL="${STAGE_URL}" NAMESPACE="${NAMESPACE}" RELEASE="${RELEASE}" \
    RUN="${RUN:-1}" ROLLBACK="${ROLLBACK:-0}" TIMEOUT="${TIMEOUT}" scripts/stoke-stage-verify.sh
}

step "inventory" inventory
step "secrets" secrets
step "release" release
# shellcheck source=/dev/null
. "${TMP}/release.env"
step "bundle" bundle
step "gitops pull request" gitops
step "flux sync" flux_sync
step "verify" verify
echo "deploy-stoke: all steps passed; record in ${RECORD_FILE:-private/stoke-stage-record.md}, log in ${LOG_FILE}"
