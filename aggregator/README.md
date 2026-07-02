# P17 云端权威汇聚服务（VPS 端，形态甲）

云端建立全网单一权威库，并在板端 / 隧道异常时作为 nginx backup 兜底渲染扫码页。
常态下扫码页仍由板端渲染，本服务是纯增量兜底层，板端能力不减、代码可回滚。

零 pip 依赖，Python 标准库 + sqlite3 + 文件存储；复用 07 的 `laptop_traceability`
包（`render_view` / `TraceabilityStore`），兜底页与板端逐像素一致。

数据进云有两种形态，按线上拓扑二选一：

- **拉取式 `/sync`（当前生产主线，单板单隧道 demo）**：VPS 侧 `cloud_pull_agent.py`
  经板端已有反向隧道，每 5min 只读拉取板端 07 整库快照，喂给本机 `/sync` 覆盖式写入
  默认 store。板端源码与隧道授权零改动。详见下文「生产数据同步」。
- **推送式 `/ingest`（多设备 provisioning 模型）**：各板端附加式 agent 把溯源记录与
  照片增量推到云端，按 `device_id` 分租户写每设备权威库。

## 架构

```
单板 demo(生产主线): 拉取式
  板端 07 服务 ──反向隧道──> VPS:127.0.0.1:18080(只读)
                                ↑ 每 5min(p17-cloud-pull.timer)
                        cloud_pull_agent.py ──POST /sync──> 127.0.0.1:19091
                                                            aggregator_server.py
                                                              整库覆盖写默认 store(幂等)

多设备(provisioning 模型): 推送式
  板端 /complete 完成 → outbox 异步入队 → 后台 flush
    POST /ingest(照片+元数据) ──HTTPS──> nginx → 127.0.0.1:19091
                                          按 device_id 写照片 + 翻译 07 事件(幂等)

扫码出页(两种形态共用):
  常态: 扫码 ──nginx──> 板端隧道(主上游) 出页
  故障: 板端 502/超时 ──nginx proxy_next_upstream──> 127.0.0.1:19091(backup)
                                                      └ render_view 出兜底页
```

## 文件

| 文件 | 作用 |
|------|------|
| `aggregator_server.py` | 汇聚服务主程序（`/ingest` / `/sync` / `/view` / `/admin/*` / `/health`），复用 07 渲染 |
| `cloud_pull_agent.py` | 云端拉取式镜像 agent（经板端反向隧道只读拉整库 → 本机 `/sync`） |
| `p17-aggregator.service` | systemd 单元（低权限用户 `p17agg`，沙箱化，EnvironmentFile 注入口令） |
| `p17-cloud-pull.service` | 拉取 oneshot 单元（`p17agg`，`--once` 单次拉取，退出码 0/1 均视为成功避免 timer 停摆） |
| `p17-cloud-pull.timer` | 拉取定时器（开机 1min 首拉，之后每 5min 一次，`Persistent` 补跑错过周期） |
| `aggregator.env.example` | 汇聚服务环境变量示例（占位符，部署时复制为 `aggregator.env` 填真实值） |
| `cloud-pull.env.example` | 拉取 agent 环境变量示例（占位符，部署时复制为 `cloud-pull.env` 填真实值） |
| `deploy_aggregator.sh` | 部署脚本（建用户/目录、ship 07 包与拉取 agent、装两套 systemd、启用服务与 timer） |
| `tests/test_aggregator.py` | 单元测试（ingest 写盘+幂等、`/sync` 整库镜像、Host→device 解析、兜底页、跨设备聚合、只读 DB、强口令与 ingest token 守卫） |

## 端点

| 方法/路径 | 说明 |
|---|---|
| `POST /ingest` | 板端 → 云：`X-Ingest-Token` 鉴权，multipart（照片 + record_id/device_id/元数据），按设备写库，事件内容去重幂等（多设备 provisioning 模型） |
| `POST /sync` | 板端 → 云：`X-Ingest-Token` 鉴权，multipart 整库快照（`history` + `photo` + 可选 `catalog_db`），覆盖式写默认 store（单隧道 `demo` 路径，天然幂等） |
| `GET /view/<id>`、`GET /view?id=` | nginx backup 兜底入口：按 `Host` 子域识别设备 → 复用 `render_view` 出页（照片 base64 内嵌） |
| `GET /admin/records` | 跨设备聚合查询（`X-Admin-Password` 鉴权） |
| `GET /admin/devices` | 设备清单（只读 `mode=ro` 读 provisioning 的 `provision.db`） |
| `GET /health` | 健康检查 |

## 生产数据同步（拉取式）

线上常态为单块板经固定反向隧道对外（`demo.<域名>` 单隧道指向板端 07 渲染），
云端权威库通过 VPS 侧定时拉取保持更新，板端与隧道授权零改动：

```
板端 07 服务 ──反向隧道──> VPS:127.0.0.1:18080(只读)
                              ↑ 每 5min
                      p17-cloud-pull.timer
                              └ p17-cloud-pull.service(oneshot, --once)
                                  cloud_pull_agent.py:
                                    GET /generated/history.jsonl + /uploads/<name>
                                    (同机已有照片跳过, 稳态只传 history+新增)
                                    POST 127.0.0.1:19091/sync(整库覆盖, 幂等)
```

- 只用板端 07 已对外的只读 HTTP 路径，不改板端源码、不动隧道 `reverse-only` 锁定。
- `cloud_pull_agent.py` 以 `--once` 单次运行，周期完全交给 systemd timer；单轮失败
  （如隧道瞬断）退出码 1，`SuccessExitStatus=0 1` 使 timer 不进入 failed，下个周期重试。
- 产品目录默认不重建（`PULL_CATALOG=0`，已 seed 且极少变动）；目录变更时临时置 1 跑一轮。
  云端 catalog 的 `.json`/`.db` 落在可写数据目录 `<data_dir>/catalog/`（生产即
  `/var/lib/p17-aggregator/catalog/`），首次启动从随包 ship 的 07 默认目录拷入 seed，
  故 `PULL_CATALOG=1` 覆盖写 `products.db` 不触碰只读的 `/opt` 包目录。
- 多设备 provisioning 模型下，板端改走附加式推送（`p17-cloud-mirror.service`：
  `cloud_mirror_agent.py` 整库快照后 POST 云端 `/sync`），与拉取式互为两种部署形态，
  按线上拓扑二选一。逐条增量写入的 `/ingest` 端点供独立增量 agent 使用，非本 service。

## 安全

- 管理后台强制强口令：`P17_ADMIN_PASSWORD` 为空或默认 `admin123` 时服务**拒绝启动**。
- 写入端点鉴权 token 强制非空：`P17_INGEST_TOKEN` 为空或部署占位符时服务**拒绝启动**，
  杜绝 `/ingest` / `/sync` 在误配下无鉴权写权威库。
- 口令 / token 只来自环境变量（`aggregator.env`），不入任何分发包。
- 服务以低权限用户 `p17agg` 运行，systemd 沙箱仅可写自己的数据目录；`provision.db` 只读打开。

## 部署

```bash
# 1. 在 VPS 上填好 /etc/p17-aggregator/aggregator.env（参考 aggregator.env.example）
#    以及 /etc/p17-aggregator/cloud-pull.env（参考 cloud-pull.env.example，token 与上一致）
# 2. 从开发机部署（VPS / 域名 / 口令通过环境变量或 env 文件注入，不写死）
VPS=root@YOUR_VPS_IP ./deploy_aggregator.sh
# 3. 启用 nginx 故障转移：provisioning 侧设 P17_AGGREGATOR_PORT=19091 后重签设备 nginx 配置
```

部署脚本会同时装 `p17-aggregator.service`（常驻汇聚服务）与 `p17-cloud-pull.timer`
（每 5min 拉取）。拉取状态可查：

```bash
ssh root@YOUR_VPS_IP 'systemctl list-timers p17-cloud-pull.timer'
ssh root@YOUR_VPS_IP 'journalctl -u p17-cloud-pull.service -n 20 --no-pager'
```

## 本地测试

```bash
cd 11_vps_aggregator && python3 -m unittest discover -s tests
```
