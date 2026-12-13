#!/usr/bin/env bash
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
#
# LiteLLM narrative key (ADR-137, TS-DEP-986 to TS-DEP-990). Owner, cluster only.
#
#   make stokeai-litellm-models [MATCH=qwen]   list the models LiteLLM serves (MODE=models)
#   make stokeai-litellm-key LLM_MODEL=<model> create a LiteLLM virtual key that may call only
#                                              that model, prove it with a one-token chat call,
#                                              and store it in the Secret supertrends-litellm
#                                              (key SUPERTRENDS_LLM_API_KEY) that
#                                              `make stokeai-deploy-spark LITELLM=1` reads
#
# Idempotent: an existing Secret is kept unless ROTATE=1; with ROTATE=1 the new key is stored
# and the old key is deleted in LiteLLM. A key that fails the chat check is deleted and nothing
# is stored.
#
# Secrets: the LiteLLM admin key is read from its Kubernetes Secret at run time. It and the new
# virtual key go to curl on stdin as a config file and to kubectl on stdin; they are never in
# argv, in the log, or in the output. The admin key is only used here; the app gets the
# narrow virtual key.
#
# LiteLLM API (https://docs.litellm.ai/docs/proxy/virtual_keys, checked 2026-12-12):
# POST /key/generate {models, key_alias, metadata} with the admin key returns {"key": "sk-..."};
# POST /key/delete {keys: [...]}; GET /v1/models lists the model names (OpenAI shape, data[].id).
#
# Inputs (environment), all optional except LLM_MODEL in key mode:
#   MODE                key (default) or models
#   LLM_MODEL           key mode: the LiteLLM model name the key may call
#   MATCH               models mode: case-insensitive filter on the listed names
#   KUBE_CONTEXT        default stoke-bundle1-1
#   NAMESPACE           default supertrends-stage; supertrends (production) needs
#                       CONFIRM_PRODUCTION=supertrends
#   KEY_SECRET          default supertrends-litellm (in NAMESPACE)
#   LITELLM_URL         default https://llm.openstoke.com
#   LITELLM_NAMESPACE   default default; LITELLM_ADMIN_SECRET default litellm-master-key;
#                       LITELLM_ADMIN_FIELD default master-key
#   ROTATE              1 replaces an existing Secret (and deletes its old key in LiteLLM)
#   VERIFY              default 1; 0 skips the chat check
#   DRY_RUN             1 prints the plan and calls nothing
set -euo pipefail

MODE="${MODE:-key}"
LLM_MODEL="${LLM_MODEL:-}"
MATCH="${MATCH:-}"
KUBE_CONTEXT="${KUBE_CONTEXT:-stoke-bundle1-1}"
NAMESPACE="${NAMESPACE:-supertrends-stage}"
KEY_SECRET="${KEY_SECRET:-supertrends-litellm}"
LITELLM_URL="${LITELLM_URL:-https://llm.openstoke.com}"
LITELLM_URL="${LITELLM_URL%/}"
LITELLM_NAMESPACE="${LITELLM_NAMESPACE:-default}"
LITELLM_ADMIN_SECRET="${LITELLM_ADMIN_SECRET:-litellm-master-key}"
LITELLM_ADMIN_FIELD="${LITELLM_ADMIN_FIELD:-master-key}"
CONFIRM_PRODUCTION="${CONFIRM_PRODUCTION:-}"
ROTATE="${ROTATE:-0}"
VERIFY="${VERIFY:-1}"
DRY_RUN="${DRY_RUN:-0}"

die() { echo "litellm-key: $*" >&2; exit 2; }
case "${MODE}" in key | models) ;; *) die "MODE must be key or models" ;; esac
[[ "${LITELLM_URL}" =~ ^https?://[^[:space:]\"\\]+$ ]] || die "LITELLM_URL must be an http(s) URL, got '${LITELLM_URL}'"
[[ "${LLM_MODEL}" =~ ^[A-Za-z0-9._:/@-]*$ ]] || die "LLM_MODEL has characters a model name does not use"
[[ "${MATCH}" =~ ^[A-Za-z0-9._:/@-]*$ ]] || die "MATCH has characters a model name does not use"
[[ "${KEY_SECRET}" =~ ^[a-z0-9]([-a-z0-9]*[a-z0-9])?$ ]] || die "KEY_SECRET must be a Kubernetes name"
if [ "${MODE}" = "key" ]; then
  [ -n "${LLM_MODEL}" ] || die "LLM_MODEL=<a model LiteLLM serves> is required; list them with make stokeai-litellm-models"
  if [ "${NAMESPACE}" = "supertrends" ]; then
    [ "${CONFIRM_PRODUCTION}" = "supertrends" ] || die "the production namespace needs CONFIRM_PRODUCTION=supertrends"
  fi
fi
ALIAS="${NAMESPACE}-narratives"

if [ "${DRY_RUN}" = "1" ]; then
  if [ "${MODE}" = "models" ]; then
    printf 'litellm-key: dry run, nothing is called\n  list    GET %s/v1/models%s\n' "${LITELLM_URL}" "${MATCH:+ (names matching ${MATCH})}"
  else
    cat <<PLAN
litellm-key: dry run, nothing is called
  LiteLLM   ${LITELLM_URL}  (admin key from secret ${LITELLM_ADMIN_SECRET}/${LITELLM_ADMIN_FIELD} in ${KUBE_CONTEXT}/${LITELLM_NAMESPACE})
  key       POST /key/generate  models [${LLM_MODEL}]  alias ${ALIAS}-<UTC time>
  verify    POST /v1/chat/completions with the new key, max_tokens 1$([ "${VERIFY}" = "1" ] || printf ' (skipped)')
  secret    ${KEY_SECRET} (key SUPERTRENDS_LLM_API_KEY) in ${KUBE_CONTEXT}/${NAMESPACE}$([ "${ROTATE}" = "1" ] && printf ', replaced; the old key is deleted in LiteLLM')
  next      make stokeai-deploy-spark LITELLM=1 LLM_MODEL=${LLM_MODEL}
PLAN
  fi
  exit 0
fi

kc() { kubectl --context "${KUBE_CONTEXT}" "$@"; }
decode() { base64 -d 2>/dev/null || base64 -D; }
secret_value() { # ns name field
  kc -n "$1" get secret "$2" -o "jsonpath={.data.$3}" | decode
}
safe() { [[ "$1" =~ ^[A-Za-z0-9._~+/=-]+$ ]]; }
json_py() { python3 -I -c "$1"; }

ADMIN_KEY="$(secret_value "${LITELLM_NAMESPACE}" "${LITELLM_ADMIN_SECRET}" "${LITELLM_ADMIN_FIELD}")"
[ -n "${ADMIN_KEY}" ] || die "secret ${LITELLM_ADMIN_SECRET} in ${LITELLM_NAMESPACE} has no key ${LITELLM_ADMIN_FIELD}; set LITELLM_ADMIN_FIELD"
safe "${ADMIN_KEY}" || die "the LiteLLM admin key has characters this script does not quote"

# call KEY METHOD URL [JSON_BODY]: the curl config goes in on stdin, so keys stay out of argv.
call() {
  local key="$1" method="$2" url="$3" body="${4-}" cfg
  cfg="url = \"${url}\"
request = \"${method}\"
header = \"Authorization: Bearer ${key}\"
header = \"Content-Type: application/json\""
  if [ -n "${body}" ]; then
    body="${body//\\/\\\\}"
    body="${body//\"/\\\"}"
    cfg="${cfg}
data = \"${body}\""
  fi
  printf '%s\n' "${cfg}" | curl -sS --fail --max-time 60 -K - \
    || { echo "litellm-key: ${method} ${url} failed" >&2; return 1; }
}

if [ "${MODE}" = "models" ]; then
  call "${ADMIN_KEY}" GET "${LITELLM_URL}/v1/models" | MATCH="${MATCH}" json_py '
import json, os, sys
d = json.load(sys.stdin)
names = sorted({str(m.get("id", "")) for m in d.get("data", []) if m.get("id")})
want = os.environ["MATCH"].lower()
shown = [n for n in names if want in n.lower()]
for n in shown:
    print(n)
print(f"litellm-key: {len(shown)} of {len(names)} models" + (f" match {want!r}" if want else ""), file=sys.stderr)
'
  exit 0
fi

OLD_KEY=""
if kc -n "${NAMESPACE}" get secret "${KEY_SECRET}" -o name > /dev/null 2>&1; then
  if [ "${ROTATE}" != "1" ]; then
    echo "litellm-key: secret ${KEY_SECRET} already exists in ${NAMESPACE}; kept (ROTATE=1 replaces it)"
    echo "Next: make stokeai-deploy-spark LITELLM=1 LLM_MODEL=${LLM_MODEL}"
    exit 0
  fi
  OLD_KEY="$(secret_value "${NAMESPACE}" "${KEY_SECRET}" SUPERTRENDS_LLM_API_KEY || true)"
fi

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
echo "==> [1/3] create a LiteLLM key for ${LLM_MODEL} (alias ${ALIAS}-${STAMP})"
GEN="$(call "${ADMIN_KEY}" POST "${LITELLM_URL}/key/generate" \
  "{\"models\":[\"${LLM_MODEL}\"],\"key_alias\":\"${ALIAS}-${STAMP}\",\"metadata\":{\"app\":\"supertrends\",\"namespace\":\"${NAMESPACE}\",\"purpose\":\"narratives\"}}")"
NEW_KEY="$(printf '%s' "${GEN}" | json_py 'import json, sys; print(json.load(sys.stdin).get("key", ""))')"
[ -n "${NEW_KEY}" ] || die "LiteLLM returned no key"
safe "${NEW_KEY}" || die "the new key has characters this script does not quote"

drop_key() { # best effort
  call "${ADMIN_KEY}" POST "${LITELLM_URL}/key/delete" "{\"keys\":[\"$1\"]}" > /dev/null 2>&1 || true
}

if [ "${VERIFY}" = "1" ]; then
  echo "==> [2/3] check the key with a one-token chat call to ${LLM_MODEL}"
  if ! call "${NEW_KEY}" POST "${LITELLM_URL}/v1/chat/completions" \
    "{\"model\":\"${LLM_MODEL}\",\"messages\":[{\"role\":\"user\",\"content\":\"Reply with OK.\"}],\"max_tokens\":1}" > /dev/null; then
    drop_key "${NEW_KEY}"
    echo "litellm-key: ${LLM_MODEL} did not answer with the new key; the key was deleted and nothing was stored (is the name right? make stokeai-litellm-models)" >&2
    exit 1
  fi
else
  echo "==> [2/3] chat check skipped"
fi

echo "==> [3/3] store it in secret ${KEY_SECRET} (key SUPERTRENDS_LLM_API_KEY) in ${NAMESPACE}"
printf '%s' "${NEW_KEY}" \
  | kc -n "${NAMESPACE}" create secret generic "${KEY_SECRET}" --from-file=SUPERTRENDS_LLM_API_KEY=/dev/stdin \
    --dry-run=client -o yaml \
  | kc -n "${NAMESPACE}" apply -f - > /dev/null
if [ -n "${OLD_KEY}" ] && [ "${OLD_KEY}" != "${NEW_KEY}" ] && safe "${OLD_KEY}"; then
  drop_key "${OLD_KEY}"
  echo "litellm-key: the previous key was deleted in LiteLLM"
fi
echo "litellm-key: stored a ${LLM_MODEL}-only key in ${KEY_SECRET} (${NAMESPACE}); the key itself is not shown"
echo "Next: make stokeai-deploy-spark LITELLM=1 LLM_MODEL=${LLM_MODEL}"
