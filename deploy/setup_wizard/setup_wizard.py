#!/usr/bin/env python3
"""Board Setup Wizard — First-boot configuration service.

Runs on port 8888 (LAN only). When the board has no /etc/p17/setup.complete
sentinel, this service starts instead of the traceability service+tunnel. It presents a web UI
for the manufacturer to configure VPS connection, admin password, etc.

After successful configuration and validation, it:
1. Writes /root/project/zhuisu_fuwu/board-p17.env
2. Generates SSH keypair if not present
3. Tests SSH tunnel connectivity
4. Writes /etc/p17/setup.complete sentinel
5. Enables and starts traceability service + tunnel services

Zero pip dependencies — Python 3.12 stdlib only.
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import subprocess
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs
from urllib.request import Request, urlopen

LISTEN_PORT = int(os.environ.get("SETUP_PORT", "8888"))
SENTINEL_PATH = Path(os.environ.get("SETUP_SENTINEL", "/etc/p17/setup.complete"))
ENV_PATH = Path(os.environ.get("SETUP_ENV_PATH", "/root/project/zhuisu_fuwu/board-p17.env"))
SSH_KEY_PATH = Path(os.environ.get("SETUP_SSH_KEY", "/root/.ssh/vps_tunnel_key"))
TUNNEL_SERVICE_PATH = Path(os.environ.get(
    "SETUP_TUNNEL_SERVICE", "/etc/systemd/system/board-ssh-tunnel.service"))
DATA_DIR = os.environ.get("SETUP_DATA_DIR", "/root/project/zhuisu_shuju")
# When set to "1", skip systemctl actions (for contained testing)
SETUP_DRY_FINALIZE = os.environ.get("SETUP_DRY_FINALIZE", "") == "1"

# --- PLACEHOLDER_CONTINUE ---


SETUP_HTML = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>设备首次配置</title>
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:system-ui,sans-serif;background:#f0f5f2;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:20px}
.card{background:#fff;border-radius:12px;box-shadow:0 4px 20px rgba(0,0,0,.1);max-width:560px;width:100%;padding:32px}
h1{color:#1c4733;margin-bottom:8px;font-size:1.5em}
.subtitle{color:#666;margin-bottom:24px;font-size:.92em}
.form-group{margin-bottom:16px}
.form-group label{display:block;font-weight:600;color:#333;margin-bottom:4px;font-size:.9em}
.form-group input{width:100%;padding:10px 12px;border:1px solid #ddd;border-radius:6px;font-size:1em}
.form-group input:focus{outline:none;border-color:#246b4b;box-shadow:0 0 0 2px rgba(36,107,75,.1)}
.form-group .hint{font-size:.8em;color:#888;margin-top:4px}
.section-title{font-weight:700;color:#1c4733;margin:20px 0 12px;padding-top:12px;border-top:1px solid #eee;font-size:.95em}
.btn{display:block;width:100%;padding:12px;background:#1c4733;color:#fff;border:none;border-radius:6px;font-size:1em;cursor:pointer;margin-top:20px}
.btn:hover{background:#246b4b}
.btn:disabled{background:#999;cursor:not-allowed}
#result{margin-top:16px;padding:12px;border-radius:6px;display:none;font-size:.9em}
.result-ok{background:#e8f5e9;color:#2e7d32;display:block!important}
.result-err{background:#ffebee;color:#c62828;display:block!important}
.result-info{background:#e3f2fd;color:#1565c0;display:block!important}
.pubkey-box{background:#f5f5f5;padding:10px;border-radius:4px;font-family:monospace;font-size:.8em;word-break:break-all;margin-top:8px;display:none;white-space:pre-wrap}
.mode-tabs{display:flex;gap:8px;margin-bottom:18px}
.mode-tab{flex:1;padding:10px;border:1px solid #cbd8d1;background:#f0f5f2;color:#40544b;border-radius:6px;cursor:pointer;font-size:.92em}
.mode-tab.active{background:#1c4733;color:#fff;border-color:#1c4733}
</style></head><body>
<div class="card">
<h1>设备首次配置向导</h1>
<p class="subtitle">请填写以下信息以连接到您的追溯服务器</p>
<div class="mode-tabs">
<button type="button" id="tab-token" class="mode-tab active" onclick="switchMode('token')">令牌配置（推荐）</button>
<button type="button" id="tab-manual" class="mode-tab" onclick="switchMode('manual')">高级手动</button>
</div>
<form id="setup-form" onsubmit="return doSetup(event)">

<div id="mode-token">
<div class="section-title">设备注册</div>
<div class="form-group"><label>配置服务地址</label><input id="provision_url" value="https://<YOUR_DOMAIN>"><div class="hint">设备随附说明中的配置服务地址</div></div>
<div class="form-group"><label>配置令牌</label><input id="token" placeholder="设备随附的一次性令牌"><div class="hint">每台设备唯一，仅可使用一次</div></div>
<div class="form-group"><label>设备名称</label><input id="device_name" placeholder="如 仓库一号机"><div class="hint">便于识别，可自定义</div></div>
</div>

<div id="mode-manual" style="display:none">
<div class="section-title">服务器连接（手动）</div>
<div class="form-group"><label>VPS 公网 IP</label><input id="vps_ip" placeholder="如 <YOUR_VPS_IP>"><div class="hint">您的云服务器 IP 地址</div></div>
<div class="form-group"><label>公网域名</label><input id="domain" placeholder="如 <YOUR_DOMAIN>"><div class="hint">已解析到 VPS 且配置了 HTTPS 的域名</div></div>
<div class="form-group"><label>SSH 隧道用户名</label><input id="tunnel_user" value="tunnel"></div>
<div class="form-group"><label>远程端口</label><input id="remote_port" type="number" value="18080"></div>
</div>

<div class="section-title">管理设置</div>
<div class="form-group"><label>管理密码</label><input id="admin_password" type="password" required minlength="6"><div class="hint">产品仓库管理后台登录密码（至少 6 位）</div></div>
<div class="form-group"><label>确认密码</label><input id="admin_password2" type="password" required></div>
<div class="section-title">AI 服务（可选）</div>
<div class="form-group"><label>DeepSeek API Key</label><input id="deepseek_key" placeholder="sk-...（留空则使用模板建议）"><div class="hint">用于生成个性化食用建议</div></div>
<div class="form-group"><label>高德地图 Key</label><input id="amap_key" placeholder="留空则不使用天气功能"></div>
<button type="submit" class="btn" id="submit-btn">开始配置</button>
</form>
<div id="result"></div>
<div class="pubkey-box" id="pubkey-box"></div>
</div>
<script>
var currentMode='token';
function switchMode(m){currentMode=m;
document.getElementById('mode-token').style.display=(m==='token')?'block':'none';
document.getElementById('mode-manual').style.display=(m==='manual')?'block':'none';
document.getElementById('tab-token').classList.toggle('active',m==='token');
document.getElementById('tab-manual').classList.toggle('active',m==='manual');}
function showResult(msg,cls){var el=document.getElementById('result');el.textContent=msg;el.className=cls;}
function val(id){var el=document.getElementById(id);return el?el.value.trim():'';}
function doSetup(e){e.preventDefault();
var pw=document.getElementById('admin_password').value;
if(pw!==document.getElementById('admin_password2').value){showResult('两次密码不一致','result-err');return false;}
var body={mode:currentMode,admin_password:pw,deepseek_key:val('deepseek_key'),amap_key:val('amap_key')};
if(currentMode==='token'){
  if(!val('token')){showResult('请输入配置令牌','result-err');return false;}
  body.provision_url=val('provision_url');body.token=val('token');body.device_name=val('device_name');
}else{
  if(!val('vps_ip')||!val('domain')){showResult('请填写 VPS IP 和域名','result-err');return false;}
  body.vps_ip=val('vps_ip');body.domain=val('domain');body.tunnel_user=val('tunnel_user')||'tunnel';body.remote_port=parseInt(val('remote_port'))||18080;
}
document.getElementById('submit-btn').disabled=true;
showResult('正在配置...','result-info');
fetch('/api/setup',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}).then(r=>r.json()).then(function(d){if(d.ok){showResult(d.message||'配置成功！设备即将重启服务...','result-ok');if(d.pubkey){var pk=document.getElementById('pubkey-box');pk.textContent=d.pubkey;pk.style.display='block';}if(d.redirect)setTimeout(function(){location.href=d.redirect;},5000);}else{showResult(d.error||'配置失败','result-err');if(d.pubkey){var pk=document.getElementById('pubkey-box');pk.textContent='本设备公钥(如需手动授权):\\n'+d.pubkey;pk.style.display='block';}document.getElementById('submit-btn').disabled=false;}}).catch(function(err){showResult('请求失败：'+err,'result-err');document.getElementById('submit-btn').disabled=false;});
return false;}
</script>
</div></body></html>"""

# --- PLACEHOLDER_HANDLER ---


def generate_ssh_key() -> str:
    """Generate ed25519 key pair if not exists, return public key."""
    if not SSH_KEY_PATH.exists():
        SSH_KEY_PATH.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["ssh-keygen", "-t", "ed25519", "-f", str(SSH_KEY_PATH), "-N", ""],
            check=True, capture_output=True,
        )
        SSH_KEY_PATH.chmod(0o600)
    return SSH_KEY_PATH.with_suffix(".pub").read_text().strip()


def normalize_provision_url(raw: str) -> str:
    """Build the /api/provision endpoint from a user-entered server URL."""
    url = str(raw or "").strip().rstrip("/")
    if not url:
        raise ValueError("provisioning server URL required")
    if not url.startswith("http://") and not url.startswith("https://"):
        url = "https://" + url
    if url.endswith("/provision"):
        return url + "/api/provision"
    return url + "/api/provision"


def provision_with_token(server_url: str, token: str, pubkey: str,
                         device_name: str) -> dict:
    """POST {token, pubkey, device_name} to the VPS provisioning API.

    Returns the validated response dict. Raises ValueError/Exception on failure.
    """
    import ssl
    endpoint = normalize_provision_url(server_url)
    payload = json.dumps({
        "token": token, "pubkey": pubkey, "device_name": device_name,
    }).encode("utf-8")
    req = Request(endpoint, data=payload, method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Accept", "application/json")
    ctx = ssl.create_default_context()
    with urlopen(req, timeout=30, context=ctx) as resp:
        data = json.loads(resp.read())
    if not data.get("ok"):
        raise ValueError(data.get("error", "provisioning failed"))
    for key in ("device_id", "assigned_port", "public_url", "tunnel_user", "vps_host"):
        if not data.get(key):
            raise ValueError("provisioning response missing %s" % key)
    port = int(data["assigned_port"])
    if not (1 <= port <= 65535):
        raise ValueError("invalid assigned_port")
    if not str(data["public_url"]).startswith("https://"):
        raise ValueError("invalid public_url")
    return data



def write_env_file(config: dict) -> None:
    """Write board-p17.env from config dict.

    Token mode supplies an explicit public_base_url + device metadata;
    manual mode supplies a domain (legacy single-demo path).
    """
    public_base_url = config.get("public_base_url") or ("https://%s" % config["domain"])
    lines = [
        f"P17_PUBLIC_BASE_URL={public_base_url}",
        "P17_HOST=0.0.0.0",
        "P17_PORT=18080",
        f"P17_DATA_DIR={DATA_DIR}",
        f"P17_ADMIN_PASSWORD={config['admin_password']}",
        "P17_AI_ADVICE_ENABLED=1",
    ]
    if config.get("device_id"):
        lines.append(f"DEVICE_ID={config['device_id']}")
    if config.get("remote_port"):
        lines.append(f"P17_REMOTE_PORT={config['remote_port']}")
    if config.get("deepseek_key"):
        lines.extend([
            f"DEEPSEEK_API_KEY={config['deepseek_key']}",
            "DEEPSEEK_BASE_URL=https://api.deepseek.com",
            "DEEPSEEK_MODEL=deepseek-v4-flash",
            "DEEPSEEK_TIMEOUT=30",
        ])
    if config.get("amap_key"):
        lines.append(f"P17_AMAP_KEY={config['amap_key']}")
    ENV_PATH.parent.mkdir(parents=True, exist_ok=True)
    ENV_PATH.write_text("\n".join(lines) + "\n")
    ENV_PATH.chmod(0o600)



def write_tunnel_service(config: dict) -> None:
    """Write board-ssh-tunnel.service with actual VPS IP."""
    service = (
        "[Unit]\n"
        "Description=SSH reverse tunnel to VPS for public HTTPS access\n"
        "After=network-online.target board-p17-traceability.service\n"
        "Wants=network-online.target\n"
        "StartLimitIntervalSec=0\n\n"
        "[Service]\nType=simple\n"
        "ExecStartPre=/bin/sh -c 'curl -sf -m 3 http://127.0.0.1:18080/api/status >/dev/null'\n"
        "ExecStart=/usr/bin/ssh -N -T "
        "-o ExitOnForwardFailure=yes "
        "-o ServerAliveInterval=5 "
        "-o ServerAliveCountMax=4 "
        "-o StrictHostKeyChecking=accept-new "
        "-o ConnectTimeout=30 "
        "-o TCPKeepAlive=no "
        "-o BatchMode=yes "
        f"-i {SSH_KEY_PATH} "
        f"-R 127.0.0.1:{config['remote_port']}:127.0.0.1:18080 "
        f"{config['tunnel_user']}@{config['vps_ip']}\n"
        "Restart=always\nRestartSec=3\nTimeoutStopSec=5\n\n"
        "[Install]\nWantedBy=multi-user.target\n"
    )
    TUNNEL_SERVICE_PATH.write_text(service)


def test_ssh_connection(config: dict) -> tuple[bool, str]:
    """Test the reverse-tunnel forward works (not a remote command).

    The device key is restricted (command="/bin/false"), so we cannot run a
    remote command. Instead we open the actual reverse forward with
    ExitOnForwardFailure and -O check style: bring the tunnel up briefly and
    confirm ssh does not exit immediately with a forwarding error.
    """
    remote_port = config.get("remote_port", 18080)
    cmd = [
        "ssh", "-N", "-T",
        "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
        "-o", "ExitOnForwardFailure=yes",
        "-o", "StrictHostKeyChecking=accept-new",
        "-i", str(SSH_KEY_PATH),
        "-R", "127.0.0.1:%s:127.0.0.1:18080" % remote_port,
        f"{config['tunnel_user']}@{config['vps_ip']}",
    ]
    try:
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        # Give it a few seconds; if the forward fails, ssh exits non-zero fast.
        try:
            _, stderr = proc.communicate(timeout=6)
            # Process exited within the window => failure (forward rejected, auth fail)
            err = stderr.decode("utf-8", "replace").strip()
            return False, err or "tunnel exited early"
        except subprocess.TimeoutExpired:
            # Still running after 6s => forward established successfully
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
            return True, ""
    except Exception as e:
        return False, str(e)


def finalize_setup(config: dict) -> tuple[bool, str]:
    """Write sentinel, reload systemd, enable services."""
    try:
        SENTINEL_PATH.parent.mkdir(parents=True, exist_ok=True)
        SENTINEL_PATH.write_text(json.dumps({
            "configured_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "domain": config["domain"],
            "vps_ip": config["vps_ip"],
        }, ensure_ascii=False))
        if SETUP_DRY_FINALIZE:
            return True, ""
        subprocess.run(["systemctl", "daemon-reload"], check=True, capture_output=True)
        subprocess.run(
            ["systemctl", "enable", "board-p17-traceability", "board-ssh-tunnel"],
            check=True, capture_output=True,
        )
        # 用 restart 而非 start：若服务已在运行(重新配置场景), start 是 no-op
        # 不会重载新的 env, 必须 restart 才能让新配置生效。
        subprocess.run(
            ["systemctl", "restart", "board-p17-traceability"],
            check=True, capture_output=True,
        )
        time.sleep(2)
        subprocess.run(["systemctl", "restart", "board-ssh-tunnel"], capture_output=True)
        return True, ""
    except Exception as e:
        return False, str(e)


class SetupHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        if SENTINEL_PATH.exists():
            self.send_response(302)
            self.send_header("Location", "https://" + self._read_domain() + "/admin/products")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(SETUP_HTML.encode("utf-8"))

    def do_POST(self):
        if self.path != "/api/setup":
            self.send_response(404)
            self.end_headers()
            return
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        try:
            config = json.loads(body)
        except (json.JSONDecodeError, ValueError):
            self._json_response(400, {"ok": False, "error": "invalid JSON"})
            return

        if not config.get("admin_password") or len(config["admin_password"]) < 6:
            self._json_response(400, {"ok": False, "error": "密码至少 6 位"})
            return

        mode = config.get("mode", "token")
        if mode == "token":
            self._handle_token_mode(config)
        else:
            self._handle_manual_mode(config)

    def _handle_token_mode(self, config: dict):
        """Token mode: self-enroll via VPS provisioning API."""
        if not config.get("provision_url") or not config.get("token"):
            self._json_response(400, {"ok": False, "error": "配置服务地址和令牌不能为空"})
            return
        device_name = config.get("device_name") or "p17-device"
        pubkey = generate_ssh_key()
        try:
            resp = provision_with_token(
                config["provision_url"], config["token"], pubkey, device_name
            )
        except Exception as exc:
            self._json_response(200, {
                "ok": False,
                "error": f"令牌注册失败: {exc}",
                "pubkey": pubkey,
            })
            return

        # Build a full config from the provisioning response
        full = {
            "admin_password": config["admin_password"],
            "public_base_url": resp["public_url"],
            "device_id": resp["device_id"],
            "remote_port": resp["assigned_port"],
            "tunnel_user": resp["tunnel_user"],
            "vps_ip": resp["vps_host"],
            "deepseek_key": config.get("deepseek_key", ""),
            "amap_key": config.get("amap_key", ""),
        }
        write_env_file(full)
        write_tunnel_service(full)

        ssh_ok, ssh_err = test_ssh_connection(full)
        if not ssh_ok:
            self._json_response(200, {
                "ok": False,
                "error": f"隧道连接测试失败: {ssh_err}",
                "pubkey": pubkey,
            })
            return

        ok, err = finalize_setup({"domain": resp["public_url"].replace("https://", ""),
                                  "vps_ip": resp["vps_host"]})
        if not ok:
            self._json_response(200, {"ok": False, "error": f"服务启动失败: {err}"})
            return

        self._json_response(200, {
            "ok": True,
            "message": f"设备已注册！分配地址 {resp['public_url']}，服务已启动。",
            "device_id": resp["device_id"],
            "redirect": f"{resp['public_url']}/admin/products",
        })

    def _handle_manual_mode(self, config: dict):
        """Manual/advanced mode: legacy single-demo-device path."""
        if not config.get("vps_ip") or not config.get("domain"):
            self._json_response(400, {"ok": False, "error": "VPS IP 和域名不能为空"})
            return
        config.setdefault("tunnel_user", "tunnel")
        config.setdefault("remote_port", 18080)

        pubkey = generate_ssh_key()
        write_env_file(config)
        write_tunnel_service(config)

        ssh_ok, ssh_err = test_ssh_connection(config)
        if not ssh_ok:
            self._json_response(200, {
                "ok": False,
                "error": f"SSH 连接失败: {ssh_err}。请确认公钥已添加到 VPS。",
                "pubkey": pubkey,
            })
            return

        ok, err = finalize_setup(config)
        if not ok:
            self._json_response(200, {"ok": False, "error": f"服务启动失败: {err}"})
            return

        self._json_response(200, {
            "ok": True,
            "message": "配置成功！追溯服务已启动。5 秒后自动跳转管理页面...",
            "pubkey": pubkey,
            "redirect": f"https://{config['domain']}/admin/products",
        })

    def _json_response(self, code: int, data: dict):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_domain(self) -> str:
        try:
            info = json.loads(SENTINEL_PATH.read_text())
            return info.get("domain", "localhost")
        except Exception:
            return "localhost"


def main():
    if SENTINEL_PATH.exists():
        print(f"Setup already complete ({SENTINEL_PATH}). Exiting.")
        return
    print(f"Setup wizard starting on port {LISTEN_PORT}...")
    print(f"Open http://<board-ip>:{LISTEN_PORT} in your browser.")
    server = HTTPServer(("0.0.0.0", LISTEN_PORT), SetupHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    server.server_close()


if __name__ == "__main__":
    main()
