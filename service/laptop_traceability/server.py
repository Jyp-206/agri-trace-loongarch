from __future__ import annotations

import base64
import hashlib
import hmac
import html
import importlib.util
import json
import math
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlencode, urlparse
from urllib.request import Request, urlopen

from .ai_advice import AdviceConfig, AdviceGenerator, build_template_advice
from .admin_pages import render_admin_page
from .product_catalog import ProductCatalog, default_catalog_path
from .visual_match import match_product


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp"}
WEATHER_TIMEOUT_SECONDS = 10.0
WEATHER_ONLY_TIMEOUT_SECONDS = 4.0
CITY_LOOKUP_TIMEOUT_SECONDS = 3.0
ENVIRONMENT_CACHE_SECONDS = 300.0
ENVIRONMENT_CACHE: dict[tuple[str, float, float], tuple[float, dict]] = {}
DEFAULT_ADMIN_SESSION_SECONDS = 12 * 60 * 60

ADMIN_SUBPAGES = {
    "/admin/products",
    "/admin/products/dashboard",
    "/admin/products/products",
    "/admin/products/batches",
    "/admin/products/log",
    "/admin/products/records",
}


ADMIN_LOGIN_HTML = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>产品仓库管理登录</title>
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{min-height:100vh;display:flex;align-items:center;justify-content:center;background:#eef3f0;font-family:system-ui,sans-serif;color:#19352b;padding:24px}
.warehouse-login{width:min(420px,100%);background:#fff;border:1px solid #d8e2dc;border-radius:8px;padding:28px;box-shadow:0 14px 32px rgba(20,48,36,.12)}
.warehouse-login h1{font-size:24px;margin-bottom:8px}
.warehouse-login p{color:#60726a;font-size:14px;margin-bottom:22px}
.warehouse-login label{display:flex;flex-direction:column;gap:6px;color:#40544b;font-size:14px}
.warehouse-login input{height:42px;border:1px solid #cbd8d1;border-radius:6px;padding:0 12px;font-size:16px}
.warehouse-login button{width:100%;height:42px;margin-top:16px;border:0;border-radius:6px;background:#246b4b;color:#fff;font-size:16px;cursor:pointer}
.warehouse-login .error{min-height:20px;margin-top:12px;color:#b42318;font-size:14px}
</style></head><body>
<main class="warehouse-login">
<h1>进入产品仓库管理系统</h1>
<p>登录后才能查看和维护产品档案、批次库存与操作记录。</p>
<label>管理密码<input id="admin-password" type="password" autocomplete="current-password" autofocus></label>
<button type="button" onclick="login()">登录</button>
<div class="error" id="login-error"></div>
</main>
<script>
function login(){
var password=document.getElementById("admin-password").value;
fetch("/admin/products/login",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({password:password})}).then(function(r){return r.json().then(function(d){return{ok:r.ok,data:d};});}).then(function(result){if(result.ok&&result.data.ok){sessionStorage.setItem("warehouse_admin_tab","1");window.location="/admin/products";return;}document.getElementById("login-error").textContent=(result.data&&result.data.error)||"登录失败";}).catch(function(){document.getElementById("login-error").textContent="登录请求失败";});
}
document.getElementById("admin-password").addEventListener("keydown",function(event){if(event.key==="Enter")login();});
</script></body></html>"""


@dataclass(frozen=True)
class TraceabilityConfig:
    data_dir: Path
    public_base_url: str
    host: str = "0.0.0.0"
    port: int = 18080
    upload_token: str = ""
    admin_password: str = "admin123"
    admin_session_seconds: int = DEFAULT_ADMIN_SESSION_SECONDS
    product_catalog_file: Path | None = None
    advice_config: AdviceConfig | None = None

    def normalized(self) -> "TraceabilityConfig":
        return TraceabilityConfig(
            data_dir=Path(self.data_dir).resolve(),
            public_base_url=self.public_base_url.rstrip("/"),
            host=self.host,
            port=self.port,
            upload_token=self.upload_token,
            admin_password=self.admin_password,
            admin_session_seconds=max(0, int(self.admin_session_seconds or 0)),
            product_catalog_file=(
                Path(self.product_catalog_file).resolve()
                if self.product_catalog_file is not None
                else None
            ),
            advice_config=self.advice_config,
        )


class TraceabilityStore:
    def __init__(self, config: TraceabilityConfig):
        self.config = config.normalized()
        self.base = self.config.data_dir
        self.uploads = self.base / "uploads"
        self.generated = self.base / "generated"
        self.logs = self.base / "logs"
        self.history_file = self.generated / "history.jsonl"
        self.current_record_file = self.generated / "current_record_id.txt"
        self.latest_qr = self.generated / "latest_qr.png"
        self.latest_payload = self.generated / "latest_qr_payload.txt"
        self.log_file = self.logs / "server.log"
        self.lock = threading.RLock()
        self._log_lock = threading.Lock()
        self._log_handle = None
        self.catalog = ProductCatalog(self.config.product_catalog_file or default_catalog_path())
        self.advice_generator = AdviceGenerator(self.config.advice_config or AdviceConfig())
        self._merged_cache: list[dict] | None = None
        self._merged_cache_sig: tuple[int, int, int] | None = None
        self.ensure_dirs()

    def ensure_dirs(self) -> None:
        for path in (self.base, self.uploads, self.generated, self.logs):
            path.mkdir(parents=True, exist_ok=True)

    def log(self, message: str) -> None:
        line = f"{now_iso()} {message}"
        # Keep a single long-lived append handle instead of open()/close() per
        # request. On the single-core board with eMMC storage, the previous
        # per-call open + flush=True caused occasional write stalls that showed
        # up as latency spikes under polling load. We still flush each line so
        # the on-disk log stays current (same durability as the old close()),
        # but avoid the repeated syscalls. logs/ remains the source of truth.
        with self._log_lock:
            print(line)
            try:
                if self._log_handle is None:
                    self.ensure_dirs()
                    self._log_handle = self.log_file.open("a", encoding="utf-8")
                self._log_handle.write(line + "\n")
                self._log_handle.flush()
            except OSError:
                # Never let logging I/O break request handling; retry next call.
                try:
                    if self._log_handle is not None:
                        self._log_handle.close()
                except OSError:
                    pass
                self._log_handle = None

    def close(self) -> None:
        """Release the long-lived append log handle.

        The handle in log() is kept open for the store's lifetime to avoid
        per-request open/close syscalls on the board. Long-running processes
        exit and let the OS reclaim it, but short-lived owners (tests, one-shot
        tools) should release it explicitly so the file is not left dangling.
        Idempotent and safe to call more than once; acquires the same
        _log_lock that log() uses to avoid racing a concurrent write.
        """
        with self._log_lock:
            handle, self._log_handle = self._log_handle, None
            if handle is not None:
                try:
                    handle.close()
                except OSError:
                    pass

    def append_event(self, event: dict) -> None:
        with self.lock:
            self.ensure_dirs()
            with self.history_file.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")

    def set_current_record(self, record_id: str) -> None:
        with self.lock:
            self.ensure_dirs()
            self.current_record_file.write_text(record_id, encoding="utf-8")

    def clear_current_record(self) -> None:
        with self.lock:
            try:
                self.current_record_file.unlink()
            except FileNotFoundError:
                pass

    def latest_record_id(self) -> str:
        with self.lock:
            if self.current_record_file.is_file():
                value = self.current_record_file.read_text(encoding="utf-8").strip()
                if value:
                    return value
        return ""

    def record_upload(
        self,
        record_id: str,
        saved: list[dict],
        kind: str = "unknown",
        harvest_time: str = "",
        product_tag_id: str = "",
    ) -> None:
        self.append_event(
            {
                "id": record_id,
                "kind": kind or "unknown",
                "upload_time": now_iso(),
                "harvest_time": str(harvest_time or "").strip(),
                "product_tag_id": str(product_tag_id or "").strip(),
                "photos": saved,
                "source": "upload",
            }
        )
        self.set_current_record(record_id)

    def record_complete(
        self,
        record_id: str,
        kind: str,
        qr_file: str,
        qr_payload: str,
        batch_id: str = "",
        harvest_time: str = "",
    ) -> None:
        completed_at = now_iso()
        self.append_event(
            {
                "id": record_id,
                "kind": kind or "unknown",
                "complete_time": completed_at,
                "package_time": completed_at,
                "harvest_time": str(harvest_time or "").strip(),
                "qr_file": qr_file,
                "qr_mode": "real",
                "qr_payload": qr_payload,
                "public_url": qr_payload,
                "batch_id": batch_id,
                "source": "complete",
            }
        )
        self.set_current_record(record_id)

    def record_product_confirmation(
        self,
        record_id: str,
        product_tag_id: str,
        confirmed_by: str = "operator",
        product_confirmed: bool = True,
    ) -> None:
        self.append_event(
            {
                "id": record_id,
                "product_tag_id": product_tag_id,
                "product_confirmed": bool(product_confirmed),
                "product_confirmed_by": confirmed_by or "operator",
                "source": "product_confirmation",
            }
        )

    def record_scan(self, record_id: str) -> None:
        self.append_event({"id": record_id, "scan_time": now_iso(), "source": "scan"})

    def record_consumer_context(self, record_id: str, consumer_context: dict) -> None:
        item = dict(consumer_context)
        item["record_id"] = record_id
        self.append_event(
            {
                "id": record_id,
                "consumer_context": item,
                "source": "consumer_context",
            }
        )

    def record_ai_advice(self, record_id: str, advice: dict) -> None:
        self.append_event(
            {
                "id": record_id,
                "ai_advice": dict(advice),
                "source": "ai_advice",
            }
        )

    def record_recognition(self, record_id: str, recognition: dict) -> None:
        self.append_event(
            {
                "id": record_id,
                "recognition": dict(recognition),
                "source": "recognition",
            }
        )

    def events(self) -> list[dict]:
        if not self.history_file.is_file():
            return []
        result = []
        with self.lock:
            lines = self.history_file.read_text(encoding="utf-8").splitlines()
        for line in lines:
            if not line.strip():
                continue
            try:
                result.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return result

    def _history_signature(self) -> tuple[int, int, int]:
        try:
            stat = self.history_file.stat()
            file_part = (stat.st_mtime_ns, stat.st_size)
        except FileNotFoundError:
            file_part = (0, 0)
        return (file_part[0], file_part[1], self.catalog.revision())

    def _merged_records(self) -> list[dict]:
        """Return the fully merged + enriched record list, cached by history signature.

        The signature combines history.jsonl (mtime_ns, size) with the product
        catalog revision, so the cache invalidates both when a new event is
        appended and when product/batch data (used during enrichment) changes.
        """
        with self.lock:
            signature = self._history_signature()
            if self._merged_cache is not None and self._merged_cache_sig == signature:
                return self._merged_cache

            merged: dict[str, dict] = {}
            order = 0
            for event in self.events():
                record_id = str(event.get("id", "")).strip()
                if not record_id:
                    continue
                order += 1
                record = merged.setdefault(record_id, empty_record(record_id))
                record["_order"] = order
                source = event.get("source")
                if source == "upload":
                    record["upload_time"] = event.get("upload_time", record["upload_time"])
                    if event.get("harvest_time"):
                        record["harvest_time"] = event.get("harvest_time", "")
                    if event.get("product_tag_id"):
                        record["product_tag_id"] = event.get("product_tag_id", "")
                    record["kind"] = event.get("kind") or record.get("kind", "unknown")
                    photos = event.get("photos") or []
                    if photos:
                        record["photos"] = photos
                elif source == "complete":
                    record["kind"] = event.get("kind") or record.get("kind", "unknown")
                    record["complete_time"] = event.get("complete_time", "")
                    record["package_time"] = event.get("package_time") or event.get("complete_time", "")
                    if event.get("harvest_time"):
                        record["harvest_time"] = event.get("harvest_time", "")
                    record["qr_file"] = event.get("qr_file", "")
                    record["qr_mode"] = event.get("qr_mode", "")
                    record["qr_payload"] = event.get("qr_payload", "")
                    record["public_url"] = event.get("public_url") or event.get("qr_payload", "")
                    if event.get("batch_id"):
                        record["batch_id"] = event.get("batch_id", "")
                    if event.get("product_tag_id"):
                        record["product_tag_id"] = event.get("product_tag_id", "")
                        record["product_confirmed"] = bool(event.get("product_confirmed", False))
                        record["product_confirmed_by"] = event.get("product_confirmed_by", "")
                elif source == "scan":
                    record["scan_count"] = int(record.get("scan_count", 0)) + 1
                    record["last_scan_time"] = event.get("scan_time", "")
                elif source == "product_confirmation":
                    record["product_tag_id"] = event.get("product_tag_id", "")
                    record["product_confirmed"] = bool(event.get("product_confirmed", False))
                    record["product_confirmed_by"] = event.get("product_confirmed_by", "")
                elif source == "recognition":
                    record["recognition"] = event.get("recognition", {})
                elif source == "consumer_context":
                    record["consumer_context"] = event.get("consumer_context", {})
                elif source == "ai_advice":
                    record["ai_advice"] = event.get("ai_advice", {})
                else:
                    record.update(event)

            enriched = []
            for record_id, record in merged.items():
                item = dict(record)
                order_value = item.pop("_order", 0)
                stage, stage_label = record_stage(item)
                item["photo_count"] = len(item.get("photos") or [])
                item["filenames"] = [p.get("name", "") for p in item.get("photos", [])]
                item["filename"] = item["filenames"][0] if item["filenames"] else ""
                item["public_url"] = item.get("public_url") or self.public_view_url(record_id)
                product = self.catalog.product_for_record(item)
                item["product"] = product
                if not item.get("product_tag_id"):
                    item["product_tag_id"] = product.get("product_tag_id", "")
                item["display_name"] = product.get("display_name", item.get("kind", "unknown"))
                if stage != "uploaded":
                    if not item.get("batch_id"):
                        item["batch_id"] = product.get("batch_id", "")
                    if not item.get("harvest_time"):
                        item["harvest_time"] = product.get("harvest_time", "")
                    if not item.get("package_time"):
                        item["package_time"] = item.get("complete_time", "") or product.get("package_time", "")
                item["record_stage"] = stage
                item["record_stage_label"] = stage_label
                item["_order"] = order_value
                enriched.append(item)

            enriched.sort(key=lambda item: item.get("_order", 0), reverse=True)
            self._merged_cache = enriched
            self._merged_cache_sig = signature
            return enriched

    def records(self, kind: str | None = "", limit: int | str | None = 50) -> list[dict]:
        kind_filter = normalize_kind(kind)
        result = []
        for item in self._merged_records():
            if kind_filter and item.get("kind") != kind_filter:
                continue
            clean = dict(item)
            clean.pop("_order", None)
            result.append(clean)
        return result[:normalize_limit(limit)]

    def all_records(self) -> list[dict]:
        """Return every merged record (no limit), newest first. For admin queries."""
        result = []
        for item in self._merged_records():
            clean = dict(item)
            clean.pop("_order", None)
            result.append(clean)
        return result

    def find_record(self, record_id: str) -> dict | None:
        target = str(record_id or "").strip()
        for item in self._merged_records():
            if item.get("id") == target:
                clean = dict(item)
                clean.pop("_order", None)
                return clean
        return None

    def events_for_record(self, record_id: str) -> list[dict]:
        target = str(record_id or "").strip()
        result = []
        for index, event in enumerate(self.events(), 1):
            if str(event.get("id", "")).strip() != target:
                continue
            item = dict(event)
            item["_line"] = index
            result.append(item)
        return result

    def completed_record_counts_by_product(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for record in self._merged_records():
            if not record.get("complete_time"):
                continue
            product_id = str(record.get("product_tag_id") or "").strip()
            if not product_id:
                continue
            counts[product_id] = counts.get(product_id, 0) + 1
        return counts

    def public_view_url(self, record_id: str) -> str:
        return f"{self.config.public_base_url}/view/{quote(record_id, safe='')}"

    def save_qr(self, record_id: str, png: bytes, payload: str) -> str:
        safe_id = safe_name(record_id)
        name = f"qr_{safe_id}.png"
        payload_name = f"qr_{safe_id}_payload.txt"
        target = self.generated / name
        target.write_bytes(png)
        self.latest_qr.write_bytes(png)
        (self.generated / payload_name).write_text(payload + "\n", encoding="utf-8")
        self.latest_payload.write_text(payload + "\n", encoding="utf-8")
        return f"generated/{name}"


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def parse_display_time(value: object) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            pass
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def transport_duration_text(start: object, end: object) -> str:
    start_time = parse_display_time(start)
    end_time = parse_display_time(end)
    if start_time is None or end_time is None:
        return "待扫码后计算"
    seconds = int((end_time - start_time).total_seconds())
    if seconds < 0:
        return "刚采收"
    hours, remainder = divmod(seconds, 3600)
    minutes = remainder // 60
    if hours >= 48:
        days = hours // 24
        remaining_hours = hours % 24
        if remaining_hours:
            return "约 %s 天 %s 小时" % (days, remaining_hours)
        return "约 %s 天" % days
    if hours:
        return "约 %s 小时%s" % (hours, " %s 分钟" % minutes if minutes else "")
    return "约 %s 分钟" % minutes


def timestamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S_%f")


def new_record_id() -> str:
    # 仅在上游(板端)未携带 record_id 时由本服务发号; 带上配网分配的 DEVICE_ID
    # 作为命名空间前缀以保证多设备全局唯一, 未配置时回退原格式保持向后兼容。
    device = os.environ.get("DEVICE_ID", "").strip()
    ts = datetime.now().strftime("%Y%m%d%H%M%S%f")
    return "T%s-%s" % (device, ts) if device else "T%s" % ts


def empty_record(record_id: str) -> dict:
    return {
        "id": record_id,
        "kind": "unknown",
        "upload_time": "",
        "complete_time": "",
        "qr_file": "",
        "qr_mode": "",
        "qr_payload": "",
        "public_url": "",
        "photos": [],
        "photo_count": 0,
        "scan_count": 0,
        "last_scan_time": "",
        "harvest_time": "",
        "package_time": "",
        "product_tag_id": "",
        "product_confirmed": False,
        "product_confirmed_by": "",
        "batch_id": "",
        "recognition": {},
        "consumer_context": {},
        "ai_advice": {},
    }


def safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(name)).strip("._") or "upload.bin"


def safe_static_name(value: object) -> str:
    raw = str(value or "").replace("\\", "/").rsplit("/", 1)[-1]
    if not raw or raw != safe_name(raw):
        return ""
    return raw


def normalize_kind(kind: str | None) -> str:
    value = (kind or "").strip()
    if value in {"", "全部", "all", "ALL", "*"}:
        return ""
    return value


def normalize_limit(limit: int | str | None) -> int:
    try:
        value = int(limit) if limit is not None else 50
    except (TypeError, ValueError):
        value = 50
    return max(1, min(500, value))


def content_type_for_name(name: str) -> str:
    lower = name.lower()
    if lower.endswith((".jpg", ".jpeg")):
        return "image/jpeg"
    if lower.endswith(".png"):
        return "image/png"
    if lower.endswith(".gif"):
        return "image/gif"
    if lower.endswith(".webp"):
        return "image/webp"
    if lower.endswith(".txt"):
        return "text/plain; charset=utf-8"
    return "application/octet-stream"


def is_display_image(name: str) -> bool:
    return Path(name).suffix.lower() in IMAGE_EXTENSIONS


def parse_multipart(body: bytes, content_type: str) -> tuple[list[dict], dict[str, str]]:
    marker = "boundary="
    if marker not in content_type:
        return [], {}
    boundary = content_type.split(marker, 1)[1].split(";", 1)[0].strip().strip('"')
    boundary_bytes = ("--" + boundary).encode("utf-8", errors="replace")
    files = []
    fields: dict[str, str] = {}
    for raw_part in body.split(boundary_bytes):
        part = raw_part.strip()
        if not part or part == b"--":
            continue
        if part.endswith(b"--"):
            part = part[:-2].strip()
        if b"\r\n\r\n" not in part:
            continue
        header, data = part.split(b"\r\n\r\n", 1)
        data = data.rstrip(b"\r\n")
        header_text = header.decode("utf-8", errors="replace")
        name_match = re.search(r'name="([^"]*)"', header_text)
        field_name = name_match.group(1) if name_match else "file"
        filename_match = re.search(r'filename="([^"]*)"', header_text)
        if filename_match:
            files.append(
                {
                    "field": field_name,
                    "filename": safe_name(filename_match.group(1)),
                    "data": data,
                    "content_type": parse_part_content_type(header_text),
                }
            )
        else:
            fields[field_name] = data.decode("utf-8", errors="replace")
    return files, fields


def parse_part_content_type(header_text: str) -> str:
    match = re.search(r"(?im)^Content-Type:\s*([^\r\n]+)", header_text)
    return match.group(1).strip() if match else "application/octet-stream"


def json_bytes(payload: dict) -> bytes:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")


ADMIN_COOKIE_NAME = "warehouse_admin"
ADMIN_SESSION_FUTURE_SKEW_SECONDS = 300
REVOKED_ADMIN_SESSION_TOKENS: set[str] = set()
ADMIN_SESSION_LOCK = threading.Lock()


def admin_session_signature(password: str, issued_at: int, nonce: str) -> str:
    secret = ("warehouse-admin:" + str(password or "")).encode("utf-8")
    message = ("%s:%s" % (int(issued_at), nonce)).encode("ascii")
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


def admin_session_token(
    password: str,
    issued_at: int | None = None,
    nonce: str | None = None,
) -> str:
    issued = int(time.time() if issued_at is None else issued_at)
    session_nonce = nonce or secrets.token_urlsafe(16)
    return "%s.%s.%s" % (
        issued,
        session_nonce,
        admin_session_signature(password, issued, session_nonce),
    )


def is_valid_admin_session_token(token: str, password: str, session_seconds: int) -> bool:
    token = str(token or "")
    with ADMIN_SESSION_LOCK:
        if token in REVOKED_ADMIN_SESSION_TOKENS:
            return False
    try:
        issued_text, nonce, signature = token.split(".", 2)
        issued = int(issued_text)
    except (TypeError, ValueError):
        return False
    expected = admin_session_signature(password, issued, nonce)
    if not hmac.compare_digest(signature, expected):
        return False
    now = time.time()
    if issued - now > ADMIN_SESSION_FUTURE_SKEW_SECONDS:
        return False
    if session_seconds > 0 and now - issued > session_seconds:
        return False
    return True


def revoke_admin_session_token(token: str) -> None:
    token = str(token or "").strip()
    if not token:
        return
    with ADMIN_SESSION_LOCK:
        REVOKED_ADMIN_SESSION_TOKENS.add(token)


def parse_cookie_header(header: str) -> dict[str, str]:
    cookies: dict[str, str] = {}
    for part in str(header or "").split(";"):
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        cookies[key.strip()] = unquote(value.strip())
    return cookies


def make_qr_png(payload: str) -> bytes:
    try:
        import qrcode  # type: ignore

        image = qrcode.make(payload)
        import io

        out = io.BytesIO()
        image.save(out, format="PNG")
        return out.getvalue()
    except Exception:
        return make_qr_png_with_board_generator(payload)


def make_qr_png_with_board_generator(payload: str) -> bytes:
    here = Path(__file__).resolve()
    source = here.parents[2] / "04_board_local_service" / "board_local_server" / "p12_3_board_local_server_qr.py"
    if not source.is_file():
        source = here.parents[3] / "04_board_local_service" / "board_local_server" / "p12_3_board_local_server_qr.py"
    if not source.is_file():
        source = here.parents[2] / "board" / "local_service_dev" / "p12_3_board_local_server_qr.py"
    if not source.is_file():
        source = here.parents[2] / "board" / "local_service_freeze" / "p12_3_board_local_server_qr.py"
    if not source.is_file():
        source = here.parent / "qr_generator.py"
    if not source.is_file():
        raise RuntimeError("QR generator not found and qrcode package is unavailable")
    cwd = Path.cwd()
    try:
        spec = importlib.util.spec_from_file_location("_p17_board_qr_generator", source)
        if spec is None or spec.loader is None:
            raise RuntimeError("failed to load QR generator spec")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.make_qr_png(payload)
    finally:
        os.chdir(cwd)


def static_file(path: str, prefix: str, directory: Path) -> tuple[str, bytes] | None:
    if not path.startswith(prefix):
        return None
    raw = unquote(path[len(prefix):])
    if "/" in raw or "\\" in raw:
        return None
    name = safe_static_name(raw)
    if not name:
        return None
    target = directory / name
    if not target.is_file():
        return None
    return content_type_for_name(name), target.read_bytes()


def photo_url(photo: dict) -> str:
    return "/uploads/%s" % quote(str(photo.get("name", "")), safe="")


def generated_url(qr_file: str) -> str:
    return "/generated/%s" % quote(safe_static_name(qr_file), safe="")


def image_data_uri(directory: Path, name: str) -> str:
    safe = safe_static_name(name)
    if not safe or not is_display_image(safe):
        return ""
    target = directory / safe
    if not target.is_file():
        return ""
    encoded = base64.b64encode(target.read_bytes()).decode("ascii")
    return "data:%s;base64,%s" % (content_type_for_name(safe), encoded)


def record_api_target(path: str) -> tuple[str, str] | None:
    prefix = "/api/records/"
    if not path.startswith(prefix):
        return None
    rest = path[len(prefix):]
    if "/" not in rest:
        return None
    record_id, action = rest.split("/", 1)
    record_id = unquote(record_id).strip()
    action = action.strip("/")
    if not record_id or not action:
        return None
    return record_id, action


def _record_package_basis(record: dict) -> str:
    return str(record.get("package_time") or record.get("complete_time") or "")


RECORD_STAGE_LABELS = {
    "uploaded": "已上传",
    "generated": "已生成",
    "scanned": "已扫码",
}


def record_stage(record: dict) -> tuple[str, str]:
    try:
        scan_count = int(record.get("scan_count") or 0)
    except (TypeError, ValueError):
        scan_count = 0
    if scan_count > 0:
        stage = "scanned"
    elif record.get("qr_file") or _record_package_basis(record):
        stage = "generated"
    else:
        stage = "uploaded"
    return stage, RECORD_STAGE_LABELS[stage]


def filter_admin_records(records: list[dict], filters: dict) -> list[dict]:
    """Apply admin record-management filters to an already-merged record list."""
    search = str(filters.get("search") or "").strip().lower()
    product_tag_id = str(filters.get("product_tag_id") or "").strip()
    batch_id = str(filters.get("batch_id") or "").strip()
    kind = normalize_kind(filters.get("kind"))
    complete_from = str(filters.get("complete_from") or "").strip()
    complete_to = str(filters.get("complete_to") or "").strip()
    stage = str(filters.get("stage") or "").strip()

    result = []
    for record in records:
        if kind and record.get("kind") != kind:
            continue
        if product_tag_id and record.get("product_tag_id") != product_tag_id:
            continue
        if batch_id and batch_id.lower() not in str(record.get("batch_id") or "").lower():
            continue
        if stage and record.get("record_stage") != stage:
            continue
        if complete_from or complete_to:
            basis = _record_package_basis(record)[:10]
            if complete_from and (not basis or basis < complete_from):
                continue
            if complete_to and (not basis or basis > complete_to):
                continue
        if search:
            haystack = " ".join(
                str(record.get(field) or "")
                for field in ("id", "display_name", "product_tag_id", "batch_id")
            ).lower()
            if search not in haystack:
                continue
        result.append(record)
    return result


def env_enabled(value: str | None) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def admin_session_seconds_from_env(value: str | None) -> int:
    text = str(value or "").strip()
    if not text:
        return DEFAULT_ADMIN_SESSION_SECONDS
    try:
        seconds = int(float(text))
    except ValueError:
        return DEFAULT_ADMIN_SESSION_SECONDS
    return max(0, seconds)


def payload_bool(value: object, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    text = str(value).strip().lower()
    if not text:
        return default
    return text in {"1", "true", "yes", "on"}


def default_weather_transport(url: str, timeout: float) -> dict:
    request = Request(url, headers={"User-Agent": "P17LaptopTraceability/0.1"})
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


WEATHER_TRANSPORT = default_weather_transport


def current_environment_from_coordinates(
    latitude: object,
    longitude: object,
    transport=None,
    timeout: float = WEATHER_TIMEOUT_SECONDS,
    mode: str = "all",
    default_city: str = "",
) -> dict:
    try:
        lat = float(latitude)
        lon = float(longitude)
    except (TypeError, ValueError):
        return {"ok": False, "error": "invalid_coordinates"}
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return {"ok": False, "error": "invalid_coordinates"}

    mode = (mode or "all").strip().lower()
    if mode not in {"all", "weather", "city"}:
        mode = "all"
    cache_key = (mode, round(lat, 3), round(lon, 3))
    cached = ENVIRONMENT_CACHE.get(cache_key)
    if cached and (time.time() - cached[0]) <= ENVIRONMENT_CACHE_SECONDS:
        result = dict(cached[1])
        if mode == "weather" or result.get("city_ok"):
            result["cache"] = "hit"
            return result

    base_result = {
        "ok": False,
        "weather_ok": False,
        "city_ok": False,
        "source": "open_meteo",
        "latitude": lat,
        "longitude": lon,
        "city": "",
        "city_error": "",
        "city_source_detail": "",
        "city_provider_errors": [],
        "city_attempted_providers": [],
    }
    if mode in {"all", "city"}:
        city_timeout = min(timeout, CITY_LOOKUP_TIMEOUT_SECONDS)
        location = reverse_geocode_coordinates(
            lat,
            lon,
            transport=transport,
            timeout=city_timeout,
            amap_key=os.environ.get("P17_AMAP_KEY", "").strip() or os.environ.get("AMAP_KEY", "").strip(),
        )
        if location.get("city"):
            result = dict(base_result)
            result.update(
                {
                    "ok": mode == "city",
                    "city_ok": True,
                    "city": location["city"],
                    "adcode": location.get("adcode", ""),
                    "location_source": location.get("source", ""),
                    "location_display_name": location.get("display_name", ""),
                    "city_source_detail": location.get("source_detail", ""),
                    "city_provider_errors": location.get("provider_errors", []),
                    "city_attempted_providers": location.get("attempted_providers", []),
                }
            )
            if mode == "city":
                ENVIRONMENT_CACHE[cache_key] = (time.time(), dict(result))
                return result
            city_result = result
        else:
            city_result = dict(base_result)
            city_result.update(
                {
                    "city_ok": False,
                    "city_error": location.get("error", "city_missing"),
                    "location_source": location.get("source", ""),
                    "location_display_name": location.get("display_name", ""),
                    "city_source_detail": location.get("source_detail", ""),
                    "city_provider_errors": location.get("provider_errors", []),
                    "city_attempted_providers": location.get("attempted_providers", []),
                }
            )
            if default_city:
                city_result.update(
                    {
                        "city": default_city,
                        "city_error": city_result.get("city_error") or "demo_default_city",
                        "city_source_detail": "demo_default_city",
                    }
                )
            if mode == "city":
                city_result["ok"] = bool(city_result.get("city"))
                if city_result.get("city_ok") or city_result.get("city_source_detail") == "demo_default_city":
                    ENVIRONMENT_CACHE[cache_key] = (time.time(), dict(city_result))
                return city_result
    else:
        city_result = dict(base_result)

    if mode == "city":
        return city_result

    amap_key = os.environ.get("P17_AMAP_KEY", "").strip() or os.environ.get("AMAP_KEY", "").strip()
    adcode = city_result.get("adcode", "")
    weather_source = "amap_weather"
    temperature = None
    humidity = None
    observed_time = ""

    if amap_key and adcode:
        weather_query = urlencode({"key": amap_key, "city": adcode, "extensions": "base", "output": "JSON"})
        weather_url = "https://restapi.amap.com/v3/weather/weatherInfo?" + weather_query
        try:
            wdata = (transport or WEATHER_TRANSPORT)(weather_url, min(timeout, WEATHER_ONLY_TIMEOUT_SECONDS))
            lives = (wdata.get("lives") or [{}])[0] if str(wdata.get("status") or "") == "1" else {}
            temp_val = lives.get("temperature")
            if temp_val is not None and temp_val != "":
                temperature = float(temp_val)
                humidity = int(lives.get("humidity") or 0)
                observed_time = str(lives.get("reporttime") or "")
        except Exception:
            pass

    if temperature is None:
        query = urlencode({"latitude": "%.6f" % lat, "longitude": "%.6f" % lon, "current": "temperature_2m,relative_humidity_2m", "timezone": "auto"})
        url = "https://api.open-meteo.com/v1/forecast?" + query
        weather_source = "open_meteo"
        try:
            data = (transport or WEATHER_TRANSPORT)(url, min(timeout, WEATHER_ONLY_TIMEOUT_SECONDS))
            current = data.get("current") or {}
            temperature = current.get("temperature_2m")
            humidity = current.get("relative_humidity_2m")
            observed_time = str(current.get("time") or "")
        except Exception:
            pass

    if temperature in {None, ""} or humidity in {None, ""}:
        result = dict(base_result)
        result.update({
            "ok": False, "weather_ok": False,
            "city_ok": bool(city_result.get("city_ok", False)),
            "error": "weather_request_failed",
            "city": city_result.get("city", ""),
            "city_error": city_result.get("city_error", ""),
            "city_source_detail": city_result.get("city_source_detail", ""),
            "city_provider_errors": city_result.get("city_provider_errors", []),
            "city_attempted_providers": city_result.get("city_attempted_providers", []),
        })
        return result

    result = {
        "ok": True, "weather_ok": True,
        "city_ok": bool(city_result.get("city_ok", False)),
        "source": weather_source,
        "latitude": lat, "longitude": lon,
        "temperature_c": round(float(temperature), 1),
        "humidity_percent": int(round(float(humidity))),
        "observed_time": observed_time,
        "city": city_result.get("city", ""),
        "city_error": city_result.get("city_error", ""),
        "city_source_detail": city_result.get("city_source_detail", ""),
        "city_provider_errors": city_result.get("city_provider_errors", []),
        "city_attempted_providers": city_result.get("city_attempted_providers", []),
    }
    if city_result.get("location_source"):
        result["location_source"] = city_result.get("location_source", "")
    if city_result.get("location_display_name"):
        result["location_display_name"] = city_result.get("location_display_name", "")
    if mode == "weather" or result.get("city_ok"):
        ENVIRONMENT_CACHE[cache_key] = (time.time(), dict(result))
    return result


def reverse_geocode_coordinates(
    latitude: float,
    longitude: float,
    transport=None,
    timeout: float = WEATHER_TIMEOUT_SECONDS,
    amap_key: str = "",
) -> dict:
    transport_func = transport or WEATHER_TRANSPORT
    errors = []
    attempted = []
    if amap_key:
        attempted.append("amap_web_service")
        amap = reverse_geocode_amap(latitude, longitude, amap_key, transport=transport_func, timeout=timeout)
        if amap.get("city"):
            amap["provider_errors"] = []
            amap["attempted_providers"] = attempted
            return amap
        errors.append(amap.get("error", "amap_failed"))

    attempted.append("nominatim_openstreetmap")
    nominatim = reverse_geocode_nominatim(latitude, longitude, transport=transport_func, timeout=timeout)
    if nominatim.get("city"):
        nominatim["provider_errors"] = errors
        nominatim["attempted_providers"] = attempted
        return nominatim
    errors.append(nominatim.get("error", "reverse_geocode_failed"))
    result = dict(nominatim)
    result["error"] = "reverse_geocode_failed"
    result["provider_errors"] = errors
    result["attempted_providers"] = attempted
    return result


def reverse_geocode_amap(
    latitude: float,
    longitude: float,
    amap_key: str,
    transport=None,
    timeout: float = WEATHER_TIMEOUT_SECONDS,
) -> dict:
    gcj_lat, gcj_lon = wgs84_to_gcj02(latitude, longitude)
    query = urlencode(
        {
            "key": amap_key,
            "location": "%.6f,%.6f" % (gcj_lon, gcj_lat),
            "extensions": "base",
            "output": "JSON",
            "radius": "1000",
        }
    )
    url = "https://restapi.amap.com/v3/geocode/regeo?" + query
    try:
        data = (transport or WEATHER_TRANSPORT)(url, timeout)
        if str(data.get("status") or "") != "1":
            return {
                "ok": False,
                "source": "amap_web_service",
                "error": "amap_%s" % str(data.get("info") or "request_failed").lower(),
            }
        regeocode = data.get("regeocode") or {}
        address = regeocode.get("addressComponent") or {}
        city = first_non_empty(
            component_text(address.get("city")),
            component_text(address.get("province")),
            component_text(address.get("district")),
        )
        return {
            "ok": bool(city),
            "source": "amap_web_service",
            "city": city,
            "adcode": str(address.get("adcode") or ""),
            "display_name": str(regeocode.get("formatted_address") or ""),
            "source_detail": "amap_address_component" if city else "",
            "error": "" if city else "city_missing",
        }
    except Exception:
        return {"ok": False, "source": "amap_web_service", "error": "amap_request_failed"}


def reverse_geocode_nominatim(
    latitude: float,
    longitude: float,
    transport=None,
    timeout: float = WEATHER_TIMEOUT_SECONDS,
) -> dict:
    query = urlencode(
        {
            "format": "jsonv2",
            "lat": "%.6f" % latitude,
            "lon": "%.6f" % longitude,
            "accept-language": "zh-CN",
            "addressdetails": "1",
            "zoom": "10",
        }
    )
    url = "https://nominatim.openstreetmap.org/reverse?" + query
    try:
        data = (transport or WEATHER_TRANSPORT)(url, timeout)
        address = data.get("address") or {}
        city = first_non_empty(
            address.get("city"),
            address.get("town"),
            address.get("county"),
            address.get("municipality"),
            address.get("state"),
            address.get("village"),
        )
        source_detail = "address"
        display_name = str(data.get("display_name") or "")
        if not city:
            city = city_from_display_name(display_name)
            source_detail = "display_name_fallback" if city else ""
        return {
            "ok": bool(city),
            "source": "nominatim_openstreetmap",
            "city": city,
            "display_name": display_name,
            "source_detail": source_detail,
            "error": "" if city else "city_missing",
        }
    except Exception:
        return {"ok": False, "source": "nominatim_openstreetmap", "error": "reverse_geocode_failed"}


def component_text(value: object) -> str:
    if isinstance(value, list):
        return str(value[0]).strip() if value else ""
    return str(value or "").strip()


def city_from_display_name(display_name: str) -> str:
    parts = [part.strip() for part in str(display_name or "").split(",") if part.strip()]
    for suffix in ("市", "州", "盟"):
        for part in parts:
            if part.endswith(suffix):
                return part
    for part in parts:
        if part not in {"中国", "China"} and not part.endswith("省"):
            return part
    return ""


def wgs84_to_gcj02(latitude: float, longitude: float) -> tuple[float, float]:
    if not in_mainland_china(latitude, longitude):
        return latitude, longitude
    a = 6378245.0
    ee = 0.00669342162296594323
    d_lat = transform_lat(longitude - 105.0, latitude - 35.0)
    d_lon = transform_lon(longitude - 105.0, latitude - 35.0)
    rad_lat = latitude / 180.0 * math.pi
    magic = math.sin(rad_lat)
    magic = 1 - ee * magic * magic
    sqrt_magic = math.sqrt(magic)
    d_lat = (d_lat * 180.0) / ((a * (1 - ee)) / (magic * sqrt_magic) * math.pi)
    d_lon = (d_lon * 180.0) / (a / sqrt_magic * math.cos(rad_lat) * math.pi)
    return latitude + d_lat, longitude + d_lon


def in_mainland_china(latitude: float, longitude: float) -> bool:
    return 0.8293 <= latitude <= 55.8271 and 72.004 <= longitude <= 137.8347


def transform_lat(x: float, y: float) -> float:
    ret = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y
    ret += 0.2 * math.sqrt(abs(x))
    ret += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    ret += (20.0 * math.sin(y * math.pi) + 40.0 * math.sin(y / 3.0 * math.pi)) * 2.0 / 3.0
    ret += (160.0 * math.sin(y / 12.0 * math.pi) + 320 * math.sin(y * math.pi / 30.0)) * 2.0 / 3.0
    return ret


def transform_lon(x: float, y: float) -> float:
    ret = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y
    ret += 0.1 * math.sqrt(abs(x))
    ret += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    ret += (20.0 * math.sin(x * math.pi) + 40.0 * math.sin(x / 3.0 * math.pi)) * 2.0 / 3.0
    ret += (150.0 * math.sin(x / 12.0 * math.pi) + 300.0 * math.sin(x / 30.0 * math.pi)) * 2.0 / 3.0
    return ret


def first_non_empty(*values: object) -> str:
    for value in values:
        text = str(value or "").strip()
        if text:
            return text
    return ""


def photo_layer_label(index: int) -> str:
    names = ["一", "二", "三", "四", "五", "六", "七", "八", "九", "十"]
    if 1 <= index <= len(names):
        return f"第{names[index - 1]}层"
    return f"第{index}层"


def product_quick_answer(display_name: str, product_story: str, consumer_traits: object) -> str:
    traits = [
        str(item).strip()
        for item in (consumer_traits or [])
        if str(item).strip()
    ]
    if traits:
        feature = "、".join(traits[:2])
    else:
        feature = re.split(r"[。！？.!?]", str(product_story or "").strip(), maxsplit=1)[0].strip()
    if feature:
        return f"{display_name}：{feature}"
    return display_name


def numeric_elapsed_hours(start: object, end: object) -> float | None:
    start_time = parse_display_time(start)
    end_time = parse_display_time(end)
    if start_time is None or end_time is None:
        return None
    seconds = (end_time - start_time).total_seconds()
    if seconds < 0:
        return 0.0
    return seconds / 3600


def freshness_judgment(harvest_time: object, scan_time: object, room_temp_hours: object, fallback: str) -> str:
    try:
        room_hours = float(room_temp_hours)
    except (TypeError, ValueError):
        room_hours = 0.0
    elapsed_hours = numeric_elapsed_hours(harvest_time, scan_time)
    if elapsed_hours is None or room_hours <= 0:
        return f"采后{fallback}" if fallback else "待扫码后判断"
    if elapsed_hours < room_hours * 0.5:
        return "非常新鲜"
    if elapsed_hours < room_hours:
        return "新鲜，建议尽快食用"
    if elapsed_hours < room_hours * 1.5:
        return "已接近或超出常温保存限，建议尽快处理"
    return "已明显超出常温保存时限，食用前请仔细检查品质状态"


def _freshness_level(harvest_time: object, scan_time: object, room_temp_hours: object) -> str:
    """返回 'fresh' / 'near_limit' / 'over_limit' / 'far_over_limit' / 'unknown'"""
    try:
        room_hours = float(room_temp_hours)
    except (TypeError, ValueError):
        room_hours = 0.0
    elapsed_hours = numeric_elapsed_hours(harvest_time, scan_time)
    if elapsed_hours is None or room_hours <= 0:
        return "unknown"
    if elapsed_hours < room_hours * 0.5:
        return "fresh"
    if elapsed_hours < room_hours:
        return "near_limit"
    if elapsed_hours < room_hours * 1.5:
        return "over_limit"
    return "far_over_limit"


def storage_quick_action(ideal_temperature: str, freshness_level: str = "unknown") -> str:
    if freshness_level == "far_over_limit":
        return "先检查是否变质，可食则立即冷藏并尽快食用"
    if freshness_level == "over_limit":
        if ideal_temperature:
            return "立即放入冰箱冷藏层，尽快食用"
        return "立即冷藏或放阴凉处，尽快食用"
    if ideal_temperature:
        return "放冰箱冷藏层"
    return "阴凉通风，尽快食用"


def render_view(record_id: str, store: TraceabilityStore) -> bytes:
    record = store.find_record(record_id)
    if record is None:
        body = """<!doctype html>
<html><head><meta charset="utf-8"><title>记录不存在</title></head>
<body><h1>记录不存在</h1><p>%s</p></body></html>""" % html.escape(record_id)
        return body.encode("utf-8")

    store.record_scan(record_id)
    record = store.find_record(record_id) or record
    photos = record.get("photos") or []
    figures = []
    photo_names = []
    for index, photo in enumerate(photos, 1):
        name = safe_static_name(photo.get("name", ""))
        if not name or not is_display_image(name):
            continue
        label = photo_layer_label(index)
        original = photo.get("original_name") or name
        photo_names.append(str(original))
        image_src = image_data_uri(store.uploads, name) or photo_url(photo)
        figures.append(
            """
      <figure>
        <img src="%s" alt="%s">
        <figcaption><strong>%s</strong><span>产品照片</span></figcaption>
      </figure>"""
            % (
                html.escape(image_src, quote=True),
                html.escape(label),
                html.escape(label),
            )
        )
    if not figures:
        figures.append("<p class=\"empty\">暂无图片</p>")

    qr_name = safe_static_name(record.get("qr_file", ""))
    qr_block = ""
    if qr_name:
        qr_src = image_data_uri(store.generated, qr_name) or generated_url(qr_name)
        qr_block = """<img class="qr" src="%s" alt="二维码">""" % html.escape(
            qr_src, quote=True
        )

    product = record.get("product") if isinstance(record.get("product"), dict) else {}
    if not product:
        product = store.catalog.product_for_record(record)
    storage_profile = product.get("storage_profile") or {}
    display_name = str(product.get("display_name") or record.get("display_name") or record.get("kind") or "未知产品")
    fruit_kind = str(product.get("fruit_kind") or record.get("kind") or "unknown")
    variety = str(product.get("variety") or "")
    origin = str(product.get("origin") or "")
    batch_id = str(product.get("batch_id") or "")
    harvest_time = str(record.get("harvest_time") or product.get("harvest_time") or record.get("upload_time") or "")
    product_story = str(product.get("product_story") or "")
    package_time = str(record.get("package_time") or record.get("complete_time") or product.get("package_time") or "")
    # 与 record_with_transport_duration 保持一致:
    # 板端 record_scan() 写 last_scan_time; 云端镜像 record_scan() 是 no-op,
    # 故回退到 consumer_context.scan_time(用户扫过一次后落盘), 再回退到当前时间。
    _rview_ctx = record.get("consumer_context") if isinstance(record.get("consumer_context"), dict) else {}
    scan_time = str(record.get("last_scan_time") or _rview_ctx.get("scan_time") or now_iso())
    harvest_duration = transport_duration_text(harvest_time, scan_time)
    transport_duration = transport_duration_text(package_time, scan_time)
    room_temp_hours = storage_profile.get("room_temp_hours", "")
    cold_storage_days = storage_profile.get("cold_storage_days", "")
    ideal_temperature = str(storage_profile.get("ideal_temperature_c") or "")
    humidity_note = str(storage_profile.get("humidity_note") or "保持通风，避免高温和阳光直射")
    product_confirmed = "已确认" if record.get("product_confirmed") else "未确认"
    confirmed_by = str(record.get("product_confirmed_by") or "")
    ai_advice = record.get("ai_advice") if isinstance(record.get("ai_advice"), dict) else {}

    storage_items = [
        "常温环境建议在 %s 小时内优先食用。" % room_temp_hours
        if room_temp_hours
        else "常温环境建议尽快食用。",
        "未食用时建议放入 %s°C 冷藏环境。" % ideal_temperature
        if ideal_temperature
        else "未食用时建议冷藏保存。",
        "冷藏可保存约 %s 天，建议尽早食用以保持口感。" % cold_storage_days
        if cold_storage_days
        else "冷藏后也建议尽早食用。",
        humidity_note,
    ]
    advice_items = storage_items
    risk_items = ["如果外观出现明显软烂、异味或渗液，不建议食用。"]
    advice_summary = "当前显示基础模板建议；保存环境信息后将结合扫码环境刷新建议。"
    consumer_tip = ""
    advice_source = "系统建议（待刷新）"
    advice_generated_by = ""
    if ai_advice:
        advice_summary = str(
            ai_advice.get("summary") or ai_advice.get("best_before_advice") or advice_summary
        )
        consumer_tip = str(ai_advice.get("consumer_tip") or "")
        advice_items = [
            str(item)
            for item in (ai_advice.get("storage_advice") or [])
            if str(item).strip()
        ] or storage_items
        risk_items = [
            str(item)
            for item in (ai_advice.get("risk_notes") or [])
            if str(item).strip()
        ] or risk_items
        advice_generated_by = str(ai_advice.get("generated_by") or "")
        if advice_generated_by == "deepseek":
            advice_source = "AI 智能分析"
        elif advice_generated_by == "template_fallback":
            advice_source = "系统建议"
        elif advice_generated_by:
            advice_source = advice_generated_by
    if not consumer_tip:
        tip_record = dict(record)
        tip_record["transport_duration"] = transport_duration
        template_advice = build_template_advice(product, tip_record, record.get("consumer_context") or {})
        consumer_tip = template_advice.get("consumer_tip", advice_summary)
        advice_items = [
            str(item)
            for item in (template_advice.get("storage_advice") or [])
            if str(item).strip()
        ] or advice_items
        risk_items = [
            str(item)
            for item in (template_advice.get("risk_notes") or [])
            if str(item).strip()
        ] or risk_items
    storage_list = "\n".join(
        "<li>%s</li>" % html.escape(str(item)) for item in advice_items
    )
    risk_list = "\n".join(
        "<li>%s</li>" % html.escape(str(item)) for item in risk_items
    )
    photo_names_text = "、".join(photo_names) if photo_names else "暂无"
    identity_detail = "、".join(
        item for item in (origin, variety, batch_id) if str(item).strip()
    ) or fruit_kind
    product_answer = product_quick_answer(display_name, product_story, product.get("consumer_traits") or [])
    freshness_answer = freshness_judgment(harvest_time, scan_time, room_temp_hours, harvest_duration)
    f_level = _freshness_level(harvest_time, scan_time, room_temp_hours)
    storage_answer = storage_quick_action(ideal_temperature, f_level)

    body = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>农副产品预检预视记录</title>
  <style>
    :root {
      --paper: #f6f7f2;
      --ink: #18251f;
      --muted: #68736b;
      --line: #d8ded5;
      --leaf: #2f6f4e;
      --citrus: #d28b25;
      --blue: #23627d;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      background: var(--paper);
      color: var(--ink);
      font-family: "Noto Serif SC", "Source Han Serif SC", "Microsoft YaHei", serif;
      letter-spacing: 0;
    }
    header {
      padding: 22px 18px 14px;
      border-bottom: 1px solid var(--line);
      background: #fffef8;
    }
    .wrap { max-width: 980px; margin: 0 auto; }
    .eyebrow { color: var(--leaf); font-size: 13px; font-weight: 700; }
    h1 { margin: 6px 0 8px; font-size: clamp(24px, 5vw, 42px); line-height: 1.12; }
    .subtitle { margin: 0; color: var(--muted); font-size: 14px; }
    main { padding: 18px; }
    .consumer-hero {
      display: grid;
      grid-template-columns: minmax(0, 1.1fr) minmax(260px, 0.9fr);
      gap: 16px;
      align-items: start;
    }
    .hero-photos {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
      gap: 12px;
    }
    .core-panel, .tip-panel, .trace-details, .environment-panel {
      background: #fffef8;
      border: 1px solid var(--line);
      padding: 14px;
    }
    .core-grid {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 10px;
      margin-top: 10px;
    }
    .core-item { border-top: 1px solid var(--line); padding-top: 8px; min-width: 0; }
    .core-item span { display: block; color: var(--muted); font-size: 12px; }
    .core-item strong { display: block; margin-top: 3px; font-size: 15px; word-break: break-word; }
    .quick-answer {
      border: 1px solid var(--line);
      background: var(--line);
      margin-bottom: 12px;
    }
    .quick-title {
      margin: 0;
      padding: 10px 12px;
      background: #f8fbf4;
      color: var(--leaf);
      font-size: 14px;
      font-weight: 700;
    }
    .answer-row {
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 1px;
    }
    .answer-item {
      min-height: 96px;
      padding: 12px;
      background: #fffef8;
      min-width: 0;
    }
    .answer-item span { display: block; color: var(--muted); font-size: 12px; }
    .answer-item strong {
      display: block;
      margin-top: 4px;
      font-size: 17px;
      line-height: 1.35;
      word-break: break-word;
    }
    .tip-panel { margin-top: 18px; }
    .tip-text { font-size: 15px; color: var(--ink); line-height: 1.75; }
    .trace-details { margin-top: 18px; }
    .trace-details summary, .environment-panel summary { cursor: pointer; color: var(--blue); font-weight: 700; }
    .summary {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
      gap: 1px;
      overflow: hidden;
      border: 1px solid var(--line);
      background: var(--line);
    }
    .metric { background: #fffef8; padding: 12px; min-width: 0; }
    .metric span { display: block; color: var(--muted); font-size: 12px; }
    .metric strong { display: block; margin-top: 4px; font-size: 15px; word-break: break-word; }
    .section-title { margin: 0 0 10px; font-size: 18px; line-height: 1.3; }
    .photos {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
      gap: 14px;
      margin-top: 18px;
    }
    figure {
      margin: 0;
      background: #fffef8;
      border: 1px solid var(--line);
      min-width: 0;
    }
    figure img { width: 100%%; aspect-ratio: 4 / 3; object-fit: contain; display: block; background: #eef1ea; }
    figcaption {
      display: flex;
      justify-content: space-between;
      gap: 10px;
      padding: 10px 12px;
      color: var(--muted);
      font-size: 13px;
    }
    figcaption strong { color: var(--ink); }
    .details {
      margin-top: 18px;
      display: grid;
      grid-template-columns: minmax(0, 1fr) auto;
      gap: 14px;
      align-items: start;
    }
    table { width: 100%%; border-collapse: collapse; background: #fffef8; border: 1px solid var(--line); }
    th, td { padding: 10px 12px; border-bottom: 1px solid var(--line); text-align: left; vertical-align: top; }
    th { width: 120px; color: var(--blue); font-weight: 700; }
    td { word-break: break-word; }
    .qr { width: 148px; height: 148px; background: white; border: 1px solid var(--line); padding: 8px; }
    .panel {
      margin-top: 18px;
      padding: 14px;
      background: #fffef8;
      border: 1px solid var(--line);
    }
    .panel p { margin: 0; color: var(--muted); line-height: 1.6; }
    .env-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
      gap: 10px;
      margin-top: 10px;
    }
    label { display: grid; gap: 5px; color: var(--muted); font-size: 12px; }
    input, textarea {
      width: 100%%;
      padding: 9px 10px;
      border: 1px solid var(--line);
      background: #fff;
      color: var(--ink);
      font: inherit;
      font-size: 14px;
    }
    textarea { min-height: 70px; resize: vertical; }
    .actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; }
    button {
      border: 1px solid var(--leaf);
      background: var(--leaf);
      color: white;
      padding: 9px 12px;
      font: inherit;
      font-size: 14px;
    }
    button.secondary { background: #fffef8; color: var(--leaf); }
    .status-text { margin-top: 8px; color: var(--muted); font-size: 13px; }
    .advice-list { margin: 8px 0 0; padding-left: 20px; line-height: 1.7; }
    .badge { color: var(--leaf); font-weight: 700; }
    .empty { margin: 0; padding: 18px; background: #fffef8; border: 1px solid var(--line); }
    @media (max-width: 700px) {
      .consumer-hero { grid-template-columns: 1fr; }
      .answer-row { grid-template-columns: 1fr; }
      .core-grid { grid-template-columns: 1fr; }
      .details { grid-template-columns: 1fr; }
      .qr { width: 128px; height: 128px; }
      th { width: 96px; }
    }
  </style>
</head>
<body>
  <header>
    <div class="wrap">
      <div class="eyebrow">产品追溯与食用建议</div>
      <h1>%s</h1>
      <p class="subtitle">%s</p>
    </div>
  </header>
  <main class="wrap">
    <section class="consumer-hero" data-record-id="%s">
      <div class="hero-photos">%s
      </div>
      <div class="core-panel">
        <h2 class="section-title">扫码结果</h2>
        <section class="quick-answer" aria-label="先看这三件事">
          <p class="quick-title">先看这三件事</p>
          <div class="answer-row">
            <div class="answer-item"><span>这是什么产品</span><strong>%s</strong></div>
            <div class="answer-item"><span>新鲜程度</span><strong>%s</strong></div>
            <div class="answer-item"><span>怎么保存</span><strong>%s</strong></div>
          </div>
        </section>
        <div class="core-grid">
          <div class="core-item"><span>水果种类</span><strong>%s</strong></div>
          <div class="core-item"><span>品种</span><strong>%s</strong></div>
          <div class="core-item"><span>产地</span><strong>%s</strong></div>
          <div class="core-item"><span>采收时间</span><strong>%s</strong></div>
        </div>
      </div>
    </section>
    <section class="tip-panel" id="consumer-tip">
      <h2 class="section-title">食用建议</h2>
      <p class="tip-text" id="advice-summary">%s</p>
      <ul class="advice-list" id="storage-advice-list">%s</ul>
      <ul class="advice-list" id="risk-notes-list">%s</ul>
      <p><span class="badge">建议来源</span> <span id="advice-source" data-generated-by="%s">%s</span></p>
    </section>
    <details class="panel environment environment-panel" id="consumer-context" open>
      <summary>补充环境 <span id="env-summary-text"></span></summary>
      <form id="consumer-context-form" data-record-id="%s">
        <div class="env-grid">
          <label>城市<input name="city" autocomplete="address-level2" placeholder="例如：上海"></label>
          <label>温度 °C<input name="temperature_c" inputmode="decimal" placeholder="例如：28"></label>
          <label>湿度 %%<input name="humidity_percent" inputmode="decimal" placeholder="例如：75"></label>
          <label>定位坐标<input name="location_display" readonly placeholder="点击手机定位后显示"></label>
          <label>环境说明<textarea name="manual_environment" placeholder="例如：常温偏热、室内存放"></textarea></label>
        </div>
        <input type="hidden" name="location_source" value="manual">
        <input type="hidden" name="latitude">
        <input type="hidden" name="longitude">
        <div class="actions">
          <button type="button" class="secondary" id="use-location">使用手机定位</button>
          <button type="submit">保存并刷新建议</button>
        </div>
        <p class="status-text" id="consumer-context-status">页面会尝试自动获取位置、天气并刷新建议；也可手动修正后刷新。</p>
      </form>
    </details>
    <details class="trace-details">
      <summary>追溯详情</summary>
      <section class="summary">
        <div class="metric"><span>扫码次数</span><strong>%s</strong></div>
        <div class="metric"><span>记录编号</span><strong>%s</strong></div>
        <div class="metric"><span>批次</span><strong>%s</strong></div>
        <div class="metric"><span>照片数量</span><strong>%s</strong></div>
      </section>
      <section class="details">
        <table>
          <tr><th>公网地址</th><td>%s</td></tr>
          <tr><th>原始品类</th><td>%s</td></tr>
          <tr><th>采收时间</th><td>%s</td></tr>
          <tr><th>打包时间</th><td>%s</td></tr>
          <tr><th>采后时长</th><td>%s</td></tr>
          <tr><th>运输时间 / 运输时长</th><td>%s</td></tr>
          <tr><th>扫码时间</th><td>%s</td></tr>
          <tr><th>完成时间</th><td>%s</td></tr>
          <tr><th>照片名称</th><td>%s</td></tr>
          <tr><th>产品确认</th><td><span class="badge">%s</span> %s</td></tr>
        </table>
        %s
      </section>
    </details>
  </main>
  <script>
    (function () {
      var form = document.getElementById("consumer-context-form");
      if (!form) { return; }
      var contextStatus = document.getElementById("consumer-context-status");
      var adviceSummary = document.getElementById("advice-summary");
      var storageAdviceList = document.getElementById("storage-advice-list");
      var riskNotesList = document.getElementById("risk-notes-list");
      var adviceSource = document.getElementById("advice-source");
      var contextUrl = "/api/records/%s/consumer-context";
      var adviceUrl = "/api/records/%s/ai-advice";
      var environmentUrl = "/api/environment/current";
      var productName = %s;

      function numeric(value) {
        if (value === "") { return ""; }
        var parsed = Number(value);
        return Number.isFinite(parsed) ? parsed : value;
      }

      function formPayload() {
        var data = new FormData(form);
        return {
          scan_time: new Date().toISOString(),
          location_source: data.get("location_source") || "manual",
          city: data.get("city") || "",
          latitude: numeric(data.get("latitude") || ""),
          longitude: numeric(data.get("longitude") || ""),
          location_display: data.get("location_display") || "",
          temperature_c: numeric(data.get("temperature_c") || ""),
          humidity_percent: numeric(data.get("humidity_percent") || ""),
          manual_environment: data.get("manual_environment") || ""
        };
      }

      function renderAdvice(advice) {
        if (!advice) { return; }
        var currentSource = adviceSource ? adviceSource.getAttribute("data-generated-by") : "";
        if (currentSource === "deepseek" && advice.generated_by && advice.generated_by !== "deepseek") {
          return;
        }
        adviceSummary.textContent = advice.consumer_tip || advice.summary || advice.best_before_advice || "已刷新建议。";
        if (adviceSource) {
          var generatedBy = advice.generated_by || "";
          adviceSource.setAttribute("data-generated-by", generatedBy);
          if (generatedBy === "deepseek") {
            adviceSource.textContent = "AI 智能分析";
          } else if (generatedBy === "template_fallback") {
            adviceSource.textContent = "系统建议";
          } else {
            adviceSource.textContent = generatedBy || "系统建议（待刷新）";
          }
        }
        storageAdviceList.innerHTML = "";
        (advice.storage_advice || []).forEach(function (item) {
          var li = document.createElement("li");
          li.textContent = item;
          storageAdviceList.appendChild(li);
        });
        riskNotesList.innerHTML = "";
        (advice.risk_notes || []).forEach(function (item) {
          var li = document.createElement("li");
          li.textContent = item;
          riskNotesList.appendChild(li);
        });
      }

      var envDetails = document.getElementById("consumer-context");
      var envSummaryText = document.getElementById("env-summary-text");

      function collapseEnvIfReady() {
        var city = form.elements.city.value;
        var temp = form.elements.temperature_c.value;
        var hum = form.elements.humidity_percent.value;
        if (city && temp && hum) {
          envSummaryText.textContent = "（" + city + " " + temp + "°C 湿度" + hum + "%%）";
          if (envDetails) { envDetails.removeAttribute("open"); }
        }
      }

      function saveConsumerContext(payload, statusText) {
        if (statusText) {
          contextStatus.textContent = statusText;
        }
        return fetch(contextUrl, {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify(payload)
        }).then(function (response) {
          return response.json();
        }).then(function () {
          collapseEnvIfReady();
          return payload;
        }).catch(function () {
          return payload;
        });
      }

      function saveAndRefreshAdvice(payload, statusText) {
        contextStatus.textContent = statusText || "正在保存环境并刷新建议...";
        return fetch(contextUrl, {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify(payload)
        }).then(function () {
          return fetch(adviceUrl, {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({})
          });
        }).then(function (response) {
          return response.json();
        }).then(function (result) {
          renderAdvice(result.ai_advice);
          contextStatus.textContent = "环境信息已保存，建议已刷新。";
          collapseEnvIfReady();
        }).catch(function () {
          contextStatus.textContent = "刷新失败，当前仍显示基础建议。";
        });
      }

      function buildEnvironmentNote(city, temperature, humidity) {
        var place = city || "定位附近";
        var tempValue = Number(temperature);
        var humidityValue = Number(humidity);
        var tempLevel = "适中";
        var humidityLevel = "适中";
        if (Number.isFinite(tempValue)) {
          if (tempValue >= 28) {
            tempLevel = "偏高";
          } else if (tempValue <= 8) {
            tempLevel = "偏低";
          }
        }
        if (Number.isFinite(humidityValue)) {
          if (humidityValue >= 70) {
            humidityLevel = "偏高";
          } else if (humidityValue <= 35) {
            humidityLevel = "偏低";
          }
        }
        var tempText = "当地温度待确认";
        if (Number.isFinite(tempValue)) {
          if (tempLevel === "偏高") {
            tempText = "当地温度偏高（" + tempValue + "°C）";
          } else if (tempLevel === "偏低") {
            tempText = "当地温度偏低（" + tempValue + "°C）";
          } else {
            tempText = "当地温度适中（" + tempValue + "°C）";
          }
        }
        var humidityText = "湿度待确认";
        if (Number.isFinite(humidityValue)) {
          if (humidityLevel === "偏高") {
            humidityText = "湿度偏高（" + humidityValue + "%%）";
          } else if (humidityLevel === "偏低") {
            humidityText = "湿度偏低（" + humidityValue + "%%）";
          } else {
            humidityText = "湿度适中（" + humidityValue + "%%）";
          }
        }
        var actionText = "";
        if (tempLevel === "偏高" || humidityLevel === "偏高") {
          actionText = "建议将" + productName + "尽快转入阴凉或冷藏环境，减少高温高湿导致的软化和霉变风险。";
        } else if (tempLevel === "偏低") {
          actionText = "建议避免长时间低温冻伤，食用前观察果面和口感变化。";
        } else if (humidityLevel === "偏低") {
          actionText = "建议保持包装适度遮盖，减少失水变软。";
        } else {
          actionText = "当前环境相对平稳，仍建议按批次保鲜规则尽快食用。";
        }
        return "当前位于" + place + "，" + tempText + "，" + humidityText + "；" + actionText;
      }

      function shouldReplaceEnvironmentNote(value) {
        return !value || value.indexOf("自动天气：") === 0 || value.indexOf("当前位于") === 0;
      }

      function renderPendingEnvironmentTip(payload) {
        if (!adviceSummary || !payload) { return; }
        adviceSummary.textContent = "正在结合当前位置和天气刷新增量食用建议。";
        if (adviceSource) {
          adviceSource.textContent = "正在结合环境刷新";
          adviceSource.setAttribute("data-generated-by", "refreshing");
        }
      }

      function fetchWeatherForLocation(latitude, longitude) {
        var url = environmentUrl + "?mode=weather&latitude=" + encodeURIComponent(latitude) + "&longitude=" + encodeURIComponent(longitude);
        contextStatus.textContent = "已获取定位，正在自动获取当地温湿度...";
        return fetch(url).then(function (response) {
          return response.json();
        }).then(function (weather) {
          if (!weather || !weather.weather_ok) {
            contextStatus.textContent = "已获取定位，但自动温湿度获取失败；可手动补充后刷新建议。";
            return formPayload();
          }
          form.elements.temperature_c.value = weather.temperature_c;
          form.elements.humidity_percent.value = weather.humidity_percent;
          if (shouldReplaceEnvironmentNote(form.elements.manual_environment.value)) {
            form.elements.manual_environment.value = buildEnvironmentNote(
              form.elements.city.value || "",
              weather.temperature_c,
              weather.humidity_percent
            );
          }
          contextStatus.textContent = "已获取温湿度，城市正在补齐；正在先刷新建议。";
          var payload = formPayload();
          payload.weather_source = weather.source || "open_meteo";
          payload.weather_observed_time = weather.observed_time || "";
          return payload;
        }).catch(function () {
          contextStatus.textContent = "已获取定位，但自动温湿度获取失败；可手动补充后刷新建议。";
          return formPayload();
        });
      }

      function fetchCityForLocation(latitude, longitude) {
        var url = environmentUrl + "?mode=city&latitude=" + encodeURIComponent(latitude) + "&longitude=" + encodeURIComponent(longitude);
        return fetch(url).then(function (response) {
          return response.json();
        }).then(function (location) {
          if (location && location.city) {
            form.elements.city.value = location.city;
            form.elements.location_source.value = location.location_source || "browser_geolocation";
            if (shouldReplaceEnvironmentNote(form.elements.manual_environment.value)) {
              form.elements.manual_environment.value = buildEnvironmentNote(
                location.city,
                form.elements.temperature_c.value,
                form.elements.humidity_percent.value
              );
            }
            contextStatus.textContent = "城市已补齐。";
            return formPayload();
          } else {
            form.elements.city.placeholder = "城市待补充";
            contextStatus.textContent = "温湿度已获取，城市待补充。";
          }
          return null;
        }).catch(function () {
          form.elements.city.placeholder = "城市待补充";
          contextStatus.textContent = "温湿度已获取，城市待补充。";
          return null;
        });
      }

      function requestEnvironmentFastPath(latitude, longitude) {
        return fetchWeatherForLocation(latitude, longitude).then(function (weatherPayload) {
          renderPendingEnvironmentTip(weatherPayload);
          return saveAndRefreshAdvice(weatherPayload, "正在保存环境并刷新建议...").then(function () {
            return fetchCityForLocation(latitude, longitude);
          }).then(function (cityPayload) {
            if (cityPayload.city) {
              return saveConsumerContext(cityPayload, "城市已补齐，环境信息已保存。");
            }
            return null;
          }).catch(function () {
            return null;
          });
        });
      }

      var locationButton = document.getElementById("use-location");
      function refreshFromPhoneLocation(autoMode) {
        if (!navigator.geolocation) {
          if (autoMode) {
            saveAndRefreshAdvice(formPayload(), "正在获取建议（浏览器不支持定位）...");
          } else {
            contextStatus.textContent = "当前浏览器不支持定位，请手动填写环境。";
          }
          return;
        }
        contextStatus.textContent = autoMode ? "正在自动获取当前位置和当地环境..." : "正在请求定位授权...";
        navigator.geolocation.getCurrentPosition(function (position) {
          var latitude = position.coords.latitude.toFixed(6);
          var longitude = position.coords.longitude.toFixed(6);
          var locationText = "纬度 " + latitude + "，经度 " + longitude;
          form.elements.location_source.value = "browser_geolocation";
          form.elements.latitude.value = latitude;
          form.elements.longitude.value = longitude;
          form.elements.location_display.value = locationText;
          requestEnvironmentFastPath(latitude, longitude);
        }, function () {
          form.elements.location_source.value = "manual";
          if (autoMode) {
            saveAndRefreshAdvice(formPayload(), "正在获取建议（未获取定位）...");
          } else {
            contextStatus.textContent = "定位未授权，请手动填写环境。";
          }
        }, {enableHighAccuracy: false, timeout: 8000, maximumAge: 600000});
      }
      if (locationButton) {
        locationButton.addEventListener("click", function () {
          refreshFromPhoneLocation(false);
        });
      }
      refreshFromPhoneLocation(true);

      form.addEventListener("submit", function (event) {
        event.preventDefault();
        renderPendingEnvironmentTip(formPayload());
        saveAndRefreshAdvice(formPayload());
      });
    }());
  </script>
</body>
</html>""" % (
        html.escape(display_name),
        html.escape(product_story or "扫码查看产品图片、产地时间和适合当前环境的食用储藏建议。"),
        html.escape(str(record.get("id", "")), quote=True),
        "\n".join(figures),
        html.escape(product_answer),
        html.escape(freshness_answer),
        html.escape(storage_answer),
        html.escape(fruit_kind),
        html.escape(variety),
        html.escape(origin),
        html.escape(harvest_time),
        html.escape(consumer_tip or advice_summary),
        storage_list,
        risk_list,
        html.escape(advice_generated_by, quote=True),
        html.escape(advice_source),
        html.escape(str(record.get("id", "")), quote=True),
        html.escape(str(record.get("scan_count", 0))),
        html.escape(str(record.get("id", ""))),
        html.escape(batch_id),
        html.escape(str(record.get("photo_count", 0))),
        html.escape(str(record.get("public_url") or record.get("qr_payload", ""))),
        html.escape(str(record.get("kind", "unknown"))),
        html.escape(harvest_time),
        html.escape(package_time),
        html.escape(harvest_duration),
        html.escape(transport_duration),
        html.escape(scan_time),
        html.escape(str(record.get("complete_time", ""))),
        html.escape(photo_names_text),
        html.escape(product_confirmed),
        html.escape(confirmed_by),
        qr_block,
        quote(str(record.get("id", "")), safe=""),
        quote(str(record.get("id", "")), safe=""),
        json.dumps(display_name, ensure_ascii=False),
    )
    return body.encode("utf-8")


def record_with_transport_duration(record: dict, product: dict) -> dict:
    enriched = dict(record)
    consumer_context = enriched.get("consumer_context") if isinstance(enriched.get("consumer_context"), dict) else {}
    scan_time = str(
        enriched.get("last_scan_time")
        or consumer_context.get("scan_time")
        or now_iso()
    )
    if not enriched.get("transport_duration"):
        package_time = str(enriched.get("package_time") or enriched.get("complete_time") or product.get("package_time") or "")
        enriched["transport_duration"] = transport_duration_text(package_time, scan_time)
    if not enriched.get("harvest_duration"):
        harvest_time = str(enriched.get("harvest_time") or product.get("harvest_time") or enriched.get("upload_time") or "")
        enriched["harvest_duration"] = transport_duration_text(harvest_time, scan_time)
    return enriched


def check_item(name: str, ok: bool, detail: object = "", required: bool = True) -> dict:
    return {
        "name": name,
        "ok": bool(ok),
        "required": bool(required),
        "detail": "" if detail is None else str(detail),
    }


def record_field_checks(record: dict | None) -> list[dict]:
    if not record:
        return [
            check_item("record_exists", False, "record not found"),
            check_item("harvest_time", False, "missing"),
            check_item("package_time", False, "missing"),
            check_item("public_view_url", False, "missing"),
            check_item("ai_advice", False, "missing"),
        ]
    advice = record.get("ai_advice") if isinstance(record.get("ai_advice"), dict) else {}
    consumer_tip = str(advice.get("consumer_tip") or "")
    repeats_harvest_elapsed = "采后" in consumer_tip
    repeats_transport_time = "运输时间" in consumer_tip or "运输时长" in consumer_tip
    return [
        check_item("record_exists", True, record.get("id", "")),
        check_item("photos_present", bool(record.get("photos")), record.get("photo_count", 0)),
        check_item("harvest_time", bool(record.get("harvest_time")), record.get("harvest_time", "")),
        check_item("package_time", bool(record.get("package_time")), record.get("package_time", "")),
        check_item("complete_time", bool(record.get("complete_time")), record.get("complete_time", "")),
        check_item("public_view_url", bool(record.get("public_url") or record.get("qr_payload")), record.get("public_url") or record.get("qr_payload", "")),
        check_item("product_tag_id", bool(record.get("product_tag_id")), record.get("product_tag_id", "")),
        check_item("ai_advice", bool(advice), advice.get("generated_by", "")),
        check_item(
            "advice_has_incremental_consumer_tip",
            bool(consumer_tip.strip()),
            "present" if consumer_tip.strip() else "missing",
        ),
        check_item(
            "advice_avoids_repeated_harvest_elapsed",
            bool(consumer_tip.strip()) and not repeats_harvest_elapsed,
            "contains 采后" if repeats_harvest_elapsed else "ok",
        ),
        check_item(
            "advice_avoids_repeated_transport_time",
            bool(consumer_tip.strip()) and not repeats_transport_time,
            "contains transport time" if repeats_transport_time else "ok",
        ),
    ]


def demo_health_payload(store: TraceabilityStore, record_id: str = "") -> dict:
    target_id = safe_name(record_id) if record_id else store.latest_record_id()
    if not target_id:
        records = store.records("", 1)
        target_id = str(records[0].get("id", "")) if records else ""
    record = store.find_record(target_id) if target_id else None
    public_url = ""
    if record:
        public_url = str(record.get("public_url") or record.get("qr_payload") or store.public_view_url(target_id))
    checks = [
        check_item("service_status", True, "handler active"),
        check_item(
            "public_base_url",
            public_url_looks_public(store.config.public_base_url),
            store.config.public_base_url,
        ),
    ]
    checks.extend(record_field_checks(record))
    ok = all(item["ok"] for item in checks if item.get("required", True))
    return {
        "ok": ok,
        "server_time": now_iso(),
        "record_id": target_id,
        "public_base_url": store.config.public_base_url,
        "public_view_url": public_url,
        "records_count": len(store.records("", 500)),
        "checks": checks,
    }


def event_time(event: dict) -> str:
    for key in ("upload_time", "complete_time", "scan_time", "generated_at"):
        value = event.get(key)
        if value:
            return str(value)
    advice = event.get("ai_advice") if isinstance(event.get("ai_advice"), dict) else {}
    if advice.get("generated_at"):
        return str(advice.get("generated_at"))
    context = event.get("consumer_context") if isinstance(event.get("consumer_context"), dict) else {}
    if context.get("scan_time"):
        return str(context.get("scan_time"))
    return ""


def event_summary(event: dict) -> str:
    source = str(event.get("source") or "")
    if source == "upload":
        return "%s photos, harvest_time=%s" % (len(event.get("photos") or []), event.get("harvest_time", ""))
    if source == "complete":
        return "package_time=%s, harvest_time=%s" % (event.get("package_time") or event.get("complete_time", ""), event.get("harvest_time", ""))
    if source == "product_confirmation":
        return "product_tag_id=%s, confirmed_by=%s" % (event.get("product_tag_id", ""), event.get("product_confirmed_by", ""))
    if source == "consumer_context":
        context = event.get("consumer_context") if isinstance(event.get("consumer_context"), dict) else {}
        return "city=%s, temperature=%s, humidity=%s" % (
            context.get("city", ""),
            context.get("temperature_c", ""),
            context.get("humidity_percent", ""),
        )
    if source == "ai_advice":
        advice = event.get("ai_advice") if isinstance(event.get("ai_advice"), dict) else {}
        return "generated_by=%s, confidence=%s" % (advice.get("generated_by", ""), advice.get("confidence", ""))
    if source == "scan":
        return "scan_time=%s" % event.get("scan_time", "")
    return ", ".join(sorted(str(key) for key in event.keys() if not key.startswith("_")))


def render_debug_page(record_id: str, store: TraceabilityStore) -> bytes:
    record = store.find_record(record_id)
    if record is None:
        body = """<!doctype html>
<html><head><meta charset="utf-8"><title>追溯调试台</title></head>
<body><h1>追溯调试台</h1><p>记录不存在：%s</p></body></html>""" % html.escape(record_id)
        return body.encode("utf-8")

    events = store.events_for_record(record_id)
    field_rows = "\n".join(
        "<tr><td>%s</td><td><span class=\"%s\">%s</span></td><td>%s</td></tr>"
        % (
            html.escape(item["name"]),
            "pass" if item["ok"] else "fail",
            "PASS" if item["ok"] else "FAIL",
            html.escape(item.get("detail", "")),
        )
        for item in record_field_checks(record)
    )
    event_rows = "\n".join(
        """
        <tr>
          <td>%s</td>
          <td><span class="source">%s</span></td>
          <td>%s</td>
          <td>%s</td>
        </tr>"""
        % (
            html.escape(str(event.get("_line", ""))),
            html.escape(str(event.get("source", ""))),
            html.escape(event_time(event)),
            html.escape(event_summary(event)),
        )
        for event in events
    )
    event_json_blocks = "\n".join(
        """
        <details>
          <summary>#%s %s JSON</summary>
          <pre>%s</pre>
        </details>"""
        % (
            html.escape(str(event.get("_line", ""))),
            html.escape(str(event.get("source", ""))),
            html.escape(json.dumps({k: v for k, v in event.items() if k != "_line"}, ensure_ascii=False, indent=2, sort_keys=True)),
        )
        for event in events
    )
    final_record_json = html.escape(json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True))
    body = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>追溯调试台</title>
  <style>
    body { margin: 0; background: #f5f6f1; color: #18251f; font-family: "Microsoft YaHei", sans-serif; letter-spacing: 0; }
    main { max-width: 1080px; margin: 0 auto; padding: 20px; }
    h1 { margin: 0 0 6px; font-size: 30px; }
    h2 { margin: 22px 0 10px; font-size: 20px; }
    .muted { color: #68736b; }
    table { width: 100%%; border-collapse: collapse; background: #fffef8; border: 1px solid #d8ded5; }
    th, td { padding: 9px 10px; border-bottom: 1px solid #d8ded5; text-align: left; vertical-align: top; word-break: break-word; }
    th { color: #23627d; }
    .source, .pass, .fail { display: inline-block; padding: 3px 7px; border: 1px solid #d8ded5; font-weight: 700; font-size: 12px; }
    .source { color: #23627d; background: #eef5f7; }
    .pass { color: #2f6f4e; background: #eaf3ec; }
    .fail { color: #9b2f2f; background: #f8e9e5; }
    details { margin-top: 8px; background: #fffef8; border: 1px solid #d8ded5; padding: 10px; }
    summary { cursor: pointer; color: #23627d; font-weight: 700; }
    pre { white-space: pre-wrap; overflow-wrap: anywhere; margin: 10px 0 0; font-size: 12px; line-height: 1.45; }
  </style>
</head>
<body>
  <main>
    <h1>追溯调试台</h1>
    <p class="muted">记录编号：%s</p>
    <h2>字段检查</h2>
    <table>
      <tr><th>字段</th><th>状态</th><th>当前值</th></tr>
      %s
    </table>
    <h2>事件时间线</h2>
    <table>
      <tr><th>行号</th><th>事件</th><th>时间</th><th>摘要</th></tr>
      %s
    </table>
    <h2>事件原文</h2>
    %s
    <h2>最终合成记录</h2>
    <details open><summary>record JSON</summary><pre>%s</pre></details>
  </main>
</body>
</html>""" % (
        html.escape(record_id),
        field_rows,
        event_rows,
        event_json_blocks or "<p>暂无事件</p>",
        final_record_json,
    )
    return body.encode("utf-8")


class TraceabilityHandler(BaseHTTPRequestHandler):
    server_version = "P17LaptopTraceability/0.1"
    protocol_version = "HTTP/1.0"

    @property
    def store(self) -> TraceabilityStore:
        return self.server.store  # type: ignore[attr-defined]

    def send_bytes(self, status: int, content_type: str, data: bytes, extra_headers: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.close_connection = True
        if data:
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True

    def send_json(self, status: int, payload: dict) -> None:
        self.send_bytes(status, "application/json; charset=utf-8", json_bytes(payload))

    def send_redirect(self, location: str) -> None:
        self.send_bytes(
            302,
            "text/plain; charset=utf-8",
            b"",
            {"Location": location},
        )

    def do_HEAD(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path in {"/api/status", "/status", "/health"}:
            data = json_bytes(self.status_payload())
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            self.store.log(f"HEAD {parsed.path}")
            return
        self.send_response(404)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", "0")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)

        record_target = record_api_target(parsed.path)
        if record_target is not None:
            record_id, action = record_target
            if action == "ai-advice":
                self.handle_get_ai_advice(record_id)
                return

        for prefix, directory in (("/uploads/", self.store.uploads), ("/generated/", self.store.generated)):
            static = static_file(parsed.path, prefix, directory)
            if static is not None:
                content_type, data = static
                self.send_bytes(200, content_type, data)
                self.store.log(f"GET {parsed.path} bytes={len(data)}")
                return

        if parsed.path == "/api/admin/records":
            if not self.is_admin_page_authenticated():
                self.send_json(401, {"ok": False, "error": "admin login required"})
                return
            self.handle_admin_records(query)
            return

        if parsed.path.startswith("/api/admin/records/"):
            if not self.is_admin_page_authenticated():
                self.send_json(401, {"ok": False, "error": "admin login required"})
                return
            record_id = unquote(parsed.path[len("/api/admin/records/"):]).strip("/").strip()
            self.handle_admin_record_detail(record_id)
            return

        if parsed.path in {"/api/records", "/records"}:
            kind = query.get("kind", ["全部"])[0]
            limit = query.get("limit", ["50"])[0]
            records = self.store.records(kind, limit)
            payload = self.status_payload()
            payload["records"] = records
            self.send_json(200, payload)
            self.store.log(f"GET {parsed.path} kind={kind} count={len(records)}")
            return

        if parsed.path == "/api/products/log":
            self.send_json(200, {"ok": True, "operation_log": self.store.catalog.operation_log()})
            self.store.log("GET /api/products/log")
            return

        if parsed.path == "/api/batches/next-id":
            product_tag_id = query.get("product_tag_id", [""])[0].strip()
            date_str = query.get("date", [""])[0].strip()
            if not product_tag_id:
                self.send_json(400, {"ok": False, "error": "product_tag_id required"})
                return
            suggested = self.store.catalog.suggest_batch_id(product_tag_id, date_str)
            self.send_json(200, {"ok": True, "suggested_batch_id": suggested})
            self.store.log("GET /api/batches/next-id product=%s -> %s" % (product_tag_id, suggested))
            return

        if parsed.path == "/api/batches":
            try:
                page = max(1, int(query.get("page", ["1"])[0] or 1))
            except ValueError:
                page = 1
            try:
                page_size = int(query.get("page_size", ["0"])[0] or 0)
            except ValueError:
                page_size = 0
            filter_kwargs = dict(
                product_tag_id=query.get("product_tag_id", [""])[0],
                status=query.get("status", [""])[0],
                harvest_from=query.get("harvest_from", [""])[0],
                harvest_to=query.get("harvest_to", [""])[0],
                search=query.get("search", query.get("q", [""]))[0],
                seasonal=env_enabled(query.get("seasonal", [""])[0]),
            )
            batches = self.store.catalog.batches(**filter_kwargs, page=page, page_size=page_size)
            total = self.store.catalog.batches_count(**filter_kwargs)
            pages = max(1, -(-total // page_size)) if page_size > 0 else 1
            self.send_json(200, {
                "ok": True,
                "batches": batches,
                "pagination": {
                    "page": page,
                    "page_size": page_size,
                    "total": total,
                    "pages": pages,
                },
            })
            self.store.log("GET /api/batches page=%s count=%s total=%s" % (page, len(batches), total))
            return

        if parsed.path == "/api/products":
            self.send_json(
                200,
                {
                    "ok": True,
                    "products": self.products_with_record_counts(
                        seasonal=env_enabled(query.get("seasonal", [""])[0])
                    ),
                },
            )
            self.store.log("GET /api/products")
            return

        if parsed.path == "/api/environment/current":
            self.handle_current_environment(query)
            return

        if parsed.path == "/api/demo-health":
            record_id = query.get("record_id", [""])[0].strip()
            self.send_json(200, demo_health_payload(self.store, record_id))
            self.store.log("GET /api/demo-health record_id=%s" % (record_id or self.store.latest_record_id()))
            return

        if parsed.path == "/api/product-sets/current":
            self.send_json(
                200,
                {"ok": True, "active_product_set": self.store.catalog.current_set()},
            )
            self.store.log("GET /api/product-sets/current")
            return

        if parsed.path in {"/api/status", "/status", "/health"}:
            self.send_json(200, self.status_payload())
            self.store.log(f"GET {parsed.path}")
            return

        if parsed.path == "/admin/products/login":
            self.send_admin_login_page()
            return

        if parsed.path in ADMIN_SUBPAGES:
            if not self.is_admin_page_authenticated():
                self.send_redirect("/admin/products/login")
                return
            self.send_admin_page(parsed.path)
            return

        if parsed.path == "/view":
            record_id = query.get("id", [""])[0].strip() or self.store.latest_record_id()
            self.send_view(record_id)
            return

        if parsed.path.startswith("/view/"):
            record_id = unquote(parsed.path[len("/view/"):]).strip()
            self.send_view(record_id)
            return

        if parsed.path == "/debug":
            record_id = query.get("record_id", [""])[0].strip() or self.store.latest_record_id()
            self.send_debug_view(record_id)
            return

        if parsed.path.startswith("/debug/records/"):
            record_id = unquote(parsed.path[len("/debug/records/"):]).strip()
            self.send_debug_view(record_id)
            return

        if parsed.path.startswith("/api/"):
            self.send_json(404, {"ok": False, "error": "not found"})
            return

        self.send_bytes(404, "text/plain; charset=utf-8", b"Not found\n")

    def send_view(self, record_id: str) -> None:
        if not record_id:
            self.send_bytes(400, "text/plain; charset=utf-8", b"record_id required\n")
            return
        data = render_view(record_id, self.store)
        self.send_bytes(200, "text/html; charset=utf-8", data)
        self.store.log(f"GET /view record_id={record_id}")

    def send_debug_view(self, record_id: str) -> None:
        if not record_id:
            self.send_bytes(400, "text/plain; charset=utf-8", b"record_id required\n")
            return
        found = self.store.find_record(record_id) is not None
        data = render_debug_page(record_id, self.store)
        self.send_bytes(200 if found else 404, "text/html; charset=utf-8", data)
        self.store.log(f"GET /debug record_id={record_id}")

    def handle_admin_records(self, query: dict) -> None:
        try:
            page = max(1, int(query.get("page", ["1"])[0] or 1))
        except ValueError:
            page = 1
        try:
            page_size = int(query.get("page_size", ["20"])[0] or 20)
        except ValueError:
            page_size = 20
        stage = query.get("stage", [""])[0].strip()
        if stage not in RECORD_STAGE_LABELS:
            stage = ""
        filters = {
            "search": query.get("search", query.get("q", [""]))[0],
            "product_tag_id": query.get("product_tag_id", [""])[0],
            "batch_id": query.get("batch_id", [""])[0],
            "kind": query.get("kind", [""])[0],
            "complete_from": query.get("complete_from", [""])[0],
            "complete_to": query.get("complete_to", [""])[0],
            "stage": stage,
        }
        matched = filter_admin_records(self.store.all_records(), filters)
        total = len(matched)
        if page_size > 0:
            pages = max(1, -(-total // page_size))
            start = (page - 1) * page_size
            window = matched[start:start + page_size]
        else:
            pages = 1
            window = matched
        self.send_json(200, {
            "ok": True,
            "records": window,
            "pagination": {
                "page": page,
                "page_size": page_size,
                "total": total,
                "pages": pages,
            },
        })
        self.store.log("GET /api/admin/records page=%s count=%s total=%s" % (page, len(window), total))

    def handle_admin_record_detail(self, record_id: str) -> None:
        if not record_id:
            self.send_json(400, {"ok": False, "error": "record_id required"})
            return
        record = self.store.find_record(record_id)
        if record is None:
            self.send_json(404, {"ok": False, "error": "record not found"})
            self.store.log(f"GET /api/admin/records detail record_id={record_id} not_found")
            return
        events = self.store.events_for_record(record_id)
        self.send_json(200, {"ok": True, "record": record, "events": events})
        self.store.log(f"GET /api/admin/records detail record_id={record_id} events={len(events)}")

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length", "0") or "0")
        content_type = self.headers.get("Content-Type", "")
        body = self.rfile.read(length)

        if parsed.path == "/admin/products/login":
            self.handle_admin_login(body)
            return

        if parsed.path == "/admin/products/logout":
            self.handle_admin_logout()
            return

        if parsed.path in {"/api/upload", "/upload"}:
            self.handle_upload(body, content_type)
            return

        if parsed.path in {"/api/complete", "/complete"}:
            self.handle_complete(body)
            return

        if parsed.path == "/api/batches":
            if not self.require_admin(body):
                return
            self.handle_add_batch(body)
            return

        if parsed.path == "/api/batches/bulk-action":
            if not self.require_admin(body):
                return
            self.handle_bulk_batch_action(body)
            return

        if parsed.path.startswith("/api/batches/") and parsed.path.endswith("/status"):
            batch_id = unquote(parsed.path[len("/api/batches/"):-len("/status")])
            if not self.require_admin(body):
                return
            self.handle_update_batch_status(batch_id, body)
            return

        if parsed.path.startswith("/api/batches/") and parsed.path.endswith("/delete"):
            batch_id = unquote(parsed.path[len("/api/batches/"):-len("/delete")])
            if not self.require_admin(body):
                return
            try:
                self.store.catalog.remove_batch(batch_id)
            except ValueError as exc:
                self.send_json(400, {"ok": False, "error": str(exc)})
                return
            self.send_json(200, {"ok": True, "removed": batch_id})
            self.store.log("POST /api/batches/%s/delete" % batch_id)
            return

        if parsed.path == "/api/products":
            if not self.require_admin(body):
                return
            self.handle_upsert_product(body)
            return

        if parsed.path == "/api/products/bulk-action":
            if not self.require_admin(body):
                return
            self.handle_bulk_product_action(body)
            return

        if parsed.path.startswith("/api/products/") and parsed.path.endswith("/status"):
            product_id = unquote(parsed.path[len("/api/products/"):-len("/status")])
            if not self.require_admin(body):
                return
            self.handle_update_product_status(product_id, body)
            return

        if parsed.path.startswith("/api/products/") and parsed.path.endswith("/season"):
            product_id = unquote(parsed.path[len("/api/products/"):-len("/season")])
            if not self.require_admin(body):
                return
            self.handle_update_product_season(product_id, body)
            return

        if parsed.path.startswith("/api/products/") and parsed.path.endswith("/delete"):
            product_id = unquote(parsed.path[len("/api/products/"):-len("/delete")])
            if not self.require_admin(body):
                return
            try:
                self.store.catalog.remove_product(product_id)
            except ValueError as exc:
                self.send_json(400, {"ok": False, "error": str(exc)})
                return
            self.send_json(200, {"ok": True, "removed": product_id})
            self.store.log("POST /api/products/%s/delete" % product_id)
            return

        if parsed.path == "/api/product-sets/current":
            if not self.require_admin(body):
                return
            self.handle_update_current_product_set(body)
            return

        if parsed.path == "/api/ai-advice/live-check":
            self.handle_ai_advice_live_check()
            return

        if parsed.path == "/api/recognize":
            self.handle_recognize(body)
            return

        record_target = record_api_target(parsed.path)
        if record_target is not None:
            record_id, action = record_target
            if action == "consumer-context":
                self.handle_consumer_context(record_id, body)
                return
            if action == "ai-advice":
                self.handle_post_ai_advice(record_id, body)
                return
            if action == "product-confirmation":
                self.handle_product_confirmation(record_id, body)
                return

        if parsed.path in {"/api/reset", "/reset"}:
            self.store.clear_current_record()
            self.send_json(200, {"ok": True})
            self.store.log(f"POST {parsed.path} -> reset current")
            return

        self.send_bytes(404, "text/plain; charset=utf-8", b"Not found\n")

    def handle_upload(self, body: bytes, content_type: str) -> None:
        if self.store.config.upload_token and self.headers.get("X-Upload-Token") != self.store.config.upload_token:
            self.send_json(401, {"ok": False, "error": "invalid upload token"})
            return

        files, fields = parse_multipart(body, content_type)
        if not files and body and "multipart/form-data" not in content_type:
            files = [
                {
                    "field": "file",
                    "filename": "upload.bin",
                    "data": body,
                    "content_type": "application/octet-stream",
                }
            ]
        if not files:
            self.send_json(400, {"ok": False, "error": "no uploaded files"})
            return

        record_id = safe_name(fields.get("record_id") or new_record_id())
        kind = fields.get("kind", "unknown")
        saved = []
        for index, item in enumerate(files, 1):
            original = safe_name(item.get("filename", f"upload_{index}.bin"))
            role = fields.get("role") or ("front" if index == 1 else "back" if index == 2 else f"photo{index}")
            name = f"{record_id}_{index:02d}_{original}"
            target = self.store.uploads / name
            target.write_bytes(item["data"])
            saved.append(
                {
                    "name": name,
                    "original_name": original,
                    "field": item.get("field", "file"),
                    "content_type": item.get("content_type", content_type_for_name(original)),
                    "role": role,
                    "size": len(item["data"]),
                }
            )

        harvest_time = str(
            fields.get("harvest_time")
            or fields.get("collection_time")
            or ""
        ).strip()
        product_tag_id = str(fields.get("product_tag_id") or "").strip()
        self.store.record_upload(record_id, saved, kind, harvest_time, product_tag_id)
        public_url = self.store.public_view_url(record_id)
        payload = {
            "ok": True,
            "record_id": record_id,
            "saved": [item["name"] for item in saved],
            "photos": saved,
            "photo_count": len(saved),
            "public_url": public_url,
        }
        self.send_json(200, payload)
        self.store.log(f"POST /upload record_id={record_id} photos={len(saved)}")

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/products/"):
            product_id = unquote(parsed.path[len("/api/products/"):])
            if not self.require_admin():
                return
            try:
                self.store.catalog.remove_product(product_id)
            except ValueError as exc:
                self.send_json(400, {"ok": False, "error": str(exc)})
                return
            self.send_json(200, {"ok": True, "removed": product_id})
            self.store.log("DELETE /api/products/%s" % product_id)
            return
        self.send_json(404, {"ok": False, "error": "not found"})

    def handle_complete(self, body: bytes) -> None:
        payload = {}
        if body:
            try:
                payload = json.loads(body.decode("utf-8"))
            except json.JSONDecodeError:
                payload = {}

        record_id = safe_name(payload.get("record_id") or self.store.latest_record_id())
        if not record_id or self.store.find_record(record_id) is None:
            self.send_json(400, {"ok": False, "error": "record_id required or current task missing"})
            return

        record = self.store.find_record(record_id) or {}
        kind = str(payload.get("kind") or record.get("kind") or "unknown")
        product_tag_id = str(payload.get("product_tag_id") or "").strip()
        selected_product = self.store.catalog.get_product(product_tag_id) if product_tag_id else {}
        requested_batch_id = str(payload.get("batch_id") or "").strip()
        batch_id = str(requested_batch_id or selected_product.get("batch_id") or "").strip()
        harvest_time = str(
            payload.get("harvest_time")
            or payload.get("collection_time")
            or record.get("harvest_time")
            or selected_product.get("harvest_time")
            or ""
        ).strip()
        if product_tag_id:
            if not self.validate_seasonal_product_and_batch(product_tag_id, requested_batch_id):
                return
            confirmed_by = str(payload.get("product_confirmed_by") or "operator")
            product_confirmed = bool(payload.get("product_confirmed", True))
            self.store.record_product_confirmation(
                record_id,
                product_tag_id,
                confirmed_by,
                product_confirmed,
            )
        qr_payload = self.store.public_view_url(record_id)
        try:
            png = make_qr_png(qr_payload)
        except Exception as exc:
            self.send_json(500, {"ok": False, "error": f"QR generation failed: {exc}"})
            self.store.log(f"POST /complete QR generation failed record_id={record_id} error={exc}")
            return

        qr_file = self.store.save_qr(record_id, png, qr_payload)
        self.store.record_complete(record_id, kind, qr_file, qr_payload, batch_id, harvest_time)
        if requested_batch_id:
            self.store.catalog.decrement_batch(requested_batch_id)
        self.send_bytes(
            200,
            "image/png",
            png,
            {"X-Record-Id": record_id, "X-Public-Url": qr_payload},
        )
        self.store.log(f"POST /complete record_id={record_id} payload={qr_payload} bytes={len(png)}")

    def handle_product_confirmation(self, record_id: str, body: bytes) -> None:
        record_id = safe_name(record_id)
        if self.store.find_record(record_id) is None:
            self.send_json(404, {"ok": False, "error": "record not found"})
            return
        payload = self.parse_json_body(body)
        product_tag_id = str(payload.get("product_tag_id") or "").strip()
        valid_ids = {str(product.get("product_tag_id")) for product in self.store.catalog.products()}
        if product_tag_id not in valid_ids:
            self.send_json(400, {"ok": False, "error": "unknown product_tag_id"})
            return
        if not self.store.catalog.is_seasonal_product(product_tag_id):
            self.send_json(400, {"ok": False, "error": "product is not seasonal: %s" % product_tag_id})
            return
        confirmed_by = str(
            payload.get("confirmed_by")
            or payload.get("product_confirmed_by")
            or "operator"
        )
        self.store.record_product_confirmation(
            record_id,
            product_tag_id,
            confirmed_by,
            True,
        )
        record = self.store.find_record(record_id) or {}
        self.send_json(
            200,
            {
                "ok": True,
                "record_id": record_id,
                "product_tag_id": record.get("product_tag_id", product_tag_id),
                "product_confirmed": bool(record.get("product_confirmed", True)),
                "product_confirmed_by": record.get("product_confirmed_by", confirmed_by),
                "product": record.get("product", {}),
            },
        )
        self.store.log(
            "POST /api/records/%s/product-confirmation product_tag_id=%s confirmed_by=%s"
            % (record_id, product_tag_id, confirmed_by)
        )

    def handle_update_current_product_set(self, body: bytes) -> None:
        payload = self.parse_json_body(body)
        try:
            active_product_set = self.store.catalog.update_current_set(payload)
        except ValueError as exc:
            self.send_json(400, {"ok": False, "error": str(exc)})
            return
        self.send_json(
            200,
            {"ok": True, "active_product_set": active_product_set},
        )
        self.store.log(
            "POST /api/product-sets/current active_set_id=%s default=%s"
            % (
                active_product_set.get("active_set_id", ""),
                active_product_set.get("default_product_tag_id", ""),
            )
        )

    def send_admin_page(self, path: str) -> None:
        data = render_admin_page(path).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def send_admin_login_page(self) -> None:
        self.send_bytes(
            200,
            "text/html; charset=utf-8",
            ADMIN_LOGIN_HTML.encode("utf-8"),
        )

    def handle_admin_login(self, body: bytes) -> None:
        payload = self.parse_json_body(body)
        password = str(payload.get("password") or payload.get("_password") or "")
        if self.store.config.admin_password and password != self.store.config.admin_password:
            self.send_json(401, {"ok": False, "error": "管理密码错误"})
            return
        token = admin_session_token(self.store.config.admin_password)
        self.send_bytes(
            200,
            "application/json; charset=utf-8",
            json_bytes({"ok": True}),
            {
                "Set-Cookie": (
                    f"{ADMIN_COOKIE_NAME}={quote(token, safe='')}; "
                    "Path=/; SameSite=Lax; HttpOnly"
                )
            },
        )

    def handle_admin_logout(self) -> None:
        cookies = parse_cookie_header(self.headers.get("Cookie", ""))
        revoke_admin_session_token(cookies.get(ADMIN_COOKIE_NAME, ""))
        self.send_bytes(
            200,
            "application/json; charset=utf-8",
            json_bytes({"ok": True}),
            {
                "Set-Cookie": (
                    f"{ADMIN_COOKIE_NAME}=; Path=/; SameSite=Lax; "
                    "HttpOnly; Max-Age=0; Expires=Thu, 01 Jan 1970 00:00:00 GMT"
                )
            },
        )

    def handle_upsert_product(self, body: bytes) -> None:
        payload = self.parse_json_body(body)
        try:
            product, created = self.store.catalog.upsert_product(
                payload,
                activate=bool(payload.get("activate", False)),
                default_for_active_set=bool(payload.get("default_for_active_set", False)),
            )
        except ValueError as exc:
            self.send_json(400, {"ok": False, "error": str(exc)})
            return
        self.send_json(
            200,
            {
                "ok": True,
                "created": created,
                "product": product,
                "active_product_set": self.store.catalog.current_set(),
            },
        )
        self.store.log(
            "POST /api/products product_tag_id=%s created=%s"
            % (product.get("product_tag_id", ""), created)
        )

    def handle_update_product_status(self, product_id: str, body: bytes) -> None:
        payload = self.parse_json_body(body)
        try:
            product = self.store.catalog.update_product_status(
                product_id,
                str(payload.get("status") or ""),
            )
        except ValueError as exc:
            self.send_json(400, {"ok": False, "error": str(exc)})
            return
        self.send_json(200, {"ok": True, "product": product})
        self.store.log(
            "POST /api/products/%s/status status=%s"
            % (product.get("product_tag_id", ""), product.get("status", ""))
        )

    def handle_update_product_season(self, product_id: str, body: bytes) -> None:
        payload = self.parse_json_body(body)
        try:
            product = self.store.catalog.set_product_seasonal(
                product_id,
                payload_bool(payload.get("seasonal"), default=True),
                default_for_active_set=payload_bool(
                    payload.get("default_for_active_set"),
                    default=False,
                ),
            )
        except ValueError as exc:
            self.send_json(400, {"ok": False, "error": str(exc)})
            return
        active_product_set = self.store.catalog.current_set()
        self.send_json(
            200,
            {
                "ok": True,
                "product": product,
                "active_product_set": active_product_set,
            },
        )
        self.store.log(
            "POST /api/products/%s/season seasonal=%s"
            % (product.get("product_tag_id", ""), product.get("is_seasonal", False))
        )

    def handle_bulk_product_action(self, body: bytes) -> None:
        payload = self.parse_json_body(body)
        action = payload.get("action", "")
        ids = [str(i).strip() for i in (payload.get("ids") or []) if str(i).strip()]
        valid_actions = {"archive", "activate", "make_seasonal", "make_non_seasonal", "delete"}
        if action not in valid_actions or not ids:
            self.send_json(400, {"ok": False, "error": "invalid action or empty ids"})
            return
        results = []
        updated = 0
        failed = 0
        for pid in ids:
            try:
                if action == "archive":
                    self.store.catalog.update_product_status(pid, "archived")
                elif action == "activate":
                    self.store.catalog.update_product_status(pid, "active")
                elif action == "make_seasonal":
                    self.store.catalog.set_product_seasonal(pid, True, default_for_active_set=False)
                elif action == "make_non_seasonal":
                    self.store.catalog.set_product_seasonal(pid, False)
                elif action == "delete":
                    self.store.catalog.remove_product(pid)
                results.append({"id": pid, "success": True})
                updated += 1
            except Exception as exc:
                results.append({"id": pid, "success": False, "error": str(exc)})
                failed += 1
        self.send_json(200, {"ok": failed == 0, "results": results, "updated": updated, "failed": failed})
        self.store.log("POST /api/products/bulk-action action=%s updated=%d failed=%d" % (action, updated, failed))

    def handle_bulk_batch_action(self, body: bytes) -> None:
        payload = self.parse_json_body(body)
        action = payload.get("action", "")
        ids = [str(i).strip() for i in (payload.get("ids") or []) if str(i).strip()]
        valid_actions = {"out_of_stock", "delete"}
        if action not in valid_actions or not ids:
            self.send_json(400, {"ok": False, "error": "invalid action or empty ids"})
            return
        results = []
        updated = 0
        failed = 0
        for bid in ids:
            try:
                if action == "out_of_stock":
                    self.store.catalog.update_batch_status(bid, "out_of_stock")
                elif action == "delete":
                    self.store.catalog.remove_batch(bid)
                results.append({"id": bid, "success": True})
                updated += 1
            except Exception as exc:
                results.append({"id": bid, "success": False, "error": str(exc)})
                failed += 1
        self.send_json(200, {"ok": failed == 0, "results": results, "updated": updated, "failed": failed})
        self.store.log("POST /api/batches/bulk-action action=%s updated=%d failed=%d" % (action, updated, failed))

    def handle_add_batch(self, body: bytes) -> None:
        payload = self.parse_json_body(body)
        try:
            batch = self.store.catalog.add_batch(payload)
        except ValueError as exc:
            self.send_json(400, {"ok": False, "error": str(exc)})
            return
        self.send_json(200, {"ok": True, "batch": batch})
        self.store.log(
            "POST /api/batches batch_id=%s product_tag_id=%s"
            % (batch.get("batch_id", ""), batch.get("product_tag_id", ""))
        )

    def handle_update_batch_status(self, batch_id: str, body: bytes) -> None:
        payload = self.parse_json_body(body)
        quantity = None
        if "quantity" in payload:
            try:
                quantity = int(payload["quantity"])
            except (TypeError, ValueError):
                pass
        try:
            batch = self.store.catalog.update_batch_status(
                batch_id,
                str(payload.get("status") or ""),
                quantity=quantity,
            )
        except ValueError as exc:
            self.send_json(400, {"ok": False, "error": str(exc)})
            return
        self.send_json(200, {"ok": True, "batch": batch})
        self.store.log(
            "POST /api/batches/%s/status status=%s"
            % (batch.get("batch_id", ""), batch.get("status", ""))
        )

    def products_with_record_counts(self, seasonal: bool = False) -> list[dict]:
        counts = self.store.completed_record_counts_by_product()
        result = []
        seasonal_ids = set(self.store.catalog.seasonal_product_ids())
        products = (
            self.store.catalog.active_products()
            if seasonal
            else self.store.catalog.products()
        )
        for product in products:
            item = dict(product)
            item["record_count"] = counts.get(str(item.get("product_tag_id") or ""), 0)
            item["is_seasonal"] = str(item.get("product_tag_id") or "").strip() in seasonal_ids
            result.append(item)
        return result

    def validate_seasonal_product_and_batch(self, product_tag_id: str, batch_id: str = "") -> bool:
        product_id = str(product_tag_id or "").strip()
        if not self.store.catalog.is_seasonal_product(product_id):
            self.send_json(400, {"ok": False, "error": "product is not seasonal: %s" % product_id})
            return False
        batch_value = str(batch_id or "").strip()
        if not batch_value:
            return True
        matches = [
            batch
            for batch in self.store.catalog.batches(product_tag_id=product_id, seasonal=True)
            if str(batch.get("batch_id") or "").strip() == batch_value
        ]
        if not matches:
            self.send_json(400, {"ok": False, "error": "batch is not available for seasonal product: %s" % batch_value})
            return False
        batch = matches[0]
        if batch.get("status") != "in_stock" or batch.get("is_expired"):
            self.send_json(400, {"ok": False, "error": "batch is not available: %s" % batch_value})
            return False
        return True

    def handle_ai_advice_live_check(self) -> None:
        result = self.store.advice_generator.live_check()
        self.send_json(200, result)
        self.store.log(
            "POST /api/ai-advice/live-check verified=%s generated_by=%s reason=%s"
            % (
                result.get("verified", False),
                result.get("generated_by", ""),
                result.get("reason", ""),
            )
        )

    def handle_current_environment(self, query: dict) -> None:
        result = current_environment_from_coordinates(
            (query.get("latitude") or [""])[0],
            (query.get("longitude") or [""])[0],
            mode=(query.get("mode") or ["all"])[0],
            default_city=os.environ.get("P17_DEMO_CITY", "").strip(),
        )
        self.send_json(200, result)
        self.store.log(
            "GET /api/environment/current ok=%s weather_ok=%s city_ok=%s city_error=%s city_providers=%s city_provider_errors=%s source=%s"
            % (
                result.get("ok", False),
                result.get("weather_ok", False),
                result.get("city_ok", False),
                result.get("city_error", ""),
                ",".join(result.get("city_attempted_providers", []) or []),
                ",".join(result.get("city_provider_errors", []) or []),
                result.get("source", ""),
            )
        )

    def handle_recognize(self, body: bytes) -> None:
        payload = self.parse_json_body(body)
        record_id = safe_name(payload.get("record_id") or self.store.latest_record_id())
        record = self.store.find_record(record_id)
        if record is None:
            self.send_json(404, {"ok": False, "error": "record not found"})
            return
        photo_bytes = []
        for photo in record.get("photos") or []:
            name = safe_static_name(photo.get("name", ""))
            if not name:
                continue
            path = self.store.uploads / name
            if path.is_file():
                photo_bytes.append(path.read_bytes())
        result = match_product(photo_bytes, self.store.catalog.active_products())
        self.store.record_recognition(record_id, result)
        response = {"ok": True, "record_id": record_id}
        response.update(result)
        self.send_json(200, response)
        self.store.log(
            "POST /api/recognize record_id=%s suggested=%s confidence=%s"
            % (
                record_id,
                result.get("suggested_product_tag_id", ""),
                result.get("confidence", 0.0),
            )
        )

    def handle_consumer_context(self, record_id: str, body: bytes) -> None:
        record_id = safe_name(record_id)
        if self.store.find_record(record_id) is None:
            self.send_json(404, {"ok": False, "error": "record not found"})
            return
        payload = self.parse_json_body(body)
        if not isinstance(payload, dict):
            payload = {}
        if not payload.get("scan_time"):
            payload["scan_time"] = now_iso()
        self.store.record_consumer_context(record_id, payload)
        record = self.store.find_record(record_id) or {}
        self.send_json(
            200,
            {
                "ok": True,
                "record_id": record_id,
                "consumer_context": record.get("consumer_context", payload),
            },
        )
        self.store.log(f"POST /api/records/{record_id}/consumer-context")

    def handle_post_ai_advice(self, record_id: str, body: bytes) -> None:
        record_id = safe_name(record_id)
        record = self.store.find_record(record_id)
        if record is None:
            self.send_json(404, {"ok": False, "error": "record not found"})
            return
        payload = self.parse_json_body(body)
        if not isinstance(payload, dict):
            payload = {}
        consumer_context = payload.get("consumer_context") if isinstance(payload.get("consumer_context"), dict) else None
        if consumer_context is not None:
            self.store.record_consumer_context(record_id, consumer_context)
            record = self.store.find_record(record_id) or record
        product = record.get("product") if isinstance(record.get("product"), dict) else self.store.catalog.product_for_record(record)
        advice_record = record_with_transport_duration(record, product)
        advice = self.store.advice_generator.generate(
            product,
            advice_record,
            record.get("consumer_context") or {},
        )
        existing_advice = record.get("ai_advice") if isinstance(record.get("ai_advice"), dict) else None
        if (
            advice.get("generated_by") != "deepseek"
            and existing_advice
            and existing_advice.get("generated_by") == "deepseek"
        ):
            advice = existing_advice
        else:
            self.store.record_ai_advice(record_id, advice)
        self.send_json(200, {"ok": True, "record_id": record_id, "ai_advice": advice})
        self.store.log(f"POST /api/records/{record_id}/ai-advice generated_by={advice.get('generated_by')}")

    def handle_get_ai_advice(self, record_id: str) -> None:
        record_id = safe_name(record_id)
        record = self.store.find_record(record_id)
        if record is None:
            self.send_json(404, {"ok": False, "error": "record not found"})
            return
        advice = record.get("ai_advice") or {}
        if not advice:
            product = record.get("product") if isinstance(record.get("product"), dict) else self.store.catalog.product_for_record(record)
            advice_record = record_with_transport_duration(record, product)
            advice = self.store.advice_generator.generate(
                product,
                advice_record,
                record.get("consumer_context") or {},
            )
            self.store.record_ai_advice(record_id, advice)
        self.send_json(200, {"ok": True, "record_id": record_id, "ai_advice": advice})
        self.store.log(f"GET /api/records/{record_id}/ai-advice")

    def parse_json_body(self, body: bytes) -> dict:
        if not body:
            return {}
        try:
            payload = json.loads(body.decode("utf-8"))
        except json.JSONDecodeError:
            return {}
        return payload if isinstance(payload, dict) else {}

    def check_admin_password(self, body: bytes | None = None) -> bool:
        expected = self.store.config.admin_password
        if not expected:
            return True
        return self.is_admin_page_authenticated()

    def require_admin(self, body: bytes | None = None) -> bool:
        if self.check_admin_password(body):
            return True
        self.send_json(401, {"ok": False, "error": "admin password required"})
        return False

    def is_admin_page_authenticated(self) -> bool:
        expected = self.store.config.admin_password
        if not expected:
            return True
        cookies = parse_cookie_header(self.headers.get("Cookie", ""))
        return is_valid_admin_session_token(
            cookies.get(ADMIN_COOKIE_NAME, ""),
            expected,
            self.store.config.admin_session_seconds,
        )

    def status_payload(self) -> dict:
        records = self.store.records("", 500)
        return {
            "ok": True,
            "server_time": now_iso(),
            "public_base_url": self.store.config.public_base_url,
            "public_url_looks_public": public_url_looks_public(self.store.config.public_base_url),
            "records_count": len(records),
            "ai_advice": self.store.advice_generator.readiness(),
            "city_lookup": city_lookup_status(),
        }

    def log_message(self, fmt: str, *args: object) -> None:
        return


def public_url_looks_public(value: str) -> bool:
    parsed = urlparse(value)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https":
        return False
    if host in {"localhost", "127.0.0.1"}:
        return False
    if host.startswith("192.168.") or host.startswith("10."):
        return False
    if re.match(r"^172\.(1[6-9]|2\d|3[0-1])\.", host):
        return False
    return bool(host)


def city_lookup_status() -> dict:
    amap_key_configured = bool(
        os.environ.get("P17_AMAP_KEY", "").strip() or os.environ.get("AMAP_KEY", "").strip()
    )
    providers = []
    if amap_key_configured:
        providers.append("amap_web_service")
    providers.append("nominatim_openstreetmap")
    return {
        "amap_key_configured": amap_key_configured,
        "providers": providers,
        "fallback_provider": "nominatim_openstreetmap",
    }


class ReusableHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


def create_http_server(config: TraceabilityConfig) -> ReusableHTTPServer:
    config = config.normalized()
    store = TraceabilityStore(config)
    server = ReusableHTTPServer((config.host, config.port), TraceabilityHandler)
    server.store = store  # type: ignore[attr-defined]
    return server


def config_from_env() -> TraceabilityConfig:
    data_dir = Path(os.environ.get("P17_DATA_DIR", str(Path(__file__).resolve().parents[1] / "data")))
    catalog_file = os.environ.get("P17_PRODUCT_CATALOG_FILE", "").strip()
    advice_timeout = os.environ.get("DEEPSEEK_TIMEOUT", "20").strip()
    try:
        advice_timeout_value = float(advice_timeout)
    except ValueError:
        advice_timeout_value = 20.0
    advice_max_attempts = os.environ.get("DEEPSEEK_MAX_ATTEMPTS", "1").strip()
    try:
        advice_max_attempts_value = int(float(advice_max_attempts))
    except ValueError:
        advice_max_attempts_value = 1
    return TraceabilityConfig(
        data_dir=data_dir,
        public_base_url=os.environ.get("P17_PUBLIC_BASE_URL", "https://example.invalid").rstrip("/"),
        host=os.environ.get("P17_HOST", "0.0.0.0"),
        port=int(os.environ.get("P17_PORT", "18080")),
        upload_token=os.environ.get("P17_UPLOAD_TOKEN", ""),
        admin_password=os.environ.get("P17_ADMIN_PASSWORD", "admin123"),
        admin_session_seconds=admin_session_seconds_from_env(
            os.environ.get("P17_ADMIN_SESSION_SECONDS")
        ),
        product_catalog_file=Path(catalog_file) if catalog_file else None,
        advice_config=AdviceConfig(
            enabled=env_enabled(os.environ.get("P17_AI_ADVICE_ENABLED")),
            api_key=os.environ.get("DEEPSEEK_API_KEY", ""),
            base_url=os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
            model=os.environ.get("DEEPSEEK_MODEL", "deepseek-v4-flash"),
            timeout=advice_timeout_value,
            max_attempts=max(1, advice_max_attempts_value),
        ),
    )


def require_strong_admin_password(config: TraceabilityConfig) -> None:
    """生产环境守卫: 拒绝用空口令或出厂默认口令 admin123 启动管理后台。

    由环境变量 P17_REQUIRE_STRONG_ADMIN 开关控制, 默认关 —— 关时行为完全不变
    (保留单板演示与现有测试用默认 admin123)。公网部署(板端隧道暴露管理后台)
    建议置 1; 云端汇聚服务则始终强制(见 11_vps_aggregator)。口令只来自环境变量,
    不入任何分发包(符合 CHARTER「真实密钥 0 泄漏」不变量)。
    """
    if not env_enabled(os.environ.get("P17_REQUIRE_STRONG_ADMIN")):
        return
    password = config.admin_password
    if not password or password == "admin123":
        raise SystemExit(
            "refusing to start: P17_REQUIRE_STRONG_ADMIN is set but P17_ADMIN_PASSWORD "
            "is empty or the default 'admin123'; set a strong admin password"
        )


def main() -> None:
    config = config_from_env()
    require_strong_admin_password(config)
    server = create_http_server(config)
    host, port = server.server_address
    server.store.log(f"P17 laptop traceability service listening on http://{host}:{port}")
    server.store.log(f"public_base_url={server.store.config.public_base_url}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.store.log("shutdown requested")
    finally:
        server.server_close()
        time.sleep(0.1)


if __name__ == "__main__":
    main()
