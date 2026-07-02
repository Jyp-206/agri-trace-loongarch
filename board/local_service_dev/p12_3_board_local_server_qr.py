#!/usr/bin/env python3
from __future__ import annotations

import html
import json
import os
import re
import struct
import subprocess
import threading
import time
import zlib
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse
from urllib.request import Request, urlopen


BASE = Path(__file__).resolve().parent

UPLOADS = BASE / "uploads"
GENERATED = BASE / "generated"
LOGS = BASE / "logs"
HISTORY_FILE = GENERATED / "history.jsonl"
OUTBOX_FILE = GENERATED / "outbox.jsonl"
CURRENT_RECORD_FILE = GENERATED / "current_record_id.txt"
LATEST_QR_NAME = "latest_qr.png"
LATEST_QR_PAYLOAD_NAME = "latest_qr_payload.txt"
LATEST_SNAPSHOT_NAME = "latest_snapshot.jpg"
LOG_FILE = LOGS / "server.log"
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp"}

HOST = os.environ.get("P12_3_SERVER_HOST", "0.0.0.0")
PORT = int(os.environ.get("P12_3_SERVER_PORT", "8080"))
PUBLIC_BASE_URL = os.environ.get("P12_3_PUBLIC_BASE_URL", "http://192.168.43.24:8080").rstrip("/")
CAMERA_DEVICE = os.environ.get("P12_3_CAMERA_DEVICE", "/dev/video0")
CAMERA_RESOLUTION = os.environ.get("P12_3_CAMERA_RESOLUTION", "640x480")
FSWEBCAM = os.environ.get("P12_3_FSWEBCAM_BIN", "fswebcam")
CAPTURE_TIMEOUT = int(os.environ.get("P12_3_CAPTURE_TIMEOUT", "10"))
PRINT_DEVICE = os.environ.get("P12_3_PRINT_DEVICE", "/dev/usb/lp0")
PRINT_LABEL_W_MM = int(os.environ.get("P12_3_PRINT_LABEL_W_MM", "50"))
PRINT_LABEL_H_MM = int(os.environ.get("P12_3_PRINT_LABEL_H_MM", "30"))
PRINT_GAP_MM = int(os.environ.get("P12_3_PRINT_GAP_MM", "2"))
MIN_VALID_YEAR = int(os.environ.get("P12_3_MIN_VALID_YEAR", "2025"))
P17_LAPTOP_BASE_URL = os.environ.get("P17_LAPTOP_BASE_URL", "").rstrip("/")
P17_SYNC_REQUIRED = os.environ.get("P17_SYNC_REQUIRED", "0").strip().lower() in {"1", "true", "yes", "on"}
P17_UPLOAD_TOKEN = os.environ.get("P17_UPLOAD_TOKEN", "")
P17_SYNC_TIMEOUT = float(os.environ.get("P17_SYNC_TIMEOUT", "10"))
# 云端权威汇聚平台(形态甲)异步推送配置。
# URL 未配置时 outbox 整体禁用, 板端行为零变化(保单板演示与离线打印不受影响)。
# 推送在 /complete 完成后异步入队, 由后台 flush 线程批量重试, 绝不阻塞打印关键路径。
CLOUD_AGGREGATOR_URL = os.environ.get("CLOUD_AGGREGATOR_URL", "").rstrip("/")
CLOUD_AGGREGATOR_TOKEN = os.environ.get("CLOUD_AGGREGATOR_TOKEN", "")
CLOUD_AGGREGATOR_TIMEOUT = float(os.environ.get("CLOUD_AGGREGATOR_TIMEOUT", "15"))
CLOUD_OUTBOX_FLUSH_INTERVAL = float(os.environ.get("CLOUD_OUTBOX_FLUSH_INTERVAL", "30"))
CLOUD_OUTBOX_MAX_ATTEMPTS = int(os.environ.get("CLOUD_OUTBOX_MAX_ATTEMPTS", "0"))
# 由配网阶段(setup_wizard)写入的全局唯一设备标识(provisioning 分配, 形如 d+12位hex)。
# 用作记录 ID 的命名空间前缀, 保证多块板生成的二维码标识全局不冲突。
# 未配置时回退原有格式, 保持单板/旧数据/测试向后兼容。
DEVICE_ID = os.environ.get("DEVICE_ID", "").strip()

QR_VERSION = 5
QR_SIZE = 21 + (QR_VERSION - 1) * 4
QR_DATA_CODEWORDS = 108
QR_ECC_CODEWORDS = 26
QR_ERROR_CORRECTION_FORMAT_BITS = 1  # L = 01
QR_MASK = 0
QR_SCALE = int(os.environ.get("P12_3_QR_SCALE", "8"))
QR_BORDER = int(os.environ.get("P12_3_QR_BORDER", "4"))
PRINT_DOTS_PER_MM = int(os.environ.get("P12_3_PRINT_DOTS_PER_MM", "8"))
TSPL_QR_CELL_DOTS = int(os.environ.get("P12_3_TSPL_QR_CELL_DOTS", "5"))
TSPL_QR_Y_OFFSET_DOTS = int(os.environ.get("P12_3_TSPL_QR_Y_OFFSET_DOTS", "-45"))
SNAPSHOT_LOCK = threading.Lock()
# 专用锁: outbox.jsonl 独立于 history.jsonl, 入队/flush 不与历史写入抢锁。
OUTBOX_LOCK = threading.Lock()


def ensure_dirs() -> None:
    for path in (UPLOADS, GENERATED, LOGS):
        path.mkdir(parents=True, exist_ok=True)


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def timestamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S_%f")


def time_status_payload() -> dict:
    now = datetime.now()
    valid = now.year >= MIN_VALID_YEAR
    if valid:
        message = "system clock is within the expected year range"
    else:
        message = "system clock appears stale; run sync_board_time.sh before new records"
    return {
        "ok": True,
        "server_time": now.isoformat(timespec="seconds"),
        "time_valid": valid,
        "min_valid_year": MIN_VALID_YEAR,
        "p17_laptop_base_url": P17_LAPTOP_BASE_URL,
        "p17_sync_required": P17_SYNC_REQUIRED,
        "p17_sync_configured": bool(P17_LAPTOP_BASE_URL),
        "message": message,
    }


def log(message: str) -> None:
    ensure_dirs()
    line = "%s %s" % (now_iso(), message)
    print(line, flush=True)
    with LOG_FILE.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def json_bytes(payload: dict) -> bytes:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")


def safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name).strip("._") or "upload.bin"


def safe_static_name(value: object) -> str:
    raw = str(value or "").replace("\\", "/").rsplit("/", 1)[-1]
    if not raw or raw != safe_name(raw):
        return ""
    return raw


def static_url(prefix: str, name: object) -> str:
    safe = safe_static_name(name)
    if not safe:
        return ""
    return "/%s/%s" % (prefix.strip("/"), quote(safe, safe=""))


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


def record_upload_names(record: dict) -> list[str]:
    names = []
    filenames = record.get("filenames") or []
    if isinstance(filenames, list):
        names.extend(str(item) for item in filenames)
    elif filenames:
        names.append(str(filenames))
    filename = record.get("filename")
    if filename:
        names.append(str(filename))

    result = []
    seen = set()
    for name in names:
        safe = safe_static_name(name)
        if safe and safe not in seen:
            result.append(safe)
            seen.add(safe)
    return result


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


def static_file_response(request_path: str, prefix: str, directory: Path) -> tuple[str, bytes] | None:
    if not request_path.startswith(prefix):
        return None
    raw_name = unquote(request_path[len(prefix):])
    if "/" in raw_name or "\\" in raw_name:
        return None
    name = safe_static_name(raw_name)
    if not name:
        return None
    target = directory / name
    if not target.is_file():
        return None
    return content_type_for_name(name), target.read_bytes()


def record_id_from_timestamp(value: str) -> str:
    if DEVICE_ID:
        full = value if len(value) >= 15 else datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        return "%s-%s" % (DEVICE_ID, full)
    return value[:15] if len(value) >= 15 else datetime.now().strftime("%Y%m%d_%H%M%S")


def write_current_record_id(record_id: str) -> None:
    ensure_dirs()
    CURRENT_RECORD_FILE.write_text(record_id, encoding="utf-8")


def clear_current_record_id() -> None:
    try:
        CURRENT_RECORD_FILE.unlink()
    except FileNotFoundError:
        pass


def append_history_event(event: dict) -> None:
    ensure_dirs()
    with HISTORY_FILE.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")


def record_upload(
    record_id: str,
    saved: list[str],
    harvest_time: str = "",
    kind: str = "unknown",
    product_tag_id: str = "",
) -> None:
    append_history_event({
        "id": record_id,
        "kind": kind or "unknown",
        "upload_time": now_iso(),
        "harvest_time": str(harvest_time or "").strip(),
        "product_tag_id": str(product_tag_id or "").strip(),
        "qr_file": "",
        "filenames": saved,
        "filename": saved[0] if saved else "",
        "source": "upload",
    })
    write_current_record_id(record_id)


def record_complete(
    record_id: str,
    kind: str,
    qr_file: str,
    qr_payload: str,
    qr_mode: str = "real",
    remote_record_id: str = "",
    metadata: dict | None = None,
) -> None:
    metadata = metadata or {}
    completed_at = now_iso()
    append_history_event({
        "id": record_id,
        "kind": kind or "unknown",
        "upload_time": "",
        "complete_time": completed_at,
        "package_time": completed_at,
        "harvest_time": str(metadata.get("harvest_time") or "").strip(),
        "qr_file": qr_file,
        "qr_payload": qr_payload,
        "qr_mode": qr_mode,
        "remote_record_id": remote_record_id,
        "product_tag_id": metadata.get("product_tag_id", ""),
        "batch_id": metadata.get("batch_id", ""),
        "product_confirmed": metadata.get("product_confirmed", False),
        "product_confirmed_by": metadata.get("product_confirmed_by", ""),
        "source": "complete",
    })
    write_current_record_id(record_id)


def latest_record_id() -> str:
    if CURRENT_RECORD_FILE.exists():
        value = CURRENT_RECORD_FILE.read_text(encoding="utf-8").strip()
        if value:
            return value
    if HISTORY_FILE.exists():
        for line in reversed(HISTORY_FILE.read_text(encoding="utf-8").splitlines()):
            try:
                item = json.loads(line)
            except Exception:
                continue
            value = str(item.get("id", "")).strip()
            if value:
                return value
    value = record_id_from_timestamp(timestamp())
    write_current_record_id(value)
    return value


def normalized_kind_filter(kind: str | None) -> str:
    value = (kind or "").strip()
    if value in {"", "全部", "all", "ALL", "*"}:
        return ""
    return value


def normalized_limit(limit: str | int | None) -> int:
    try:
        value = int(limit) if limit is not None else 50
    except Exception:
        value = 50
    return max(1, min(500, value))


def load_history_records(kind: str | None, limit: str | int | None) -> list[dict]:
    if not HISTORY_FILE.exists():
        return []
    records: dict[str, dict] = {}
    order = 0
    for line in HISTORY_FILE.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except Exception:
            continue
        record_id = str(event.get("id", "")).strip()
        if not record_id:
            continue
        order += 1
        record = records.setdefault(record_id, {
            "id": record_id,
            "kind": "unknown",
            "upload_time": "",
            "complete_time": "",
            "qr_file": "",
            "qr_mode": "",
            "qr_payload": "",
            "filename": "",
            "filenames": [],
        })
        record["_order"] = order
        source = event.get("source")
        if source == "upload":
            record["upload_time"] = event.get("upload_time", record.get("upload_time", ""))
            if event.get("harvest_time"):
                record["harvest_time"] = event.get("harvest_time")
            record["kind"] = event.get("kind") or record.get("kind", "unknown")
            if event.get("product_tag_id"):
                record["product_tag_id"] = event.get("product_tag_id")
            record["filename"] = event.get("filename", record.get("filename", ""))
            if event.get("filenames"):
                record["filenames"] = event.get("filenames")
        elif source == "complete":
            record["kind"] = event.get("kind") or record.get("kind", "unknown")
            record["complete_time"] = event.get("complete_time", "")
            record["package_time"] = event.get("package_time") or event.get("complete_time", "")
            if event.get("harvest_time"):
                record["harvest_time"] = event.get("harvest_time")
            record["qr_file"] = event.get("qr_file", "")
            record["qr_mode"] = event.get("qr_mode", "")
            record["qr_payload"] = event.get("qr_payload", "")
            for key in ("product_tag_id", "batch_id", "product_confirmed", "product_confirmed_by"):
                if event.get(key) not in {None, ""}:
                    record[key] = event.get(key)
        else:
            record.update(event)
    kind_filter = normalized_kind_filter(kind)
    result = []
    for record in records.values():
        if kind_filter and record.get("kind") != kind_filter:
            continue
        item = dict(record)
        item.pop("_order", None)
        item.setdefault("id", "")
        item.setdefault("kind", "unknown")
        item.setdefault("upload_time", "")
        item.setdefault("complete_time", "")
        item.setdefault("harvest_time", "")
        item.setdefault("package_time", item.get("complete_time", ""))
        item.setdefault("qr_file", "")
        item.setdefault("qr_mode", "")
        item.setdefault("qr_payload", "")
        item.setdefault("filename", "")
        item.setdefault("filenames", [])
        item.setdefault("product_tag_id", "")
        item.setdefault("batch_id", "")
        item.setdefault("product_confirmed", False)
        item.setdefault("product_confirmed_by", "")
        result.append(item)
    result.sort(key=lambda item: records[item["id"]].get("_order", 0), reverse=True)
    return result[:normalized_limit(limit)]


def find_record(record_id: str) -> dict | None:
    for item in load_history_records("", 500):
        if item.get("id") == record_id:
            return item
    return None


def parse_multipart(body: bytes, content_type: str) -> tuple[list[tuple[str, bytes]], dict[str, str]]:
    marker = "boundary="
    if marker not in content_type:
        return [], {}
    boundary = content_type.split(marker, 1)[1].split(";", 1)[0].strip().strip('"')
    boundary_bytes = ("--" + boundary).encode("utf-8", errors="replace")
    files = []
    fields: dict[str, str] = {}
    for part in body.split(boundary_bytes):
        part = part.strip()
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
            files.append((safe_name(filename_match.group(1)), data))
        else:
            fields[field_name] = data.decode("utf-8", errors="replace")
    return files, fields


def make_multipart_body(fields: list[tuple[str, str]], files: list[tuple[str, str, str, bytes]]) -> tuple[bytes, str]:
    boundary = "----p17-board-sync-%s" % timestamp()
    chunks: list[bytes] = []
    for name, value in fields:
        chunks.append(("--%s\r\n" % boundary).encode("utf-8"))
        chunks.append(('Content-Disposition: form-data; name="%s"\r\n\r\n' % name).encode("utf-8"))
        chunks.append(str(value).encode("utf-8"))
        chunks.append(b"\r\n")
    for field, filename, content_type, data in files:
        chunks.append(("--%s\r\n" % boundary).encode("utf-8"))
        chunks.append(
            (
                'Content-Disposition: form-data; name="%s"; filename="%s"\r\n'
                "Content-Type: %s\r\n\r\n"
            % (field, safe_name(filename), content_type)).encode("utf-8")
        )
        chunks.append(data)
        chunks.append(b"\r\n")
    chunks.append(("--%s--\r\n" % boundary).encode("utf-8"))
    return b"".join(chunks), "multipart/form-data; boundary=%s" % boundary


def http_post_to_p17(path: str, body: bytes, content_type: str) -> tuple[int, dict[str, str], bytes]:
    if not P17_LAPTOP_BASE_URL:
        raise RuntimeError("P17_LAPTOP_BASE_URL is not configured")
    url = P17_LAPTOP_BASE_URL + path
    headers = {"Content-Type": content_type}
    if P17_UPLOAD_TOKEN:
        headers["X-Upload-Token"] = P17_UPLOAD_TOKEN
    request = Request(url, data=body, headers=headers, method="POST")
    with urlopen(request, timeout=P17_SYNC_TIMEOUT) as response:
        response_headers = {key.lower(): value for key, value in response.headers.items()}
        return response.status, response_headers, response.read()


def http_get_to_p17(path: str) -> tuple[int, dict[str, str], bytes]:
    if not P17_LAPTOP_BASE_URL:
        raise RuntimeError("P17_LAPTOP_BASE_URL is not configured")
    request = Request(P17_LAPTOP_BASE_URL + path, method="GET")
    with urlopen(request, timeout=P17_SYNC_TIMEOUT) as response:
        response_headers = {key.lower(): value for key, value in response.headers.items()}
        return response.status, response_headers, response.read()


def current_p17_sync(record_id: str) -> dict:
    record = find_record(record_id)
    if record is None:
        return {}
    remote_record_id = str(record.get("p17_remote_record_id", "")).strip()
    public_url = str(record.get("p17_public_url", "")).strip()
    return {
        "remote_record_id": remote_record_id,
        "public_url": public_url,
        "photo_count": len(record_upload_names(record)),
    }


def sync_upload_to_p17_laptop(record_id: str, kind: str) -> dict:
    record = find_record(record_id)
    if record is None:
        raise RuntimeError("record not found before upload sync: %s" % record_id)

    cached = current_p17_sync(record_id)
    if cached.get("remote_record_id"):
        return cached

    upload_names = record_upload_names(record)
    if not upload_names:
        raise RuntimeError("no uploaded photos found for sync: %s" % record_id)

    files = []
    for name in upload_names:
        safe = safe_static_name(name)
        if not safe:
            continue
        path = UPLOADS / safe
        if not path.is_file():
            raise RuntimeError("uploaded photo missing for sync: %s" % path)
        files.append(("file", safe, content_type_for_name(safe), path.read_bytes()))
    if not files:
        raise RuntimeError("no readable uploaded photos for sync: %s" % record_id)

    fields = [("record_id", record_id), ("kind", kind or record.get("kind") or "unknown")]
    if record.get("product_tag_id"):
        fields.append(("product_tag_id", str(record.get("product_tag_id") or "")))
    if record.get("harvest_time"):
        fields.append(("harvest_time", str(record.get("harvest_time") or "")))
    body, content_type = make_multipart_body(fields, files)
    upload_status, _, upload_body = http_post_to_p17("/api/upload", body, content_type)
    if upload_status != 200:
        raise RuntimeError("upload returned HTTP %s" % upload_status)
    try:
        upload_payload = json.loads(upload_body.decode("utf-8"))
    except Exception as exc:
        raise RuntimeError("upload returned invalid JSON: %s" % exc) from exc
    if not upload_payload.get("ok"):
        raise RuntimeError("upload failed: %s" % upload_payload)

    remote_record_id = str(upload_payload.get("record_id") or record_id)
    public_url = str(upload_payload.get("public_url") or "")
    append_history_event({
        "id": record_id,
        "p17_remote_record_id": remote_record_id,
        "p17_public_url": public_url,
        "source": "p17_upload_sync",
    })
    return {
        "remote_record_id": remote_record_id,
        "public_url": public_url,
        "photo_count": len(files),
    }


def recognize_record_on_p17_laptop(record_id: str, kind: str) -> dict:
    sync = sync_upload_to_p17_laptop(record_id, kind)
    remote_record_id = str(sync.get("remote_record_id") or record_id).strip()
    recognize_body = json.dumps(
        {"record_id": remote_record_id},
        ensure_ascii=False,
    ).encode("utf-8")
    status, _, body = http_post_to_p17(
        "/api/recognize",
        recognize_body,
        "application/json; charset=utf-8",
    )
    if status != 200:
        raise RuntimeError("recognize returned HTTP %s" % status)
    try:
        result = json.loads(body.decode("utf-8"))
    except Exception as exc:
        raise RuntimeError("recognize returned invalid JSON: %s" % exc) from exc
    if not result.get("ok"):
        raise RuntimeError("recognize failed: %s" % result)
    append_history_event({
        "id": record_id,
        "recognition": result,
        "source": "recognition",
    })
    result["remote_record_id"] = remote_record_id
    result["public_url"] = sync.get("public_url", "")
    return result


def sync_record_to_p17_laptop(record_id: str, kind: str, metadata: dict | None = None) -> dict:
    record = find_record(record_id)
    if record is None:
        raise RuntimeError("record not found before sync: %s" % record_id)
    sync = sync_upload_to_p17_laptop(record_id, kind)
    remote_record_id = str(sync.get("remote_record_id") or record_id)
    complete_payload = {"record_id": remote_record_id, "kind": kind or "unknown"}
    harvest_time = str((metadata or {}).get("harvest_time") or record.get("harvest_time") or "").strip()
    if harvest_time:
        complete_payload["harvest_time"] = harvest_time
    for key in ("product_tag_id", "batch_id", "product_confirmed", "product_confirmed_by"):
        if metadata and key in metadata:
            complete_payload[key] = metadata[key]
    complete_body = json.dumps(complete_payload, ensure_ascii=False).encode("utf-8")
    complete_status, complete_headers, png = http_post_to_p17(
        "/api/complete",
        complete_body,
        "application/json; charset=utf-8",
    )
    if complete_status != 200:
        raise RuntimeError("complete returned HTTP %s" % complete_status)
    if not png.startswith(b"\x89PNG\r\n\x1a\n"):
        raise RuntimeError("complete did not return a PNG QR")
    public_url = complete_headers.get("x-public-url") or str(sync.get("public_url") or "")
    if not public_url.startswith("https://"):
        raise RuntimeError("public URL is not HTTPS: %s" % public_url)
    return {
        "ok": True,
        "png": png,
        "public_url": public_url,
        "remote_record_id": remote_record_id,
        "photo_count": sync.get("photo_count", 0),
    }


# --------------------------------------------------------------------------
# 云端权威汇聚平台异步 outbox(形态甲)
#
# 设计要点(见实施计划 模块1):
#   * CLOUD_AGGREGATOR_URL 未配置 → outbox 整体禁用, 板端行为零变化。
#   * /complete 完成后只做一次本地 append(写一条 pending), 不发网络, 不阻塞打印。
#   * 后台 daemon 线程每 CLOUD_OUTBOX_FLUSH_INTERVAL 秒扫描 pending 项, 打包照片
#     POST 到云端 /ingest; 成功则移出队列, 失败则保留 pending 下轮重试。
#   * 幂等键 = DEVICE_ID 前缀的 record_id, 云端按内容去重, 重推无害。
# --------------------------------------------------------------------------


def cloud_outbox_enabled() -> bool:
    return bool(CLOUD_AGGREGATOR_URL)


def _read_outbox_entries() -> list[dict]:
    """Load all outbox entries (caller must hold OUTBOX_LOCK)."""
    if not OUTBOX_FILE.exists():
        return []
    entries: list[dict] = []
    for line in OUTBOX_FILE.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            entries.append(json.loads(line))
        except Exception:
            # 损坏行不应阻断整个队列, 跳过即可(完整日志在 logs/)。
            continue
    return entries


def _write_outbox_entries(entries: list[dict]) -> None:
    """Atomically rewrite the outbox (caller must hold OUTBOX_LOCK)."""
    ensure_dirs()
    tmp = OUTBOX_FILE.with_suffix(".jsonl.tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        for entry in entries:
            handle.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n")
    os.replace(tmp, OUTBOX_FILE)


def enqueue_cloud_outbox(record_id: str) -> None:
    """Append a pending push for record_id. No-op when the cloud is not configured.

    本地 I/O only — 绝不发网络, 不在打印关键路径上。已存在未完成的同 record_id
    则跳过, 避免重复入队。
    """
    if not cloud_outbox_enabled():
        return
    record_id = str(record_id or "").strip()
    if not record_id:
        return
    with OUTBOX_LOCK:
        entries = _read_outbox_entries()
        for entry in entries:
            if entry.get("record_id") == record_id and entry.get("status") == "pending":
                return
        entries.append({
            "record_id": record_id,
            "status": "pending",
            "attempts": 0,
            "enqueued_at": now_iso(),
            "last_error": "",
        })
        _write_outbox_entries(entries)


def build_cloud_ingest_request(record: dict) -> tuple[bytes, str]:
    """Build the multipart body pushed to the cloud /ingest endpoint.

    携带记录元数据 + 全部照片字节。云端据此重建与板端逐像素一致的兜底页。
    """
    record_id = str(record.get("id") or "").strip()
    fields: list[tuple[str, str]] = [("record_id", record_id)]
    if DEVICE_ID:
        fields.append(("device_id", DEVICE_ID))
    for key in (
        "kind",
        "harvest_time",
        "product_tag_id",
        "batch_id",
        "qr_payload",
        "qr_mode",
        "upload_time",
        "complete_time",
        "package_time",
        "product_confirmed_by",
    ):
        value = record.get(key)
        if value not in (None, ""):
            fields.append((key, str(value)))
    if record.get("product_confirmed"):
        fields.append(("product_confirmed", "1"))

    files: list[tuple[str, str, str, bytes]] = []
    for name in record_upload_names(record):
        path = UPLOADS / name
        if not path.is_file():
            continue
        files.append(("file", name, content_type_for_name(name), path.read_bytes()))
    return make_multipart_body(fields, files)


def http_post_to_cloud(path: str, body: bytes, content_type: str) -> int:
    if not CLOUD_AGGREGATOR_URL:
        raise RuntimeError("CLOUD_AGGREGATOR_URL is not configured")
    headers = {"Content-Type": content_type}
    if CLOUD_AGGREGATOR_TOKEN:
        headers["X-Ingest-Token"] = CLOUD_AGGREGATOR_TOKEN
    request = Request(CLOUD_AGGREGATOR_URL + path, data=body, headers=headers, method="POST")
    with urlopen(request, timeout=CLOUD_AGGREGATOR_TIMEOUT) as response:
        response.read()
        return response.status


def push_record_to_cloud(record_id: str) -> None:
    """Push one record to the cloud aggregator. Raises on any failure."""
    record = find_record(record_id)
    if record is None:
        raise RuntimeError("record not found for cloud push: %s" % record_id)
    body, content_type = build_cloud_ingest_request(record)
    status = http_post_to_cloud("/ingest", body, content_type)
    if status != 200:
        raise RuntimeError("cloud /ingest returned HTTP %s" % status)


def flush_cloud_outbox_once() -> int:
    """Try to push every pending entry. Returns the number successfully pushed.

    成功项移出队列; 失败项保留 pending(attempts+1)下轮重试。配置了
    CLOUD_OUTBOX_MAX_ATTEMPTS(>0) 时, 超过上限的项标 failed 并移出队列(仅记日志,
    不阻塞后续记录)。
    """
    if not cloud_outbox_enabled():
        return 0
    with OUTBOX_LOCK:
        entries = _read_outbox_entries()
    if not entries:
        return 0

    remaining: list[dict] = []
    pushed = 0
    for entry in entries:
        if entry.get("status") != "pending":
            continue
        record_id = str(entry.get("record_id") or "").strip()
        if not record_id:
            continue
        try:
            push_record_to_cloud(record_id)
            pushed += 1
            log("cloud outbox flushed record_id=%s attempts=%s" % (record_id, entry.get("attempts", 0)))
        except Exception as exc:
            attempts = int(entry.get("attempts", 0)) + 1
            entry["attempts"] = attempts
            entry["last_error"] = str(exc)
            entry["updated_at"] = now_iso()
            if CLOUD_OUTBOX_MAX_ATTEMPTS > 0 and attempts >= CLOUD_OUTBOX_MAX_ATTEMPTS:
                log("cloud outbox giving up record_id=%s attempts=%s error=%s" % (record_id, attempts, exc))
            else:
                log("cloud outbox push failed record_id=%s attempts=%s error=%s" % (record_id, attempts, exc))
                remaining.append(entry)

    with OUTBOX_LOCK:
        # 重新读取以合并 flush 期间新入队的 pending 项, 避免覆盖丢失。
        current = _read_outbox_entries()
        processed_ids = {e.get("record_id") for e in entries}
        for entry in current:
            if entry.get("record_id") not in processed_ids:
                remaining.append(entry)
        _write_outbox_entries(remaining)
    return pushed


def cloud_outbox_worker(stop_event: threading.Event) -> None:
    interval = max(1.0, CLOUD_OUTBOX_FLUSH_INTERVAL)
    log("cloud outbox worker started url=%s interval=%ss" % (CLOUD_AGGREGATOR_URL, interval))
    while not stop_event.is_set():
        try:
            flush_cloud_outbox_once()
        except Exception as exc:
            # worker 永不因单轮异常退出。
            log("cloud outbox worker error: %s" % exc)
        stop_event.wait(interval)


def capture_snapshot() -> bytes:
    ensure_dirs()
    with SNAPSHOT_LOCK:
        target = GENERATED / LATEST_SNAPSHOT_NAME
        tmp = GENERATED / ("snapshot_%s.jpg" % timestamp())
        cmd = [
            FSWEBCAM,
            "-d",
            CAMERA_DEVICE,
            "-r",
            CAMERA_RESOLUTION,
            "--jpeg",
            "95",
            "--no-banner",
            str(tmp),
        ]
        log("capture snapshot command: %s" % " ".join(cmd))
        result = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=CAPTURE_TIMEOUT,
            check=False,
        )
        if result.returncode != 0 or not tmp.exists() or tmp.stat().st_size == 0:
            log("snapshot capture failed rc=%s output=%s" % (result.returncode, result.stdout[-500:]))
            raise RuntimeError("fswebcam capture failed")
        tmp.replace(target)
        data = target.read_bytes()
        log("snapshot captured device=%s resolution=%s bytes=%d" % (CAMERA_DEVICE, CAMERA_RESOLUTION, len(data)))
        return data


GF_EXP = [0] * 512
GF_LOG = [0] * 256


def _init_gf() -> None:
    value = 1
    for i in range(255):
        GF_EXP[i] = value
        GF_LOG[value] = i
        value <<= 1
        if value & 0x100:
            value ^= 0x11D
    for i in range(255, 512):
        GF_EXP[i] = GF_EXP[i - 255]


_init_gf()


def gf_mul(x: int, y: int) -> int:
    if x == 0 or y == 0:
        return 0
    return GF_EXP[GF_LOG[x] + GF_LOG[y]]


def rs_generator_poly(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        term = [1, GF_EXP[i]]
        product = [0] * (len(poly) + 1)
        for j, a in enumerate(poly):
            product[j] ^= gf_mul(a, term[0])
            product[j + 1] ^= gf_mul(a, term[1])
        poly = product
    return poly


def rs_remainder(data: list[int], degree: int) -> list[int]:
    generator = rs_generator_poly(degree)
    rem = [0] * degree
    for byte in data:
        factor = byte ^ rem[0]
        rem = rem[1:] + [0]
        for i in range(degree):
            rem[i] ^= gf_mul(generator[i + 1], factor)
    return rem


def append_bits(bits: list[int], value: int, length: int) -> None:
    for i in range(length - 1, -1, -1):
        bits.append((value >> i) & 1)


def make_data_codewords(payload: str) -> list[int]:
    data = payload.encode("utf-8")
    max_payload = (QR_DATA_CODEWORDS * 8 - 4 - 8) // 8
    if len(data) > max_payload:
        raise ValueError("QR payload too long for version 5-L: %d bytes > %d" % (len(data), max_payload))
    bits: list[int] = []
    append_bits(bits, 0b0100, 4)
    append_bits(bits, len(data), 8)
    for byte in data:
        append_bits(bits, byte, 8)
    capacity = QR_DATA_CODEWORDS * 8
    append_bits(bits, 0, min(4, capacity - len(bits)))
    while len(bits) % 8:
        bits.append(0)
    result = []
    for i in range(0, len(bits), 8):
        value = 0
        for bit in bits[i:i + 8]:
            value = (value << 1) | bit
        result.append(value)
    pad = 0xEC
    while len(result) < QR_DATA_CODEWORDS:
        result.append(pad)
        pad = 0x11 if pad == 0xEC else 0xEC
    return result


def set_module(modules: list[list[bool]], reserved: list[list[bool]], x: int, y: int, value: bool, reserve: bool = True) -> None:
    if 0 <= x < QR_SIZE and 0 <= y < QR_SIZE:
        modules[y][x] = value
        if reserve:
            reserved[y][x] = True


def add_finder(modules: list[list[bool]], reserved: list[list[bool]], x0: int, y0: int) -> None:
    for dy in range(-1, 8):
        for dx in range(-1, 8):
            x = x0 + dx
            y = y0 + dy
            if not (0 <= x < QR_SIZE and 0 <= y < QR_SIZE):
                continue
            dark = False
            if 0 <= dx <= 6 and 0 <= dy <= 6:
                dark = dx in (0, 6) or dy in (0, 6) or (2 <= dx <= 4 and 2 <= dy <= 4)
            set_module(modules, reserved, x, y, dark, True)


def add_alignment(modules: list[list[bool]], reserved: list[list[bool]], cx: int, cy: int) -> None:
    for dy in range(-2, 3):
        for dx in range(-2, 3):
            x = cx + dx
            y = cy + dy
            dark = max(abs(dx), abs(dy)) == 2 or (dx == 0 and dy == 0)
            set_module(modules, reserved, x, y, dark, True)


def reserve_format_areas(reserved: list[list[bool]]) -> None:
    for i in range(9):
        if i != 6:
            reserved[i][8] = True
            reserved[8][i] = True
    for i in range(8):
        reserved[8][QR_SIZE - 1 - i] = True
    for i in range(7):
        reserved[QR_SIZE - 1 - i][8] = True


def add_function_patterns(modules: list[list[bool]], reserved: list[list[bool]]) -> None:
    add_finder(modules, reserved, 0, 0)
    add_finder(modules, reserved, QR_SIZE - 7, 0)
    add_finder(modules, reserved, 0, QR_SIZE - 7)
    add_alignment(modules, reserved, 30, 30)
    for i in range(8, QR_SIZE - 8):
        value = i % 2 == 0
        set_module(modules, reserved, i, 6, value, True)
        set_module(modules, reserved, 6, i, value, True)
    reserve_format_areas(reserved)
    set_module(modules, reserved, 8, QR_SIZE - 8, True, True)


def place_data(modules: list[list[bool]], reserved: list[list[bool]], bits: list[int]) -> None:
    bit_index = 0
    upward = True
    x = QR_SIZE - 1
    while x > 0:
        if x == 6:
            x -= 1
        y_range = range(QR_SIZE - 1, -1, -1) if upward else range(QR_SIZE)
        for y in y_range:
            for col in (x, x - 1):
                if reserved[y][col]:
                    continue
                bit = bits[bit_index] if bit_index < len(bits) else 0
                modules[y][col] = bool(bit)
                bit_index += 1
        upward = not upward
        x -= 2


def mask_condition(x: int, y: int, mask: int) -> bool:
    if mask != 0:
        raise ValueError("only mask 0 is implemented")
    return (x + y) % 2 == 0


def apply_mask(modules: list[list[bool]], reserved: list[list[bool]], mask: int) -> None:
    for y in range(QR_SIZE):
        for x in range(QR_SIZE):
            if not reserved[y][x] and mask_condition(x, y, mask):
                modules[y][x] = not modules[y][x]


def format_bits(error_correction_bits: int, mask: int) -> int:
    data = (error_correction_bits << 3) | mask
    value = data << 10
    generator = 0x537
    for i in range(14, 9, -1):
        if (value >> i) & 1:
            value ^= generator << (i - 10)
    return ((data << 10) | (value & 0x3FF)) ^ 0x5412


def add_format_bits(modules: list[list[bool]], reserved: list[list[bool]], mask: int) -> None:
    bits = format_bits(QR_ERROR_CORRECTION_FORMAT_BITS, mask)

    def bit(i: int) -> bool:
        return ((bits >> i) & 1) != 0

    for i in range(6):
        set_module(modules, reserved, 8, i, bit(i), True)
    set_module(modules, reserved, 8, 7, bit(6), True)
    set_module(modules, reserved, 8, 8, bit(7), True)
    set_module(modules, reserved, 7, 8, bit(8), True)
    for i in range(9, 15):
        set_module(modules, reserved, 14 - i, 8, bit(i), True)

    for i in range(8):
        set_module(modules, reserved, QR_SIZE - 1 - i, 8, bit(i), True)
    for i in range(8, 15):
        set_module(modules, reserved, 8, QR_SIZE - 15 + i, bit(i), True)

    set_module(modules, reserved, 8, QR_SIZE - 8, True, True)


def png_chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def qr_modules_to_png(modules: list[list[bool]]) -> bytes:
    module_count = QR_SIZE + QR_BORDER * 2
    width = module_count * QR_SCALE
    height = width
    white = b"\xff\xff\xff"
    black = b"\x00\x00\x00"
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        my = y // QR_SCALE - QR_BORDER
        for x in range(width):
            mx = x // QR_SCALE - QR_BORDER
            dark = 0 <= mx < QR_SIZE and 0 <= my < QR_SIZE and modules[my][mx]
            raw.extend(black if dark else white)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", ihdr) + png_chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + png_chunk(b"IEND", b"")


def make_qr_png(payload: str) -> bytes:
    data_codewords = make_data_codewords(payload)
    ecc = rs_remainder(data_codewords, QR_ECC_CODEWORDS)
    all_codewords = data_codewords + ecc
    bits: list[int] = []
    for byte in all_codewords:
        append_bits(bits, byte, 8)
    modules = [[False for _ in range(QR_SIZE)] for _ in range(QR_SIZE)]
    reserved = [[False for _ in range(QR_SIZE)] for _ in range(QR_SIZE)]
    add_function_patterns(modules, reserved)
    place_data(modules, reserved, bits)
    apply_mask(modules, reserved, QR_MASK)
    add_format_bits(modules, reserved, QR_MASK)
    return qr_modules_to_png(modules)


def build_qr_payload(record_id: str) -> str:
    return "%s/view?id=%s" % (PUBLIC_BASE_URL, record_id)


def latest_qr_payload() -> str:
    path = GENERATED / LATEST_QR_PAYLOAD_NAME
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8").strip()


def tspl_quote(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def centered_axis_offset(total_dots: int, item_dots: int, minimum: int = 0) -> int:
    if total_dots <= item_dots:
        return minimum
    return max(minimum, (total_dots - item_dots) // 2)


def bounded_axis_offset(total_dots: int, item_dots: int, offset_dots: int, minimum: int = 0) -> int:
    if total_dots <= item_dots:
        return minimum
    maximum = max(minimum, total_dots - item_dots)
    return min(maximum, max(minimum, centered_axis_offset(total_dots, item_dots, minimum) + offset_dots))


def tspl_qr_print_size_dots() -> int:
    return QR_SIZE * TSPL_QR_CELL_DOTS


def build_gp2120tu_tspl(payload: str, label_w_mm: int, label_h_mm: int, gap_mm: int) -> bytes:
    label_w_dots = label_w_mm * PRINT_DOTS_PER_MM
    label_h_dots = label_h_mm * PRINT_DOTS_PER_MM
    qr_dots = tspl_qr_print_size_dots()
    qr_x = centered_axis_offset(label_w_dots, qr_dots)
    qr_y = bounded_axis_offset(label_h_dots, qr_dots, TSPL_QR_Y_OFFSET_DOTS)
    lines = [
        "SIZE %d mm,%d mm" % (label_w_mm, label_h_mm),
        "GAP %d mm,0" % gap_mm,
        "REFERENCE 0,0",
        "GAPDETECT",
        "DIRECTION 1",
        "CLS",
        "SHIFT 0,-30",
        'QRCODE %d,%d,H,5,A,0,M2,S7,"%s"' % (qr_x, qr_y, tspl_quote(payload)),
        "PRINT 1,1",
    ]
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


def print_gp2120tu_latest_payload(
    device: str,
    label_w_mm: int,
    label_h_mm: int,
    gap_mm: int,
    expected_record_id: str = "",
) -> dict:
    payload = latest_qr_payload()
    if not payload:
        return {
            "ok": False,
            "stage": "P15",
            "backend": "gp2120tu-tspl-raw",
            "device": device,
            "error": "latest QR payload missing; run /complete before /print",
        }
    if expected_record_id and expected_record_id not in payload:
        return {
            "ok": False,
            "stage": "P15",
            "backend": "gp2120tu-tspl-raw",
            "device": device,
            "payload": payload,
            "expected_record_id": expected_record_id,
            "error": "latest QR payload does not match current record; run /complete before /print",
        }
    data = build_gp2120tu_tspl(payload, label_w_mm, label_h_mm, gap_mm)
    try:
        with open(device, "wb") as handle:
            handle.write(data)
    except Exception as exc:
        return {
            "ok": False,
            "stage": "P15",
            "backend": "gp2120tu-tspl-raw",
            "device": device,
            "payload": payload,
            "error": "raw print write failed: %s" % exc,
        }
    return {
        "ok": True,
        "stage": "P15",
        "backend": "gp2120tu-tspl-raw",
        "device": device,
        "payload": payload,
        "label_w_mm": label_w_mm,
        "label_h_mm": label_h_mm,
        "gap_mm": gap_mm,
        "bytes": len(data),
    }


def save_qr_outputs(png: bytes, record_id: str, payload: str) -> str:
    ensure_dirs()
    out_name = "qr_%s.png" % record_id
    payload_name = "qr_%s_payload.txt" % record_id
    out = GENERATED / out_name
    out.write_bytes(png)
    (GENERATED / LATEST_QR_NAME).write_bytes(png)
    (GENERATED / payload_name).write_text(payload + "\n", encoding="utf-8")
    (GENERATED / LATEST_QR_PAYLOAD_NAME).write_text(payload + "\n", encoding="utf-8")
    return "generated/%s" % out_name


def chinese_layer_number(value: int) -> str:
    digits = ["零", "一", "二", "三", "四", "五", "六", "七", "八", "九"]
    if 0 < value < len(digits):
        return digits[value]
    if value == 10:
        return "十"
    if 10 < value < 20:
        return "十" + digits[value % 10]
    if 20 <= value < 100:
        tens = value // 10
        ones = value % 10
        suffix = digits[ones] if ones else ""
        return digits[tens] + "十" + suffix
    return str(value)


def layer_photo_caption(index: int) -> str:
    return "第%s层" % chinese_layer_number(index)


def view_html(record_id: str) -> bytes:
    record = find_record(record_id)
    if record is None:
        body = "<!doctype html><html><head><meta charset='utf-8'><title>Record not found</title></head><body><h1>Record not found</h1><p>%s</p></body></html>" % html.escape(record_id)
        return body.encode("utf-8")
    upload_names = record_upload_names(record)
    filename_text = ", ".join(upload_names) or str(record.get("filename", ""))
    qr_file = str(record.get("qr_file", ""))
    rows = [
        ("record_id", record.get("id", "")),
        ("kind", record.get("kind", "")),
        ("upload_time", record.get("upload_time", "")),
        ("complete_time", record.get("complete_time", "")),
        ("uploaded filename", filename_text),
        ("qr_file", qr_file),
        ("qr_mode", record.get("qr_mode", "")),
        ("qr_payload", record.get("qr_payload", "")),
    ]
    items = "\n".join("<tr><th>%s</th><td>%s</td></tr>" % (html.escape(k), html.escape(str(v))) for k, v in rows)
    preview_items = []
    layer_index = 0
    for name in upload_names:
        if not is_display_image(name):
            continue
        layer_index += 1
        caption = layer_photo_caption(layer_index)
        preview_items.append(
            "<figure><img src=\"%s\" alt=\"%s\"><figcaption>%s</figcaption></figure>"
            % (
                html.escape(static_url("uploads", name), quote=True),
                html.escape(caption, quote=True),
                html.escape(caption),
            )
        )
    qr_name = safe_static_name(qr_file)
    if qr_name and is_display_image(qr_name):
        preview_items.append(
            "<figure><img src=\"%s\" alt=\"QR image\"><figcaption>二维码</figcaption></figure>"
            % html.escape(static_url("generated", qr_name), quote=True)
        )
    previews = "\n".join(preview_items)
    if previews:
        previews = "<section class=\"previews\">\n%s\n</section>" % previews
    body = """<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <title>P12_3 Record %s</title>
  <style>
    body { font-family: sans-serif; margin: 24px; line-height: 1.5; }
    table { border-collapse: collapse; min-width: 520px; }
    th, td { border: 1px solid #bbb; padding: 6px 10px; text-align: left; }
    th { background: #f2f2f2; }
    .previews { margin-top: 18px; display: flex; flex-wrap: wrap; gap: 18px; align-items: flex-start; }
    figure { margin: 0; }
    img { max-width: 360px; max-height: 360px; border: 1px solid #bbb; display: block; }
    figcaption { margin-top: 6px; color: #444; font-size: 14px; word-break: break-all; max-width: 360px; }
  </style>
</head>
<body>
  <h1>P12_3 Record</h1>
  <table>
%s
  </table>
%s
</body>
</html>""" % (html.escape(record_id), items, previews)
    return body.encode("utf-8")


class BoardLocalHandler(BaseHTTPRequestHandler):
    server_version = "P12_3BoardLocal/0.1"
    protocol_version = "HTTP/1.0"

    def send_bytes(self, status: int, content_type: str, data: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        if data:
            self.wfile.write(data)

    def send_json(self, status: int, payload: dict) -> None:
        self.send_bytes(status, "application/json; charset=utf-8", json_bytes(payload))

    def send_text(self, status: int, text: str) -> None:
        self.send_bytes(status, "text/plain; charset=utf-8", text.encode("utf-8"))

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        static = static_file_response(parsed.path, "/uploads/", UPLOADS)
        if static is not None:
            content_type, data = static
            self.send_bytes(200, content_type, data)
            log("GET %s bytes=%d" % (parsed.path, len(data)))
            return

        static = static_file_response(parsed.path, "/generated/", GENERATED)
        if static is not None:
            content_type, data = static
            self.send_bytes(200, content_type, data)
            log("GET %s bytes=%d" % (parsed.path, len(data)))
            return

        if parsed.path == "/" and query.get("action", [""])[0] == "snapshot":
            try:
                data = capture_snapshot()
                self.send_bytes(200, "image/jpeg", data)
            except Exception as exc:
                log("GET snapshot failed: %s" % exc)
                self.send_text(503, "snapshot unavailable\n")
            return

        if parsed.path == "/records":
            kind = query.get("kind", ["全部"])[0]
            limit = query.get("limit", ["50"])[0]
            records = load_history_records(kind, limit)
            payload = time_status_payload()
            payload["records"] = records
            log("GET /records kind=%s limit=%s count=%d" % (kind, limit, len(records)))
            self.send_json(200, payload)
            return

        if parsed.path in {"/time", "/status"}:
            payload = time_status_payload()
            payload["records_count"] = len(load_history_records("", 500))
            payload["public_base_url"] = PUBLIC_BASE_URL
            self.send_json(200, payload)
            log("GET %s time_valid=%s server_time=%s" % (
                parsed.path,
                payload.get("time_valid"),
                payload.get("server_time"),
            ))
            return

        if parsed.path in {"/api/products", "/api/batches"}:
            target_path = parsed.path + (("?" + parsed.query) if parsed.query else "")
            empty_key = "products" if parsed.path == "/api/products" else "batches"
            try:
                status, headers, data = http_get_to_p17(target_path)
                self.send_bytes(status, headers.get("content-type", "application/json"), data)
                log("GET %s proxied from traceability service" % target_path)
            except Exception as exc:
                log("GET %s proxy failed: %s" % (target_path, exc))
                self.send_json(200, {"ok": True, empty_key: []})
            return

        if parsed.path == "/view":
            record_id = query.get("id", [""])[0].strip()
            if not record_id:
                record_id = latest_record_id()
            self.send_bytes(200, "text/html; charset=utf-8", view_html(record_id))
            log("GET /view id=%s" % record_id)
            return

        self.send_text(404, "Not found\n")

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length", "0") or "0")
        content_type = self.headers.get("Content-Type", "")
        body = self.rfile.read(length)
        ts = timestamp()

        if parsed.path == "/upload":
            saved = []
            parts, fields = parse_multipart(body, content_type) if "multipart/form-data" in content_type else ([], {})
            if parts:
                for filename, data in parts:
                    target = UPLOADS / ("%s_%s" % (ts, safe_name(filename)))
                    target.write_bytes(data)
                    saved.append(target.name)
            else:
                target = UPLOADS / ("%s_upload.bin" % ts)
                target.write_bytes(body)
                saved.append(target.name)
            record_id = record_id_from_timestamp(ts)
            harvest_time = str(fields.get("harvest_time") or fields.get("collection_time") or "").strip()
            kind = str(fields.get("kind") or "unknown").strip()
            product_tag_id = str(fields.get("product_tag_id") or "").strip()
            record_upload(record_id, saved, harvest_time, kind, product_tag_id)
            response = {"ok": True, "saved": saved, "record_id": record_id}
            if P17_SYNC_REQUIRED and not P17_LAPTOP_BASE_URL:
                self.send_json(500, {
                    "ok": False,
                    "stage": "traceability",
                    "error": "P17 sync is required but P17_LAPTOP_BASE_URL is not configured",
                })
                log("POST /upload failed: sync required but base URL missing")
                return
            if P17_LAPTOP_BASE_URL:
                try:
                    sync = sync_upload_to_p17_laptop(record_id, kind)
                    response["p17_remote_record_id"] = sync.get("remote_record_id", "")
                    response["p17_public_url"] = sync.get("public_url", "")
                    log(
                        "POST /upload synced to laptop traceability base=%s record_id=%s remote_record_id=%s photos=%s"
                        % (
                            P17_LAPTOP_BASE_URL,
                            record_id,
                            sync.get("remote_record_id", ""),
                            sync.get("photo_count", ""),
                        )
                    )
                except Exception as exc:
                    log("POST /upload upload sync failed: %s" % exc)
                    if P17_SYNC_REQUIRED:
                        self.send_json(502, {
                            "ok": False,
                            "stage": "traceability",
                            "error": "upload sync failed: %s" % exc,
                        })
                        return
                    response["p17_sync_error"] = str(exc)
            self.send_json(200, response)
            log("POST /upload bytes=%d saved=%s record_id=%s" % (len(body), ",".join(saved), record_id))
            return

        if parsed.path == "/api/recognize":
            payload = {}
            try:
                payload = json.loads(body.decode("utf-8")) if body else {}
            except Exception as exc:
                log("POST /api/recognize JSON parse warning: %s" % exc)
            record_id = str(payload.get("record_id") or latest_record_id()).strip()
            kind = str(payload.get("kind") or "unknown")
            if not record_id:
                self.send_json(400, {"ok": False, "error": "record_id required"})
                return
            try:
                result = recognize_record_on_p17_laptop(record_id, kind)
            except Exception as exc:
                if P17_SYNC_REQUIRED:
                    self.send_json(502, {
                        "ok": False,
                        "stage": "traceability",
                        "error": "recognize sync failed: %s" % exc,
                    })
                    log("POST /api/recognize failed: %s" % exc)
                    return
                self.send_json(502, {"ok": False, "error": "recognize sync failed: %s" % exc})
                log("POST /api/recognize failed: %s" % exc)
                return
            self.send_json(200, result)
            log(
                "POST /api/recognize record_id=%s remote_record_id=%s suggested=%s confidence=%s"
                % (
                    record_id,
                    result.get("remote_record_id", ""),
                    result.get("suggested_product_tag_id", ""),
                    result.get("confidence", 0.0),
                )
            )
            return

        record_target = record_api_target(parsed.path)
        if record_target is not None:
            record_id, action = record_target
            if action == "product-confirmation":
                self.handle_product_confirmation(record_id, body)
                return

        if parsed.path == "/complete":
            kind = "unknown"
            payload_json = {}
            try:
                payload_json = json.loads(body.decode("utf-8")) if body else {}
                kind = str(payload_json.get("kind", "unknown"))
            except Exception as exc:
                log("POST /complete JSON parse warning: %s" % exc)
            product_metadata = {}
            for key in ("product_tag_id", "batch_id", "product_confirmed", "product_confirmed_by"):
                if key in payload_json:
                    product_metadata[key] = payload_json[key]
            record_id = latest_record_id()
            record = find_record(record_id) or {}
            harvest_time = str(
                payload_json.get("harvest_time")
                or payload_json.get("collection_time")
                or record.get("harvest_time")
                or ""
            ).strip()
            if harvest_time:
                product_metadata["harvest_time"] = harvest_time
            qr_mode = "real"
            remote_record_id = ""

            if P17_SYNC_REQUIRED and not P17_LAPTOP_BASE_URL:
                self.send_json(500, {
                    "ok": False,
                    "stage": "traceability",
                    "error": "P17 sync is required but P17_LAPTOP_BASE_URL is not configured",
                })
                log("POST /complete failed: sync required but base URL missing")
                return

            if P17_LAPTOP_BASE_URL:
                try:
                    sync = sync_record_to_p17_laptop(record_id, kind, product_metadata)
                    png = sync["png"]
                    qr_payload = sync["public_url"]
                    qr_mode = "p17-laptop"
                    remote_record_id = sync.get("remote_record_id", "")
                    log(
                        "POST /complete synced to laptop traceability base=%s record_id=%s remote_record_id=%s payload=%s photos=%s"
                        % (
                            P17_LAPTOP_BASE_URL,
                            record_id,
                            remote_record_id,
                            qr_payload,
                            sync.get("photo_count", ""),
                        )
                    )
                except Exception as exc:
                    log("POST /complete upload sync failed: %s" % exc)
                    if P17_SYNC_REQUIRED:
                        self.send_json(502, {
                            "ok": False,
                            "stage": "traceability",
                            "error": "upload sync failed: %s" % exc,
                        })
                        return
                    qr_payload = build_qr_payload(record_id)
                    try:
                        png = make_qr_png(qr_payload)
                    except Exception as qr_exc:
                        log("POST /complete local QR fallback failed: %s" % qr_exc)
                        self.send_json(500, {
                            "ok": False,
                            "stage": "P12_3",
                            "error": "local QR fallback failed: %s" % qr_exc,
                        })
                        return
            else:
                qr_payload = build_qr_payload(record_id)
                try:
                    png = make_qr_png(qr_payload)
                except Exception as exc:
                    log("POST /complete real QR generation failed: %s" % exc)
                    self.send_json(500, {
                        "ok": False,
                        "stage": "P12_3",
                        "error": "real QR generation failed: %s" % exc,
                    })
                    return

            qr_file = save_qr_outputs(png, record_id, qr_payload)
            record_complete(record_id, kind, qr_file, qr_payload, qr_mode, remote_record_id, product_metadata)
            # 入队云端异步推送(仅本地 append, 不发网络); 云端未配置则 no-op。
            # 放在出页响应之前, 但仅写本地一行, 不阻塞打印关键路径。
            try:
                enqueue_cloud_outbox(record_id)
            except Exception as outbox_exc:
                # outbox 永不影响出页/打印主流程。
                log("POST /complete cloud outbox enqueue failed: %s" % outbox_exc)
            log("POST /complete produced QR mode=%s record_id=%s payload=%s bytes=%d" % (qr_mode, record_id, qr_payload, len(png)))
            self.send_bytes(200, "image/png", png)
            return

        if parsed.path == "/reset":
            clear_current_record_id()
            self.send_bytes(200, "text/plain; charset=utf-8", b"OK")
            log("POST /reset -> OK")
            return

        if parsed.path == "/print":
            request_payload = {}
            try:
                request_payload = json.loads(body.decode("utf-8")) if body else {}
            except Exception as exc:
                log("POST /print JSON parse warning: %s" % exc)
            expected_record_id = str(request_payload.get("record_id") or "").strip()
            payload = print_gp2120tu_latest_payload(
                PRINT_DEVICE,
                PRINT_LABEL_W_MM,
                PRINT_LABEL_H_MM,
                PRINT_GAP_MM,
                expected_record_id,
            )
            self.send_json(200, payload)
            log("POST /print -> gp2120tu-tspl-raw ok=%s device=%s bytes=%s error=%s" % (
                payload.get("ok"),
                payload.get("device", ""),
                payload.get("bytes", ""),
                payload.get("error", ""),
            ))
            return

        self.send_text(404, "Not found\n")

    def handle_product_confirmation(self, record_id: str, body: bytes) -> None:
        payload = {}
        try:
            payload = json.loads(body.decode("utf-8")) if body else {}
        except Exception as exc:
            log("POST /api/records/%s/product-confirmation JSON parse warning: %s" % (record_id, exc))
        product_tag_id = str(payload.get("product_tag_id") or "").strip()
        if not product_tag_id:
            self.send_json(400, {"ok": False, "error": "product_tag_id required"})
            return
        confirmed_by = str(
            payload.get("confirmed_by")
            or payload.get("product_confirmed_by")
            or "operator"
        )
        confirm_body = json.dumps(
            {
                "product_tag_id": product_tag_id,
                "confirmed_by": confirmed_by,
            },
            ensure_ascii=False,
        ).encode("utf-8")
        try:
            status, _, response_body = http_post_to_p17(
                f"/api/records/{record_id}/product-confirmation",
                confirm_body,
                "application/json; charset=utf-8",
            )
        except Exception as exc:
            if P17_SYNC_REQUIRED:
                self.send_json(502, {
                    "ok": False,
                    "stage": "traceability",
                    "error": "product confirmation sync failed: %s" % exc,
                })
                log("POST /api/records/%s/product-confirmation failed: %s" % (record_id, exc))
                return
            self.send_json(502, {"ok": False, "error": "product confirmation sync failed: %s" % exc})
            log("POST /api/records/%s/product-confirmation failed: %s" % (record_id, exc))
            return
        if status != 200:
            self.send_json(502, {"ok": False, "error": "product confirmation returned HTTP %s" % status})
            log("POST /api/records/%s/product-confirmation returned HTTP %s" % (record_id, status))
            return
        try:
            result = json.loads(response_body.decode("utf-8"))
        except Exception as exc:
            self.send_json(502, {"ok": False, "error": "product confirmation returned invalid JSON: %s" % exc})
            log("POST /api/records/%s/product-confirmation invalid JSON: %s" % (record_id, exc))
            return
        append_history_event({
            "id": record_id,
            "product_tag_id": result.get("product_tag_id", product_tag_id),
            "product_confirmed": bool(result.get("product_confirmed", True)),
            "product_confirmed_by": result.get("product_confirmed_by", confirmed_by),
            "source": "product_confirmation",
        })
        self.send_json(200, result)
        log(
            "POST /api/records/%s/product-confirmation product_tag_id=%s confirmed_by=%s"
            % (record_id, product_tag_id, confirmed_by)
        )

    def log_message(self, fmt: str, *args: object) -> None:
        return


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


def main() -> None:
    ensure_dirs()
    log("P12_3 board local server starting host=%s port=%d base=%s" % (HOST, PORT, BASE))
    log("snapshot uses fswebcam device=%s resolution=%s" % (CAMERA_DEVICE, CAMERA_RESOLUTION))
    log("QR mode=pure-python-version5-L public_base_url=%s no-placeholder-fallback" % PUBLIC_BASE_URL)
    server = ReusableThreadingHTTPServer((HOST, PORT), BoardLocalHandler)
    outbox_stop = threading.Event()
    outbox_thread = None
    if cloud_outbox_enabled():
        outbox_thread = threading.Thread(
            target=cloud_outbox_worker,
            args=(outbox_stop,),
            name="cloud-outbox",
            daemon=True,
        )
        outbox_thread.start()
    else:
        log("cloud outbox disabled (CLOUD_AGGREGATOR_URL not set) — board behavior unchanged")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log("KeyboardInterrupt, server stopping")
    finally:
        outbox_stop.set()
        if outbox_thread is not None:
            outbox_thread.join(timeout=2)
        server.server_close()
        log("P12_3 board local server stopped")


if __name__ == "__main__":
    main()
