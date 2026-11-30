#!/usr/bin/env bash
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
# Validates the observability assets with the real tools, through Docker (ADR-104):
#   1. promtool check rules and promtool test rules on deploy/prometheus/
#   2. importing deploy/dashboards/supertrends.json into a throwaway Grafana (POST /api/dashboards/db)
# Usage: check-observability.sh [rules|grafana]   (default: both)
set -euo pipefail
cd "$(dirname "$0")/.."

PROM_IMAGE="${PROM_IMAGE:-prom/prometheus:v3.16.0}"
GRAFANA_IMAGE="${GRAFANA_IMAGE:-grafana/grafana:13.3.2}"
GRAFANA_PORT="${GRAFANA_PORT:-13000}"
DASHBOARD=deploy/dashboards/supertrends.json
what="${1:-all}"

command -v docker >/dev/null || { echo "x docker is required" >&2; exit 1; }

check_rules() {
  local dir="$PWD/deploy/prometheus"
  docker run --rm -v "$dir:/r:ro" --entrypoint promtool "$PROM_IMAGE" check rules /r/supertrends.rules.yaml
  docker run --rm -v "$dir:/r:ro" --entrypoint promtool "$PROM_IMAGE" test rules /r/supertrends.rules.test.yaml
}

check_grafana() {
  local name="supertrends-obs-grafana-$$" body
  # Throwaway admin password for a local, short-lived container.
  local gf_pass="obs-$$-${RANDOM}${RANDOM}"
  trap 'docker rm -f "$name" >/dev/null 2>&1 || true' RETURN
  docker run -d --rm --name "$name" -p "127.0.0.1:$GRAFANA_PORT:3000" \
    -e GF_SECURITY_ADMIN_PASSWORD="$gf_pass" "$GRAFANA_IMAGE" >/dev/null
  for _ in $(seq 1 60); do
    curl -sf "http://127.0.0.1:$GRAFANA_PORT/api/health" >/dev/null && break
    sleep 2
  done
  body="$(python3 -c 'import json,sys; print(json.dumps({"dashboard": json.load(open(sys.argv[1])), "overwrite": True}))' "$DASHBOARD")"
  out="$(curl -s -u "admin:${gf_pass}" -H 'Content-Type: application/json' \
    -X POST "http://127.0.0.1:$GRAFANA_PORT/api/dashboards/db" -d "$body")"
  echo "$out"
  [[ "$out" == *'"status":"success"'* ]] || { echo "x Grafana rejected $DASHBOARD" >&2; return 1; }
  echo "ok $DASHBOARD imported into $GRAFANA_IMAGE"
}

case "$what" in
  rules) check_rules ;;
  grafana) check_grafana ;;
  all) check_rules; check_grafana ;;
  *) echo "usage: $0 [rules|grafana]" >&2; exit 2 ;;
esac
