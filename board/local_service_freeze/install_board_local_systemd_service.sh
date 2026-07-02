#!/bin/sh
# Install native systemd autostart for the board local demo service.

set -eu

BASE=/root/project/preView_board_local_demo_freeze
UNIT=/etc/systemd/system/board-local-demo.service
CLIENT_UNIT=/etc/systemd/system/board-local-client.service
LEGACY_INIT=/etc/init.d/S95board-local-demo
ENV_FILE="$BASE/board-local-demo.env"

echo "===== install board local demo systemd service ====="

if [ ! -d "$BASE" ]; then
    echo "ERROR: missing base directory: $BASE"
    exit 1
fi

if [ ! -f "$BASE/p12_3_board_local_server_qr.py" ]; then
    echo "ERROR: missing server script: $BASE/p12_3_board_local_server_qr.py"
    exit 1
fi

if [ ! -f "$BASE/run_board_local_client.sh" ]; then
    echo "ERROR: missing Qt client runner: $BASE/run_board_local_client.sh"
    exit 1
fi

if ! command -v systemctl >/dev/null 2>&1; then
    echo "ERROR: systemctl not found; use install_board_local_autostart.sh instead"
    exit 1
fi

mkdir -p "$BASE/logs" "$BASE/uploads" "$BASE/generated"

cat > "$ENV_FILE" <<EOF
P12_3_PUBLIC_BASE_URL=${P12_3_PUBLIC_BASE_URL:-http://192.168.1.24:8080}
P12_3_FSWEBCAM_BIN=${P12_3_FSWEBCAM_BIN:-/root/project/preView_board_local_demo_freeze/fswebcam_newpng}
P12_3_PRINT_DEVICE=${P12_3_PRINT_DEVICE:-/dev/usb/lp0}
P12_3_PRINT_LABEL_W_MM=${P12_3_PRINT_LABEL_W_MM:-50}
P12_3_PRINT_LABEL_H_MM=${P12_3_PRINT_LABEL_H_MM:-30}
P12_3_PRINT_GAP_MM=${P12_3_PRINT_GAP_MM:-2}
P17_LAPTOP_BASE_URL=${P17_LAPTOP_BASE_URL:-http://192.168.1.16:18080}
P17_SYNC_REQUIRED=${P17_SYNC_REQUIRED:-1}
P17_SYNC_TIMEOUT=${P17_SYNC_TIMEOUT:-10}
EOF

if [ -f "$UNIT" ]; then
    cp -a "$UNIT" "$BASE/logs/board-local-demo.service.before_$(date +%Y%m%d_%H%M%S)"
fi
if [ -f "$CLIENT_UNIT" ]; then
    cp -a "$CLIENT_UNIT" "$BASE/logs/board-local-client.service.before_$(date +%Y%m%d_%H%M%S)"
fi

cat > "$UNIT" <<'EOF'
[Unit]
Description=Board local demo HTTP service
After=network.target

[Service]
Type=simple
WorkingDirectory=/root/project/preView_board_local_demo_freeze
EnvironmentFile=-/root/project/preView_board_local_demo_freeze/board-local-demo.env
ExecStartPre=/bin/sh -c 'mkdir -p /root/project/preView_board_local_demo_freeze/logs /root/project/preView_board_local_demo_freeze/uploads /root/project/preView_board_local_demo_freeze/generated'
ExecStartPre=/bin/sh -c 'cd /root/project/preView_board_local_demo_freeze && if [ -f ./sync_board_time.sh ]; then sh ./sync_board_time.sh --best-effort; fi'
ExecStartPre=/bin/sh -c 'cd /root/project/preView_board_local_demo_freeze && if [ -f ./ensure_fswebcam_wrapper.sh ]; then sh ./ensure_fswebcam_wrapper.sh; fi'
ExecStart=/bin/sh -c 'echo $$$$ > /root/project/preView_board_local_demo_freeze/service.pid; exec python3 /root/project/preView_board_local_demo_freeze/p12_3_board_local_server_qr.py'
Restart=always
RestartSec=3
TimeoutStopSec=10
StandardOutput=append:/root/project/preView_board_local_demo_freeze/logs/service_stdout.log
StandardError=append:/root/project/preView_board_local_demo_freeze/logs/service_stderr.log

[Install]
WantedBy=multi-user.target
EOF

chmod 644 "$UNIT"

cat > "$CLIENT_UNIT" <<'EOF'
[Unit]
Description=Board local Qt capture client
After=board-local-demo.service
Requires=board-local-demo.service

[Service]
Type=simple
WorkingDirectory=/root/project/preView_board_local_demo_freeze
ExecStartPre=/bin/sh -c 'for i in 1 2 3 4 5 6 7 8 9 10; do if command -v curl >/dev/null 2>&1 && curl -sS --max-time 2 http://127.0.0.1:8080/status >/dev/null 2>&1; then exit 0; fi; if command -v wget >/dev/null 2>&1 && wget -q -T 2 -O /dev/null http://127.0.0.1:8080/status >/dev/null 2>&1; then exit 0; fi; sleep 2; done; exit 1'
ExecStart=/root/project/preView_board_local_demo_freeze/run_board_local_client.sh
Restart=always
RestartSec=3
TimeoutStopSec=10
StandardOutput=append:/root/project/preView_board_local_demo_freeze/logs/client_stdout.log
StandardError=append:/root/project/preView_board_local_demo_freeze/logs/client_stderr.log

[Install]
WantedBy=multi-user.target
EOF

chmod 644 "$CLIENT_UNIT"

systemctl daemon-reload
systemctl enable board-local-demo.service
systemctl enable board-local-client.service

if [ -f "$LEGACY_INIT" ]; then
    cp -a "$LEGACY_INIT" "$BASE/logs/S95board-local-demo.before_systemd_$(date +%Y%m%d_%H%M%S)"
    chmod 644 /etc/init.d/S95board-local-demo
    echo "Disabled executable bit on legacy $LEGACY_INIT to avoid duplicate boot starts."
fi

systemctl restart board-local-demo.service
systemctl restart board-local-client.service

echo "Installed $UNIT"
echo "Installed $CLIENT_UNIT"
echo "Environment file: $ENV_FILE"
echo "Check with:"
echo "  systemctl status board-local-demo.service --no-pager"
echo "  systemctl status board-local-client.service --no-pager"
echo "  sh $BASE/status_board_local_service.sh"
echo "  sh $BASE/cold_start_check.sh"
echo "===== systemd service install complete ====="
