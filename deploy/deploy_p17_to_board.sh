#!/usr/bin/env bash
set -eu

ROOT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
P17_SRC="$ROOT_DIR/07_laptop_traceability_service/laptop_traceability"
BOARD_IP="${BOARD_IP:-192.168.1.24}"
VPS_IP="${VPS_IP:-}"
VPS_DOMAIN="${VPS_DOMAIN:-}"

usage() {
  cat <<'USAGE'
用法: ./deploy_p17_to_board.sh [--apply] [--setup-keys] [--skip-vps-check]

环境变量:
  BOARD_IP      板端 IP (默认 192.168.1.24)
  VPS_IP        VPS 公网 IP (必填)
  VPS_DOMAIN    VPS 域名 (必填)

示例:
  BOARD_IP=192.168.1.24 VPS_IP=1.2.3.4 VPS_DOMAIN=trace.example.com ./deploy_p17_to_board.sh --apply
USAGE
}

APPLY=0
SETUP_KEYS=0
SKIP_VPS=0

while [ "$#" -gt 0 ]; do
  case "$1" in
    --apply) APPLY=1 ;;
    --setup-keys) SETUP_KEYS=1 ;;
    --skip-vps-check) SKIP_VPS=1 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "未知参数: $1"; usage; exit 2 ;;
  esac
  shift
done

if [ -z "$VPS_IP" ] || [ -z "$VPS_DOMAIN" ]; then
  echo "错误: 必须设置 VPS_IP 和 VPS_DOMAIN 环境变量"
  usage
  exit 1
fi

run() {
  if [ "$APPLY" -eq 1 ]; then
    "$@"
  else
    printf '+ %s\n' "$*"
  fi
}

echo "=== P17 板端全本地化部署 ==="
echo "模式: $([ $APPLY -eq 1 ] && echo '执行' || echo '预览 (加 --apply 执行)')"
echo "板端: root@$BOARD_IP"
echo "VPS:  $VPS_IP ($VPS_DOMAIN)"
echo ""

echo "[1/7] 检查板端 SSH 连通性..."
if [ "$APPLY" -eq 1 ]; then
  ssh -o ConnectTimeout=5 "root@${BOARD_IP}" "echo ok" >/dev/null 2>&1 || { echo "FAIL: 无法连接板端"; exit 1; }
  echo "  OK"
fi

echo "[2/7] 部署 P17 代码到板端..."
run ssh "root@${BOARD_IP}" "mkdir -p /root/project/p17_laptop_traceability/laptop_traceability/data"
if [ "$APPLY" -eq 1 ]; then
  if command -v rsync >/dev/null 2>&1; then
    rsync -az --delete "$P17_SRC/" "root@${BOARD_IP}:/root/project/p17_laptop_traceability/laptop_traceability/"
  else
    scp -r "$P17_SRC"/. "root@${BOARD_IP}:/root/project/p17_laptop_traceability/laptop_traceability/"
  fi
  echo "  代码已同步"
else
  echo "+ rsync -az $P17_SRC/ root@${BOARD_IP}:/root/project/p17_laptop_traceability/laptop_traceability/"
fi

echo "[3/7] 创建 QR 生成器符号链接..."
run ssh "root@${BOARD_IP}" "ln -sf /root/project/preView_board_local_demo_freeze/p12_3_board_local_server_qr.py /root/project/p17_laptop_traceability/laptop_traceability/qr_generator.py"

echo "[4/7] 部署环境配置和 systemd 服务..."
if [ "$APPLY" -eq 1 ]; then
  sed "s|YOUR_DOMAIN_HERE|${VPS_DOMAIN}|g" "$SCRIPT_DIR/board-p17.env" | \
    ssh "root@${BOARD_IP}" "cat > /root/project/p17_laptop_traceability/board-p17.env"

  sed "s|VPS_IP_HERE|${VPS_IP}|g" "$SCRIPT_DIR/board-ssh-tunnel.service" | \
    ssh "root@${BOARD_IP}" "cat > /etc/systemd/system/board-ssh-tunnel.service"

  scp "$SCRIPT_DIR/board-p17-traceability.service" "root@${BOARD_IP}:/etc/systemd/system/"
  scp "$SCRIPT_DIR/board-tunnel-watchdog.service" "root@${BOARD_IP}:/etc/systemd/system/"
  scp "$SCRIPT_DIR/board-tunnel-watchdog.sh" "root@${BOARD_IP}:/root/project/p17_laptop_traceability/"
  echo "  配置已部署"
else
  echo "+ scp board-p17.env (替换域名) -> 板端"
  echo "+ scp board-ssh-tunnel.service (替换 VPS IP) -> 板端"
  echo "+ scp board-p17-traceability.service -> 板端"
  echo "+ scp board-tunnel-watchdog.service + .sh -> 板端"
fi

echo "[5/7] 修改 board-local-demo.env 指向本地 P17..."
run ssh "root@${BOARD_IP}" "sed -i 's|P17_LAPTOP_BASE_URL=.*|P17_LAPTOP_BASE_URL=http://127.0.0.1:18080|' /root/project/preView_board_local_demo_freeze/board-local-demo.env"

echo "[6/7] SSH 密钥配置..."
if [ "$SETUP_KEYS" -eq 1 ] && [ "$APPLY" -eq 1 ]; then
  ssh "root@${BOARD_IP}" "[ -f /root/.ssh/vps_tunnel_key ] || ssh-keygen -t ed25519 -f /root/.ssh/vps_tunnel_key -N ''"
  PUBKEY=$(ssh "root@${BOARD_IP}" "cat /root/.ssh/vps_tunnel_key.pub")
  echo "  板端公钥已生成"
  echo ""
  echo "  请将以下公钥添加到 VPS 的 /home/tunnel/.ssh/authorized_keys:"
  echo "  $PUBKEY"
  echo ""
  read -p "  添加完成后按回车继续..." _
else
  echo "  跳过 (首次部署请加 --setup-keys)"
fi

echo "[7/7] 启动服务..."
if [ "$APPLY" -eq 1 ]; then
  ssh "root@${BOARD_IP}" "systemctl daemon-reload && \
    systemctl enable board-p17-traceability.service board-ssh-tunnel.service board-tunnel-watchdog.service && \
    systemctl restart board-p17-traceability.service && \
    sleep 2 && \
    systemctl restart board-ssh-tunnel.service && \
    systemctl restart board-tunnel-watchdog.service && \
    sleep 2 && \
    systemctl restart board-local-demo.service board-local-client.service"
  echo "  所有服务已重启"
else
  echo "+ systemctl enable/restart board-p17-traceability, board-ssh-tunnel, board-tunnel-watchdog, board-local-demo, board-local-client"
fi

echo ""
echo "=== 部署完成 ==="
echo ""
echo "验证步骤:"
echo "  1. ssh root@$BOARD_IP 'curl -s http://127.0.0.1:18080/api/status | python3 -m json.tool'"
echo "  2. curl -s https://$VPS_DOMAIN/api/status"
echo "  3. ssh root@$BOARD_IP '/root/project/preView_board_local_demo_freeze/cold_start_check.sh'"
