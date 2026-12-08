#!/usr/bin/env bash
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
#
# `make stokeai-deploy-spark`: Super Trends staging on one Spark node with Helm, outside GitOps
# (TS-DEP-967). Use it until the Stoke GitOps repository renders a supertrends-stage layer;
# `make stokeai-deploy` stays the GitOps path.
#
# Steps, one terminal line each (full output in LOG_FILE):
#   1. resolve  chart from REF (git archive), image digest of sha-<REF short> on GHCR
#   2. install  helm upgrade --install with values-stoke.yaml and deploy/spark/values.yaml, plus
#               deploy/spark/values-alpaca.yaml for PROVIDER=alternate
#   3. test     helm test
#   4. smoke    tests/smoke through kubectl port-forward (SMOKE=0 skips it)
#
# Inputs (environment), all optional:
#   KUBE_CONTEXT  default stoke-bundle1-1 (the platform node with the most free memory)
#   NAMESPACE     default supertrends-stage; the production namespace is refused
#   RELEASE       default supertrends
#   REF           default origin/staging (fetched first); the chart and image come from it
#   IMAGE         default ghcr.io/mohnishbasha/stokeai-supertrends
#   IMAGE_DIGEST  skips the GHCR lookup
#   PROVIDER      default alternate: Alpaca Market Data, key pair synced from OpenBao by the
#                 chart's ExternalSecret (needs a chart at REF with providers.alternateSecret);
#                 fixture: synthetic data, nothing to set up. massive goes through stokeai-deploy.
#   SMOKE         default 1; LOCAL_PORT default 18092; TIMEOUT default 10m
#   LOG_FILE      default private/deploy-spark.log
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${REPO}"

KUBE_CONTEXT="${KUBE_CONTEXT:-stoke-bundle1-1}"
NAMESPACE="${NAMESPACE:-supertrends-stage}"
RELEASE="${RELEASE:-supertrends}"
REF="${REF:-origin/staging}"
IMAGE="${IMAGE:-ghcr.io/mohnishbasha/stokeai-supertrends}"
IMAGE_DIGEST="${IMAGE_DIGEST:-}"
PROVIDER="${PROVIDER:-alternate}"
SMOKE="${SMOKE:-1}"
LOCAL_PORT="${LOCAL_PORT:-18092}"
TIMEOUT="${TIMEOUT:-10m}"
LOG_FILE="${LOG_FILE:-${REPO}/private/deploy-spark.log}"

die() { echo "deploy-spark: $*" >&2; exit 2; }
[ "${NAMESPACE}" != "supertrends" ] || die "refusing the production namespace; this target is for staging"
case "${PROVIDER}" in
  fixture | alternate) ;;
  *) die "PROVIDER must be fixture or alternate here; use make stokeai-deploy for massive" ;;
esac

mkdir -p "$(dirname "${LOG_FILE}")"
: > "${LOG_FILE}"
TMP="$(mktemp -d)"
# The port-forward runs in the smoke step's subshell; its pid file lets the trap stop it.
cleanup() { [ ! -f "${TMP}/pf.pid" ] || kill "$(cat "${TMP}/pf.pid")" 2>/dev/null || true; rm -rf "${TMP}"; }
trap cleanup EXIT
exec 3>&1

STEPS=3; [ "${SMOKE}" = "1" ] && STEPS=4
N=0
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
      echo "deploy-spark: step '${name}' failed (exit ${rc}); full output in ${LOG_FILE}"
      tail -n 20 "${LOG_FILE}"
    } >&2
    exit 1
  fi
}

kc() { kubectl --context "${KUBE_CONTEXT}" -n "${NAMESPACE}" "$@"; }
hm() { helm --kube-context "${KUBE_CONTEXT}" -n "${NAMESPACE}" "$@"; }
CHART="${TMP}/deploy/helm/stokeai-supertrends"

resolve() {
  local sha digest="${IMAGE_DIGEST}"
  case "${REF}" in origin/*) git fetch -q origin "${REF#origin/}" ;; esac
  sha="$(git rev-parse --short=7 "${REF}")"
  git archive "${REF}" deploy/helm | tar -x -C "${TMP}"
  if [ "${PROVIDER}" = "alternate" ] && ! grep -q '^  alternateSecret:' "${CHART}/values.yaml"; then
    echo "the chart at ${REF} has no providers.alternateSecret; use a newer REF or PROVIDER=fixture" >&2
    return 1
  fi
  if [ -z "${digest}" ]; then
    digest="$(docker buildx imagetools inspect "${IMAGE}:sha-${sha}" --format '{{json .Manifest}}' \
      | grep -o '"digest": *"sha256:[0-9a-f]*"' | head -1 | grep -o 'sha256:[0-9a-f]*')"
  fi
  [[ "${digest}" =~ ^sha256:[0-9a-f]{64}$ ]] || { echo "no image digest for ${IMAGE}:sha-${sha}" >&2; return 1; }
  printf '%s\n' "${digest}" > "${TMP}/digest"
  echo "chart from ${REF} (${sha}), image ${IMAGE}@${digest}"
}

install() {
  local extra=()
  [ "${PROVIDER}" = "fixture" ] || extra=(-f "${REPO}/deploy/spark/values-alpaca.yaml")
  hm upgrade --install "${RELEASE}" "${CHART}" --create-namespace \
    -f "${CHART}/values-stoke.yaml" -f "${REPO}/deploy/spark/values.yaml" ${extra[@]+"${extra[@]}"} \
    --set "image.repository=${IMAGE}" --set "image.digest=$(cat "${TMP}/digest")" \
    --wait --timeout "${TIMEOUT}"
}

helm_test() { hm test "${RELEASE}" --timeout "${TIMEOUT}" --logs; }

smoke() {
  local token
  token="$(kc get secret "${RELEASE}-credentials" -o 'jsonpath={.data.SUPERTRENDS_API_TOKEN}' \
    | { base64 -d 2>/dev/null || base64 -D; })"
  # kubectl itself (not the kc function) so $! is the process to stop; fd 3 closed so a
  # leftover forward never holds the caller's terminal or pipe open.
  kubectl --context "${KUBE_CONTEXT}" -n "${NAMESPACE}" port-forward "svc/${RELEASE}" "${LOCAL_PORT}:8080" \
    > "${TMP}/port-forward.log" 2>&1 3>&- &
  echo $! > "${TMP}/pf.pid"
  for _ in $(seq 1 30); do
    curl -fsS -o /dev/null "http://127.0.0.1:${LOCAL_PORT}/healthz" && break
    sleep 1
  done
  SMOKE_BASE_URL="http://127.0.0.1:${LOCAL_PORT}" SUPERTRENDS_API_TOKEN="${token}" \
    uv run pytest tests/smoke -q -p no:cacheprovider
}

step "resolve chart and image" resolve
step "install ${RELEASE} on ${KUBE_CONTEXT}/${NAMESPACE}" install
step "helm test" helm_test
if [ "${SMOKE}" = "1" ]; then
  step "smoke" smoke
fi
printf '\ndeploy-spark: %s deployed to %s/%s (image %s)\n' \
  "${RELEASE}" "${KUBE_CONTEXT}" "${NAMESPACE}" "$(cat "${TMP}/digest")"
printf 'Reach it: kubectl --context %s -n %s port-forward svc/%s %s:8080\n' \
  "${KUBE_CONTEXT}" "${NAMESPACE}" "${RELEASE}" "${LOCAL_PORT}"
