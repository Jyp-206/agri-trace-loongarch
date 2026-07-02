#!/bin/sh
# Board-side cold-start readiness check for the first-stage demo.

set +e

BASE=/root/project/preView_board_local_demo_freeze
LOG_DIR="$BASE/logs"
STATUS_JSON="$BASE/logs/cold_start_status.json"
CHECK_LOG="$BASE/logs/cold_start_check.log"
CAMERA_DEVICE="${P12_3_CAMERA_DEVICE:-/dev/video0}"
PRINT_DEVICE="${P12_3_PRINT_DEVICE:-/dev/usb/lp0}"
PASS=1

if [ -f "$BASE/board_local_demo.env" ]; then
    . "$BASE/board_local_demo.env"
fi
if [ -f "$BASE/board-local-demo.env" ]; then
    . "$BASE/board-local-demo.env"
fi

P17_LAPTOP_BASE_URL="${P17_LAPTOP_BASE_URL:-http://192.168.1.16:18080}"
P17_SYNC_REQUIRED="${P17_SYNC_REQUIRED:-1}"
P12_3_PRINT_DEVICE="${P12_3_PRINT_DEVICE:-$PRINT_DEVICE}"
CAMERA_DEVICE="${P12_3_CAMERA_DEVICE:-$CAMERA_DEVICE}"
PRINT_DEVICE="$P12_3_PRINT_DEVICE"

mkdir -p "$LOG_DIR"
: > "$CHECK_LOG"

log() {
    printf '%s\n' "$*" | tee -a "$CHECK_LOG"
}

fail() {
    PASS=0
    log "$1"
}

pass() {
    log "$1"
}

check_systemd_unit() {
    unit="$1"
    if ! command -v systemctl >/dev/null 2>&1; then
        fail "SYSTEMD=FAIL_NO_SYSTEMCTL unit=$unit"
        return
    fi
    if systemctl is-enabled "$unit" >/dev/null 2>&1; then
        pass "SYSTEMD_ENABLED=PASS unit=$unit"
    else
        fail "SYSTEMD_ENABLED=FAIL unit=$unit"
    fi
    if systemctl is-active "$unit" >/dev/null 2>&1; then
        pass "SYSTEMD_ACTIVE=PASS unit=$unit"
    else
        fail "SYSTEMD_ACTIVE=FAIL unit=$unit"
    fi
}

http_get() {
    url="$1"
    out="$2"
    if command -v curl >/dev/null 2>&1; then
        curl -sS -f --max-time 5 -o "$out" "$url" >> "$CHECK_LOG" 2>&1
        return $?
    fi
    if command -v wget >/dev/null 2>&1; then
        wget -q -T 5 -O "$out" "$url" >> "$CHECK_LOG" 2>&1
        return $?
    fi
    return 127
}

json_true() {
    key="$1"
    grep -q "\"$key\"[[:space:]]*:[[:space:]]*true" "$STATUS_JSON"
}

log "===== board cold start check ====="
log "BASE=$BASE"
log "EXPECTED_P17_LAPTOP_BASE_URL=$P17_LAPTOP_BASE_URL"
log "EXPECTED_P17_SYNC_REQUIRED=$P17_SYNC_REQUIRED"
log "CAMERA_DEVICE=$CAMERA_DEVICE"
log "PRINT_DEVICE=$PRINT_DEVICE"

check_systemd_unit board-local-demo.service
check_systemd_unit board-local-client.service

if http_get "http://127.0.0.1:8080/status" "$STATUS_JSON"; then
    pass "HTTP_STATUS=PASS url=http://127.0.0.1:8080/status"
    if json_true time_valid; then
        pass "TIME_VALID=PASS"
    else
        fail "TIME_VALID=FAIL"
    fi
    if json_true p17_sync_configured; then
        pass "P17_SYNC_CONFIGURED=PASS"
    else
        fail "P17_SYNC_CONFIGURED=FAIL"
    fi
    if json_true p17_sync_required; then
        pass "P17_SYNC_REQUIRED=PASS"
    else
        fail "P17_SYNC_REQUIRED=FAIL"
    fi
    if grep -q "\"p17_laptop_base_url\"[[:space:]]*:[[:space:]]*\"$P17_LAPTOP_BASE_URL\"" "$STATUS_JSON"; then
        pass "P17_LAPTOP_BASE_URL=PASS value=$P17_LAPTOP_BASE_URL"
    else
        fail "P17_LAPTOP_BASE_URL=FAIL expected=$P17_LAPTOP_BASE_URL"
    fi
else
    fail "HTTP_STATUS=FAIL url=http://127.0.0.1:8080/status"
fi

if [ -e "$CAMERA_DEVICE" ]; then
    pass "CAMERA_DEVICE=PASS path=$CAMERA_DEVICE"
else
    fail "CAMERA_DEVICE=FAIL path=$CAMERA_DEVICE"
fi

if [ -e "$PRINT_DEVICE" ]; then
    pass "PRINT_DEVICE=PASS path=$PRINT_DEVICE"
else
    fail "PRINT_DEVICE=FAIL path=$PRINT_DEVICE"
fi

if [ -x "$BASE/run_board_local_client.sh" ]; then
    pass "QT_RUNNER=PASS path=$BASE/run_board_local_client.sh"
else
    fail "QT_RUNNER=FAIL path=$BASE/run_board_local_client.sh"
fi

if [ -x "$BASE/preView" ]; then
    pass "QT_BINARY=PASS path=$BASE/preView"
else
    fail "QT_BINARY=FAIL path=$BASE/preView"
fi

if [ -f "$BASE/client_config.ini" ]; then
    pass "QT_CONFIG=PASS path=$BASE/client_config.ini"
else
    fail "QT_CONFIG=FAIL path=$BASE/client_config.ini"
fi

log "CHECK_LOG=$CHECK_LOG"
if [ "$PASS" -eq 1 ]; then
    log "COLD_START_STATUS=PASS"
    exit 0
fi

log "COLD_START_STATUS=FAIL"
exit 1
