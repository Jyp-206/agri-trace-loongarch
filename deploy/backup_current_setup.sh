#!/usr/bin/env bash
set -eu

ROOT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
BACKUP_DIR="$ROOT_DIR/_backups/pre_vps_migration"
BOARD_IP="${BOARD_IP:-192.168.1.24}"

echo "=== 备份当前可用方案 ==="
echo "板端 IP: $BOARD_IP"
echo "备份目录: $BACKUP_DIR"

mkdir -p "$BACKUP_DIR/board" "$BACKUP_DIR/laptop"

echo "[1/4] 备份笔记本 P17 配置..."
cp -f "$ROOT_DIR/07_laptop_traceability_service/p17_local_config.cmd" "$BACKUP_DIR/laptop/" 2>/dev/null || true
cp -f "$ROOT_DIR/07_laptop_traceability_service/p17_local_config.example.sh" "$BACKUP_DIR/laptop/" 2>/dev/null || true

echo "[2/4] 备份板端环境配置..."
scp "root@${BOARD_IP}:/root/project/preView_board_local_demo_freeze/board-local-demo.env" "$BACKUP_DIR/board/" 2>/dev/null || echo "  WARN: 无法获取板端 env 文件"

echo "[3/4] 备份板端 systemd 服务文件..."
ssh "root@${BOARD_IP}" "cat /etc/systemd/system/board-local-demo.service" > "$BACKUP_DIR/board/board-local-demo.service" 2>/dev/null || true
ssh "root@${BOARD_IP}" "cat /etc/systemd/system/board-local-client.service" > "$BACKUP_DIR/board/board-local-client.service" 2>/dev/null || true

echo "[4/4] 生成回退文档..."
cat > "$BACKUP_DIR/ROLLBACK.md" << 'EOF'
# 回退到笔记本方案

如果板端全本地化出问题，按以下步骤恢复：

## 1. 停止板端新服务

```bash
ssh root@BOARD_IP "systemctl stop board-p17-traceability board-ssh-tunnel 2>/dev/null; systemctl disable board-p17-traceability board-ssh-tunnel 2>/dev/null"
```

## 2. 恢复板端 env 指向笔记本

```bash
ssh root@BOARD_IP "sed -i 's|P17_LAPTOP_BASE_URL=.*|P17_LAPTOP_BASE_URL=http://192.168.1.16:18080|' /root/project/preView_board_local_demo_freeze/board-local-demo.env"
ssh root@BOARD_IP "systemctl restart board-local-demo.service board-local-client.service"
```

## 3. 笔记本重新启动 P17 + ngrok

```bat
cd /d "D:\竞赛\本地化系统\07_laptop_traceability_service"
start_p17_laptop_server.bat https://YOUR-NGROK-URL
```

## 4. 验证

- 笔记本: http://127.0.0.1:18080/api/status
- 公网: https://YOUR-NGROK-URL/api/status
- 板端: ./cold_start_check.sh
EOF

echo ""
echo "=== 备份完成 ==="
echo "备份位置: $BACKUP_DIR"
echo "回退指南: $BACKUP_DIR/ROLLBACK.md"
