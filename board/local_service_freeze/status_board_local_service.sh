#!/bin/sh
# Check P12_4 local service pid, port, snapshot, and records.

set +e

BASE=/root/project/preView_board_local_demo_freeze
PID_FILE="$BASE/service.pid"
LOG_DIR="$BASE/logs"
SNAPSHOT_OUT="$LOG_DIR/status_snapshot.jpg"
RECORDS_OUT="$LOG_DIR/status_records.json"
HTTP_STATUS_OUT="$LOG_DIR/status_time.json"
STATUS_LOG="$LOG_DIR/status_check.log"

mkdir -p "$LOG_DIR"
: > "$STATUS_LOG"

log() {
    printf '%s\n' "$*" | tee -a "$STATUS_LOG"
}

is_service_pid() {
    pid="$1"
    [ -n "$pid" ] || return 1
    [ -r "/proc/$pid/cmdline" ] || return 1
    tr '\000' ' ' < "/proc/$pid/cmdline" 2>/dev/null | grep -q 'p12_3_board_local_server_qr.py'
}

hex_prefix() {
    file="$1"
    bytes="$2"
    dd if="$file" bs=1 count="$bytes" 2>/dev/null | od -An -tx1 | tr -d ' \n'
}

http_get() {
    url="$1"
    out="$2"
    if command -v curl >/dev/null 2>&1; then
        curl -sS -f -o "$out" "$url" >> "$STATUS_LOG" 2>&1
        return $?
    fi
    if command -v wget >/dev/null 2>&1; then
        wget -q -O "$out" "$url" >> "$STATUS_LOG" 2>&1
        return $?
    fi
    return 127
}

log "===== board local service status ====="

if [ -f "$PID_FILE" ]; then
    PID=$(cat "$PID_FILE" 2>/dev/null)
    if is_service_pid "$PID"; then
        log "PID_STATUS=RUNNING pid=$PID"
    elif [ -n "$PID" ] && kill -0 "$PID" 2>/dev/null; then
        log "PID_STATUS=STALE_OTHER_PROCESS pid=$PID"
    else
        log "PID_STATUS=STALE_OR_STOPPED pid=$PID"
    fi
else
    log "PID_STATUS=NO_PID_FILE"
fi

if command -v ss >/dev/null 2>&1; then
    if ss -ltn 2>/dev/null | grep -Eq '(:|\.)8080[[:space:]]'; then
        log "PORT_8080=LISTENING"
    else
        log "PORT_8080=NOT_LISTENING"
    fi
elif command -v netstat >/dev/null 2>&1; then
    if netstat -ltn 2>/dev/null | grep -Eq '(:|\.)8080[[:space:]]'; then
        log "PORT_8080=LISTENING"
    else
        log "PORT_8080=NOT_LISTENING"
    fi
else
    log "PORT_8080=UNKNOWN_NO_SS_NETSTAT"
fi

if http_get "http://127.0.0.1:8080/?action=snapshot" "$SNAPSHOT_OUT"; then
    if [ "$(hex_prefix "$SNAPSHOT_OUT" 3)" = "ffd8ff" ]; then
        log "SNAPSHOT=PASS file=$SNAPSHOT_OUT"
    else
        log "SNAPSHOT=FAIL_NOT_JPEG file=$SNAPSHOT_OUT"
    fi
else
    log "SNAPSHOT=FAIL_HTTP"
fi

if http_get "http://127.0.0.1:8080/records?kind=%E5%85%A8%E9%83%A8&limit=5" "$RECORDS_OUT"; then
    if grep -q '"ok"[[:space:]]*:[[:space:]]*true' "$RECORDS_OUT"; then
        log "RECORDS=PASS file=$RECORDS_OUT"
    else
        log "RECORDS=FAIL_NO_OK_TRUE file=$RECORDS_OUT"
    fi
else
    log "RECORDS=FAIL_HTTP"
fi

if http_get "http://127.0.0.1:8080/status" "$HTTP_STATUS_OUT"; then
    if grep -q '"time_valid"[[:space:]]*:[[:space:]]*true' "$HTTP_STATUS_OUT"; then
        log "TIME_STATUS=PASS file=$HTTP_STATUS_OUT"
    elif grep -q '"time_valid"[[:space:]]*:[[:space:]]*false' "$HTTP_STATUS_OUT"; then
        log "TIME_STATUS=STALE file=$HTTP_STATUS_OUT"
    else
        log "TIME_STATUS=UNKNOWN file=$HTTP_STATUS_OUT"
    fi
    if grep -q '"p17_sync_configured"[[:space:]]*:[[:space:]]*true' "$HTTP_STATUS_OUT"; then
        log "P17_SYNC_CONFIGURED=YES"
    else
        log "P17_SYNC_CONFIGURED=NO"
    fi
    if grep -q '"p17_sync_required"[[:space:]]*:[[:space:]]*true' "$HTTP_STATUS_OUT"; then
        log "P17_SYNC_REQUIRED=YES"
    else
        log "P17_SYNC_REQUIRED=NO"
    fi
else
    log "TIME_STATUS=FAIL_HTTP"
fi

log "STATUS_LOG=$STATUS_LOG"
