#!/usr/bin/env bash
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
#
# `make stokeai-register-litellm`: register the Super Trends MCP server with a LiteLLM proxy
# (TS-DEP-980 to TS-DEP-982, ADR-137). Owner, cluster only. Idempotent: it lists the servers
# LiteLLM knows, creates this one (POST /v1/mcp/server) or updates it (PUT /v1/mcp/server), then
# lists the tools through LiteLLM's own MCP endpoint and expects the seven Super Trends tools.
#
# The MCP URL is the in-cluster Service, http://RELEASE.NAMESPACE.svc.cluster.local:8080/mcp.
# The chart already puts that host in the API's allowed Host list (st.allowedHosts), LiteLLM runs
# on the same cluster, and the tailnet host is not needed. deploy/spark/values-litellm.yaml lets
# the LiteLLM pods through the namespace NetworkPolicy. Set MCP_URL to use another URL.
#
# Secrets: the LiteLLM admin key and the Super Trends API token are read from their Kubernetes
# Secrets at run time and sent to curl on stdin as a config file. They are never in argv, in the
# log, or in the output. The token is stored by LiteLLM as a static Authorization header for the
# upstream server; clients of LiteLLM never see it.
#
# Inputs (environment), all optional:
#   KUBE_CONTEXT        default stoke-bundle1-1
#   NAMESPACE           default supertrends-stage; supertrends (production) needs
#                       CONFIRM_PRODUCTION=supertrends
#   RELEASE             default supertrends
#   LITELLM_URL         default https://llm.openstoke.com
#   LITELLM_NAMESPACE   default default; LITELLM_KEY_SECRET default litellm-master-key;
#                       LITELLM_KEY_FIELD default master-key (the key inside that Secret)
#   SERVER_NAME         default supertrends_stage (supertrends_prod in production); it is also the
#                       LiteLLM alias, the path /<alias>/mcp, and the prefix of every tool name
#   MCP_URL             default the in-cluster Service URL above
#   EXPECTED_TOOLS      default 7
#   VERIFY_TRIES        default 6 (VERIFY_SLEEP seconds apart, default 5); VERIFY=0 skips
#   DRY_RUN             1 prints the plan and calls nothing
set -euo pipefail

KUBE_CONTEXT="${KUBE_CONTEXT:-stoke-bundle1-1}"
NAMESPACE="${NAMESPACE:-supertrends-stage}"
RELEASE="${RELEASE:-supertrends}"
LITELLM_URL="${LITELLM_URL:-https://llm.openstoke.com}"
LITELLM_URL="${LITELLM_URL%/}"
LITELLM_NAMESPACE="${LITELLM_NAMESPACE:-default}"
LITELLM_KEY_SECRET="${LITELLM_KEY_SECRET:-litellm-master-key}"
LITELLM_KEY_FIELD="${LITELLM_KEY_FIELD:-master-key}"
CONFIRM_PRODUCTION="${CONFIRM_PRODUCTION:-}"
EXPECTED_TOOLS="${EXPECTED_TOOLS:-7}"
VERIFY="${VERIFY:-1}"
VERIFY_TRIES="${VERIFY_TRIES:-6}"
VERIFY_SLEEP="${VERIFY_SLEEP:-5}"
DRY_RUN="${DRY_RUN:-0}"

die() { echo "register-litellm: $*" >&2; exit 2; }
if [ "${NAMESPACE}" = "supertrends" ]; then
  [ "${CONFIRM_PRODUCTION}" = "supertrends" ] \
    || die "the production namespace needs CONFIRM_PRODUCTION=supertrends"
  default_name="supertrends_prod"
else
  default_name="supertrends_stage"
fi
SERVER_NAME="${SERVER_NAME:-${default_name}}"
MCP_URL="${MCP_URL:-http://${RELEASE}.${NAMESPACE}.svc.cluster.local:8080/mcp}"
[[ "${LITELLM_URL}" =~ ^https?://[^[:space:]\"\\]+$ ]] || die "LITELLM_URL must be an http(s) URL, got '${LITELLM_URL}'"
[[ "${MCP_URL}" =~ ^https?://[^[:space:]\"\\]+$ ]] || die "MCP_URL must be an http(s) URL, got '${MCP_URL}'"
[[ "${SERVER_NAME}" =~ ^[A-Za-z0-9_]+$ ]] || die "SERVER_NAME must be letters, digits and underscores (it prefixes tool names), got '${SERVER_NAME}'"

if [ "${DRY_RUN}" = "1" ]; then
  cat <<PLAN
register-litellm: dry run, nothing is called
  LiteLLM        ${LITELLM_URL}  (admin key from secret ${LITELLM_KEY_SECRET}/${LITELLM_KEY_FIELD} in ${KUBE_CONTEXT}/${LITELLM_NAMESPACE})
  server         ${SERVER_NAME}  (alias ${SERVER_NAME}, transport http)
  upstream       ${MCP_URL}  (Authorization: Bearer from secret ${RELEASE}-api-token, else ${RELEASE}-credentials, key SUPERTRENDS_API_TOKEN in ${KUBE_CONTEXT}/${NAMESPACE})
  steps          list servers, create (POST) or update (PUT) /v1/mcp/server, then tools/list at ${LITELLM_URL}/${SERVER_NAME}/mcp expecting ${EXPECTED_TOOLS} tools
  clients        ${LITELLM_URL}/${SERVER_NAME}/mcp with header x-litellm-api-key: Bearer <LiteLLM virtual key>
PLAN
  exit 0
fi

decode() { base64 -d 2>/dev/null || base64 -D; }
secret_value() { # ns name field
  kubectl --context "${KUBE_CONTEXT}" -n "$1" get secret "$2" -o "jsonpath={.data.$3}" | decode
}

ADMIN_KEY="$(secret_value "${LITELLM_NAMESPACE}" "${LITELLM_KEY_SECRET}" "${LITELLM_KEY_FIELD}")"
[ -n "${ADMIN_KEY}" ] || die "secret ${LITELLM_KEY_SECRET} in ${LITELLM_NAMESPACE} has no key ${LITELLM_KEY_FIELD}; set LITELLM_KEY_FIELD (kubectl describe secret lists key names, not values)"
# The token synced from OpenBao (ADR-141) when there is one, else the chart-generated one.
TOKEN="$(secret_value "${NAMESPACE}" "${RELEASE}-api-token" SUPERTRENDS_API_TOKEN 2> /dev/null || true)"
[ -n "${TOKEN}" ] || TOKEN="$(secret_value "${NAMESPACE}" "${RELEASE}-credentials" SUPERTRENDS_API_TOKEN)"
[ -n "${TOKEN}" ] || die "neither ${RELEASE}-api-token nor ${RELEASE}-credentials in ${NAMESPACE} has SUPERTRENDS_API_TOKEN"
# Both go into JSON and a curl config by plain interpolation, so only a safe alphabet is allowed.
[[ "${ADMIN_KEY}" =~ ^[A-Za-z0-9._~+/=-]+$ ]] || die "the LiteLLM admin key has characters this script does not quote"
[[ "${TOKEN}" =~ ^[A-Za-z0-9._~+/=-]+$ ]] || die "the Super Trends API token has characters this script does not quote"

# call METHOD URL [JSON_BODY [EXTRA_HEADER...]]: the curl config goes in on stdin, so the keys
# stay out of argv. A JSON body inside a config value needs its quotes and backslashes escaped.
call() {
  local method="$1" url="$2" body="${3-}" cfg
  cfg="url = \"${url}\"
request = \"${method}\"
header = \"Authorization: Bearer ${ADMIN_KEY}\"
header = \"x-litellm-api-key: Bearer ${ADMIN_KEY}\"
header = \"Content-Type: application/json\"
header = \"Accept: application/json, text/event-stream\""
  if [ -n "${body}" ]; then
    body="${body//\\/\\\\}"
    body="${body//\"/\\\"}"
    cfg="${cfg}
data = \"${body}\""
  fi
  printf '%s\n' "${cfg}" | curl -sS --fail --max-time 30 -K - \
    || { echo "register-litellm: ${method} ${url} failed" >&2; return 1; }
}

json_py() { python3 -I -c "$1"; }

echo "==> [1/3] look up ${SERVER_NAME} on ${LITELLM_URL}"
LIST="$(call GET "${LITELLM_URL}/v1/mcp/server" "")"
SERVER_ID="$(printf '%s' "${LIST}" | NAME="${SERVER_NAME}" json_py '
import json, os, sys
d = json.load(sys.stdin)
items = d if isinstance(d, list) else d.get("data", d.get("servers", []))
for s in items:
    if os.environ["NAME"] in (s.get("server_name"), s.get("alias")):
        print(s.get("server_id", ""))
        break
')"

BODY="\"server_name\":\"${SERVER_NAME}\",\"alias\":\"${SERVER_NAME}\",\"description\":\"Super Trends: scored buy and sell candidates with evidence (informational, not advice)\",\"url\":\"${MCP_URL}\",\"transport\":\"http\",\"static_headers\":{\"Authorization\":\"Bearer ${TOKEN}\"}"
if [ -n "${SERVER_ID}" ]; then
  echo "==> [2/3] update ${SERVER_NAME} (${SERVER_ID}) -> ${MCP_URL}"
  call PUT "${LITELLM_URL}/v1/mcp/server" "{\"server_id\":\"${SERVER_ID}\",${BODY}}" > /dev/null
else
  echo "==> [2/3] create ${SERVER_NAME} -> ${MCP_URL}"
  call POST "${LITELLM_URL}/v1/mcp/server" "{${BODY}}" > /dev/null
fi

if [ "${VERIFY}" != "1" ]; then
  echo "register-litellm: registered ${SERVER_NAME}; verify skipped"
  exit 0
fi
echo "==> [3/3] list tools through ${LITELLM_URL}/${SERVER_NAME}/mcp"
count=0
for i in $(seq 1 "${VERIFY_TRIES}"); do
  RESP="$(call POST "${LITELLM_URL}/${SERVER_NAME}/mcp" '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' 2> /dev/null || true)"
  count="$(printf '%s' "${RESP}" | PREFIX="${SERVER_NAME}-" json_py '
import json, os, sys
text = sys.stdin.read()
lines = [ln[5:].strip() for ln in text.splitlines() if ln.startswith("data:")]
try:
    d = json.loads(lines[-1] if lines else text)
    tools = d.get("result", {}).get("tools", [])
    print(len({t.get("name") for t in tools if str(t.get("name", "")).startswith(os.environ["PREFIX"])}))
except Exception:
    print(0)
')"
  [ "${count}" -ge "${EXPECTED_TOOLS}" ] && break
  [ "${i}" -lt "${VERIFY_TRIES}" ] && sleep "${VERIFY_SLEEP}"
done
if [ "${count}" -lt "${EXPECTED_TOOLS}" ]; then
  echo "register-litellm: expected ${EXPECTED_TOOLS} tools from ${SERVER_NAME}, LiteLLM listed ${count}; check that the LiteLLM pods can reach ${MCP_URL} (NetworkPolicy, Host allowlist)" >&2
  exit 1
fi
printf 'register-litellm: %s registered; %s tools listed through LiteLLM\n' "${SERVER_NAME}" "${count}"
printf 'Clients: %s/%s/mcp  header x-litellm-api-key: Bearer <LiteLLM virtual key>\n' "${LITELLM_URL}" "${SERVER_NAME}"
