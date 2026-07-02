# 配置参考

本文件列出代码包中主要环境变量和占位符。真实密钥、服务器地址和域名不进入提交包。

## P17 追溯服务

| 变量 | 作用 | 示例/默认 |
|---|---|---|
| `P17_PUBLIC_BASE_URL` | 对外访问根地址，用于生成追溯链接 | `https://<YOUR_DOMAIN>` |
| `P17_HOST` | HTTP 监听地址 | `0.0.0.0` |
| `P17_PORT` | HTTP 监听端口 | `18080` |
| `P17_DATA_DIR` | 运行数据目录 | `/root/project/p17_traceability_data` |
| `P17_UPLOAD_TOKEN` | 板端上传鉴权令牌 | `<YOUR_UPLOAD_TOKEN>` |
| `P17_ADMIN_PASSWORD` | 管理后台口令 | `<YOUR_ADMIN_PASSWORD>` |
| `P17_AI_ADVICE_ENABLED` | 云端 DeepSeek 建议服务开关 | `1`/`0` |
| `DEEPSEEK_API_KEY` | DeepSeek API Key | `<YOUR_DEEPSEEK_API_KEY>` |
| `DEEPSEEK_BASE_URL` | DeepSeek API 地址 | `https://api.deepseek.com` |
| `DEEPSEEK_MODEL` | DeepSeek 模型名 | `deepseek-v4-flash` |
| `DEEPSEEK_TIMEOUT` | DeepSeek 请求超时秒数 | `30` |
| `P17_AMAP_KEY` | 高德天气/定位接口 Key | `<YOUR_AMAP_KEY>` |

## 板端本地服务

| 变量 | 作用 | 示例/默认 |
|---|---|---|
| `P12_3_SERVER_HOST` | 板端 HTTP 监听地址 | `0.0.0.0` |
| `P12_3_SERVER_PORT` | 板端 HTTP 监听端口 | `8080` |
| `P12_3_PUBLIC_BASE_URL` | 手机扫码访问的板端地址 | `http://<BOARD_IP>:8080` |
| `P12_3_CAMERA_DEVICE` | 摄像头设备节点 | `/dev/video0` |
| `P12_3_CAMERA_RESOLUTION` | 拍照分辨率 | `640x480` |
| `P12_3_FSWEBCAM_BIN` | fswebcam 或兼容包装器路径 | `fswebcam` |
| `P12_3_CAPTURE_TIMEOUT` | 拍照超时秒数 | `10` |
| `P12_3_PRINT_DEVICE` | 热敏打印设备节点 | `/dev/usb/lp0` |
| `P12_3_PRINT_LABEL_W_MM` | 标签宽度毫米 | `50` |
| `P12_3_PRINT_LABEL_H_MM` | 标签高度毫米 | `30` |
| `P12_3_PRINT_GAP_MM` | 标签间隙毫米 | `2` |
| `P17_LAPTOP_BASE_URL` | 板端同步到 P17 的内网地址 | `http://127.0.0.1:18080` |
| `P17_SYNC_REQUIRED` | 上传同步失败时是否阻断完成流程 | `1`/`0` |
| `P17_SYNC_TIMEOUT` | 同步 P17 超时秒数 | `10` |

## 设备接入与公网转发

| 变量/占位符 | 作用 |
|---|---|
| `<YOUR_VENDOR_SECRET>` | 设备注册服务的厂商密钥占位符 |
| `<YOUR_VPS_IP>` | VPS 公网 IP 占位符 |
| `<YOUR_DOMAIN>` | 公网域名占位符 |
| `P17_VPS_HOST` | provisioning 服务连接的 VPS 地址 |
| `P17_TUNNEL_USER` | SSH 隧道用户 |
| `P17_TUNNEL_HOST` | SSH 隧道目标主机 |
| `P17_TUNNEL_KEY` | SSH 隧道私钥路径 |
| `DEVICE_ID` | 已注册设备 ID |
| `P17_REMOTE_PORT` | 分配给设备的公网反向代理端口 |

## 云端汇聚服务（aggregator，形态甲）

| 变量 | 作用 | 示例/默认 |
|---|---|---|
| `P17_AGG_HOST` | 汇聚服务监听地址 | `127.0.0.1` |
| `P17_AGG_PORT` | 汇聚服务监听端口 | `19091` |
| `P17_AGG_DATA_DIR` | 汇聚服务数据目录 | `/var/lib/p17-aggregator` |
| `P17_INGEST_TOKEN` | 板端推送/同步鉴权令牌（消费者查询接口不需要） | `<YOUR_UPLOAD_TOKEN>` |
| `P17_PUBLIC_DOMAIN_SUFFIX` | 单隧道路径对外扫码域名后缀 | `<YOUR_DOMAIN>` |
| `P17_AGGREGATOR_PORT` | provisioning 生成 nginx 配置时的云端 backup 端口（不设则不生成兜底上游） | `19091` |
| `LAPTOP_TRACEABILITY_DIR` | `laptop_traceability` 包父目录（复用 service 包，本地测试设为 `../service`） | 部署时随服务 ship |

## 板端 → 云端异步推送（cloud outbox）

| 变量 | 作用 | 示例/默认 |
|---|---|---|
| `CLOUD_AGGREGATOR_URL` | 云端汇聚服务 `/ingest` 地址（不设则 outbox 整体禁用，板端行为零变化） | 经隧道的内网地址 |
| `CLOUD_AGGREGATOR_TOKEN` | 推送鉴权令牌（与汇聚服务 `P17_INGEST_TOKEN` 一致） | `<YOUR_UPLOAD_TOKEN>` |
| `CLOUD_AGGREGATOR_TIMEOUT` | 推送请求超时秒数 | `15` |
| `CLOUD_OUTBOX_FLUSH_INTERVAL` | 后台 flush 扫描间隔秒数 | `30` |
| `CLOUD_OUTBOX_MAX_ATTEMPTS` | 单条最大重试次数（`0`=不限） | `0` |
