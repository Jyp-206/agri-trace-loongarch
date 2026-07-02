#!/bin/sh
# Tunnel watchdog: restart SSH reverse tunnel only when the VPS reverse port
# cannot reach local traceability service. Public HTTPS can fail in nginx/CDN without the SSH
# tunnel being broken, so do not use the public URL as the restart signal.

LOCAL_URL="http://127.0.0.1:18080"
VPS_USER="${P17_TUNNEL_USER:-tunnel}"
VPS_HOST="${P17_TUNNEL_HOST:-<YOUR_VPS_IP>}"
VPS_KEY="${P17_TUNNEL_KEY:-/root/.ssh/vps_tunnel_key}"
VPS_URL="${P17_TUNNEL_CHECK_URL:-http://127.0.0.1:18080/api/status}"
CHECK_INTERVAL=15
FAIL_THRESHOLD=4

fail_count=0

while true; do
    sleep "$CHECK_INTERVAL"

    local_ok=$(curl -sf -m 3 "$LOCAL_URL/api/status" >/dev/null 2>&1 && echo 1 || echo 0)
    if [ "$local_ok" = "0" ]; then
        fail_count=0
        continue
    fi

    vps_ok=$(ssh -i "$VPS_KEY" \
        -o BatchMode=yes \
        -o StrictHostKeyChecking=accept-new \
        -o ConnectTimeout=8 \
        -o ServerAliveInterval=5 \
        -o ServerAliveCountMax=2 \
        "$VPS_USER@$VPS_HOST" \
        "curl -sf -m 5 '$VPS_URL' >/dev/null" >/dev/null 2>&1 && echo 1 || echo 0)
    if [ "$vps_ok" = "1" ]; then
        fail_count=0
    else
        fail_count=$((fail_count + 1))
        if [ "$fail_count" -ge "$FAIL_THRESHOLD" ]; then
            logger -t tunnel-watchdog "VPS reverse tunnel check failed ($fail_count checks), restarting tunnel"
            systemctl restart board-ssh-tunnel.service
            fail_count=0
            sleep 30
        fi
    fi
done
