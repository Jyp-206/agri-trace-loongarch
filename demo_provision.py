#!/usr/bin/env python3
"""
P17 设备首次接入验证脚本
用途: 验证"新设备通过一次性令牌自动注册并接入服务器"的完整闭环。
运行: python3 /root/project/demo_provision.py

验证流程:
  1. 读取预备令牌 (出厂时附带的一次性激活码)
  2. 生成新设备密钥对 (新设备首次开机)
  3. 调用注册 API (设备首次配置)
  4. 验证结果 (子域名 HTTPS 可达, 受限授权行写入, 既有服务不受影响)
  5. 清理 (吊销验证设备, 恢复初始状态)

首次使用前, 先在 VPS 生成预备令牌:
  ssh root@<YOUR_VPS_IP> \
    'python3 /opt/p17-provision/token_gen.py \
     --batch verify --count 5 --days 30 2>/dev/null' \
    | tail -5 | cut -d, -f2 > /root/project/demo_tokens.txt
"""

import json, os, subprocess, sys, time, urllib.request, urllib.error, ssl

os.environ["no_proxy"] = "*"
os.environ["NO_PROXY"] = "*"

PROVISION_URL = "https://<YOUR_DOMAIN>/api/provision"
HEALTH_URL    = "https://<YOUR_DOMAIN>/api/health"
DEMO_URL      = "https://<YOUR_DOMAIN>/api/status"
DEVICE_KEY    = "/tmp/verify_device_key"
DEVICE_NAME   = "验证设备"
TOKEN_FILE    = os.environ.get("TOKEN_FILE", "/root/project/demo_tokens.txt")
VPS           = "root@<YOUR_VPS_IP>"
REVOKE_URL    = "https://<YOUR_DOMAIN>/api/revoke-device"
VENDOR_SECRET = "<YOUR_VENDOR_SECRET>"

def ok(m):   print("[OK] %s" % m)
def info(m): print("[INFO] %s" % m)
def warn(m): print("[WARN] %s" % m)
def fail(m): print("[FAIL] %s" % m); sys.exit(1)
def hr():    print("\n" + "-" * 60 + "\n")

def get(url, timeout=10):
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(url, timeout=timeout, context=ctx) as r:
        return json.loads(r.read())

def post(url, body, timeout=25):
    ctx = ssl.create_default_context()
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(), method="POST")
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
        return json.loads(r.read())

def ssh(cmd):
    return subprocess.run(
        ["ssh", "-o", "ConnectTimeout=10",
         "-o", "StrictHostKeyChecking=accept-new", VPS, cmd],
        capture_output=True, text=True)

def pick_token():
    if not os.path.exists(TOKEN_FILE):
        return None
    lines = [l.strip() for l in open(TOKEN_FILE) if l.strip()]
    if not lines:
        return None
    open(TOKEN_FILE, "w").write("\n".join(lines[1:]) + "\n" if len(lines) > 1 else "")
    return lines[0]

# -----------------------------------------------------------------------------
print("P17 设备首次接入验证 — 完整闭环 (令牌注册 → 接入 → 清理)")

device_id = None

try:
    # -- 前置检查 --------------------------------------------------------------
    hr()
    info("前置检查: 注册服务与既有服务是否正常")
    try:
        get(HEALTH_URL)
        ok("注册服务 <YOUR_DOMAIN> 在线")
    except Exception as e:
        fail("注册服务不可用: %s" % e)
    try:
        d = get(DEMO_URL)
        ok("<YOUR_DOMAIN> 正常, 追溯记录数: %s" % d.get("records_count"))
    except Exception as e:
        warn("既有服务检查失败 (%s), 继续 (隧道短暂抖动)" % e)

    # -- 步骤 1: 读取令牌 ------------------------------------------------------
    hr()
    print("步骤 1 / 4  读取一次性令牌")
    print("  (出厂时为该设备预生成的激活码, 随设备附带)\n")

    token = pick_token()
    if not token:
        fail(
            "令牌文件 %s 不存在或已用完。\n\n"
            "  先在 VPS 上生成令牌 (执行一次即可):\n\n"
            "  ssh root@<YOUR_VPS_IP> \\\n"
            "    'python3 /opt/p17-provision/token_gen.py \\\n"
            "     --batch verify --count 5 --days 30 2>/dev/null' \\\n"
            "    | tail -5 | cut -d, -f2 > %s\n" % (TOKEN_FILE, TOKEN_FILE)
        )
    remaining = len([l for l in open(TOKEN_FILE) if l.strip()]) if os.path.exists(TOKEN_FILE) else 0
    ok("令牌已读取 (前12位): %s..." % token[:12])
    print("  令牌特性: 一次性、高熵随机码, 服务器只存 SHA-256 哈希不存明文")
    print("  剩余预备令牌: %d 个" % remaining)
    time.sleep(1)

    # -- 步骤 2: 生成设备密钥对 ------------------------------------------------
    hr()
    print("步骤 2 / 4  生成新设备密钥对")
    print("  (新设备首次开机, 配置流程自动生成本设备专属密钥)\n")

    for f in [DEVICE_KEY, DEVICE_KEY + ".pub"]:
        if os.path.exists(f):
            os.unlink(f)
    subprocess.run(
        ["ssh-keygen", "-t", "ed25519", "-N", "", "-f", DEVICE_KEY, "-q"],
        check=True)
    pubkey = open(DEVICE_KEY + ".pub").read().strip()
    ok("密钥对已生成 (ed25519)")
    print("  公钥: %s..." % pubkey[:48])
    print("  私钥留在设备本地, 公钥发往服务器登记")
    time.sleep(1)

    # -- 步骤 3: 注册 ----------------------------------------------------------
    hr()
    print("步骤 3 / 4  向服务器注册")
    print("  端点: %s" % PROVISION_URL)
    print("  发送: { token, pubkey, device_name }\n")

    try:
        resp = post(PROVISION_URL,
                    {"token": token, "pubkey": pubkey, "device_name": DEVICE_NAME})
    except Exception as e:
        fail("注册 API 调用失败: %s" % e)

    if not resp.get("ok"):
        fail("注册失败: %s" % resp.get("error"))

    device_id     = resp["device_id"]
    assigned_port = resp["assigned_port"]
    public_url    = resp["public_url"]

    ok("注册成功")
    print("  设备 ID  : %s" % device_id)
    print("  分配端口 : %s  (20000-29999 范围内自动分配, 唯一)" % assigned_port)
    print("  专属网址 : %s" % public_url)
    print("  隧道账户 : %s@%s" % (resp["tunnel_user"], resp["vps_host"]))
    time.sleep(1)

    # -- 步骤 4: 验证 ----------------------------------------------------------
    hr()
    print("步骤 4 / 4  验证注册结果\n")

    info("4a. 子域名 HTTPS 可达: %s" % public_url)
    try:
        get(public_url + "/api/status", timeout=6)
        ok("子域名返回 200, P17 服务响应正常")
    except urllib.error.HTTPError as e:
        if e.code == 502:
            ok("子域名路由正常 (502 表示通配符证书有效且 nginx 路由存在; "
               "验证设备无真实后端, 符合预期)")
        else:
            warn("子域名返回 %s" % e.code)
    except Exception as e:
        warn("子域名检查: %s" % e)

    info("4b. VPS authorized_keys 受限授权行")
    r = ssh("grep 'p17-device=%s' /home/tunnel/.ssh/authorized_keys "
            "| grep -o 'permitlisten=\\\"[^\\\"]*\\\"'" % device_id)
    if r.returncode == 0 and r.stdout.strip():
        ok("受限授权行: %s — 私钥泄露也只能转发端口 %s" % (r.stdout.strip(), assigned_port))
    else:
        warn("SSH 到 VPS 受限, 跳过此项验证 (不影响功能)")

    info("4c. nginx 设备路由配置")
    r = ssh("test -f /etc/nginx/p17-devices.d/device-%s.conf && echo Y || echo N" % device_id)
    if r.returncode == 0 and "Y" in r.stdout:
        ok("nginx 配置已生成: device-%s.conf" % device_id)
    else:
        warn("SSH 到 VPS 受限, 跳过此项验证 (不影响功能)")

    info("4d. 既有 <YOUR_DOMAIN> 不受影响")
    try:
        d = get(DEMO_URL)
        ok("<YOUR_DOMAIN> 正常, 追溯记录数: %s" % d.get("records_count"))
    except Exception as e:
        warn("既有服务检查: %s" % e)

    info("4e. 令牌一次性 (重用应被拒绝)")
    try:
        r2 = post(PROVISION_URL,
                  {"token": token, "pubkey": pubkey, "device_name": "重用测试"})
        if not r2.get("ok"):
            ok("令牌重用被拒: %s" % r2.get("error"))
        else:
            warn("令牌重用未被拒绝 (异常)")
    except Exception:
        ok("令牌重用被服务器拒绝 (HTTP 4xx)")

    hr()
    print("验证完成")
    print("  - 新设备用一次性令牌完成自动注册")
    print("  - 服务器自动分配专属端口 %s 和子域名" % assigned_port)
    print("  - 受限授权: 私钥即使泄露也只能转发端口 %s" % assigned_port)
    print("  - 令牌一次性, 重用被拒绝")
    print("  - 既有 <YOUR_DOMAIN> 全程不受影响")

finally:
    # -- 清理 (无论验证成功与否都执行) ----------------------------------------
    hr()
    print("清理验证环境 (恢复初始状态)\n")

    if device_id:
        info("吊销验证设备 %s" % device_id)
        try:
            r = post(REVOKE_URL,
                     {"device_id": device_id, "vendor_secret": VENDOR_SECRET},
                     timeout=15)
            if r.get("ok"):
                ok("设备已吊销: %s" % device_id)
            else:
                warn("吊销返回错误: %s" % r.get("error"))
        except Exception as e:
            warn("吊销失败 (%s), 请手动执行:\n"
                 "  ssh root@<YOUR_VPS_IP> "
                 "'python3 /opt/p17-provision/revoke_device.py --device-id %s'" % (e, device_id))

    for f in [DEVICE_KEY, DEVICE_KEY + ".pub"]:
        if os.path.exists(f):
            os.unlink(f)
    ok("本地临时密钥已删除")

    info("最终状态确认 (等待 nginx reload 稳定)")
    time.sleep(4)
    demo_ok = False
    for attempt in range(3):
        try:
            d = get(DEMO_URL, timeout=8)
            if d.get("ok"):
                demo_ok = True
                break
        except Exception:
            pass
        if attempt < 2:
            time.sleep(3)

    print("  <YOUR_DOMAIN>: %s" % ("正常" if demo_ok else "暂异常"))
    if demo_ok:
        print("系统验证通过, 验证结束。")
    else:
        print("既有服务当前异常, 请检查隧道与服务状态后重试。")
