#!/usr/bin/env bash
set -eu

# Deploy the setup wizard to the board
BOARD_IP="${BOARD_IP:-192.168.1.24}"
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

echo "=== 部署配置向导到板端 ==="
echo "板端: root@$BOARD_IP"

scp "$SCRIPT_DIR/setup_wizard.py" "root@${BOARD_IP}:/root/project/zhuisu_fuwu/setup_wizard.py"
scp "$SCRIPT_DIR/board-setup-wizard.service" "root@${BOARD_IP}:/etc/systemd/system/"

ssh "root@${BOARD_IP}" "systemctl daemon-reload && systemctl enable board-setup-wizard.service"
echo "  配置向导已部署并启用"
echo ""
echo "使用说明："
echo "  - 设备首次启动时（无 /etc/p17/setup.complete），向导自动启动在 8888 端口"
echo "  - 配置完成后向导自动停止，溯源服务和隧道服务启动"
echo "  - 恢复出厂：rm /etc/p17/setup.complete && systemctl restart board-setup-wizard"
