#!/usr/bin/env bash
# Script de control de energía para antigravity-orb (sin sudo: usa logind/systemctl)
# Uso: power.sh <off|reboot|suspend>
set -euo pipefail

ACTION="${1:-}"
case "$ACTION" in
    off|poweroff|shutdown|apagar)
        exec systemctl poweroff
        ;;
    reboot|restart|reiniciar)
        exec systemctl reboot
        ;;
    suspend|sleep|suspender)
        exec systemctl suspend
        ;;
    *)
        echo "Uso: $0 <off|reboot|suspend>" >&2
        exit 1
        ;;
esac
