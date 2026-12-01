#!/usr/bin/env bash
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
#
# Print today's published picks from a running Super Trends instance (S7-T06).
# SUPERTRENDS_API_URL picks the instance (default http://localhost:8080). Extra arguments go to
# `supertrends today` (for example --json, or --date YYYY-MM-DD). Read only: no token needed.
set -euo pipefail
cd "$(dirname "$0")/../../.."
url="${SUPERTRENDS_API_URL:-http://localhost:8080}"
if command -v supertrends >/dev/null 2>&1; then
  exec supertrends --api-url "$url" today "$@"
fi
exec uv run supertrends --api-url "$url" today "$@"
