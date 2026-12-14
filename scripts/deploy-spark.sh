#!/usr/bin/env bash
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
#
# `make stokeai-deploy-spark`: Super Trends staging on one Spark node with Helm, outside GitOps
# (TS-DEP-967). Use it until the Stoke GitOps repository renders a supertrends-stage layer;
# `make stokeai-deploy` stays the GitOps path.
# `make stokeai-deploy-prod` (TS-DEP-976, ADR-135) runs the same steps in release mode: with
# CHART_VERSION set, the chart is the published OCI chart and the image is the release tag, both
# checked with cosign against the release workflows before anything is installed.
#
# Steps, one terminal line each (full output in LOG_FILE):
#   1. resolve  chart from REF (git archive), image digest of sha-<REF short> on GHCR; or, with
#               CHART_VERSION, helm pull of CHART_OCI and the digest of IMAGE:CHART_VERSION, then
#               cosign verify of both
#   2. install  helm upgrade --install with values-stoke.yaml and deploy/spark/values.yaml, plus
#               deploy/spark/values-alpaca.yaml for PROVIDER=alternate, plus
#               deploy/spark/values-api-token.yaml for API_TOKEN=openbao, plus
#               deploy/spark/values-prod.yaml in the production namespace
#   3. test     helm test
#   4. smoke    tests/smoke through kubectl port-forward (SMOKE=0 skips it)
#
# Inputs (environment), all optional:
#   KUBE_CONTEXT  default stoke-bundle1-1 (the platform node with the most free memory)
#   NAMESPACE     default supertrends-stage; the production namespace (supertrends) needs
#                 CHART_VERSION and CONFIRM_PRODUCTION=supertrends
#   CHART_VERSION a released chart version (x.y.z): release mode, REF is not used
#   CHART_OCI     default oci://ghcr.io/mohnishbasha/charts/stokeai-supertrends
#   SIGNER_REPO   default mohnishbasha/stokeai-trading-supertrends (the release workflows' repo)
#   RELEASE       default supertrends
#   REF           default origin/staging (fetched first); the chart and image come from it
#   IMAGE         default ghcr.io/mohnishbasha/stokeai-supertrends
#   IMAGE_DIGEST  skips the GHCR lookup
#   LITELLM       default 0; 1 layers deploy/spark/values-litellm.yaml: narratives through the LiteLLM
#                 proxy on the cluster (ADR-137). Needs LLM_MODEL (a model registered in LiteLLM) and
#                 the Secret supertrends-litellm (key SUPERTRENDS_LLM_API_KEY, a LiteLLM virtual key)
#                 in the namespace; docs/DEPLOYMENT.md section 6 shows how to create it.
#                 mcp layers deploy/spark/values-litellm-mcp.yaml instead: only lets the LiteLLM
#                 pods call /mcp (make stokeai-register-litellm); narratives stay on templates.
#   TRADING       default 0; 1 turns on Alpaca PAPER trading (ADR-136) with deploy/spark/values-trading.yaml:
#                 the paper pair synced from OpenBao (the market-data pair). TRADING_SECRET=<name>
#                 uses that existing Secret instead (keys SUPERTRENDS_ALPACA_TRADING_KEY_ID and
#                 SUPERTRENDS_ALPACA_TRADING_SECRET_KEY), checked first. 0 leaves trading off.
#                 docs/DEPLOYMENT.md section 7.
#   PROVIDER      default alternate: Alpaca Market Data, key pair synced from OpenBao by the
#                 chart's ExternalSecret (needs a chart at REF with providers.alternateSecret);
#                 fixture: synthetic data, nothing to set up. massive goes through stokeai-deploy.
#   API_TOKEN     default openbao: SUPERTRENDS_API_TOKEN synced from OpenBao (ADR-141) with
#                 deploy/spark/values-api-token.yaml (property SUPERTRENDS_API_TOKEN at
#                 stoke/applications/supertrends; SUPERTRENDS_PROD_API_TOKEN in production). Needs a
#                 chart with secrets.apiTokenSecret. generated keeps the token the chart generated.
#   SMOKE         default 1; LOCAL_PORT default 18092; TIMEOUT default 10m
#   LOG_FILE      default private/deploy-spark.log
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${REPO}"

KUBE_CONTEXT="${KUBE_CONTEXT:-stoke-bundle1-1}"
NAMESPACE="${NAMESPACE:-supertrends-stage}"
RELEASE="${RELEASE:-supertrends}"
REF="${REF:-origin/staging}"
CHART_VERSION="${CHART_VERSION:-}"
CHART_OCI="${CHART_OCI:-oci://ghcr.io/mohnishbasha/charts/stokeai-supertrends}"
SIGNER_REPO="${SIGNER_REPO:-mohnishbasha/stokeai-trading-supertrends}"
CONFIRM_PRODUCTION="${CONFIRM_PRODUCTION:-}"
VERIFY_SIGNATURES="${VERIFY_SIGNATURES:-1}"
IMAGE="${IMAGE:-ghcr.io/mohnishbasha/stokeai-supertrends}"
IMAGE_DIGEST="${IMAGE_DIGEST:-}"
PROVIDER="${PROVIDER:-alternate}"
LITELLM="${LITELLM:-0}"
LLM_MODEL="${LLM_MODEL:-}"
LITELLM_KEY_SECRET="${LITELLM_KEY_SECRET:-supertrends-litellm}"
TRADING="${TRADING:-0}"
TRADING_SECRET="${TRADING_SECRET:-}"
API_TOKEN="${API_TOKEN:-openbao}"
SMOKE="${SMOKE:-1}"
LOCAL_PORT="${LOCAL_PORT:-18092}"
TIMEOUT="${TIMEOUT:-10m}"
LOG_FILE="${LOG_FILE:-${REPO}/private/deploy-spark.log}"

die() { echo "deploy-spark: $*" >&2; exit 2; }
if [ -n "${CHART_VERSION}" ]; then
  [[ "${CHART_VERSION}" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] \
    || die "CHART_VERSION must be a released chart version like 1.0.0, got '${CHART_VERSION}'"
  [ "${VERIFY_SIGNATURES}" = "1" ] || die "release mode always verifies signatures; VERIFY_SIGNATURES must stay 1"
fi
if [ "${NAMESPACE}" = "supertrends" ]; then
  [ -n "${CHART_VERSION}" ] || die "production needs CHART_VERSION=<released version>; it never deploys a git ref"
  [ "${CONFIRM_PRODUCTION}" = "supertrends" ] \
    || die "deploying to the production namespace needs CONFIRM_PRODUCTION=supertrends"
fi
case "${PROVIDER}" in
  fixture | alternate) ;;
  *) die "PROVIDER must be fixture or alternate here; use make stokeai-deploy for massive" ;;
esac

case "${LITELLM}" in
  0) ;;
  1) [ -n "${LLM_MODEL}" ] || die "LITELLM=1 needs LLM_MODEL=<a model registered in LiteLLM>; there is no default" ;;
  mcp) ;;
  *) die "LITELLM must be 0, 1 or mcp" ;;
esac
[[ "${LLM_MODEL}" =~ ^[A-Za-z0-9._:/@-]*$ ]] || die "LLM_MODEL has characters a model name does not use"
case "${TRADING}" in
  0 | 1) ;;
  *) die "TRADING must be 0 or 1" ;;
esac
case "${API_TOKEN}" in
  openbao | generated) ;;
  *) die "API_TOKEN must be openbao or generated" ;;
esac
[[ -z "${TRADING_SECRET}" || "${TRADING_SECRET}" =~ ^[a-z0-9]([-a-z0-9]*[a-z0-9])?$ ]] \
  || die "TRADING_SECRET must be a Secret name (lowercase letters, digits, dashes), got '${TRADING_SECRET}'"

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

# cosign verify REF: signed keyless by release-images.yml or release-chart.yml at tag vCHART_VERSION.
verify_signature() {
  cosign verify --certificate-oidc-issuer https://token.actions.githubusercontent.com \
    --certificate-identity-regexp \
    "^https://github.com/${SIGNER_REPO}/\.github/workflows/release-(images|chart)\.yml@refs/tags/v${CHART_VERSION//./\\.}\$" \
    "$1" > /dev/null
}

resolve() {
  local sha tag source digest="${IMAGE_DIGEST}"
  if [ -n "${CHART_VERSION}" ]; then
    source="${CHART_OCI} ${CHART_VERSION}"
    tag="${CHART_VERSION}"
    mkdir -p "${TMP}/deploy/helm"
    helm pull "${CHART_OCI}" --version "${CHART_VERSION}" --untar --untardir "${TMP}/deploy/helm"
  else
    case "${REF}" in origin/*) git fetch -q origin "${REF#origin/}" ;; esac
    sha="$(git rev-parse --short=7 "${REF}")"
    source="${REF} (${sha})"
    tag="sha-${sha}"
    git archive "${REF}" deploy/helm | tar -x -C "${TMP}"
  fi
  if [ "${PROVIDER}" = "alternate" ] && ! grep -q '^  alternateSecret:' "${CHART}/values.yaml"; then
    echo "the chart from ${source} has no providers.alternateSecret; use a newer one or PROVIDER=fixture" >&2
    return 1
  fi
  if [ "${API_TOKEN}" = "openbao" ] && ! grep -q '^  apiTokenSecret:' "${CHART}/values.yaml"; then
    echo "the chart from ${source} has no secrets.apiTokenSecret; use a newer one or API_TOKEN=generated" >&2
    return 1
  fi
  if [ -z "${digest}" ]; then
    digest="$(docker buildx imagetools inspect "${IMAGE}:${tag}" --format '{{json .Manifest}}' \
      | grep -o '"digest": *"sha256:[0-9a-f]*"' | head -1 | grep -o 'sha256:[0-9a-f]*')"
  fi
  [[ "${digest}" =~ ^sha256:[0-9a-f]{64}$ ]] || { echo "no image digest for ${IMAGE}:${tag}" >&2; return 1; }
  if [ -n "${CHART_VERSION}" ]; then
    verify_signature "${IMAGE}@${digest}"
    verify_signature "${CHART_OCI#oci://}:${CHART_VERSION}"
    echo "signatures verified: image and chart from the v${CHART_VERSION} release workflows"
  fi
  printf '%s\n' "${digest}" > "${TMP}/digest"
  echo "chart from ${source}, image ${IMAGE}@${digest}"
}

install() {
  local extra=()
  [ "${PROVIDER}" = "fixture" ] || extra=(-f "${REPO}/deploy/spark/values-alpaca.yaml")
  [ "${API_TOKEN}" = "generated" ] || extra+=(-f "${REPO}/deploy/spark/values-api-token.yaml")
  [ "${NAMESPACE}" != "supertrends" ] || extra+=(-f "${REPO}/deploy/spark/values-prod.yaml")
  if [ "${LITELLM}" = "1" ]; then
    # The chart's pods wait on this Secret, so fail here with the fix instead of a stuck rollout.
    kc get secret "${LITELLM_KEY_SECRET}" -o name > /dev/null \
      || { echo "create the Secret ${LITELLM_KEY_SECRET} (key SUPERTRENDS_LLM_API_KEY) in ${NAMESPACE} first: docs/DEPLOYMENT.md" >&2; return 1; }
    extra+=(-f "${REPO}/deploy/spark/values-litellm.yaml" --set "llm.model=${LLM_MODEL}")
  elif [ "${LITELLM}" = "mcp" ]; then
    extra+=(-f "${REPO}/deploy/spark/values-litellm-mcp.yaml")
  fi
  if [ "${TRADING}" = "1" ] && [ -z "${TRADING_SECRET}" ]; then
    extra+=(-f "${REPO}/deploy/spark/values-trading.yaml")
  elif [ "${TRADING}" = "1" ]; then
    # Without the key pair the gate reports key_missing and no order is sent; fail here instead.
    kc get secret "${TRADING_SECRET}" -o name > /dev/null \
      || { echo "create the Secret ${TRADING_SECRET} (keys SUPERTRENDS_ALPACA_TRADING_KEY_ID, SUPERTRENDS_ALPACA_TRADING_SECRET_KEY) in ${NAMESPACE} first: docs/DEPLOYMENT.md section 7" >&2; return 1; }
    extra+=(--set trading.enabled=true --set "trading.existingSecret=${TRADING_SECRET}")
  fi
  # The deploy time shown in the UI header; a chart older than the value has no place for it.
  if grep -q '^deployedAt:' "${CHART}/values.yaml"; then
    extra+=(--set-string "deployedAt=$(date -u +%Y-%m-%dT%H:%M:%SZ)")
  fi
  hm upgrade --install "${RELEASE}" "${CHART}" --create-namespace \
    -f "${CHART}/values-stoke.yaml" -f "${REPO}/deploy/spark/values.yaml" ${extra[@]+"${extra[@]}"} \
    --set "image.repository=${IMAGE}" --set "image.digest=$(cat "${TMP}/digest")" \
    --wait --timeout "${TIMEOUT}"
}

helm_test() { hm test "${RELEASE}" --timeout "${TIMEOUT}" --logs; }

smoke() {
  local token
  local secret="${RELEASE}-credentials"
  [ "${API_TOKEN}" = "generated" ] || secret="${RELEASE}-api-token"
  token="$(kc get secret "${secret}" -o 'jsonpath={.data.SUPERTRENDS_API_TOKEN}' \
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
  # /healthz reports the version that was installed: the release, or VERSION at REF. The
  # checkout's own VERSION is x.y.z-dev after a release, so it is never the right answer.
  local expected="${CHART_VERSION}"
  [ -n "${expected}" ] || expected="$(git show "${REF}:VERSION" | tr -d '[:space:]')"
  SMOKE_BASE_URL="http://127.0.0.1:${LOCAL_PORT}" SUPERTRENDS_API_TOKEN="${token}" \
    SMOKE_EXPECTED_VERSION="${expected}" uv run pytest tests/smoke -q -p no:cacheprovider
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
