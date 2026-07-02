#!/bin/sh
# Remove SysV-style autostart for the board local demo service.

set -eu

INIT=/etc/init.d/S95board-local-demo

echo "===== uninstall board local demo autostart ====="

if [ -f "$INIT" ]; then
    rm -f "$INIT"
    echo "Removed $INIT"
else
    echo "No autostart script found at $INIT"
fi

echo "===== autostart uninstall complete ====="
