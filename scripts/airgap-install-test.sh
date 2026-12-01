#!/usr/bin/env bash
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
#
# Air-gap install test on kind (S8-T06, TS-DEP-022, ADR-117). Starts a local registry container on
# the kind network, mirrors the application image (docker push, because the image only exists in the
# local daemon) and the Postgres image (oras copy of the manifest for the node platform, installed
# by that digest), pushes the packaged chart as an OCI artifact, installs from that chart with
# global.imageRegistry, and asserts that every pod image comes from the local registry and that
# the Helm tests pass.
#
# It creates and removes its own resources: the kind cluster ${AIRGAP_CLUSTER} (from
# deploy/kind/cluster-airgap.yaml), the registry container ${REGISTRY_NAME}, and a temp directory.
# It never touches another cluster. KEEP=1 keeps the cluster and the registry.
#
# Inputs (environment): IMAGE and VERSION (the image must be built locally, make image),
# SUPERTRENDS_HOST_PORT (default 18080), KIND_NODE_IMAGE (optional node image override),
# REGISTRY_PORT (host port of the registry, default 5001), AIRGAP_CLUSTER (default supertrends-airgap).
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${REPO}"

GH_OWNER="${GH_OWNER:-mohnishbasha}"
IMAGE="${IMAGE:-ghcr.io/${GH_OWNER}/stokeai-supertrends}"
VERSION="${VERSION:-$(tr -d '[:space:]' < VERSION)}"
AIRGAP_CLUSTER="${AIRGAP_CLUSTER:-supertrends-airgap}"
KUBE_CONTEXT="kind-${AIRGAP_CLUSTER}"
HOST_PORT="${SUPERTRENDS_HOST_PORT:-18080}"
SMOKE_BASE_URL="${SMOKE_BASE_URL:-http://localhost:${HOST_PORT}}"
REGISTRY_NAME="${REGISTRY_NAME:-supertrends-registry}"
REGISTRY_PORT="${REGISTRY_PORT:-5001}"
# registry:2 (index digest checked 2026-12-01), pinned like every other image in this repo.
REGISTRY_IMAGE="registry:2@sha256:a3d8aaa63ed8681a604f1dea0aa03f100d5895b6a58ace528858a7b332415373"
# The registry as the kind nodes see it (container name on the kind network, container port) and
# as the host sees it.
NODE_REGISTRY="${REGISTRY_NAME}:5000"
HOST_REGISTRY="localhost:${REGISTRY_PORT}"
NAMESPACE="supertrends-airgap"
RELEASE="supertrends"
CHART_REL="deploy/helm/stokeai-supertrends"

step() { printf '\n== %s\n' "$*"; }
kc() { kubectl --context "${KUBE_CONTEXT}" -n "${NAMESPACE}" "$@"; }

for tool in docker kind kubectl helm oras uv; do
  command -v "${tool}" >/dev/null 2>&1 || { echo "airgap-install-test: ${tool} not found" >&2; exit 2; }
done
docker image inspect "${IMAGE}:${VERSION}" >/dev/null 2>&1 \
  || { echo "airgap-install-test: image ${IMAGE}:${VERSION} not found; run make image" >&2; exit 2; }
if kind get clusters 2>/dev/null | grep -qx "${AIRGAP_CLUSTER}"; then
  echo "airgap-install-test: cluster ${AIRGAP_CLUSTER} already exists; delete it or set AIRGAP_CLUSTER" >&2
  exit 2
fi

WORK="$(mktemp -d)"
cleanup() {
  status=$?
  if [ "${status}" -ne 0 ]; then
    echo "-- failure diagnostics" >&2
    kc get pods,jobs,events >&2 || true
    kc logs --all-containers --prefix -l "app.kubernetes.io/instance=${RELEASE}" --tail=60 >&2 || true
  fi
  rm -rf "${WORK}"
  if [ "${KEEP:-0}" != "1" ]; then
    kind delete cluster --name "${AIRGAP_CLUSTER}" >/dev/null 2>&1 || true
    docker rm -f "${REGISTRY_NAME}" >/dev/null 2>&1 || true
  fi
  exit "${status}"
}
trap cleanup EXIT

step "create the kind cluster ${AIRGAP_CLUSTER} (containerd reads certs.d)"
sed -e "s/hostPort: 18080/hostPort: ${HOST_PORT}/" \
  ${KIND_NODE_IMAGE:+-e "s#image: kindest/node:.*#image: ${KIND_NODE_IMAGE}#"} \
  deploy/kind/cluster-airgap.yaml | kind create cluster --name "${AIRGAP_CLUSTER}" --config -

step "start the local registry ${REGISTRY_NAME} on the kind network"
docker rm -f "${REGISTRY_NAME}" >/dev/null 2>&1 || true
docker run -d --name "${REGISTRY_NAME}" --restart=no -p "127.0.0.1:${REGISTRY_PORT}:5000" \
  --network kind "${REGISTRY_IMAGE}" >/dev/null
for _ in $(seq 1 30); do
  curl -fsS "http://${HOST_REGISTRY}/v2/" >/dev/null 2>&1 && break
  sleep 1
done
curl -fsS "http://${HOST_REGISTRY}/v2/" >/dev/null

step "point each node's containerd at ${NODE_REGISTRY} over plain HTTP"
for node in $(kind get nodes --name "${AIRGAP_CLUSTER}"); do
  docker exec "${node}" mkdir -p "/etc/containerd/certs.d/${NODE_REGISTRY}"
  printf '[host."http://%s"]\n  capabilities = ["pull", "resolve"]\n' "${NODE_REGISTRY}" \
    | docker exec -i "${node}" tee "/etc/containerd/certs.d/${NODE_REGISTRY}/hosts.toml" >/dev/null
done

# Image references come from the profile, so the mirror keeps the same repository paths.
profile="${CHART_REL}/values-kind.yaml"
pg_repo="$(awk '/^postgres:/{p=1} p&&/repository:/{print $2; exit}' "${profile}")"
pg_tag="$(awk '/^postgres:/{p=1} p&&/tag:/{print $2; exit}' "${profile}")"
pg_digest="$(awk '/^postgres:/{p=1} p&&/digest:/{print $2; exit}' "${profile}")"

step "mirror the application image (docker push; the image exists only in the local daemon)"
docker tag "${IMAGE}:${VERSION}" "${HOST_REGISTRY}/${IMAGE}:${VERSION}"
docker push -q "${HOST_REGISTRY}/${IMAGE}:${VERSION}"

step "mirror the Postgres image (oras copy of the manifest for the node platform)"
# Copying the whole multi-platform index moves several GB from Docker Hub, so only the manifest for
# the node platform is copied. Its digest differs from the index digest in the profile, so the
# install overrides postgres.image.digest with it; the pin stays a digest.
case "$(docker info --format '{{.Architecture}}')" in
  x86_64|amd64) node_arch=amd64 ;;
  aarch64|arm64) node_arch=arm64 ;;
  *) echo "airgap-install-test: unsupported architecture" >&2; exit 2 ;;
esac
pg_platform_digest="$(oras manifest fetch "docker.io/library/${pg_repo}:${pg_tag}@${pg_digest}" \
  | python3 -c 'import json,sys
arch = sys.argv[1]
for m in json.load(sys.stdin)["manifests"]:
    p = m.get("platform", {})
    if p.get("os") == "linux" and p.get("architecture") == arch:
        print(m["digest"])
        break' "${node_arch}")"
[ -n "${pg_platform_digest}" ] || { echo "no linux/${node_arch} manifest in the Postgres index" >&2; exit 1; }
oras copy --to-plain-http "docker.io/library/${pg_repo}@${pg_platform_digest}" "${HOST_REGISTRY}/${pg_repo}:${pg_tag}"
oras manifest fetch --plain-http --descriptor "${HOST_REGISTRY}/${pg_repo}@${pg_platform_digest}" >/dev/null

step "package the chart and push it to oci://${HOST_REGISTRY}/charts"
helm package "${CHART_REL}" --destination "${WORK}" >/dev/null
chart_pkg="$(ls "${WORK}"/stokeai-supertrends-*.tgz)"
chart_version="$(basename "${chart_pkg}" .tgz)"
chart_version="${chart_version#stokeai-supertrends-}"
helm push "${chart_pkg}" "oci://${HOST_REGISTRY}/charts" --plain-http

step "install from the OCI chart with global.imageRegistry=${NODE_REGISTRY}"
helm --kube-context "${KUBE_CONTEXT}" install "${RELEASE}" "oci://${HOST_REGISTRY}/charts/stokeai-supertrends" \
  --version "${chart_version}" --plain-http -n "${NAMESPACE}" --create-namespace \
  -f "${profile}" --set "global.imageRegistry=${NODE_REGISTRY}" \
  --set "image.repository=${IMAGE}" --set "image.tag=${VERSION}" \
  --set "postgres.image.digest=${pg_platform_digest}" --wait --timeout 8m

step "helm test"
helm --kube-context "${KUBE_CONTEXT}" test "${RELEASE}" -n "${NAMESPACE}" --logs

step "every pod image comes from ${NODE_REGISTRY}"
images="$(kc get pods -o 'jsonpath={range .items[*]}{range .spec.initContainers[*]}{.image}{"\n"}{end}{range .spec.containers[*]}{.image}{"\n"}{end}{end}' | sort -u)"
echo "${images}"
[ -n "${images}" ] || { echo "no pod images found" >&2; exit 1; }
if printf '%s\n' "${images}" | grep -v "^${NODE_REGISTRY}/"; then
  echo "a pod image does not come from ${NODE_REGISTRY}" >&2
  exit 1
fi
# The kubelet pulled them from the mirror: no Pulling event names another registry.
if kc get events --field-selector reason=Pulling -o 'jsonpath={range .items[*]}{.message}{"\n"}{end}' \
   | grep -v "${NODE_REGISTRY}/"; then
  echo "an image was pulled from outside the local registry" >&2
  exit 1
fi

step "smoke suite against the air-gapped install"
SMOKE_BASE_URL="${SMOKE_BASE_URL}" \
  SUPERTRENDS_API_TOKEN="$(KIND_CLUSTER="${AIRGAP_CLUSTER}" NAMESPACE="${NAMESPACE}" RELEASE="${RELEASE}" scripts/smoke-token.sh)" \
  uv run pytest tests/smoke -q -p no:cacheprovider

step "air-gap install test passed"
