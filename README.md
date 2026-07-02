# 基于龙芯2K0300的农副产品免拆封预检预视溯源系统

> 基于龙芯 LoongArch 2K0300 开发板的农副产品溯源平台，通过免拆封预检预视技术实现从田间采收到消费者扫码的完整闭环溯源。

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.12%2B-blue.svg)](https://python.org)
[![Tests](https://img.shields.io/badge/Tests-187%20passed-brightgreen.svg)](#运行测试)
[![Platform](https://img.shields.io/badge/Board-LoongArch%202K0300-orange.svg)](https://www.loongson.cn/)

---

## 系统概述

本系统由三个主要部分组成，通过 SSH 反向隧道 + nginx + 云端汇聚服务实现板端与公网的高可用连接：

```
田间采收
   │
   ▼
┌─────────────────────────────────┐
│  开发板（LoongArch 2K0300）       │
│  ┌──────────┐  ┌─────────────┐ │
│  │ Qt5 采集  │→ │  溯源服务   │ │
│  │  客户端   │  │  服务:18080 │ │
│  └──────────┘  └─────────────┘ │
│         SSH 反向隧道             │
└──────────────┬──────────────────┘
               │
               ▼
┌──────────────────────────────────┐
│  VPS（公网）                      │
│  ┌───────────┐  ┌─────────────┐ │
│  │  nginx    │  │ 云端汇聚    │ │
│  │  反代     │  │ 服务:8181   │ │
│  └───────────┘  └─────────────┘ │
│  ┌───────────────────────────┐  │
│  │  设备注册系统:19090        │  │
│  └───────────────────────────┘  │
└──────────────────────────────────┘
               │
               ▼
        消费者扫码查看
     （追溯信息 + AI 建议）
```

---

## 目录结构

```
p17-release/
├── board/                          # 板端程序
│   ├── qt_client/                  # Qt5 采集客户端（摄像头拍照 + 产品选择）
│   │   ├── main.cpp
│   │   ├── mainscene.{cpp,h,ui}
│   │   ├── searchscene.{cpp,h,ui}
│   │   ├── preView.pro
│   │   └── p16_double_side_build/  # 交叉编译脚本（含预编译二进制）
│   ├── local_service_dev/          # 板端采集服务开发版（端口 8080）
│   ├── local_service_freeze/       # 板端采集服务冻结版（生产部署用）
│   └── qt_tests/                   # Qt 客户端单元测试（4 个）
│
├── service/                        # 溯源核心服务（板端，端口 18080）
│   ├── laptop_traceability/
│   │   ├── server.py               # HTTP 路由 + 追溯记录 + 管理 API
│   │   ├── admin_pages.py          # 管理后台（产品/批次/记录管理）
│   │   ├── product_catalog.py      # 产品仓库（SQLite WAL）
│   │   ├── ai_advice.py            # DeepSeek AI 建议模块（可降级）
│   │   └── visual_match.py         # 视觉匹配辅助
│   └── tests/                      # 107 个单元测试（stdlib unittest）
│
├── aggregator/                     # 云端权威汇聚服务（VPS 端）
│   ├── aggregator_server.py        # 全网单一权威库 + nginx backup 兜底渲染
│   ├── cloud_pull_agent.py         # 拉取式同步（每 5min 经隧道拉板端整库）
│   ├── cloud_mirror_agent.py       # 推送式镜像 agent（多设备扩展）
│   ├── *.service / *.timer         # systemd 单元
│   ├── *.env.example               # 环境变量示例
│   └── tests/                      # 56 个单元测试（含端到端回环）
│
├── provisioning/                   # VPS 设备令牌注册系统
│   ├── provision_server.py         # 注册 API（127.0.0.1:19090）
│   ├── provision_core.py           # 令牌/公钥校验/端口分配（纯逻辑）
│   ├── authorized_keys.py          # authorized_keys 原子写入
│   ├── nginx_devices.py            # 每设备 nginx 配置生成
│   ├── token_gen.py                # 厂商 CLI：生成一次性令牌
│   ├── revoke_device.py / revoke_token.py
│   └── tests/                      # 24 个单元测试
│
├── deploy/                         # 部署配置与脚本
│   ├── board-p17-traceability.service
│   ├── board-ssh-tunnel.service
│   ├── board-tunnel-watchdog.{service,sh}
│   ├── board-p17.env.example       # 环境变量模板（复制后填写）
│   ├── deploy_p17_to_board.sh      # 一键部署到板端
│   ├── setup_vps.sh                # VPS 初始化（含 nginx + Let's Encrypt）
│   ├── backup_current_setup.sh
│   └── setup_wizard/               # 设备首次配置向导（LAN 端口 8888）
│
├── docs/
│   ├── README.md                   # 开发参考材料索引
│   └── CONFIGURATION_REFERENCE.md  # 环境变量与占位符完整说明
│
├── demo_provision.py               # 设备接入功能验证脚本
├── deploy_demo.sh                  # 演示环境一键启动
├── VERSION.txt
├── LICENSE
└── README.md                       # 本文件
```

---

## 技术栈

| 层次 | 技术 |
|------|------|
| 硬件平台 | LoongArch 2K0300 开发板，Buildroot Linux |
| 核心语言 | Python 3.12（**零 pip 依赖**，纯标准库） |
| 客户端 | C++ / Qt5（LoongArch 交叉编译） |
| 数据存储 | SQLite（WAL 模式，原子写入） |
| 公网接入 | SSH 反向隧道 + nginx 反代 + Let's Encrypt |
| 高可用 | 云端汇聚服务作 nginx `backup`，板端/隧道异常时自动兜底渲染 |
| AI 建议 | DeepSeek API（可降级为本地模板，功能不中断） |
| 逆地理编码 | 高德 Web Service API / Nominatim（双 fallback） |

---

## 前置条件

### 硬件

| 硬件 | 用途 | 缺少后果 |
|------|------|---------|
| LoongArch 2K0300 开发板（Buildroot Linux） | 运行所有板端服务 | 无法运行板端程序 |
| UVC 摄像头（/dev/video0） | 采集水果照片 | 拍照功能不可用 |
| USB 热敏打印机（TSPL，/dev/usb/lp0） | 打印追溯二维码标签 | 标签打印不可用 |
| 手机热点或网络连接 | 板端联网 | 无法建立公网隧道 |

### 云基础设施

| 资源 | 用途 | 说明 |
|------|------|------|
| VPS（Ubuntu 22.04/24.04，有公网 IP） | nginx 反代 + SSH 隧道终点 | 阿里云轻量服务器约 ¥24/月 |
| 已备案域名（或境外域名） | HTTPS 证书必须绑定域名 | Let's Encrypt 免费证书，`setup_vps.sh` 自动申请 |

### API Key（可选，功能降级运行）

| Key | 获取方式 | 不填的后果 |
|-----|---------|-----------|
| DeepSeek API Key | [api.deepseek.com](https://api.deepseek.com) 免费注册 | AI 建议降级为本地模板 |
| 高德地图 Web Service Key | [lbs.amap.com](https://lbs.amap.com) 免费注册 | 扫码页不显示天气 |

---

## 快速开始

### 1. 运行溯源服务（开发/测试，无需硬件）

```bash
cd service
python3 -m laptop_traceability
# 访问 http://localhost:18080
```

### 2. 运行测试

```bash
# 溯源服务（107 个单测）
cd service
python3 -m unittest discover -s tests -v

# 设备注册系统（24 个单测）
cd provisioning
python3 -m unittest discover -s tests -v

# 云端汇聚服务（56 个单测，含端到端回环）
cd aggregator
LAPTOP_TRACEABILITY_DIR=../service python3 -m unittest discover -s tests -v
```

### 3. VPS 初始化

```bash
# 在 VPS 上执行，自动完成 nginx + Let's Encrypt + systemd 配置
cd deploy
VPS_DOMAIN=<YOUR_DOMAIN> ./setup_vps.sh
```

### 4. 部署到开发板

```bash
cd deploy
# 首次部署：生成 SSH 密钥并注册到 VPS
BOARD_IP=<BOARD_IP> VPS_IP=<YOUR_VPS_IP> VPS_DOMAIN=<YOUR_DOMAIN> \
  ./deploy_p17_to_board.sh --setup-keys --apply

# 后续更新
BOARD_IP=<BOARD_IP> VPS_IP=<YOUR_VPS_IP> VPS_DOMAIN=<YOUR_DOMAIN> \
  ./deploy_p17_to_board.sh --apply
```

### 5. 功能验证（在开发板上执行）

```bash
# 查看剩余令牌数
wc -l /root/project/demo_tokens.txt

# 运行接入功能验证（令牌注册 + SSH 隧道 + 公网访问闭环）
python3 /root/project/demo_provision.py
```

**令牌不足时补充（需 SSH 到你的 VPS）：**

```bash
ssh root@<YOUR_VPS_IP> \
  'python3 /opt/p17-provision/token_gen.py --batch demo-show --count 10 --days 30 2>/dev/null' \
  | tail -10 | cut -d, -f2 >> /root/project/demo_tokens.txt
```

---

## 关键配置

将 `deploy/board-p17.env.example` 复制为 `deploy/board-p17.env` 并填写：

```bash
cp deploy/board-p17.env.example deploy/board-p17.env
# 编辑以下变量：
```

| 变量 | 示例值 | 说明 |
|------|--------|------|
| `P17_PUBLIC_BASE_URL` | `https://<YOUR_DOMAIN>` | 公网域名（含 https://） |
| `P17_ADMIN_PASSWORD` | `your-password` | 管理后台密码（≥6 位） |
| `DEEPSEEK_API_KEY` | `sk-xxxxxxxx` | DeepSeek API Key（留空则用模板） |
| `P17_AMAP_KEY` | `xxxxxxxxxxxxxxx` | 高德地图 Key（留空则不查天气） |

完整变量说明见 [`docs/CONFIGURATION_REFERENCE.md`](docs/CONFIGURATION_REFERENCE.md)。

---

## Qt 客户端编译

`board/qt_client/` 包含 Qt5 客户端源码。目录中附有本项目环境编译的预编译二进制 `p16_double_side_build/preView`，**相同 Buildroot 2K0300 环境下可直接使用**。

如需自行编译：

1. 准备 LoongArch 交叉编译工具链（`loongarch64-linux-gnu-g++`）
2. 准备与板端 Buildroot 匹配的 Qt5 sysroot
3. 修改 `board/qt_client/p16_double_side_build/build_manual.sh` 中的工具链路径
4. 执行脚本编译

---

## 本包不含的内容

出于体积、平台相关性或安全性原因，以下内容不在仓库中：

- BSP 源码和工具链（约 2.3 GB，平台相关）
- 运行时数据（照片、二维码、追溯记录 JSONL）
- `.env` 配置文件中的真实密钥（已替换为 `<YOUR_KEY>` 等占位符）
- `demo_tokens.txt` 令牌文件（按需在 VPS 端生成）

---

## 开源协议

本项目采用 [MIT License](LICENSE) 开源。
