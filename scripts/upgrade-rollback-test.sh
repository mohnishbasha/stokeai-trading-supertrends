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
# A previous ref whose /readyz predates forward-compatible readiness (ADR-133: no `schema_ahead`
# handling) reports migrations_behind on a newer schema, so its pods never become Ready. When such
# a ref meets a migration change, the script asserts the safe outcome instead: the rolled-back pods
# start and pass liveness, their /readyz says migrations_behind, the current pods stay Ready and
# serve smoke, and the schema is unchanged.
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

# After `helm upgrade --wait` or a rollback, a pod of the other ReplicaSet can stay in the Service
# endpoints for up to one readiness period and answer /readyz with 503 (TS-DEP-226). Start smoke only
# after SETTLE_OK consecutive 200 responses, and fail if that does not happen within SETTLE_TIMEOUT.
settle_readyz() {
  local ok=0 deadline=$((SECONDS + ${SETTLE_TIMEOUT:-90}))
  while [ "${ok}" -lt "${SETTLE_OK:-5}" ]; do
    if [ "${SECONDS}" -ge "${deadline}" ]; then
      echo "readyz did not settle: ${SETTLE_OK:-5} consecutive 200 responses not seen in ${SETTLE_TIMEOUT:-90}s" >&2
      return 1
    fi
    if curl -fsS -o /dev/null --max-time 3 "${SMOKE_BASE_URL}/readyz"; then ok=$((ok + 1)); else ok=0; fi
    sleep 1
  done
}

# smoke LABEL EXPECTED_VERSION: /healthz must report the version of the pods that serve.
smoke() {
  step "smoke ($1, expects version $2)"
  settle_readyz
  SMOKE_EXPECTED_VERSION="$2" SMOKE_BASE_URL="${SMOKE_BASE_URL}" \
    SUPERTRENDS_API_TOKEN="$(KIND_CLUSTER="${CLUSTER}" NAMESPACE="${NAMESPACE}" RELEASE="${RELEASE}" scripts/smoke-token.sh)" \
    uv run pytest tests/smoke -q -p no:cacheprovider
}

alembic_head() {
  # shellcheck disable=SC2016  # the variables expand inside the pod, not here
  kc exec "statefulset/${RELEASE}-postgres" -- sh -c \
    'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select version_num from alembic_version"' | tr -d '[:space:]'
}

api_pods() {
  # One line per API pod: name image started ready restarts
  kc get pods -l "app.kubernetes.io/instance=${RELEASE},app.kubernetes.io/component=api" -o json \
    | python3 -c '
import json, sys
for p in json.load(sys.stdin)["items"]:
    if p["metadata"].get("deletionTimestamp"):
        continue
    for c in p["status"].get("containerStatuses", []):
        if c["name"] == "api":
            print(p["metadata"]["name"], p["spec"]["containers"][0]["image"],
                  str(c.get("started", False)).lower(), str(c["ready"]).lower(), c["restartCount"])
'
}

pod_readyz() {
  # status code and body of /readyz, asked from inside the pod (no Service in between)
  kc exec "$1" -c api -- python3 -c '
import urllib.error, urllib.request
try:
    r = urllib.request.urlopen("http://127.0.0.1:8080/readyz", timeout=5)
    print(r.status, r.read().decode())
except urllib.error.HTTPError as e:
    print(e.code, e.read().decode())
'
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
# The previous image reports the previous ref's VERSION; each smoke run expects the version of the
# pods it reaches (TS-DEP-972).
PREV_VERSION="$(tr -d '[:space:]' < "${WORK}/prev/VERSION")"
(cd "${WORK}/prev" && docker build -q \
  --build-arg "VERSION=${PREV_VERSION}" --build-arg "COMMIT=${PREV_SHA}" \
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
smoke "previous version" "${PREV_VERSION}"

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
smoke "current version" "${VERSION}"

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
strict_prev=0
if ! grep -qs 'schema_ahead' "${WORK}/prev/src/supertrends/api/app.py"; then
  strict_prev=1
fi
if [ "${strict_prev}" = "1" ] && [ "${prev_head}" != "${new_head}" ]; then
  echo "note: ${PREV_REF} predates forward-compatible readiness (ADR-133); its /readyz reports"
  echo "      migrations_behind on schema ${new_head} (it knows ${prev_head}), so its pods cannot become"
  echo "      Ready. Asserting the safe rollback instead: the old pods start and stay live, the current"
  echo "      pods keep serving, the schema is unchanged. Releases from ADR-133 on roll back fully."
  # No --wait: the rollout is expected to stall with the current pods serving (maxUnavailable 0).
  hm rollback "${RELEASE}" "$((upgraded_rev - 1))" "${rollback_args[@]}" --timeout 5m
  [ "$(api_image)" = "${IMAGE}:${PREV_TAG}" ] || { echo "rollback did not restore ${IMAGE}:${PREV_TAG} in the Deployment" >&2; exit 1; }
  old_pod=""
  for _ in $(seq 1 60); do
    old_pod="$(api_pods | awk -v img="${IMAGE}:${PREV_TAG}" '$2 == img && $3 == "true" {print $1; exit}')"
    [ -n "${old_pod}" ] && break
    sleep 3
  done
  [ -n "${old_pod}" ] || { echo "no rolled-back API pod passed its startup probe (/healthz)" >&2; api_pods >&2; exit 1; }
  echo "rolled-back pod ${old_pod} started (startup probe on /healthz passed)"
  readyz="$(pod_readyz "${old_pod}")"
  echo "rolled-back pod /readyz: ${readyz}"
  case "${readyz}" in
    "503 "*migrations_behind*) ;;
    *) echo "expected 503 migrations_behind from the rolled-back pod" >&2; exit 1 ;;
  esac
  rolled_head="$(alembic_head)"
  echo "alembic head after rollback: ${rolled_head} (the schema stays at the upgraded version)"
  [ "${rolled_head}" = "${new_head}" ] || { echo "schema changed during rollback" >&2; exit 1; }
  smoke "rolled back (strict previous readiness: the current pods keep serving)" "${VERSION}"
  pods="$(api_pods)"
  echo "${pods}"
  echo "${pods}" | awk -v img="${IMAGE}:${VERSION}" '$2 == img && $4 == "true" {found = 1} END {exit !found}' \
    || { echo "no current API pod is Ready after the rollback: service is down" >&2; exit 1; }
  echo "${pods}" | awk -v pod="${old_pod}" '$1 == pod && $5 == 0 {found = 1} END {exit !found}' \
    || { echo "rolled-back pod ${old_pod} restarted: liveness (/healthz) failed" >&2; exit 1; }
  echo "safe rollback confirmed: the rollout stalls with the current pods serving (ADR-133)"
else
  hm rollback "${RELEASE}" "$((upgraded_rev - 1))" "${rollback_args[@]}" --wait --timeout 5m
  [ "$(api_image)" = "${IMAGE}:${PREV_TAG}" ] || { echo "rollback did not restore ${IMAGE}:${PREV_TAG}" >&2; exit 1; }
  rolled_head="$(alembic_head)"
  echo "alembic head after rollback: ${rolled_head} (the schema stays at the upgraded version)"
  [ "${rolled_head}" = "${new_head}" ] || { echo "schema changed during rollback" >&2; exit 1; }
  smoke "rolled back (old code, new schema)" "${PREV_VERSION}"
fi

step "upgrade and rollback test passed (previous ${PREV_REF}: head ${prev_head} -> ${new_head} -> rollback)"
