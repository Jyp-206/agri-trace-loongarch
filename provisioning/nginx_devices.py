"""Per-device nginx server block generation + reload. Stdlib + nginx/systemctl."""
from __future__ import annotations

import os
import subprocess
import tempfile

NGINX_DEVICES_DIR = "/etc/nginx/p17-devices.d"
PUBLIC_DOMAIN_SUFFIX = "<YOUR_DOMAIN>"
# Wildcard cert *.<YOUR_DOMAIN> issued by acme.sh (dns_ali), installed here.
# Kept separate from certbot's /etc/letsencrypt to avoid collision.
WILDCARD_CERT = "/etc/p17-ssl/wildcard/fullchain.pem"
WILDCARD_KEY = "/etc/p17-ssl/wildcard/privkey.pem"


def aggregator_fallback_port() -> int | None:
    """云端汇聚服务的本地监听端口(模块3 故障转移 backup)。

    由 P17_AGGREGATOR_PORT 环境变量配置; 未配置则返回 None ——
    此时生成的 nginx 配置保持原单上游行为(板端隧道), 不引入兜底, 向后兼容。
    """
    raw = os.environ.get("P17_AGGREGATOR_PORT", "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def device_subdomain(device_id: str) -> str:
    return "device-%s.%s" % (device_id, PUBLIC_DOMAIN_SUFFIX)


def device_public_url(device_id: str) -> str:
    return "https://" + device_subdomain(device_id)


def render_device_server_block(
    device_id: str, assigned_port: int, fallback_port: int | None = None
) -> str:
    """Render the per-device nginx server block.

    板端隧道(assigned_port)为主上游。给定 fallback_port(云端汇聚服务的本地监听端口)
    时, 额外生成一个 upstream, 把云端汇聚服务挂为 backup —— 板端 502/503/超时/连不上
    时 nginx 自动切到云端兜底页(形态甲)。不给 fallback_port 则保持原单上游行为不变。
    """
    host = device_subdomain(device_id)
    if fallback_port is None:
        proxy_target = "http://127.0.0.1:%d" % assigned_port
        upstream_block = ""
        next_upstream = ""
    else:
        upstream_name = "device_%s" % device_id.replace("-", "_")
        proxy_target = "http://%s" % upstream_name
        upstream_block = (
            "upstream %s {\n"
            "    server 127.0.0.1:%d;\n"
            "    server 127.0.0.1:%d backup;\n"
            "}\n"
        ) % (upstream_name, assigned_port, fallback_port)
        # 板端上游故障时自动改派云端 backup; 仅对幂等读路径转移, 最多再试一次。
        next_upstream = (
            "        proxy_next_upstream error timeout http_502 http_503;\n"
            "        proxy_next_upstream_tries 2;\n"
        )
    return (
        "%s"
        "server {\n"
        "    listen 80;\n"
        "    server_name %s;\n"
        "    return 301 https://$host$request_uri;\n"
        "}\n"
        "server {\n"
        "    listen 443 ssl;\n"
        "    server_name %s;\n"
        "    ssl_certificate %s;\n"
        "    ssl_certificate_key %s;\n"
        "    include /etc/letsencrypt/options-ssl-nginx.conf;\n"
        "    error_page 502 /502.html;\n"
        "    location = /502.html { root /usr/share/nginx/html; internal; }\n"
        "    location / {\n"
        "        proxy_pass %s;\n"
        "        proxy_set_header Host $host;\n"
        "        proxy_set_header X-Real-IP $remote_addr;\n"
        "        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;\n"
        "        proxy_set_header X-Forwarded-Proto https;\n"
        "%s"
        "        proxy_read_timeout 30s;\n"
        "        proxy_connect_timeout 3s;\n"
        "        client_max_body_size 20M;\n"
        "    }\n"
        "}\n"
    ) % (upstream_block, host, host, WILDCARD_CERT, WILDCARD_KEY, proxy_target, next_upstream)


def device_conf_path(device_id: str) -> str:
    return os.path.join(NGINX_DEVICES_DIR, "device-%s.conf" % device_id)


def install_device_nginx_config(
    device_id: str, assigned_port: int, fallback_port: int | None = None
) -> str:
    # 未显式传入 fallback_port 时, 回退到环境变量配置(P17_AGGREGATOR_PORT);
    # 二者都缺则不启用兜底, 保持原行为。
    if fallback_port is None:
        fallback_port = aggregator_fallback_port()
    os.makedirs(NGINX_DEVICES_DIR, exist_ok=True)
    path = device_conf_path(device_id)
    content = render_device_server_block(device_id, assigned_port, fallback_port).encode("utf-8")
    fd, tmp = tempfile.mkstemp(prefix=".device-", dir=NGINX_DEVICES_DIR)
    try:
        os.write(fd, content)
        os.fsync(fd)
        os.close(fd)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return path


def remove_device_nginx_config(device_id: str) -> bool:
    path = device_conf_path(device_id)
    if os.path.exists(path):
        os.unlink(path)
        return True
    return False


def nginx_test() -> None:
    subprocess.run(["nginx", "-t"], check=True, capture_output=True, text=True)


def nginx_reload() -> None:
    subprocess.run(["systemctl", "reload", "nginx"], check=True, capture_output=True, text=True)
