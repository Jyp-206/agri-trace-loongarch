#!/usr/bin/env bash
set -eu

# Deploy the P17 provisioning system to the VPS.
# Run AFTER the wildcard cert *<YOUR_DOMAIN> exists.
VPS="${VPS:-root@<YOUR_VPS_IP>}"
SRC="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"

echo "=== 部署 provisioning 系统到 VPS ==="

# 1. 创建目录
ssh "$VPS" "mkdir -p /opt/p17-provision /var/lib/p17-provision /etc/nginx/p17-devices.d && chmod 700 /opt/p17-provision /var/lib/p17-provision"

# 2. 同步 Python 代码
for f in db.py provision_core.py authorized_keys.py nginx_devices.py rate_limit.py \
         provision_server.py token_gen.py revoke_token.py revoke_device.py; do
  scp "$SRC/$f" "$VPS:/opt/p17-provision/"
done

# 3. systemd 服务
scp "$SRC/p17-provision.service" "$VPS:/etc/systemd/system/"

# 4. nginx 配置
scp "$SRC/nginx-p17-provision.conf" "$VPS:/etc/nginx/conf.d/p17-provision.conf"
scp "$SRC/nginx-p17-devices-include.conf" "$VPS:/etc/nginx/conf.d/p17-devices.conf"

# 5. 启用服务
ssh "$VPS" "systemctl daemon-reload && systemctl enable --now p17-provision.service && sleep 1 && systemctl is-active p17-provision.service"

# 6. nginx 校验 + reload
ssh "$VPS" "nginx -t && systemctl reload nginx"

echo ""
echo "=== 部署完成 ==="
echo "生成令牌: ssh $VPS 'python3 /opt/p17-provision/token_gen.py --batch demo --count 1 --days 30'"
echo "健康检查: ssh $VPS 'curl -s http://127.0.0.1:19090/api/health'"
