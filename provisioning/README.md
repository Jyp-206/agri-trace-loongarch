# P17 设备一次性令牌配置系统（VPS 端）

新设备通过"输入一次性令牌"自动注册到 VPS，无需手动加公钥、无需输 VPS 管理密码。
零 pip 依赖，Python 3.12 标准库 + sqlite3。

## 架构

```
新设备(板端向导)                    VPS                              公网
  生成 ed25519 密钥对
  POST {token,pubkey,name} ──HTTPS──> <YOUR_DOMAIN>
                                       └ nginx → 127.0.0.1:19090
                                          provision_server.py:
                                            1. 校验令牌(哈希/未用/未过期)
                                            2. 校验公钥(仅 ed25519)
                                            3. 分配唯一端口(20000-29999)
                                            4. 写受限 authorized_keys 行
                                            5. 生成 nginx server block
                                            6. 返回 {device_id,port,url}
  收到 assigned_port + public_url
  写 tunnel 服务(-R 127.0.0.1:port)
  启动隧道 ───────────────────────> <YOUR_DOMAIN> ──> 该设备
```

## 文件

| 文件 | 作用 |
|------|------|
| `db.py` | sqlite schema（tokens/devices/settings 表，WAL 模式） |
| `provision_core.py` | 令牌哈希、公钥校验、device_id 生成、端口分配（纯逻辑，可单测） |
| `authorized_keys.py` | 受限授权行生成 + flock 加锁 + 临时文件原子替换 |
| `nginx_devices.py` | 每设备 nginx server block 生成 + reload |
| `rate_limit.py` | 内存限流（每 IP 5次/10分钟，全局 60次/10分钟） |
| `provision_server.py` | HTTP API，监听 127.0.0.1:19090，事务化 provision 流程 |
| `token_gen.py` | 厂商 CLI：批量生成高熵令牌，只存哈希，明文打印一次 |
| `revoke_token.py` | 吊销未用令牌 |
| `revoke_device.py` | 吊销设备：删授权行 + 删 nginx 配置 + reload |
| `p17-provision.service` | systemd 单元（root + 沙箱限制） |
| `nginx-p17-provision.conf` | provision API 的 nginx 反代（<YOUR_DOMAIN>） |
| `nginx-p17-devices-include.conf` | include 所有每设备 server block |
| `tests/test_provision.py` | 19 个单元测试（stdlib unittest） |
| `deploy_provision.sh` | 部署脚本 |

## 安全模型

- **令牌**：一次性、高熵（secrets.token_urlsafe(32)）、只存 SHA-256 哈希、hmac.compare_digest 比对
- **公钥**：仅接受 ssh-ed25519 单行，拒绝任何注入字符（换行/引号/shell 元字符/authorized_keys 选项）
- **授权行受限**：`restrict,port-forwarding,no-pty,no-agent-forwarding,no-X11-forwarding,command="/bin/false",permitlisten="127.0.0.1:<端口>"` — 即使设备私钥泄露，攻击者也只能转发自己那一个端口，不能开 shell、不能转发其他端口
- **板端不存 VPS 管理密码**：令牌是唯一引导凭证
- **provision API 仅监听 127.0.0.1**：nginx 加 limit_req 限流
- **事务化**：token 标记 used 与 device 创建在同一 sqlite 事务；authorized_keys/nginx 失败则完整回滚

## 前置依赖（运维）

1. `*<YOUR_DOMAIN>` 通配符 DNS A 记录 → VPS IP
2. `*<YOUR_DOMAIN>` 通配符 TLS 证书（certbot DNS-01 验证，阿里云 DNS 插件）

## 部署

```bash
# 1. 通配符证书就绪后
VPS=root@<YOUR_VPS_IP> ./deploy_provision.sh

# 2. 生成令牌
ssh $VPS 'python3 /opt/p17-provision/token_gen.py --batch 2026-06-demo --count 1 --days 30'

# 3. 健康检查
ssh $VPS 'curl -s http://127.0.0.1:19090/api/health'
```

## 测试

```bash
python3 -m unittest discover -s tests -v
```

## 单板验证（无第二块物理板）

用造假公钥模拟第二台设备走完整 provision 流程，验证 DB/authorized_keys/端口/nginx，
然后 `revoke_device.py` 清理。配置项见 `../docs/CONFIGURATION_REFERENCE.md`。
