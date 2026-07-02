#!/bin/sh
# Install SysV-style autostart for the board local demo service.

set -eu

BASE=/root/project/preView_board_local_demo_freeze
INIT=/etc/init.d/S95board-local-demo

echo "===== install board local demo autostart ====="

if [ ! -d "$BASE" ]; then
    echo "ERROR: missing base directory: $BASE"
    exit 1
fi

if [ ! -f "$BASE/start_board_local_service.sh" ]; then
    echo "ERROR: missing start script: $BASE/start_board_local_service.sh"
    exit 1
fi

cat > "$INIT" <<'EOF'
#!/bin/sh

BASE=/root/project/preView_board_local_demo_freeze
ENV_FILE="$BASE/board_local_demo.env"
ACTION="${1:-start}"
BOOT_LOG="$BASE/logs/autostart.log"

if [ -f "$ENV_FILE" ]; then
    . "$ENV_FILE"
fi

PUBLIC_BASE_URL="${P12_3_PUBLIC_BASE_URL:-http://192.168.1.24:8080}"
P17_LAPTOP_BASE_URL="${P17_LAPTOP_BASE_URL:-}"
P17_SYNC_REQUIRED="${P17_SYNC_REQUIRED:-0}"
P17_UPLOAD_TOKEN="${P17_UPLOAD_TOKEN:-}"
P17_SYNC_TIMEOUT="${P17_SYNC_TIMEOUT:-10}"
PRINT_DEVICE="${P12_3_PRINT_DEVICE:-/dev/usb/lp0}"

mkdir -p "$BASE/logs" 2>/dev/null || true

log_boot() {
    echo "$(date '+%Y-%m-%d %H:%M:%S' 2>/dev/null) S95board-local-demo action=$ACTION $*" >> "$BOOT_LOG" 2>/dev/null || true
}

log_boot "invoked"

case "$ACTION" in
    start)
        echo "Starting board local demo service"
        cd "$BASE" || exit 1
        if [ -f ./ensure_fswebcam_wrapper.sh ]; then
            sh ./ensure_fswebcam_wrapper.sh || true
        fi
        P12_3_PUBLIC_BASE_URL="$PUBLIC_BASE_URL" \
        P17_LAPTOP_BASE_URL="$P17_LAPTOP_BASE_URL" \
        P17_SYNC_REQUIRED="$P17_SYNC_REQUIRED" \
        P17_UPLOAD_TOKEN="$P17_UPLOAD_TOKEN" \
        P17_SYNC_TIMEOUT="$P17_SYNC_TIMEOUT" \
        P12_3_PRINT_DEVICE="$PRINT_DEVICE" \
        sh ./start_board_local_service.sh
        ;;
    stop)
        echo "Stopping board local demo service"
        cd "$BASE" || exit 0
        sh ./stop_board_local_service.sh
        ;;
    restart)
        "$0" stop
        sleep 1
        "$0" start
        ;;
    status)
        cd "$BASE" || exit 1
        sh ./status_board_local_service.sh
        ;;
    *)
        echo "Usage: $0 {start|stop|restart|status}"
        exit 1
        ;;
esac

rc=$?
log_boot "finished rc=$rc"

exit "$rc"
EOF

chmod 755 "$INIT"

echo "Installed $INIT"
echo "Manual test:"
echo "  $INIT restart"
echo "  $INIT status"
echo "===== autostart install complete ====="
