#!/bin/sh
# One-key start for the local demo service.

set -eu

BASE=/root/project/preView_board_local_demo_freeze

cd "$BASE"

if [ -f ./board_local_demo.env ]; then
    . ./board_local_demo.env
fi

echo "===== one-key board local demo start ====="

if [ -f ./ensure_fswebcam_wrapper.sh ]; then
    sh ./ensure_fswebcam_wrapper.sh || {
        echo "WARN: fswebcam wrapper setup failed; falling back to default fswebcam path"
    }
fi

P12_3_PUBLIC_BASE_URL="${P12_3_PUBLIC_BASE_URL:-http://192.168.1.24:8080}" \
P17_LAPTOP_BASE_URL="${P17_LAPTOP_BASE_URL:-}" \
P17_SYNC_REQUIRED="${P17_SYNC_REQUIRED:-0}" \
P17_UPLOAD_TOKEN="${P17_UPLOAD_TOKEN:-}" \
P17_SYNC_TIMEOUT="${P17_SYNC_TIMEOUT:-10}" \
P12_3_PRINT_DEVICE="${P12_3_PRINT_DEVICE:-/dev/usb/lp0}" \
sh ./start_board_local_service.sh

sh ./status_board_local_service.sh || true

echo "===== one-key start complete ====="
if [ -n "${P17_LAPTOP_BASE_URL:-}" ]; then
    echo "P17 laptop sync target: $P17_LAPTOP_BASE_URL"
    echo "Printed QR will use the public URL returned by the laptop service."
else
    echo "Open from phone: http://192.168.1.24:8080/view"
fi
echo "Logs: $BASE/logs/service_stdout.log"
