#!/usr/bin/env bash
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
#
# Upgrade and rollback test on kind (S8-T06, TS-DEP-021, ADR-117). Installs the chart and image
# built from a previous git ref, runs the smoke suite, upgrades to the current chart and image (the
# migrate pre-upgrade hook must complete), runs smoke, rolls back with helm, runs smoke again.
#
# Rollback keeps the newer schema (ARCHITECTURE 10.6, backward-compatible migrations), so the last
# smoke run proves the old code works on the schema the new code migrated.
#
# Inputs (environment):
#   KUBE_CONTEXT  required, a kind context ("kind-<cluster>"); the only cluster this script touches
#   PREV_REF      git ref of the previous version; default is the newest sprint-*-complete tag
#                 reachable from HEAD
#   IMAGE, VERSION  current image repository and tag (default from the Makefile); the image must
#                 already be built locally (make image); the script loads it into the cluster
#   NAMESPACE     default supertrends-upgrade; deleted on exit (set KEEP=1 to keep it)
#   RELEASE       default supertrends
#   SMOKE_BASE_URL  default http://localhost:${SUPERTRENDS_HOST_PORT:-18080}
# Read-only towards the repository and the host: the previous ref is exported with git archive
# into a temporary directory, which is removed on exit.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${REPO}"

KUBE_CONTEXT="${KUBE_CONTEXT:-}"
case "${KUBE_CONTEXT}" in
  kind-*) ;;
  *) echo "upgrade-rollback-test: KUBE_CONTEXT must be a kind context (kind-<cluster>), got '${KUBE_CONTEXT}'" >&2; exit 2 ;;
esac
CLUSTER="${KUBE_CONTEXT#kind-}"
NAMESPACE="${NAMESPACE:-supertrends-upgrade}"
RELEASE="${RELEASE:-supertrends}"
GH_OWNER="${GH_OWNER:-mohnishbasha}"
IMAGE="${IMAGE:-ghcr.io/${GH_OWNER}/stokeai-supertrends}"
VERSION="${VERSION:-$(tr -d '[:space:]' < VERSION)}"
SMOKE_BASE_URL="${SMOKE_BASE_URL:-http://localhost:${SUPERTRENDS_HOST_PORT:-18080}}"
CHART_REL="deploy/helm/stokeai-supertrends"

PREV_REF="${PREV_REF:-$(git describe --tags --match 'sprint-*-complete' --abbrev=0 HEAD 2>/dev/null || true)}"
if [ -z "${PREV_REF}" ]; then
  echo "upgrade-rollback-test: no sprint-*-complete tag reachable from HEAD; set PREV_REF (is the clone shallow?)" >&2
  exit 2
fi
PREV_SHA="$(git rev-parse --short=7 "${PREV_REF}^{commit}")"
PREV_TAG="prev-${PREV_SHA}"

step() { printf '\n== %s\n' "$*"; }
kc() { kubectl --context "${KUBE_CONTEXT}" -n "${NAMESPACE}" "$@"; }
hm() { helm --kube-context "${KUBE_CONTEXT}" -n "${NAMESPACE}" "$@"; }

WORK="$(mktemp -d)"
cleanup() {
  status=$?
  if [ "${status}" -ne 0 ]; then
    echo "-- failure diagnostics" >&2
    kc get pods,jobs,events >&2 || true
    kc logs --all-containers --prefix -l "app.kubernetes.io/instance=${RELEASE}" --tail=80 >&2 || true
  fi
  rm -rf "${WORK}"
  if [ "${KEEP:-0}" != "1" ]; then
    hm uninstall "${RELEASE}" --wait --ignore-not-found >/dev/null 2>&1 || true
    kubectl --context "${KUBE_CONTEXT}" delete namespace "${NAMESPACE}" --ignore-not-found --wait=false >/dev/null 2>&1 || true
  fi
  exit "${status}"
}
trap cleanup EXIT

smoke() {
  step "smoke ($1)"
  SMOKE_BASE_URL="${SMOKE_BASE_URL}" \
    SUPERTRENDS_API_TOKEN="$(KIND_CLUSTER="${CLUSTER}" NAMESPACE="${NAMESPACE}" RELEASE="${RELEASE}" scripts/smoke-token.sh)" \
    uv run pytest tests/smoke -q -p no:cacheprovider
}

alembic_head() {
  # shellcheck disable=SC2016  # the variables expand inside the pod, not here
  kc exec "statefulset/${RELEASE}-postgres" -- sh -c \
    'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select version_num from alembic_version"' | tr -d '[:space:]'
}

api_image() {
  kc get deploy -l "app.kubernetes.io/instance=${RELEASE},app.kubernetes.io/component=api" \
    -o 'jsonpath={.items[0].spec.template.spec.containers[0].image}'
}

step "previous ref ${PREV_REF} (${PREV_SHA}), current ${IMAGE}:${VERSION}"
docker image inspect "${IMAGE}:${VERSION}" >/dev/null 2>&1 \
  || { echo "current image ${IMAGE}:${VERSION} not found; run make image" >&2; exit 2; }
if [ "$(git diff --name-only "${PREV_REF}" HEAD -- migrations | wc -l | tr -d ' ')" = "0" ]; then
  echo "note: no migration files differ between ${PREV_REF} and HEAD; the hook runs but finds nothing to apply"
else
  git diff --stat "${PREV_REF}" HEAD -- migrations
fi

step "export ${PREV_REF} and build the previous image as ${IMAGE}:${PREV_TAG}"
mkdir -p "${WORK}/prev"
git archive "${PREV_REF}" | tar -x -C "${WORK}/prev"
(cd "${WORK}/prev" && docker build -q \
  --build-arg "VERSION=$(tr -d '[:space:]' < VERSION)" --build-arg "COMMIT=${PREV_SHA}" \
  -t "${IMAGE}:${PREV_TAG}" .)
kind load docker-image "${IMAGE}:${PREV_TAG}" --name "${CLUSTER}"
kind load docker-image "${IMAGE}:${VERSION}" --name "${CLUSTER}"

step "install the previous chart (kind profile)"
if hm status "${RELEASE}" >/dev/null 2>&1; then
  echo "release ${RELEASE} already exists in ${NAMESPACE}" >&2
  exit 2
fi
helm --kube-context "${KUBE_CONTEXT}" upgrade --install "${RELEASE}" "${WORK}/prev/${CHART_REL}" \
  -n "${NAMESPACE}" --create-namespace -f "${WORK}/prev/${CHART_REL}/values-kind.yaml" \
  --set "image.repository=${IMAGE}" --set "image.tag=${PREV_TAG}" --wait --timeout 5m
prev_head="$(alembic_head)"
echo "alembic head on the previous version: ${prev_head}"
[ "$(api_image)" = "${IMAGE}:${PREV_TAG}" ] || { echo "previous install runs the wrong image" >&2; exit 1; }
smoke "previous version"

step "upgrade to the current chart and image"
helm --kube-context "${KUBE_CONTEXT}" upgrade "${RELEASE}" "${CHART_REL}" \
  -n "${NAMESPACE}" -f "${CHART_REL}/values-kind.yaml" \
  --set "image.repository=${IMAGE}" --set "image.tag=${VERSION}" --wait --timeout 5m
# The hook Job is deleted on success (hook-succeeded); its Completed event stays for about an hour.
if ! kc get events --field-selector "involvedObject.name=${RELEASE}-migrate,reason=Completed" \
     -o 'jsonpath={.items[*].reason}' | grep -q Completed; then
  echo "migrate hook Job did not report Completed during the upgrade" >&2
  exit 1
fi
echo "migrate pre-upgrade hook Job completed"
new_head="$(alembic_head)"
echo "alembic head after upgrade: ${new_head}"
[ -n "${new_head}" ] || { echo "no alembic head after upgrade" >&2; exit 1; }
[ "$(api_image)" = "${IMAGE}:${VERSION}" ] || { echo "upgrade did not roll the API to ${IMAGE}:${VERSION}" >&2; exit 1; }
upgraded_rev="$(hm history "${RELEASE}" -o json | python3 -c 'import json,sys; print(json.load(sys.stdin)[-1]["revision"])')"
smoke "current version"

step "rollback to the previous revision"
# A chart that adds a ServiceAccount (the sprint-7 chart has none) cannot be rolled back by a merge
# patch: the Deployments keep serviceAccountName (the API server mirrors it into the deprecated
# serviceAccount field), Helm then deletes the ServiceAccount, and new pods are refused. Rolling
# back to such a chart needs --force-replace. Charts that both have a ServiceAccount roll back
# with a plain merge, which is what Flux does, so the flag is used only for the bridge case.
rollback_args=()
if ! helm template "${RELEASE}" "${WORK}/prev/${CHART_REL}" -f "${WORK}/prev/${CHART_REL}/values-kind.yaml" \
     | grep -q '^kind: ServiceAccount$'; then
  echo "note: the previous chart has no ServiceAccount; rolling back with --force-replace and client-side apply (ADR-117)"
  rollback_args+=(--force-replace --server-side=false)
fi
hm rollback "${RELEASE}" "$((upgraded_rev - 1))" "${rollback_args[@]}" --wait --timeout 5m
[ "$(api_image)" = "${IMAGE}:${PREV_TAG}" ] || { echo "rollback did not restore ${IMAGE}:${PREV_TAG}" >&2; exit 1; }
rolled_head="$(alembic_head)"
echo "alembic head after rollback: ${rolled_head} (the schema stays at the upgraded version)"
[ "${rolled_head}" = "${new_head}" ] || { echo "schema changed during rollback" >&2; exit 1; }
smoke "rolled back (old code, new schema)"

step "upgrade and rollback test passed (previous ${PREV_REF}: head ${prev_head} -> ${new_head} -> rollback)"
