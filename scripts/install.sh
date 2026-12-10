#!/usr/bin/env bash
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
# Single-host install without Kubernetes: wheel into /opt/supertrends, 0600 env file, systemd units.
# Usage: sudo scripts/install.sh [--wheel PATH] [--no-wheel] [--no-user] [--no-systemctl]
#        scripts/install.sh --uninstall   (keeps /etc/supertrends and the database)
# Idempotent: re-running upgrades the wheel and units and never overwrites the env file.
# Overrides (tests): SUPERTRENDS_PREFIX, SUPERTRENDS_ETC, SUPERTRENDS_UNIT_DIR.
set -euo pipefail

SRC="$(cd "$(dirname "$0")/.." && pwd)"
PREFIX="${SUPERTRENDS_PREFIX:-/opt/supertrends}"
ETC="${SUPERTRENDS_ETC:-/etc/supertrends}"
UNIT_DIR="${SUPERTRENDS_UNIT_DIR:-/etc/systemd/system}"
SVC_USER=supertrends
UNITS=(supertrends.service supertrends-daily.service supertrends-daily.timer)
WHEEL=""
DO_WHEEL=1
DO_USER=1
DO_SYSTEMCTL=1
UNINSTALL=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --wheel) WHEEL="${2:?--wheel needs a path}"; shift 2 ;;
    --no-wheel) DO_WHEEL=0; shift ;;
    --no-user) DO_USER=0; shift ;;
    --no-systemctl) DO_SYSTEMCTL=0; shift ;;
    --uninstall) UNINSTALL=1; shift ;;
    -h|--help) sed -n 5,9p "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

ctl() { if [[ $DO_SYSTEMCTL -eq 1 ]]; then systemctl "$@"; fi; }

if [[ $UNINSTALL -eq 1 ]]; then
  ctl disable --now supertrends-daily.timer supertrends.service || true
  for u in "${UNITS[@]}"; do rm -f "$UNIT_DIR/$u"; done
  ctl daemon-reload
  rm -rf "$PREFIX"
  echo "removed units and $PREFIX; kept $ETC and the database"
  exit 0
fi

if [[ $DO_WHEEL -eq 1 && -z "$WHEEL" ]]; then
  # shellcheck disable=SC2012  # wheel names are plain ASCII
  WHEEL="$(ls -1t "$SRC"/dist/supertrends-*.whl 2>/dev/null | head -n 1 || true)"
  [[ -n "$WHEEL" ]] || { echo "no wheel in dist/; run 'make build-release' or pass --wheel" >&2; exit 1; }
fi

if [[ $DO_WHEEL -eq 1 && ! -f "$WHEEL" ]]; then
  echo "wheel not found: $WHEEL" >&2
  exit 1
fi

if [[ $DO_USER -eq 1 ]] && ! id "$SVC_USER" >/dev/null 2>&1; then
  useradd --system --home-dir /var/lib/supertrends --shell /usr/sbin/nologin "$SVC_USER"
fi

install -d -m 0755 "$PREFIX"
if [[ $DO_WHEEL -eq 1 ]]; then
  [[ -x "$PREFIX/venv/bin/python" ]] || python3 -m venv "$PREFIX/venv"
  "$PREFIX/venv/bin/pip" install --quiet --upgrade "$WHEEL"
fi

# Env file (read by systemd as root before it drops to the service user): created once with mode 0600, never overwritten (it holds the database URL and API keys).
install -d -m 0750 "$ETC"
if [[ ! -e "$ETC/supertrends.env" ]]; then
  umask 077
  cat > "$ETC/supertrends.env" <<'ENV'
# Super Trends environment. Mode 0600. Set the database URL, then: systemctl restart supertrends
SUPERTRENDS_DATABASE_URL=postgresql+psycopg://supertrends:CHANGE_ME@127.0.0.1:5432/supertrends
SUPERTRENDS_BIND=127.0.0.1:8080
# SUPERTRENDS_MASSIVE_API_KEY=
ENV
fi
chmod 0600 "$ETC/supertrends.env"

install -d -m 0755 "$UNIT_DIR"
for u in "${UNITS[@]}"; do
  sed -e "s#/opt/supertrends#$PREFIX#g" -e "s#/etc/supertrends#$ETC#g" \
    "$SRC/deploy/systemd/$u" > "$UNIT_DIR/$u"
  chmod 0644 "$UNIT_DIR/$u"
done

ctl daemon-reload
ctl enable supertrends.service supertrends-daily.timer
ctl restart supertrends.service
ctl start supertrends-daily.timer
echo "installed. Edit $ETC/supertrends.env (database URL), then: systemctl restart supertrends"
