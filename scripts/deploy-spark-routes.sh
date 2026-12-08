#!/usr/bin/env bash
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
#
# `make stokeai-deploy-routes`: publish the Spark staging install on the Stoke Gateway
# (TS-DEP-969, docs/DEPLOYMENT.md section 6). Owner, cluster only. It applies:
#   - an HTTPRoute on GATEWAY for ROUTE_HOST, backed by svc/RELEASE:8080
#   - a NetworkPolicy that lets the Envoy proxy namespace reach the API on 8080
# then waits for the route to be accepted and checks /healthz and /api/v1/status on the host.
# Both objects are applied with kubectl, not Helm, so `make stokeai-deploy-spark` keeps them.
# The host must be in the chart's api.allowedHosts (deploy/spark/values.yaml), or the API
# answers 421.
#
# Inputs (environment):
#   KUBE_CONTEXT       default stoke-bundle1-1
#   NAMESPACE          default supertrends-stage; refuses supertrends (production)
#   RELEASE            default supertrends
#   ROUTE_HOST         default supertrends-stage.openstoke.com
#   GATEWAY            default stoke-gw;  GATEWAY_NAMESPACE default gateway
#   PROXY_NAMESPACE    default envoy-gateway-system (where the Gateway's Envoy pods run)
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
VERIFY="${VERIFY:-1}"
VERIFY_TRIES="${VERIFY_TRIES:-12}"

die() { echo "deploy-spark-routes: $*" >&2; exit 2; }
[ "${NAMESPACE}" != "supertrends" ] || die "refusing the production namespace; this target is for staging"
[ -n "${ROUTE_HOST}" ] || die "ROUTE_HOST is empty"

kc() { kubectl --context "${KUBE_CONTEXT}" -n "${NAMESPACE}" "$@"; }

echo "==> apply HTTPRoute ${ROUTE_HOST} and NetworkPolicy in ${KUBE_CONTEXT}/${NAMESPACE}"
kc apply -f - <<YAML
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
---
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
      ports:
        - {port: 8080, protocol: TCP}
YAML

echo "==> wait for the Gateway to accept the route"
kc wait --for='jsonpath={.status.parents[0].conditions[?(@.type=="Accepted")].status}=True' \
  "httproute/${RELEASE}" --timeout=120s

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
