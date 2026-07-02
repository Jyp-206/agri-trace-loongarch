#!/usr/bin/env python3
"""云端权威汇聚服务 (实施计划 模块2, 形态甲)。

多租户版 P17: 接收各龙芯开发板异步推送的溯源事件 + 照片, 建立全网单一权威库,
并在板端/隧道异常时作为 nginx backup 兜底渲染扫码页。常态下扫码页仍由板端渲染
(与系统简介自洽), 本服务为纯增量兜底层。

技术栈: 纯 Python 标准库 + 复用 07 的 laptop_traceability 包(TraceabilityStore /
render_view), 兜底页与板端逐像素一致。每设备一套独立数据目录 + 一个 TraceabilityStore
实例; 设备清单只读自 provisioning 的 provision.db。

端点:
  POST /ingest                              板端 → 云: 校验 token, 按 device 写照片 + 翻译为 07 事件(幂等去重)
  POST /sync                                整库快照同步(单隧道 demo 路径)
  GET  /view/<id>                           nginx backup 兜底入口: Host 子域 → device → render_view 出页
  GET  /view?id=<id>                        同上(板端 real 模式 QR 的路径形态)
  GET  /admin/records                       跨设备聚合查询(需管理口令)
  GET  /admin/devices                       设备清单(只读 provision.db)
  GET  /health                              健康检查
  GET  /api/environment/current             天气 + 城市(透传 open-meteo / 高德 / Nominatim)
  GET  /api/records/<id>/ai-advice          读已存建议(或按模板生成)
  POST /api/records/<id>/consumer-context   保存消费者扫码上下文(城市/温湿度)
  POST /api/records/<id>/ai-advice          刷新 AI 建议(DeepSeek 或模板回退)

零 pip 依赖; 与 provisioning 一致的 systemd 部署模式(见 deploy_aggregator.sh)。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse


# --------------------------------------------------------------------------
# 复用 07 laptop_traceability 包
#
# 部署时该包与本服务一同 ship 到 /opt/p17-aggregator/laptop_traceability/;
# 本地测试 / 仓库布局下回退到同级 07_laptop_traceability_service/。
# 可用 LAPTOP_TRACEABILITY_DIR 显式指定包的父目录。
# --------------------------------------------------------------------------


def _ensure_laptop_traceability_importable() -> None:
    candidates = []
    env_dir = os.environ.get("LAPTOP_TRACEABILITY_DIR", "").strip()
    if env_dir:
        candidates.append(Path(env_dir))
    here = Path(__file__).resolve().parent
    # 部署布局: 包直接复制到本服务同级目录。
    candidates.append(here)
    # 仓库布局: 兄弟目录 07_laptop_traceability_service/。
    candidates.append(here.parent / "07_laptop_traceability_service")
    for base in candidates:
        if (base / "laptop_traceability" / "server.py").is_file():
            base_str = str(base)
            if base_str not in sys.path:
                sys.path.insert(0, base_str)
            return
    raise ImportError(
        "laptop_traceability package not found; set LAPTOP_TRACEABILITY_DIR "
        "to the directory that contains the 'laptop_traceability' package"
    )


_ensure_laptop_traceability_importable()

from laptop_traceability import server as lt  # noqa: E402
from laptop_traceability.product_catalog import default_catalog_path  # noqa: E402


PUBLIC_DOMAIN_SUFFIX = os.environ.get("P17_PUBLIC_DOMAIN_SUFFIX", "<YOUR_DOMAIN>")
DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

# 消费者 API 路由: /api/records/<record_id>/(consumer-context|ai-advice)
# 不需要 ingest token, 与板端 07 server.py 行为一致。
_API_RECORD_RE = re.compile(
    r"^/api/records/([^/]+)/(consumer-context|ai-advice)$"
)


# --------------------------------------------------------------------------
# 配置
# --------------------------------------------------------------------------


class AggregatorConfig:
    def __init__(
        self,
        data_dir: Path,
        host: str = "127.0.0.1",
        port: int = 19091,
        ingest_token: str = "",
        admin_password: str = "",
        provision_db: str = "/var/lib/p17-provision/provision.db",
        public_domain_suffix: str = PUBLIC_DOMAIN_SUFFIX,
        catalog_file: Path | None = None,
        default_public_host: str = "",
        advice_config: "lt.AdviceConfig | None" = None,
    ) -> None:
        self.data_dir = Path(data_dir).resolve()
        self.devices_dir = self.data_dir / "devices"
        self.host = host
        self.port = port
        self.ingest_token = ingest_token
        self.admin_password = admin_password
        self.provision_db = provision_db
        self.public_domain_suffix = public_domain_suffix
        if catalog_file:
            self.catalog_file = Path(catalog_file).resolve()
        else:
            # 默认 catalog 落到可写数据目录下: 生产 systemd 沙箱(ProtectSystem=full)
            # 只允许写 data_dir, 而随包 ship 的 07 default_catalog_path() 在只读的
            # /opt 包目录里。PULL_CATALOG=1 时 /sync 要覆盖写 products.db, 故 catalog
            # 的 .json/.db 都必须在 data_dir。seed 由 create_server() 从 07 默认目录拷入。
            self.catalog_file = self.data_dir / "catalog" / "products.json"
        # 单隧道路径对外的扫码域名(默认 store 用), 例如 demo.<YOUR_DOMAIN>。
        self.default_public_host = default_public_host or ("demo.%s" % public_domain_suffix)
        # AI 建议配置: 传入则用指定配置; 缺省由 StoreRegistry 在运行时从环境变量读取。
        self.advice_config: "lt.AdviceConfig | None" = advice_config


def require_strong_admin_password(password: str) -> str:
    """公网权威后台不得用空口令或出厂默认口令(实施计划 模块4)。

    返回原口令; 不合规则抛 SystemExit, 拒绝启动。口令只来自环境变量, 不入任何分发包。
    """
    value = str(password or "")
    if not value or value == "admin123":
        raise SystemExit(
            "refusing to start: cloud aggregator requires a strong P17_ADMIN_PASSWORD "
            "(must be set and must not be the default 'admin123')"
        )
    return value


# 部署示例里出现的占位符值; 若误把示例直接当真实 token 注入即视为未配置。
INGEST_TOKEN_PLACEHOLDERS = frozenset({"YOUR_INGEST_TOKEN", "CHANGE_ME", "changeme"})


def require_ingest_token(token: str) -> str:
    """写入端点(/ingest、/sync)的鉴权 token 不得为空或占位符。

    与强口令守卫同理: 公网汇聚服务一旦放行无 token 写入, 任何人都能改权威库,
    因此启动时即拒绝空值或部署示例占位符, 而非等到请求期才发现误配。token 只来自
    环境变量, 不入任何分发包。返回原 token。
    """
    value = str(token or "").strip()
    if not value or value in INGEST_TOKEN_PLACEHOLDERS:
        raise SystemExit(
            "refusing to start: cloud aggregator requires a non-empty P17_INGEST_TOKEN "
            "(must be set and must not be a deployment placeholder); /ingest and /sync "
            "would otherwise accept unauthenticated writes to the authoritative store"
        )
    return value


def config_from_env() -> AggregatorConfig:
    data_dir = Path(os.environ.get("P17_AGG_DATA_DIR", "/var/lib/p17-aggregator"))
    catalog_env = os.environ.get("P17_PRODUCT_CATALOG_FILE", "").strip()

    # AI 建议: 与板端 07 server.py config_from_env 一致, 读同名环境变量。
    # DEEPSEEK_API_KEY 非空时 AdviceGenerator 走 DeepSeek; 否则模板回退。
    deepseek_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    try:
        deepseek_timeout = float(os.environ.get("DEEPSEEK_TIMEOUT", "20"))
    except ValueError:
        deepseek_timeout = 20.0
    try:
        deepseek_max_attempts = max(1, int(float(os.environ.get("DEEPSEEK_MAX_ATTEMPTS", "1"))))
    except ValueError:
        deepseek_max_attempts = 1
    advice_cfg = lt.AdviceConfig(
        enabled=bool(deepseek_key),
        api_key=deepseek_key,
        base_url=os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
        model=os.environ.get("DEEPSEEK_MODEL", "deepseek-v4-flash"),
        timeout=deepseek_timeout,
        max_attempts=deepseek_max_attempts,
    )

    return AggregatorConfig(
        data_dir=data_dir,
        host=os.environ.get("P17_AGG_HOST", "127.0.0.1"),
        port=int(os.environ.get("P17_AGG_PORT", "19091")),
        ingest_token=os.environ.get("P17_INGEST_TOKEN", ""),
        # 云端强制强口令: require_strong_admin_password 在 main() 中校验。
        admin_password=os.environ.get("P17_ADMIN_PASSWORD", ""),
        provision_db=os.environ.get("P17_PROVISION_DB", "/var/lib/p17-provision/provision.db"),
        public_domain_suffix=os.environ.get("P17_PUBLIC_DOMAIN_SUFFIX", PUBLIC_DOMAIN_SUFFIX),
        catalog_file=Path(catalog_env) if catalog_env else None,
        default_public_host=os.environ.get("P17_DEFAULT_PUBLIC_HOST", ""),
        advice_config=advice_cfg,
    )


# --------------------------------------------------------------------------
# 镜像 store: 复用 07 TraceabilityStore, 但扫码不回写(板端才是权威)。
# --------------------------------------------------------------------------


class MirrorStore(lt.TraceabilityStore):
    """云端兜底镜像库。

    与板端逐像素一致的渲染来自复用同一个 render_view; 唯一差异是 record_scan
    设为 no-op —— 兜底期间消费者扫码不应被云端当作权威计数回写(best-effort),
    待板端恢复后仍以板端为准。
    """

    def record_scan(self, record_id: str) -> None:  # noqa: D401 - intentional no-op
        return


# --------------------------------------------------------------------------
# 设备 store 注册表(每设备一例, 懒加载)
# --------------------------------------------------------------------------


# 单租户(单隧道 demo.<YOUR_DOMAIN>)路径用的默认设备槽。线上常态只有一块板经固定
# 反向隧道对外, 二维码不带 device 子域, 故归入这个默认 store; 多设备 provisioning
# 模型则继续按 device-<id> 子域分租户。两者数据目录隔离, 互不影响。
DEFAULT_DEVICE_SLOT = "_default"


class StoreRegistry:
    def __init__(self, config: AggregatorConfig) -> None:
        self.config = config
        self._stores: dict[str, MirrorStore] = {}
        self._lock = threading.Lock()

    def _device_data_dir(self, device_id: str) -> Path:
        return self.config.devices_dir / device_id

    def _public_base_url(self, device_id: str) -> str:
        if device_id == DEFAULT_DEVICE_SLOT:
            # 单隧道默认 store 的对外地址 = 线上扫码域名(demo.<suffix>),
            # 使兜底页内的 public_url 与板端二维码完全一致。
            return "https://%s" % self.config.default_public_host
        return "https://device-%s.%s" % (device_id, self.config.public_domain_suffix)

    def get(self, device_id: str) -> MirrorStore:
        device_id = str(device_id or "").strip()
        if device_id != DEFAULT_DEVICE_SLOT and not DEVICE_ID_RE.match(device_id):
            raise ValueError("invalid device_id: %r" % device_id)
        with self._lock:
            store = self._stores.get(device_id)
            if store is not None:
                return store
            cfg = lt.TraceabilityConfig(
                data_dir=self._device_data_dir(device_id),
                public_base_url=self._public_base_url(device_id),
                admin_password=self.config.admin_password,
                product_catalog_file=self.config.catalog_file,
                advice_config=self.config.advice_config,
            )
            store = MirrorStore(cfg)
            self._stores[device_id] = store
            return store

    def get_default(self) -> MirrorStore:
        return self.get(DEFAULT_DEVICE_SLOT)

    def default_data_dir(self) -> Path:
        return self._device_data_dir(DEFAULT_DEVICE_SLOT)

    def drop(self, device_id: str) -> None:
        """Forget a cached store instance (e.g. after /sync rewrites its data dir)."""
        with self._lock:
            self._stores.pop(device_id, None)

    def known_device_ids(self) -> list[str]:
        """Device ids that already have an on-disk data directory (incl. default slot)."""
        base = self.config.devices_dir
        if not base.is_dir():
            return []
        result = []
        for child in sorted(base.iterdir()):
            if child.is_dir() and (child.name == DEFAULT_DEVICE_SLOT or DEVICE_ID_RE.match(child.name)):
                result.append(child.name)
        return result


# --------------------------------------------------------------------------
# 事件翻译 + 幂等写入
# --------------------------------------------------------------------------


def append_event_dedup(store: MirrorStore, event: dict) -> bool:
    """Append event unless an identical line already exists. Returns True if written.

    板端每次推送同一条记录携带固定时间戳, 故同一事件序列化后逐字节相同 ——
    逐行比对即可幂等去重, 防止重推导致 history.jsonl 膨胀。与 07 的
    append_event 完全同构(json.dumps sort_keys), 保证 events() 可正常解析。
    """
    line = json.dumps(event, ensure_ascii=False, sort_keys=True)
    with store.lock:
        store.ensure_dirs()
        if store.history_file.exists():
            for existing in store.history_file.read_text(encoding="utf-8").splitlines():
                if existing.strip() == line:
                    return False
        with store.history_file.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    store._merged_cache = None
    store._merged_cache_sig = None
    return True


def _truthy(value: object) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def ingest_into_store(store: MirrorStore, fields: dict, files: list[dict]) -> dict:
    """Translate a board push into 07-format upload + complete events.

    照片以板端原始(已带时间戳前缀的)安全文件名落盘到该设备 uploads/;
    元数据翻译为 upload(含 photos 列表) + complete(含 qr/批次/确认) 两条事件。
    """
    record_id = lt.safe_name(fields.get("record_id") or "")
    if not record_id:
        raise ValueError("record_id is required")

    kind = str(fields.get("kind") or "unknown").strip() or "unknown"
    harvest_time = str(fields.get("harvest_time") or "").strip()
    product_tag_id = str(fields.get("product_tag_id") or "").strip()

    photos = []
    for index, item in enumerate(files, 1):
        name = lt.safe_name(item.get("filename") or ("upload_%02d.bin" % index))
        target = store.uploads / name
        store.ensure_dirs()
        if not target.exists():
            target.write_bytes(item.get("data", b""))
        role = "front" if index == 1 else "back" if index == 2 else "photo%d" % index
        photos.append({
            "name": name,
            "original_name": name,
            "field": item.get("field", "file"),
            "content_type": item.get("content_type", lt.content_type_for_name(name)),
            "role": role,
            "size": len(item.get("data", b"")),
        })

    written = 0
    upload_event = {
        "id": record_id,
        "kind": kind,
        "upload_time": str(fields.get("upload_time") or "").strip(),
        "harvest_time": harvest_time,
        "product_tag_id": product_tag_id,
        "photos": photos,
        "source": "upload",
    }
    if append_event_dedup(store, upload_event):
        written += 1

    complete_time = str(fields.get("complete_time") or "").strip()
    if complete_time or fields.get("qr_payload"):
        complete_event = {
            "id": record_id,
            "kind": kind,
            "complete_time": complete_time,
            "package_time": str(fields.get("package_time") or complete_time).strip(),
            "harvest_time": harvest_time,
            # 云端兜底页不内嵌板端 QR 图(消费者已扫码到此); qr_file 留空, render_view 自动省略。
            "qr_file": "",
            "qr_mode": str(fields.get("qr_mode") or "").strip(),
            "qr_payload": str(fields.get("qr_payload") or "").strip(),
            "public_url": str(fields.get("qr_payload") or "").strip(),
            "batch_id": str(fields.get("batch_id") or "").strip(),
            "source": "complete",
        }
        if product_tag_id:
            complete_event["product_tag_id"] = product_tag_id
            complete_event["product_confirmed"] = _truthy(fields.get("product_confirmed"))
            complete_event["product_confirmed_by"] = str(fields.get("product_confirmed_by") or "").strip()
        if append_event_dedup(store, complete_event):
            written += 1

    return {"record_id": record_id, "photos": len(photos), "events_written": written}


# --------------------------------------------------------------------------
# 单隧道整库镜像同步(/sync, 适配线上 demo.<YOUR_DOMAIN> 路径)
#
# 板端附加式 agent 把 07 服务的整库快照(history.jsonl + 引用到的照片 + 产品目录
# products.db)打包上传。云端把它原样落到默认 store 的数据目录, 之后复用同一个
# render_view, 出页与板端 07 服务逐像素一致。整库覆盖式同步 → 天然幂等, 重传无害。
# --------------------------------------------------------------------------


def sync_bundle_into_default_store(registry: "StoreRegistry", files: list[dict], fields: dict) -> dict:
    """Write a full board snapshot bundle into the default store's data dir.

    bundle 约定的 multipart 字段名:
      * history       → generated/history.jsonl(整库历史, 覆盖式)
      * catalog_db    → 产品目录 products.db(可选, 覆盖式; 缺省则沿用云端已有目录)
      * photo         → uploads/ 下的照片(文件名即落盘名; 增量, 已存在则跳过)
    """
    data_dir = registry.default_data_dir()
    generated = data_dir / "generated"
    uploads = data_dir / "uploads"
    generated.mkdir(parents=True, exist_ok=True)
    uploads.mkdir(parents=True, exist_ok=True)

    history_written = False
    catalog_written = False
    photos_written = 0
    photos_skipped = 0

    for item in files:
        field = item.get("field", "")
        data = item.get("data", b"")
        if field == "history":
            # 原子替换 history.jsonl。
            tmp = generated / "history.jsonl.tmp"
            tmp.write_bytes(data)
            os.replace(tmp, generated / "history.jsonl")
            history_written = True
        elif field == "catalog_db":
            # 产品目录: 落到 data/products.db(catalog_file 的 .db 兄弟)。
            catalog_db = registry.config.catalog_file.with_suffix(".db")
            catalog_db.parent.mkdir(parents=True, exist_ok=True)
            tmp = catalog_db.with_suffix(".db.tmp")
            tmp.write_bytes(data)
            os.replace(tmp, catalog_db)
            catalog_written = True
        elif field == "photo":
            name = lt.safe_name(item.get("filename") or "")
            if not name:
                continue
            target = uploads / name
            if target.exists() and target.stat().st_size == len(data):
                photos_skipped += 1
                continue
            target.write_bytes(data)
            photos_written += 1

    # 整库已替换 → 丢弃缓存的 store 实例, 下次 /view 用新数据重建(并重新载入目录)。
    registry.drop(DEFAULT_DEVICE_SLOT)

    # 统计当前默认 store 的记录数, 作为同步回执。
    store = registry.get_default()
    try:
        record_count = len(store.all_records())
    except Exception:
        record_count = -1
    return {
        "history_written": history_written,
        "catalog_written": catalog_written,
        "photos_written": photos_written,
        "photos_skipped": photos_skipped,
        "record_count": record_count,
    }


# --------------------------------------------------------------------------
# Host 子域 → device_id
# --------------------------------------------------------------------------


def device_id_from_host(host: str, suffix: str) -> str:
    host = str(host or "").split(":", 1)[0].strip().lower()
    prefix = "device-"
    dotsuffix = "." + suffix.lower()
    if host.startswith(prefix) and host.endswith(dotsuffix):
        candidate = host[len(prefix):-len(dotsuffix)]
        if DEVICE_ID_RE.match(candidate):
            return candidate
    return ""


def device_id_from_record(record_id: str) -> str:
    """Fallback: derive device_id from a DEVICE_ID-prefixed record id (d...-<ts>)."""
    record_id = str(record_id or "").strip()
    if "-" in record_id:
        candidate = record_id.split("-", 1)[0]
        if DEVICE_ID_RE.match(candidate):
            return candidate
    return ""


# --------------------------------------------------------------------------
# provision.db 只读查询
# --------------------------------------------------------------------------


def read_provisioned_devices(provision_db: str) -> list[dict]:
    path = Path(provision_db)
    if not path.is_file():
        return []
    uri = "file:%s?mode=ro" % path
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=5)
    except sqlite3.Error:
        return []
    try:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT device_id, device_name, assigned_port, public_url, status, provisioned_at "
            "FROM devices ORDER BY provisioned_at"
        ).fetchall()
        return [dict(row) for row in rows]
    except sqlite3.Error:
        return []
    finally:
        conn.close()


# --------------------------------------------------------------------------
# HTTP handler
# --------------------------------------------------------------------------


class AggregatorHandler(BaseHTTPRequestHandler):
    config: AggregatorConfig = None  # type: ignore[assignment]
    registry: StoreRegistry = None  # type: ignore[assignment]

    server_version = "P17Aggregator/1.0"

    # ---- helpers ---------------------------------------------------------
    def _send(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_json(self, status: int, payload: dict) -> None:
        self._send(status, "application/json; charset=utf-8",
                   json.dumps(payload, ensure_ascii=False).encode("utf-8"))

    def send_html(self, status: int, body: bytes) -> None:
        self._send(status, "text/html; charset=utf-8", body)

    def _check_ingest_token(self) -> bool:
        expected = self.config.ingest_token
        if not expected:
            return True
        return self.headers.get("X-Ingest-Token", "") == expected

    def _check_admin(self) -> bool:
        expected = self.config.admin_password
        if not expected:
            return True
        supplied = self.headers.get("X-Admin-Password", "")
        if not supplied:
            query = parse_qs(urlparse(self.path).query)
            supplied = query.get("password", [""])[0]
        return supplied == expected

    def _resolve_device(self) -> str:
        device_id = device_id_from_host(self.headers.get("Host", ""), self.config.public_domain_suffix)
        return device_id

    # ---- GET -------------------------------------------------------------
    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/health":
            self.send_json(200, {"ok": True, "service": "p17-aggregator"})
            return

        if path == "/admin/devices":
            if not self._check_admin():
                self.send_json(401, {"ok": False, "error": "admin password required"})
                return
            self.send_json(200, {"ok": True, "devices": read_provisioned_devices(self.config.provision_db)})
            return

        if path == "/admin/records":
            if not self._check_admin():
                self.send_json(401, {"ok": False, "error": "admin password required"})
                return
            self.send_json(200, self._aggregate_records(parsed))
            return

        if path == "/view" or path.startswith("/view/"):
            self._handle_view(parsed)
            return

        if path == "/api/environment/current":
            self._handle_environment(parsed)
            return

        m = _API_RECORD_RE.match(path)
        if m:
            record_id, action = m.group(1), m.group(2)
            if action == "ai-advice":
                self._handle_get_ai_advice(record_id)
                return
            # GET consumer-context 板端无此端点, 直接 404。
            self.send_json(404, {"ok": False, "error": "not found"})
            return

        self.send_json(404, {"ok": False, "error": "not found"})

    def _aggregate_records(self, parsed) -> dict:
        query = parse_qs(parsed.query)
        kind = (query.get("kind", [""])[0] or "").strip()
        limit_raw = query.get("limit", ["200"])[0]
        try:
            limit = max(1, min(2000, int(limit_raw)))
        except ValueError:
            limit = 200
        records = []
        for device_id in self.registry.known_device_ids():
            store = self.registry.get(device_id)
            for record in store.all_records():
                if kind and record.get("kind") != kind:
                    continue
                item = dict(record)
                item["device_id"] = device_id
                records.append(item)
        records.sort(key=lambda r: str(r.get("complete_time") or r.get("upload_time") or ""), reverse=True)
        return {"ok": True, "count": len(records[:limit]), "total": len(records), "records": records[:limit]}

    def _handle_view(self, parsed) -> None:
        device_id = self._resolve_device()
        path = parsed.path
        if path.startswith("/view/"):
            record_id = unquote(path[len("/view/"):]).strip()
        else:
            record_id = parse_qs(parsed.query).get("id", [""])[0].strip()

        if not device_id:
            # 不是 device-<id> 子域: 先试 record_id 前缀(多设备模型),
            # 再回退到单隧道默认 store(线上 demo.<YOUR_DOMAIN> 路径)。
            device_id = device_id_from_record(record_id) or DEFAULT_DEVICE_SLOT
        if not record_id:
            self.send_html(400, b"<!doctype html><meta charset='utf-8'><h1>missing record id</h1>")
            return
        try:
            store = self.registry.get(device_id)
        except ValueError:
            self.send_html(404, b"<!doctype html><meta charset='utf-8'><h1>invalid device</h1>")
            return
        body = lt.render_view(record_id, store)
        self.send_html(200, body)

    # ---- 消费者 API 处理器 -----------------------------------------------

    def _resolve_mirror_store(self, record_id: str):
        """record_id → (device_id, MirrorStore)。找不到 device 时 send_json 404 并返回 None。"""
        device_id = device_id_from_record(record_id) or DEFAULT_DEVICE_SLOT
        try:
            store = self.registry.get(device_id)
        except ValueError:
            self.send_json(404, {"ok": False, "error": "invalid device"})
            return None, None
        return device_id, store

    def _handle_environment(self, parsed) -> None:
        """GET /api/environment/current — 天气 + 城市(透传板端同名逻辑)。

        直接调用 07 包的 current_environment_from_coordinates, 复用 open-meteo /
        高德 / Nominatim 全套逻辑; 如 VPS 配置了 P17_AMAP_KEY 则高德生效,
        否则回退 Nominatim, 与板端行为完全一致。
        """
        query = parse_qs(parsed.query)
        lat = (query.get("latitude") or [""])[0]
        lon = (query.get("longitude") or [""])[0]
        mode = (query.get("mode") or ["all"])[0]
        default_city = os.environ.get("P17_DEMO_CITY", "").strip()
        result = lt.current_environment_from_coordinates(
            lat, lon, mode=mode, default_city=default_city
        )
        self.send_json(200, result)

    def _handle_get_ai_advice(self, record_id: str) -> None:
        """GET /api/records/<id>/ai-advice — 读已存建议; 无存量则按模板生成。

        云端保底期间不重新调 DeepSeek(除非 advice_generator 已配 key),
        但保留已有 DeepSeek 建议不被模板降级。
        """
        record_id = lt.safe_name(record_id)
        _, store = self._resolve_mirror_store(record_id)
        if store is None:
            return
        record = store.find_record(record_id)
        if record is None:
            self.send_json(404, {"ok": False, "error": "record not found"})
            return
        advice = record.get("ai_advice") or {}
        if not advice:
            product = (
                record.get("product")
                if isinstance(record.get("product"), dict)
                else store.catalog.product_for_record(record)
            )
            advice_record = lt.record_with_transport_duration(record, product)
            advice = store.advice_generator.generate(
                product, advice_record, record.get("consumer_context") or {}
            )
            store.record_ai_advice(record_id, advice)
        self.send_json(200, {"ok": True, "record_id": record_id, "ai_advice": advice})

    @staticmethod
    def _normalize_scan_time(context: dict) -> None:
        """就地规范化 consumer_context.scan_time 为本机 naive 串(与板端一致)。

        板端 record_with_transport_duration 把 scan_time 当本机 naive 串
        (%Y-%m-%dT%H:%M:%S)与同样 naive 的 package_time 相减。云端 record_scan()
        是 no-op, 不会写 last_scan_time, 因此 consumer_context.scan_time 会被直接
        用于计算运输时长/新鲜度, 必须先统一到本机时区的 naive 串:

        - 空值: 用本机本地时间, 与板端 now_iso()=datetime.now() 一致(非 UTC)。
        - 带时区(浏览器 toISOString() 的 Z, 或 +HH:MM offset): 先 astimezone()
          转到本机时区再去 tzinfo, 否则保留 UTC 墙钟会让运输时长偏差约一个时区。
        """
        if not isinstance(context, dict):
            return
        if not context.get("scan_time"):
            context["scan_time"] = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())
            return
        raw = str(context["scan_time"]).strip()
        try:
            from datetime import datetime as _dt
            dt = _dt.fromisoformat(raw.replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            return
        if dt.tzinfo is not None:
            # astimezone() 不带参数 → 转到本机时区, 再去 tzinfo 得到本机 naive。
            dt = dt.astimezone().replace(tzinfo=None)
        context["scan_time"] = dt.strftime("%Y-%m-%dT%H:%M:%S")

    def _handle_consumer_context(self, record_id: str, body: bytes) -> None:
        """POST /api/records/<id>/consumer-context — 持久化消费者扫码上下文。

        云端镜像库可写 consumer_context(只是 history.jsonl append), 这样后续
        /ai-advice 刷新时能拿到最新城市/温湿度, 生成更有针对性的建议。
        """
        record_id = lt.safe_name(record_id)
        _, store = self._resolve_mirror_store(record_id)
        if store is None:
            return
        if store.find_record(record_id) is None:
            self.send_json(404, {"ok": False, "error": "record not found"})
            return
        try:
            payload = json.loads(body.decode("utf-8")) if body else {}
        except (json.JSONDecodeError, UnicodeDecodeError):
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        self._normalize_scan_time(payload)
        store.record_consumer_context(record_id, payload)
        record = store.find_record(record_id) or {}
        self.send_json(
            200,
            {
                "ok": True,
                "record_id": record_id,
                "consumer_context": record.get("consumer_context", payload),
            },
        )

    def _handle_post_ai_advice(self, record_id: str, body: bytes) -> None:
        """POST /api/records/<id>/ai-advice — 刷新 AI 建议。

        若请求体携带 consumer_context 则先持久化, 再生成建议。
        advice_generator 配了 DeepSeek key → 真实 AI; 否则模板回退。
        云端保留已存 DeepSeek 建议不被模板降级(与板端逻辑一致)。
        """
        record_id = lt.safe_name(record_id)
        _, store = self._resolve_mirror_store(record_id)
        if store is None:
            return
        record = store.find_record(record_id)
        if record is None:
            self.send_json(404, {"ok": False, "error": "record not found"})
            return
        try:
            payload = json.loads(body.decode("utf-8")) if body else {}
        except (json.JSONDecodeError, UnicodeDecodeError):
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        # 若请求携带 consumer_context, 先落盘以便 generate 使用最新环境。
        # 同体 context 的 scan_time 必须走与 consumer-context 端点一致的规范化,
        # 否则浏览器带 Z/offset 的 aware 串会绕过规范化, 与 naive package_time
        # 相减时 TypeError(或时区偏差)。
        consumer_context = payload.get("consumer_context")
        if isinstance(consumer_context, dict):
            self._normalize_scan_time(consumer_context)
            store.record_consumer_context(record_id, consumer_context)
            record = store.find_record(record_id) or record
        product = (
            record.get("product")
            if isinstance(record.get("product"), dict)
            else store.catalog.product_for_record(record)
        )
        advice_record = lt.record_with_transport_duration(record, product)
        advice = store.advice_generator.generate(
            product, advice_record, record.get("consumer_context") or {}
        )
        existing = record.get("ai_advice") if isinstance(record.get("ai_advice"), dict) else None
        if (
            advice.get("generated_by") != "deepseek"
            and existing
            and existing.get("generated_by") == "deepseek"
        ):
            # 云端已有 DeepSeek 建议, 不被模板降级。
            advice = existing
        else:
            store.record_ai_advice(record_id, advice)
        self.send_json(200, {"ok": True, "record_id": record_id, "ai_advice": advice})

    # ---- POST ------------------------------------------------------------
    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        # 消费者 API: 不需要 ingest token(与板端一致, 无鉴权)。
        m = _API_RECORD_RE.match(path)
        if m:
            record_id, action = m.group(1), m.group(2)
            length = int(self.headers.get("Content-Length", "0") or "0")
            body = self.rfile.read(length)
            if action == "consumer-context":
                self._handle_consumer_context(record_id, body)
            else:  # ai-advice
                self._handle_post_ai_advice(record_id, body)
            return

        # 写入端点: 必须带 ingest token。
        if path not in ("/ingest", "/sync"):
            self.send_json(404, {"ok": False, "error": "not found"})
            return

        if not self._check_ingest_token():
            self.send_json(401, {"ok": False, "error": "invalid ingest token"})
            return

        length = int(self.headers.get("Content-Length", "0") or "0")
        body = self.rfile.read(length)
        content_type = self.headers.get("Content-Type", "")
        files, fields = lt.parse_multipart(body, content_type)

        if parsed.path == "/sync":
            # 单隧道整库镜像(线上 demo 路径): 把板端 07 整库快照写入默认 store。
            try:
                result = sync_bundle_into_default_store(self.registry, files, fields)
            except Exception as exc:
                self.send_json(500, {"ok": False, "error": "sync failed: %s" % exc})
                return
            result.update({"ok": True})
            self.send_json(200, result)
            return

        # /ingest: 多设备增量推送(provisioning 模型)。
        device_id = str(fields.get("device_id") or "").strip()
        if not device_id:
            device_id = device_id_from_record(fields.get("record_id", ""))
        if not device_id or not DEVICE_ID_RE.match(device_id):
            self.send_json(400, {"ok": False, "error": "device_id is required (field or record_id prefix)"})
            return

        try:
            store = self.registry.get(device_id)
            result = ingest_into_store(store, fields, files)
        except ValueError as exc:
            self.send_json(400, {"ok": False, "error": str(exc)})
            return
        result.update({"ok": True, "device_id": device_id})
        self.send_json(200, result)

    def log_message(self, fmt: str, *args: object) -> None:
        return


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def bootstrap_catalog_seed(config: AggregatorConfig) -> None:
    """把随包 ship 的 07 默认产品目录拷入可写 data_dir, 作为云端 catalog 初始 seed。

    生产沙箱下 catalog_file 落在 data_dir/catalog/(可写), 而 seed 数据(赣南脐橙等)
    在只读的 07 包默认目录里。仅当目标尚无 products.json 且来源存在、且二者不同路径
    时拷贝一次; 已有目录(含 /sync 同步来的 products.db)则原样保留, 不覆盖。
    """
    target = config.catalog_file
    if target.exists():
        return
    source = default_catalog_path()
    try:
        if source.resolve() == target.resolve():
            return
    except OSError:
        pass
    if not source.is_file():
        # 来源缺失(未随包 ship): ProductCatalog 会回退到内置 DEFAULT_CATALOG, 无需拷贝。
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(source.read_bytes())


def create_server(config: AggregatorConfig) -> ReusableThreadingHTTPServer:
    config.devices_dir.mkdir(parents=True, exist_ok=True)
    bootstrap_catalog_seed(config)
    registry = StoreRegistry(config)
    handler = type("BoundAggregatorHandler", (AggregatorHandler,), {"config": config, "registry": registry})
    server = ReusableThreadingHTTPServer((config.host, config.port), handler)
    server.aggregator_config = config  # type: ignore[attr-defined]
    server.aggregator_registry = registry  # type: ignore[attr-defined]
    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="P17 cloud aggregator service")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    args = parser.parse_args()

    config = config_from_env()
    if args.host is not None:
        config.host = args.host
    if args.port is not None:
        config.port = args.port
    # 云端权威后台强制强口令(实施计划 模块4): 空或 admin123 拒绝启动。
    require_strong_admin_password(config.admin_password)
    # 写入端点鉴权 token 同样强制非空/非占位符, 杜绝无鉴权写权威库。
    # 回写 strip 后的值: 守卫返回去首尾空白的 token, 必须让运行期比对用同一份,
    # 否则配置带空白时启动通过、请求却因 expected 仍含空白而全部 401。
    config.ingest_token = require_ingest_token(config.ingest_token)

    server = create_server(config)
    host, port = server.server_address
    print("P17 cloud aggregator listening on http://%s:%d" % (host, port), flush=True)
    print("data_dir=%s domain=*.%s" % (config.data_dir, config.public_domain_suffix), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
