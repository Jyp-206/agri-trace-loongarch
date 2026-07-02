#!/bin/sh
# Remove native systemd autostart for the board local demo service.

set -eu

BASE=/root/project/preView_board_local_demo_freeze
UNIT=/etc/systemd/system/board-local-demo.service
CLIENT_UNIT=/etc/systemd/system/board-local-client.service

echo "===== uninstall board local demo systemd service ====="

if command -v systemctl >/dev/null 2>&1; then
    systemctl stop board-local-client.service 2>/dev/null || true
    systemctl stop board-local-demo.service 2>/dev/null || true
    systemctl disable board-local-client.service 2>/dev/null || true
    systemctl disable board-local-demo.service 2>/dev/null || true
fi

if [ -f "$CLIENT_UNIT" ]; then
    mkdir -p "$BASE/logs" 2>/dev/null || true
    cp -a "$CLIENT_UNIT" "$BASE/logs/board-local-client.service.removed_$(date +%Y%m%d_%H%M%S)" 2>/dev/null || true
    rm -f "$CLIENT_UNIT"
fi

if [ -f "$UNIT" ]; then
    mkdir -p "$BASE/logs" 2>/dev/null || true
    cp -a "$UNIT" "$BASE/logs/board-local-demo.service.removed_$(date +%Y%m%d_%H%M%S)" 2>/dev/null || true
    rm -f "$UNIT"
fi

if command -v systemctl >/dev/null 2>&1; then
    systemctl daemon-reload
fi

echo "Removed $CLIENT_UNIT"
echo "Removed $UNIT"
echo "===== systemd service uninstall complete ====="
