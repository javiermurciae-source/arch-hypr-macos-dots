#!/usr/bin/env bash
# Arranca el daemon (si no está) y la bolita de Quickshell.
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SOCK="${XDG_RUNTIME_DIR:-/tmp}/antigravity-orb.sock"

PIDFILE="${XDG_RUNTIME_DIR:-/tmp}/antigravity-orb.pid"
alive() { [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; }

if ! alive; then
  echo "· arrancando daemon"
  nohup python3 "$DIR/orbd.py" >"$DIR/orbd.log" 2>&1 &
  for _ in $(seq 1 50); do
    [ -S "$SOCK" ] && break
    sleep 0.1
  done
fi

echo "· arrancando quickshell"
exec qs -p "$DIR/quickshell" "$@"
