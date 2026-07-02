#!/bin/sh
# Best-effort board clock calibration for records and QR view timestamps.

set -u

BEST_EFFORT=0
if [ "${1:-}" = "--best-effort" ]; then
    BEST_EFFORT=1
    shift
fi

BASE=/root/project/preView_board_local_demo_freeze
LOG_DIR="$BASE/logs"
LOG_FILE="$LOG_DIR/time_sync.log"
MIN_VALID_YEAR="${P12_3_MIN_VALID_YEAR:-2025}"
TIMEZONE="${P12_3_TIMEZONE:-Asia/Shanghai}"
NTP_SERVERS="${P12_3_NTP_SERVERS:-ntp.ntsc.ac.cn pool.ntp.org}"

mkdir -p "$LOG_DIR"

log() {
    line="$(date '+%Y-%m-%d %H:%M:%S' 2>/dev/null) $*"
    printf '%s\n' "$line" | tee -a "$LOG_FILE"
}

current_year() {
    date '+%Y' 2>/dev/null || printf '0'
}

time_is_valid() {
    year="$(current_year)"
    case "$year" in
        ''|*[!0-9]*) return 1 ;;
    esac
    [ "$year" -ge "$MIN_VALID_YEAR" ]
}

write_hwclock() {
    if command -v hwclock >/dev/null 2>&1; then
        hwclock -w >> "$LOG_FILE" 2>&1 || log "WARN: hwclock -w failed"
    fi
}

finish() {
    if time_is_valid; then
        log "TIME_SYNC=PASS now=$(date '+%Y-%m-%d %H:%M:%S %Z' 2>/dev/null)"
        write_hwclock
        exit 0
    fi
    log "TIME_SYNC=STALE now=$(date '+%Y-%m-%d %H:%M:%S %Z' 2>/dev/null) min_year=$MIN_VALID_YEAR"
    if [ "$BEST_EFFORT" -eq 1 ]; then
        exit 0
    fi
    exit 2
}

log "===== sync board time ====="
log "MIN_VALID_YEAR=$MIN_VALID_YEAR TIMEZONE=$TIMEZONE NTP_SERVERS=$NTP_SERVERS BEST_EFFORT=$BEST_EFFORT"

if [ "$#" -gt 0 ]; then
    manual_time="$*"
    log "Trying manual date -s: $manual_time"
    if date -s "$manual_time" >> "$LOG_FILE" 2>&1; then
        finish
    fi
    log "WARN: manual date -s failed"
fi

if [ -n "${P12_3_TIME_EPOCH:-}" ]; then
    log "Trying epoch date -s: $P12_3_TIME_EPOCH"
    if date -u -s "@$P12_3_TIME_EPOCH" >> "$LOG_FILE" 2>&1; then
        finish
    fi
    log "WARN: epoch date -s failed"
fi

if time_is_valid; then
    finish
fi

if command -v timedatectl >/dev/null 2>&1; then
    log "Trying timedatectl timezone/ntp"
    timedatectl set-timezone "$TIMEZONE" >> "$LOG_FILE" 2>&1 || true
    timedatectl set-ntp true >> "$LOG_FILE" 2>&1 || true
    if command -v systemctl >/dev/null 2>&1; then
        systemctl restart systemd-timesyncd.service >> "$LOG_FILE" 2>&1 || true
    fi
    sleep 5
    time_is_valid && finish
fi

if command -v ntpd >/dev/null 2>&1; then
    for server in $NTP_SERVERS; do
        log "Trying ntpd -q -p $server"
        ntpd -q -p "$server" >> "$LOG_FILE" 2>&1 && finish
    done
fi

if command -v ntpdate >/dev/null 2>&1; then
    for server in $NTP_SERVERS; do
        log "Trying ntpdate $server"
        ntpdate "$server" >> "$LOG_FILE" 2>&1 && finish
    done
fi

finish
