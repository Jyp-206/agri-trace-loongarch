#!/bin/sh
# Stop only the service process recorded in service.pid.

set -eu

BASE=/root/project/preView_board_local_demo_freeze
PID_FILE="$BASE/service.pid"

is_service_pid() {
    pid="$1"
    [ -n "$pid" ] || return 1
    [ -r "/proc/$pid/cmdline" ] || return 1
    tr '\000' ' ' < "/proc/$pid/cmdline" 2>/dev/null | grep -q 'p12_3_board_local_server_qr.py'
}

echo "===== stop board local service ====="

if [ ! -f "$PID_FILE" ]; then
    echo "No service.pid found. Nothing stopped."
    exit 0
fi

PID=$(cat "$PID_FILE" 2>/dev/null || true)
if [ -z "$PID" ]; then
    echo "Empty pid file. Removing stale file."
    rm -f "$PID_FILE"
    exit 0
fi

if is_service_pid "$PID"; then
    echo "Stopping pid=$PID"
    kill "$PID" 2>/dev/null || true
    sleep 1
    if is_service_pid "$PID"; then
        echo "Process still alive; sending SIGKILL to pid=$PID recorded in service.pid"
        kill -9 "$PID" 2>/dev/null || true
    fi
elif kill -0 "$PID" 2>/dev/null; then
    echo "PID file points to a different live process pid=$PID; not killing it"
else
    echo "Process pid=$PID is not running"
fi

rm -f "$PID_FILE"
echo "Service stopped or stale pid cleared."
