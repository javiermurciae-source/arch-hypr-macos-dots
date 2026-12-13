#!/usr/bin/env bash
# Toggle total de antigravity-orb integrado en la Isla Dinámica (Win + V):
#   - Si está apagado -> arranca orbd.py + inicia escucha de voz AL INSTANTE + activa modo IA en la Isla Dinámica.
#   - Si está encendido -> desconecta modo IA en la Isla y mata TODO sin dejar procesos (muerto total).
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RUNTIME="${XDG_RUNTIME_DIR:-/tmp}"
SOCK="$RUNTIME/antigravity-orb.sock"
PIDFILE="$RUNTIME/antigravity-orb.pid"
LOCKFILE="$RUNTIME/antigravity-orb.toggle.lock"
MACOS_QS="$HOME/.config/quickshell/macos"

exec 9>"$LOCKFILE"
flock -n 9 || exit 0

daemon_pids() {
    local pids=()
    if [ -f "$PIDFILE" ]; then
        local p
        p="$(cat "$PIDFILE" 2>/dev/null || true)"
        if [[ "$p" =~ ^[0-9]+$ ]] && kill -0 "$p" 2>/dev/null; then
            pids+=("$p")
        fi
    fi
    while IFS= read -r p; do
        [[ "$p" =~ ^[0-9]+$ ]] && pids+=("$p")
    done < <(pgrep -f "python3.*antigravity-orb/orbd\.py" 2>/dev/null || true)
    printf '%s\n' "${pids[@]}" | sort -u
}

qs_pids() {
    pgrep -f "(qs|quickshell) -p .*/antigravity-orb/quickshell" 2>/dev/null || true
}

is_running() {
    [ -n "$(daemon_pids)" ] || [ -n "$(qs_pids)" ]
}

stop_all() {
    # 1. Sacar la Isla Dinámica del modo IA y ocultar cualquier tarjeta
    qs ipc -p "$MACOS_QS" call island aiDisconnect >/dev/null 2>&1 || true

    # 2. Cerrar cualquier bolita standalone si quedara alguna
    local q
    for q in $(qs_pids); do
        kill "$q" 2>/dev/null || true
    done

    # 3. Cierre limpio del daemon (cuelga voz y mata su agy hijo)
    if [ -S "$SOCK" ]; then
        timeout 2 "$DIR/orbctl" quit >/dev/null 2>&1 || true
    fi

    local d
    for _ in $(seq 1 15); do
        [ -z "$(daemon_pids)" ] && [ -z "$(qs_pids)" ] && break
        sleep 0.1
    done

    for d in $(daemon_pids); do
        pkill -KILL -P "$d" 2>/dev/null || true
        kill -KILL "$d" 2>/dev/null || true
    done
    for q in $(qs_pids); do
        kill -KILL "$q" 2>/dev/null || true
    done

    rm -f "$PIDFILE" "$SOCK"
}

start_all() {
    rm -f "$SOCK"
    setsid nohup python3 "$DIR/orbd.py" >"$DIR/orbd.log" 2>&1 </dev/null 9>&- &
    setsid nohup "$DIR/tools/orb-agent" warm >/dev/null 2>&1 </dev/null 9>&- &
    for _ in $(seq 1 50); do
        [ -S "$SOCK" ] && break
        sleep 0.1
    done
    # Activar modo IA en la Isla Dinámica y empezar a escuchar DE UNA
    qs ipc -p "$MACOS_QS" call island aiConnect >/dev/null 2>&1 || true
    "$DIR/orbctl" start >/dev/null 2>&1 || true
}

if is_running; then
    stop_all
else
    start_all
fi
