#!/usr/bin/env bash
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
#
# Native development loop (ARCHITECTURE 10.4, TS-DEP-227): Postgres in Compose, then on the host
# the LLM mock, the API with auto-reload and the Vite dev server. Fixture providers, so no keys and
# no network. Everything binds to 127.0.0.1. Ctrl-C stops the host processes; `make dev-down`
# removes Postgres and its volume.
#
#   DEV_PG_PORT   host port for Postgres      (default 55432)
#   DEV_API_PORT  API port                    (default 8080)
#   DEV_LLM_PORT  LLM mock port               (default 8089)
#   UI on http://localhost:5173, proxying /api to the API.
set -euo pipefail
cd "$(dirname "$0")/.."

PG_PORT="${DEV_PG_PORT:-55432}"
API_PORT="${DEV_API_PORT:-8080}"
LLM_PORT="${DEV_LLM_PORT:-8089}"

export SUPERTRENDS_ENV=dev
export SUPERTRENDS_DATABASE_URL="postgresql+psycopg://supertrends:supertrends@127.0.0.1:${PG_PORT}/supertrends"
export SUPERTRENDS_ALLOWED_HOSTS=localhost,127.0.0.1
export SUPERTRENDS_MARKET_PROVIDER=fixture
export SUPERTRENDS_FUNDAMENTALS_PROVIDER=fixture
export SUPERTRENDS_LLM_BASE_URL="http://127.0.0.1:${LLM_PORT}/v1"
export SUPERTRENDS_LLM_MODEL=supertrends-llm-mock
export SUPERTRENDS_API_TOKEN="${SUPERTRENDS_API_TOKEN:-dev-token}"  # local-only default, rejected in stage and prod
export SUPERTRENDS_WATCHLIST_SEED="${SUPERTRENDS_WATCHLIST_SEED:-config/watchlist.fixture.yaml}"
export SUPERTRENDS_DEV_API_URL="http://127.0.0.1:${API_PORT}"

DEV_PG_PORT="${PG_PORT}" docker compose -f deploy/compose/docker-compose.dev.yml up -d --wait
uv run supertrends db migrate

pids=()
stop() {
  trap - EXIT INT TERM
  [ "${#pids[@]}" -eq 0 ] || kill "${pids[@]}" 2>/dev/null || true
  wait 2>/dev/null || true
}
trap stop EXIT INT TERM

uv run supertrends llm-mock --bind "127.0.0.1:${LLM_PORT}" &
pids+=("$!")
uv run uvicorn supertrends.api.app:create_app --factory --reload --reload-dir src \
  --host 127.0.0.1 --port "${API_PORT}" &
pids+=("$!")
npm --prefix ui run dev -- --host 127.0.0.1 &
pids+=("$!")

echo "make dev: API ${SUPERTRENDS_DEV_API_URL}, UI http://localhost:5173, LLM mock :${LLM_PORT}, Postgres :${PG_PORT}"
echo "make dev: try 'uv run supertrends ingest' and 'uv run supertrends run daily' with the same environment"
wait
