#!/bin/sh
# Start P12_4 board local HTTP service manually.

set -eu

BASE=/root/project/preView_board_local_demo_freeze
SERVER="$BASE/p12_3_board_local_server_qr.py"
PID_FILE="$BASE/service.pid"
LOG_DIR="$BASE/logs"
STDOUT_LOG="$LOG_DIR/service_stdout.log"
PUBLIC_BASE_URL="${P12_3_PUBLIC_BASE_URL:-http://192.168.1.24:8080}"
P17_LAPTOP_BASE_URL="${P17_LAPTOP_BASE_URL:-}"
P17_SYNC_REQUIRED="${P17_SYNC_REQUIRED:-0}"
P17_UPLOAD_TOKEN="${P17_UPLOAD_TOKEN:-}"
P17_SYNC_TIMEOUT="${P17_SYNC_TIMEOUT:-10}"
DEFAULT_FSWEBCAM_BIN=fswebcam
if [ -x "$BASE/fswebcam_newpng" ]; then
    DEFAULT_FSWEBCAM_BIN="$BASE/fswebcam_newpng"
fi
FSWEBCAM_BIN="${P12_3_FSWEBCAM_BIN:-$DEFAULT_FSWEBCAM_BIN}"
PRINT_DEVICE="${P12_3_PRINT_DEVICE:-/dev/usb/lp0}"
PRINT_LABEL_W_MM="${P12_3_PRINT_LABEL_W_MM:-50}"
PRINT_LABEL_H_MM="${P12_3_PRINT_LABEL_H_MM:-30}"
PRINT_GAP_MM="${P12_3_PRINT_GAP_MM:-2}"

mkdir -p "$LOG_DIR" "$BASE/uploads" "$BASE/generated"
cd "$BASE"

if [ -f "$BASE/sync_board_time.sh" ]; then
    sh "$BASE/sync_board_time.sh" --best-effort || true
fi

is_service_pid() {
    pid="$1"
    [ -n "$pid" ] || return 1
    [ -r "/proc/$pid/cmdline" ] || return 1
    tr '\000' ' ' < "/proc/$pid/cmdline" 2>/dev/null | grep -q 'p12_3_board_local_server_qr.py'
}

find_service_pids() {
    for proc_dir in /proc/[0-9]*; do
        pid="${proc_dir#/proc/}"
        [ "$pid" != "$$" ] || continue
        cmdline=$(tr '\000' ' ' < "$proc_dir/cmdline" 2>/dev/null || true)
        case "$cmdline" in
            *p12_3_board_local_server_qr.py*)
                printf '%s\n' "$pid"
                ;;
        esac
    done
}

sync_required_json_value() {
    case "$P17_SYNC_REQUIRED" in
        1|true|TRUE|yes|YES|on|ON)
            printf 'true'
            ;;
        *)
            printf 'false'
            ;;
    esac
}

running_service_matches_requested_config() {
    status_json=""
    if command -v curl >/dev/null 2>&1; then
        status_json=$(curl -sS --max-time 3 http://127.0.0.1:8080/status 2>/dev/null || true)
    elif command -v wget >/dev/null 2>&1; then
        status_json=$(wget -q -T 3 -O - http://127.0.0.1:8080/status 2>/dev/null || true)
    fi
    [ -n "$status_json" ] || return 1
    printf '%s' "$status_json" | grep -Fq "\"p17_laptop_base_url\": \"$P17_LAPTOP_BASE_URL\"" || return 1
    printf '%s' "$status_json" | grep -Fq "\"p17_sync_required\": $(sync_required_json_value)" || return 1
    return 0
}

stop_recorded_service_pid() {
    pid="$1"
    echo "Stopping existing service pid=$pid before restart"
    kill "$pid" 2>/dev/null || true
    sleep 1
    if is_service_pid "$pid"; then
        echo "Existing service still alive; sending SIGKILL to pid=$pid"
        kill -9 "$pid" 2>/dev/null || true
        sleep 1
    fi
    rm -f "$PID_FILE"
}

stop_all_detected_service_pids() {
    found_any=0
    for pid in $(find_service_pids); do
        found_any=1
        stop_recorded_service_pid "$pid"
    done
    [ "$found_any" -eq 1 ] || return 1
    rm -f "$PID_FILE"
    return 0
}

port_8080_listening() {
    if command -v ss >/dev/null 2>&1; then
        ss -ltn 2>/dev/null | grep -Eq '(:|\.)8080[[:space:]]'
        return $?
    fi
    if command -v netstat >/dev/null 2>&1; then
        netstat -ltn 2>/dev/null | grep -Eq '(:|\.)8080[[:space:]]'
        return $?
    fi
    return 2
}

echo "===== start board local service ====="
echo "BASE=$BASE"
echo "PUBLIC_BASE_URL=$PUBLIC_BASE_URL"
echo "P17_LAPTOP_BASE_URL=$P17_LAPTOP_BASE_URL"
echo "P17_SYNC_REQUIRED=$P17_SYNC_REQUIRED"
echo "FSWEBCAM_BIN=$FSWEBCAM_BIN"
echo "PRINT_DEVICE=$PRINT_DEVICE"
echo "PRINT_LABEL=${PRINT_LABEL_W_MM}x${PRINT_LABEL_H_MM}mm GAP=${PRINT_GAP_MM}mm"

if [ ! -f "$SERVER" ]; then
    echo "ERROR: missing server script: $SERVER"
    exit 1
fi

if [ -f "$PID_FILE" ]; then
    OLD_PID=$(cat "$PID_FILE" 2>/dev/null || true)
    if is_service_pid "$OLD_PID"; then
        if running_service_matches_requested_config; then
            echo "Service already running with requested config pid=$OLD_PID"
            exit 0
        fi
        echo "Service already running with pid=$OLD_PID but config differs from requested startup"
        stop_recorded_service_pid "$OLD_PID"
    else
        if [ -n "$OLD_PID" ] && kill -0 "$OLD_PID" 2>/dev/null; then
            echo "PID file points to a different live process pid=$OLD_PID; removing stale pid file"
        else
            echo "Removing stale pid file"
        fi
        rm -f "$PID_FILE"
    fi
fi

if port_8080_listening; then
    SERVICE_PIDS=$(find_service_pids | tr '\n' ' ')
    if [ -n "$SERVICE_PIDS" ]; then
        if running_service_matches_requested_config; then
            set -- $SERVICE_PIDS
            echo "$1" > "$PID_FILE"
            echo "Service already listening on 8080 with requested config pid=$1"
            exit 0
        fi
        echo "Port 8080 is held by service pid(s): $SERVICE_PIDS; restarting with requested config"
        stop_all_detected_service_pids || true
        sleep 1
        if port_8080_listening; then
            echo "ERROR: port 8080 is still in use after stopping detected service pid(s)."
            exit 1
        fi
    else
        echo "ERROR: port 8080 is already in use by an unknown process. Not killing unknown process."
        exit 1
    fi
else
    PORT_CHECK_RC=$?
    if [ "$PORT_CHECK_RC" -eq 2 ]; then
        echo "WARN: no ss/netstat found; cannot pre-check port 8080"
    fi
fi

if ! command -v python3 >/dev/null 2>&1; then
    echo "ERROR: python3 not found"
    exit 1
fi

: > "$STDOUT_LOG"
if command -v nohup >/dev/null 2>&1; then
    P12_3_PUBLIC_BASE_URL="$PUBLIC_BASE_URL" \
    P17_LAPTOP_BASE_URL="$P17_LAPTOP_BASE_URL" \
    P17_SYNC_REQUIRED="$P17_SYNC_REQUIRED" \
    P17_UPLOAD_TOKEN="$P17_UPLOAD_TOKEN" \
    P17_SYNC_TIMEOUT="$P17_SYNC_TIMEOUT" \
    P12_3_FSWEBCAM_BIN="$FSWEBCAM_BIN" \
    P12_3_PRINT_DEVICE="$PRINT_DEVICE" \
    P12_3_PRINT_LABEL_W_MM="$PRINT_LABEL_W_MM" \
    P12_3_PRINT_LABEL_H_MM="$PRINT_LABEL_H_MM" \
    P12_3_PRINT_GAP_MM="$PRINT_GAP_MM" \
    nohup python3 "$SERVER" > "$STDOUT_LOG" 2>&1 < /dev/null &
else
    P12_3_PUBLIC_BASE_URL="$PUBLIC_BASE_URL" \
    P17_LAPTOP_BASE_URL="$P17_LAPTOP_BASE_URL" \
    P17_SYNC_REQUIRED="$P17_SYNC_REQUIRED" \
    P17_UPLOAD_TOKEN="$P17_UPLOAD_TOKEN" \
    P17_SYNC_TIMEOUT="$P17_SYNC_TIMEOUT" \
    P12_3_FSWEBCAM_BIN="$FSWEBCAM_BIN" \
    P12_3_PRINT_DEVICE="$PRINT_DEVICE" \
    P12_3_PRINT_LABEL_W_MM="$PRINT_LABEL_W_MM" \
    P12_3_PRINT_LABEL_H_MM="$PRINT_LABEL_H_MM" \
    P12_3_PRINT_GAP_MM="$PRINT_GAP_MM" \
    python3 "$SERVER" > "$STDOUT_LOG" 2>&1 < /dev/null &
fi
PID=$!
echo "$PID" > "$PID_FILE"
sleep 1

if ! kill -0 "$PID" 2>/dev/null; then
    echo "ERROR: service exited early. See $STDOUT_LOG"
    rm -f "$PID_FILE"
    exit 1
fi

echo "Service started pid=$PID"
echo "stdout log=$STDOUT_LOG"
echo "Use ./status_board_local_service.sh to check snapshot and records."
