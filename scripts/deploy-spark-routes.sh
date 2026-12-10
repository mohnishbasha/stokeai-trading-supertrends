#!/usr/bin/env bash
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
#
# `make stokeai-deploy-routes`: publish the Spark staging install on the Stoke Gateway
# (TS-DEP-969, docs/DEPLOYMENT.md section 6). Owner, cluster only. It applies:
#   - an HTTPRoute on GATEWAY for ROUTE_HOST, backed by svc/RELEASE:8080
#   - a NetworkPolicy that lets the Envoy proxy namespace reach the API on 8080, on the home
#     node and (through the ClusterMesh) on every mirror bundle
# then waits for the route to be accepted and checks /healthz and /api/v1/status on the host.
#
# The tailnet entry point spreads *.openstoke.com across the stoke-gw Gateways on every bundle
# (TS-DEP-971), so a route on the home node alone answers 404 on some requests. The script marks
# svc/RELEASE as a shared Cilium ClusterMesh global service on the home node, and on each of
# MIRROR_CONTEXTS applies the namespace, a selector-less global Service of the same name
# (shared=false, so it only consumes the home endpoints) and the same HTTPRoute.
# Both objects are applied with kubectl, not Helm, so `make stokeai-deploy-spark` keeps them.
# The host must be in the chart's api.allowedHosts (deploy/spark/values.yaml), or the API
# answers 421.
#
# Inputs (environment):
#   KUBE_CONTEXT       default stoke-bundle1-1
#   NAMESPACE          default supertrends-stage; supertrends (production) needs
#                      CONFIRM_PRODUCTION=supertrends (make stokeai-deploy-prod-routes, TS-DEP-976)
#   RELEASE            default supertrends
#   ROUTE_HOST         default supertrends-stage.openstoke.com
#   GATEWAY            default stoke-gw;  GATEWAY_NAMESPACE default gateway
#   PROXY_NAMESPACE    default envoy-gateway-system (where the Gateway's Envoy pods run)
#   MIRROR_CONTEXTS    default "stoke-bundle2-1 stoke-bundle3-1"; empty serves the home node only
#   VERIFY             default 1; 0 skips the HTTPS checks
#   VERIFY_TRIES       default 12 (5 s apart)
set -euo pipefail

KUBE_CONTEXT="${KUBE_CONTEXT:-stoke-bundle1-1}"
NAMESPACE="${NAMESPACE:-supertrends-stage}"
RELEASE="${RELEASE:-supertrends}"
ROUTE_HOST="${ROUTE_HOST-supertrends-stage.openstoke.com}"
GATEWAY="${GATEWAY:-stoke-gw}"
GATEWAY_NAMESPACE="${GATEWAY_NAMESPACE:-gateway}"
PROXY_NAMESPACE="${PROXY_NAMESPACE:-envoy-gateway-system}"
MIRROR_CONTEXTS="${MIRROR_CONTEXTS-stoke-bundle2-1 stoke-bundle3-1}"
VERIFY="${VERIFY:-1}"
VERIFY_TRIES="${VERIFY_TRIES:-12}"

die() { echo "deploy-spark-routes: $*" >&2; exit 2; }
CONFIRM_PRODUCTION="${CONFIRM_PRODUCTION:-}"
[ "${NAMESPACE}" != "supertrends" ] || [ "${CONFIRM_PRODUCTION}" = "supertrends" ] \
  || die "the production namespace needs CONFIRM_PRODUCTION=supertrends (make stokeai-deploy-prod-routes)"
[ -n "${ROUTE_HOST}" ] || die "ROUTE_HOST is empty"
for ctx in ${MIRROR_CONTEXTS}; do
  [ "${ctx}" != "${KUBE_CONTEXT}" ] || die "MIRROR_CONTEXTS must not include the home context ${KUBE_CONTEXT}"
done

kc() { kubectl --context "${KUBE_CONTEXT}" -n "${NAMESPACE}" "$@"; }

route_yaml() {
  cat <<YAML
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: ${RELEASE}
  namespace: ${NAMESPACE}
  labels:
    app.kubernetes.io/name: stokeai-supertrends
    app.kubernetes.io/instance: ${RELEASE}
    app.kubernetes.io/managed-by: stokeai-deploy-routes
spec:
  parentRefs:
    - group: gateway.networking.k8s.io
      kind: Gateway
      name: ${GATEWAY}
      namespace: ${GATEWAY_NAMESPACE}
  hostnames:
    - ${ROUTE_HOST}
  rules:
    - matches:
        - path: {type: PathPrefix, value: /}
      backendRefs:
        - kind: Service
          name: ${RELEASE}
          port: 8080
YAML
}

wait_accepted() {
  kubectl --context "$1" -n "${NAMESPACE}" wait \
    --for='jsonpath={.status.parents[0].conditions[?(@.type=="Accepted")].status}=True' \
    "httproute/${RELEASE}" --timeout=120s
}

echo "==> apply HTTPRoute ${ROUTE_HOST} and NetworkPolicy in ${KUBE_CONTEXT}/${NAMESPACE}"
{ route_yaml; printf -- '---\n'; cat <<YAML
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: ${RELEASE}-api-from-gateway
  namespace: ${NAMESPACE}
  labels:
    app.kubernetes.io/name: stokeai-supertrends
    app.kubernetes.io/instance: ${RELEASE}
    app.kubernetes.io/managed-by: stokeai-deploy-routes
spec:
  podSelector:
    matchLabels:
      app.kubernetes.io/component: api
      app.kubernetes.io/instance: ${RELEASE}
      app.kubernetes.io/name: stokeai-supertrends
  policyTypes: [Ingress]
  ingress:
    - from:
        - namespaceSelector:
            matchLabels:
              kubernetes.io/metadata.name: ${PROXY_NAMESPACE}
        # The mirror gateways' Envoy pods on the other bundles (TS-DEP-974): Cilium scopes a
        # selector without the cluster label to the local cluster.
        - namespaceSelector:
            matchLabels:
              kubernetes.io/metadata.name: ${PROXY_NAMESPACE}
          podSelector:
            matchExpressions:
              - {key: io.cilium.k8s.policy.cluster, operator: Exists}
      ports:
        - {port: 8080, protocol: TCP}
YAML
} | kc apply -f -

echo "==> share svc/${RELEASE} across the ClusterMesh"
kc annotate --overwrite "service/${RELEASE}" service.cilium.io/global=true service.cilium.io/shared=true

for ctx in ${MIRROR_CONTEXTS}; do
  echo "==> mirror ${ROUTE_HOST} on ${ctx} to the ${KUBE_CONTEXT} endpoints"
  { cat <<YAML
apiVersion: v1
kind: Namespace
metadata:
  name: ${NAMESPACE}
  labels:
    app.kubernetes.io/managed-by: stokeai-deploy-routes
---
apiVersion: v1
kind: Service
metadata:
  name: ${RELEASE}
  namespace: ${NAMESPACE}
  labels:
    app.kubernetes.io/name: stokeai-supertrends
    app.kubernetes.io/instance: ${RELEASE}
    app.kubernetes.io/managed-by: stokeai-deploy-routes
  annotations:
    service.cilium.io/global: "true"
    service.cilium.io/shared: "false"
spec:
  type: ClusterIP
  ports:
    - {name: http, port: 8080, protocol: TCP, targetPort: 8080}
---
YAML
    route_yaml; } | kubectl --context "${ctx}" -n "${NAMESPACE}" apply -f -
done

echo "==> wait for the Gateways to accept the route"
for ctx in "${KUBE_CONTEXT}" ${MIRROR_CONTEXTS}; do wait_accepted "${ctx}"; done

if [ "${VERIFY}" = "1" ]; then
  for path in /healthz /api/v1/status; do
    echo "==> check https://${ROUTE_HOST}${path}"
    code=000
    for _ in $(seq 1 "${VERIFY_TRIES}"); do
      code="$(curl -sS -o /dev/null -m 20 -w '%{http_code}' "https://${ROUTE_HOST}${path}" || true)"
      [ "${code}" = "200" ] && break
      [ "${code}" = "421" ] && break
      [ "${VERIFY_TRIES}" = "1" ] || sleep 5
    done
    if [ "${code}" = "421" ]; then
      echo "deploy-spark-routes: the API refused Host ${ROUTE_HOST} (421); add it to api.allowedHosts in deploy/spark/values.yaml and rerun make stokeai-deploy-spark" >&2
      exit 1
    fi
    [ "${code}" = "200" ] || { echo "deploy-spark-routes: https://${ROUTE_HOST}${path} answered ${code}" >&2; exit 1; }
  done
fi

printf '\ndeploy-spark-routes: %s/%s served at https://%s\n' "${KUBE_CONTEXT}" "${NAMESPACE}" "${ROUTE_HOST}"
