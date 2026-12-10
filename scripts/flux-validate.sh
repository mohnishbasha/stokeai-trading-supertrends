#!/usr/bin/env bash
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
# Builds the Flux overlays and the External Secrets component with kustomize and validates the
# output with kubeconform -strict against the Kubernetes schemas plus the Flux and External Secrets
# CRD schemas (ARCHITECTURE section 10.6, ADR-115). Needs network access to fetch the schemas.
# Usage: flux-validate.sh   (KUBERNETES_VERSION and CRD_CATALOG_REF can be overridden)
set -euo pipefail
cd "$(dirname "$0")/.."

for tool in kustomize kubeconform; do
  command -v "$tool" > /dev/null || { echo "x $tool is not installed"; exit 2; }
done

KUBERNETES_VERSION="${KUBERNETES_VERSION:-1.34.0}"
# datreeio/CRDs-catalog commit checked 2026-12-01; carries the CRD schemas of flux2 v2.10.1
# (source.toolkit v1, helm.toolkit v2) and external-secrets.io v1.
CRD_CATALOG_REF="${CRD_CATALOG_REF:-b50f3fbc45169a14b6d2d3f767b32fd96ef4a3fa}"
CRD_TEMPLATE="https://raw.githubusercontent.com/datreeio/CRDs-catalog/${CRD_CATALOG_REF}/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json"

for target in overlays/stage overlays/prod components/external-secrets; do
  echo "== deploy/flux/$target"
  kustomize build "deploy/flux/$target" |
    kubeconform -strict -summary -kubernetes-version "$KUBERNETES_VERSION" \
      -schema-location default -schema-location "$CRD_TEMPLATE" -
done
