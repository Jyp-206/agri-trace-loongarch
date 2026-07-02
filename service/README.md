# P17 追溯服务

P17 核心后端服务（Python 3.12，零 pip 依赖，纯标准库），运行在 LoongArch 开发板上（端口 18080）。

## 运行

```bash
python3 -m laptop_traceability
# 或直接运行主模块
python3 laptop_traceability/server.py
```

## 测试

```bash
python3 -m unittest discover -s tests -v
```

> **注**：涉及 QR 码生成的集成测试（约 20 个）需要板端环境（`qr_generator.py` 符号链接），在开发机上会跳过/失败，属正常现象。与业务逻辑相关的 60+ 个纯逻辑单测在任何环境均可运行。

## 目录

```
laptop_traceability/
├── server.py          # 主服务（HTTP 路由 + 管理 API）
├── admin_pages.py     # 管理后台页面（侧边栏多页面架构）
├── product_catalog.py # 产品仓库管理（SQLite 后端）
├── ai_advice.py       # AI 建议模块（DeepSeek + 模板降级）
└── visual_match.py    # 视觉匹配辅助
```

配置参考：`../docs/CONFIGURATION_REFERENCE.md`

```text
board photos -> laptop HTTP service -> record storage -> public QR page -> phone scan
```

## Current Scope

- Receives front/back photos through `/api/upload` or the existing Qt-compatible `/upload`.
- Completes a task through `/api/complete` or `/complete` and returns a PNG QR image.
- Stores records and photos under `data/`.
- Serves public scan pages at `/view/<record_id>` and `/view?id=<record_id>`.
- Provides `/api/records` and `/records` JSON for query UI compatibility.
- Provides `/api/reset` and `/reset` to clear the current unfinished task.

## Start On Windows

Use Windows native Python when the board needs to upload to the laptop LAN IP. This avoids WSL networking surprises.

For DeepSeek advice, copy `p17_local_config.example.cmd` to `p17_local_config.cmd` once and fill in `DEEPSEEK_API_KEY`. For stable real-time city lookup in China, also fill in `P17_AMAP_KEY` with an AMap Web Service key. The startup script loads local config automatically and never prints keys.

```bat
cd /d D:\竞赛\本地化系统\07_laptop_traceability_service
start_p17_laptop_server.bat https://YOUR-STABLE-PUBLIC-URL
```

The service listens on:

```text
http://0.0.0.0:18080
```

Verify locally:

```bat
python smoke_test_p17_laptop_service.py http://127.0.0.1:18080
```

## Start In WSL/Linux

For DeepSeek advice, copy `p17_local_config.example.sh` to `p17_local_config.sh` once and fill in `DEEPSEEK_API_KEY`. For stable real-time city lookup in China, also fill in `P17_AMAP_KEY`.

```bash
cd /mnt/d/竞赛/本地化系统/07_laptop_traceability_service
P17_PUBLIC_BASE_URL=https://YOUR-STABLE-PUBLIC-URL bash run_p17_laptop_server.sh
```

If the board cannot reach the WSL service through the laptop LAN IP, run the service with Windows Python instead.

## Public Tunnel Order

1. Start a tunnel to local port `18080`.
2. Copy the stable public HTTPS URL from the tunnel tool.
3. Start this service with `P17_PUBLIC_BASE_URL` set to that HTTPS URL.
4. Open `http://127.0.0.1:18080/api/status`.
5. Confirm `public_url_looks_public` is `true`.
6. If DeepSeek is needed, confirm `ai_advice.ready_for_live_check` is `true`, then run `POST /api/ai-advice/live-check`.
7. Run the smoke test against local URL.
8. Run the smoke test against the public tunnel URL.
9. Use a phone on mobile data to open `https://YOUR-STABLE-PUBLIC-URL/api/status`.

Example tunnel commands:

```bash
ngrok http 18080
cloudflared tunnel --url http://localhost:18080
```

For official printed QR codes, the public URL must be stable for the whole demonstration. Do not print QR codes that contain `localhost`, `127.0.0.1`, or `192.168.x.x`.

## API Contract

Upload:

```text
POST /api/upload
Content-Type: multipart/form-data
fields:
  file: front image
  file: back image
  kind: optional product kind
```

Response:

```json
{
  "ok": true,
  "record_id": "T20260516193000000000",
  "photo_count": 2,
  "public_url": "https://YOUR-STABLE-PUBLIC-URL/view/T20260516193000000000"
}
```

Complete:

```text
POST /api/complete
Content-Type: application/json
body:
  {"record_id": "...", "kind": "apple"}
```

Response body is a PNG QR image. Existing Qt code can also call `/complete` and load the response as an image.

Query:

```text
GET /api/records?kind=全部&limit=50
GET /records?kind=全部&limit=50
```

Scan page:

```text
GET /view/<record_id>
GET /view?id=<record_id>
```

## Competition Checklist

- Laptop plugged into power.
- Sleep disabled during demonstration.
- Laptop connected to the same LAN/hotspot as the board.
- Tunnel running and public HTTPS URL confirmed.
- Service started with the same public HTTPS URL.
- `http://127.0.0.1:18080/api/status` returns `ok=true`.
- Public `/api/status` works from mobile data.
- Smoke test passes locally.
- Smoke test passes through the public tunnel.
- Only after those checks, print official QR labels.

## Next Integration Step

The laptop service is ready as the public traceability target. The next P17 step is to connect the accepted board-side P16 flow to it without breaking the local loop:

- keep board snapshot, print, and local fallback on the board;
- sync completed front/back records to the laptop service;
- make the final printed QR payload use the laptop service public URL.
