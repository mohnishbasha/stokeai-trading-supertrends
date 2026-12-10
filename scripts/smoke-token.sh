#!/usr/bin/env bash
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
#
# Print the write token the smoke suite uses (ADR-075). Order: the Secret the chart generated in
# the kind cluster (when KIND_CLUSTER is set and kubectl can read it), then SUPERTRENDS_API_TOKEN,
# then the Compose development default. Only the token is printed, to stdout, for the caller to
# put in an environment variable. Never pass it on a command line.
set -euo pipefail

NAMESPACE="${NAMESPACE:-supertrends}"
RELEASE="${RELEASE:-supertrends}"

if [ -n "${KIND_CLUSTER:-}" ] && command -v kubectl >/dev/null 2>&1; then
  encoded="$(kubectl --context "kind-${KIND_CLUSTER}" -n "${NAMESPACE}" get secret "${RELEASE}-credentials" \
    -o 'jsonpath={.data.SUPERTRENDS_API_TOKEN}' 2>/dev/null || true)"
  if [ -n "${encoded}" ]; then
    token="$(printf %s "${encoded}" | { base64 -d 2>/dev/null || base64 -D; })"
    if [ -n "${token}" ]; then
      printf '%s\n' "${token}"
      exit 0
    fi
  fi
fi

if [ -n "${SUPERTRENDS_API_TOKEN:-}" ]; then
  printf '%s\n' "${SUPERTRENDS_API_TOKEN}"
else
  printf '%s\n' "dev-token"
fi
