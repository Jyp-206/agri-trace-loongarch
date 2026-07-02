#!/bin/sh
# Run isolated demo Qt client on linuxfb manually.

set -eu

BASE=/root/project/preView_board_local_demo_freeze
LOG_DIR="$BASE/logs"
CLIENT_LOG="$LOG_DIR/client_stdout.log"

mkdir -p "$LOG_DIR"
cd "$BASE"

echo "===== run board local Qt client ====="
echo "BASE=$BASE"

if [ ! -x ./preView ]; then
    echo "ERROR: missing or non-executable ./preView"
    exit 1
fi

if [ ! -f ./client_config.ini ]; then
    echo "ERROR: missing ./client_config.ini"
    exit 1
fi

echo "client_config.ini:"
sed -n '1,20p' ./client_config.ini

if [ -f ./ensure_qt_runtime_libs.sh ]; then
    sh ./ensure_qt_runtime_libs.sh
fi

export LD_LIBRARY_PATH="$BASE/qtlibfix${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export QT_QPA_PLATFORM=linuxfb
export QT_QPA_FB_DRM=1
export QT_QPA_FB_TSLIB=1

echo "LD_LIBRARY_PATH=$LD_LIBRARY_PATH"
echo "Starting ./preView. Press Ctrl+C to stop Qt client."
./preView 2>&1 | tee -a "$CLIENT_LOG"
