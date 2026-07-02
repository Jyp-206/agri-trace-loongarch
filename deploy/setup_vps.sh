#!/usr/bin/env bash
set -eu

# VPS 初始化脚本 - 在阿里云 Ubuntu 22.04 轻量服务器上执行
# 用法: bash setup_vps.sh YOUR_DOMAIN YOUR_EMAIL

DOMAIN="${1:-}"
EMAIL="${2:-}"

if [ -z "$DOMAIN" ] || [ -z "$EMAIL" ]; then
  echo "用法: bash setup_vps.sh <域名> <邮箱>"
  echo "示例: bash setup_vps.sh trace.example.com admin@example.com"
  exit 1
fi

echo "=== VPS 初始化: $DOMAIN ==="

echo "[1/7] 安装 nginx + certbot..."
apt update
apt install -y nginx certbot python3-certbot-nginx

echo "[2/7] 配置 SSH 允许反向隧道..."
if ! grep -q "^GatewayPorts clientspecified" /etc/ssh/sshd_config; then
  cat >> /etc/ssh/sshd_config << 'SSHEOF'

# P17 板端反向隧道配置
GatewayPorts clientspecified
ClientAliveInterval 5
ClientAliveCountMax 3
SSHEOF
  systemctl restart sshd
  echo "  sshd 已重启"
else
  echo "  GatewayPorts 已配置，跳过"
fi

echo "[3/7] 创建 tunnel 用户（仅用于 SSH 隧道）..."
if ! id tunnel &>/dev/null; then
  useradd -m -s /bin/bash tunnel
  mkdir -p /home/tunnel/.ssh
  chmod 700 /home/tunnel/.ssh
  touch /home/tunnel/.ssh/authorized_keys
  chmod 600 /home/tunnel/.ssh/authorized_keys
  chown -R tunnel:tunnel /home/tunnel/.ssh
  echo "  tunnel 用户已创建，请将板端公钥添加到 /home/tunnel/.ssh/authorized_keys"
else
  echo "  tunnel 用户已存在，跳过"
fi

echo "[4/7] 配置 nginx 反向代理 + 502 友好页..."
mkdir -p /usr/share/nginx/html
cat > /usr/share/nginx/html/502.html << 'HTML502'
<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>服务暂时不可用</title><style>
body{font-family:system-ui,sans-serif;display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0;background:#f5f5f5;color:#333}
.box{text-align:center;padding:2em;max-width:400px}
h1{font-size:1.5em;margin-bottom:.5em}p{color:#666;line-height:1.6}
.retry{margin-top:1.5em;padding:.6em 1.5em;background:#1c4733;color:#fff;border:none;border-radius:6px;cursor:pointer;font-size:1em}
</style></head><body><div class="box">
<h1>服务连接中</h1>
<p>设备正在重新建立连接，通常 10-30 秒内恢复。</p>
<p style="font-size:.85em;color:#999">如果持续无法访问，请联系管理员检查设备网络。</p>
<button class="retry" onclick="location.reload()">刷新重试</button>
<script>setTimeout(function(){location.reload()},15000)</script>
</div></body></html>
HTML502

cat > /etc/nginx/sites-available/p17-traceability << NGINXEOF
server {
    listen 80;
    server_name $DOMAIN;

    error_page 502 /502.html;
    location = /502.html {
        root /usr/share/nginx/html;
        internal;
    }

    location / {
        proxy_pass http://127.0.0.1:18080;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 30s;
        proxy_connect_timeout 3s;
        client_max_body_size 20M;
    }
}
NGINXEOF

ln -sf /etc/nginx/sites-available/p17-traceability /etc/nginx/sites-enabled/
rm -f /etc/nginx/sites-enabled/default
nginx -t && systemctl reload nginx

echo "[5/7] 获取 Let's Encrypt 证书..."
certbot --nginx -d "$DOMAIN" --non-interactive --agree-tos -m "$EMAIL"

echo "[6/7] 配置防火墙..."
if command -v ufw &>/dev/null; then
  ufw allow 22/tcp
  ufw allow 80/tcp
  ufw allow 443/tcp
  ufw --force enable
  echo "  ufw 已启用"
fi

echo ""
echo "=== VPS 配置完成 ==="
echo ""
echo "[7/7] 限制 tunnel 用户权限..."
if ! grep -q "^Match User tunnel" /etc/ssh/sshd_config; then
  cat >> /etc/ssh/sshd_config << 'TUNEOF'

Match User tunnel
    AllowTcpForwarding remote
    X11Forwarding no
    AllowAgentForwarding no
    PermitTTY no
    ForceCommand /bin/false
TUNEOF
  systemctl restart sshd
  echo "  tunnel 用户权限已限制"
else
  echo "  tunnel Match 已配置，跳过"
fi

echo ""
echo "=== VPS 配置完成 ==="
echo ""
echo "下一步："
echo "1. 在板端生成 SSH 密钥: ssh-keygen -t ed25519 -f /root/.ssh/vps_tunnel_key -N ''"
echo "2. 将板端公钥添加到 VPS:"
echo "   cat /root/.ssh/vps_tunnel_key.pub | ssh root@VPS_IP 'cat >> /home/tunnel/.ssh/authorized_keys'"
echo "3. 测试隧道: ssh -N -T -i /root/.ssh/vps_tunnel_key -R 127.0.0.1:18080:127.0.0.1:18080 tunnel@VPS_IP"
echo ""
echo "验证: curl https://$DOMAIN/api/status （隧道建立后）"
