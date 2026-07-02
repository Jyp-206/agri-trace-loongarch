#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import time
import zlib
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, urlparse


BASE = Path(__file__).resolve().parent
os.chdir(BASE)

UPLOADS = BASE / "uploads"
GENERATED = BASE / "generated"
LOGS = BASE / "logs"
HISTORY_FILE = GENERATED / "history.jsonl"
CURRENT_RECORD_FILE = GENERATED / "current_record_id.txt"
LATEST_QR_NAME = "latest_qr.png"
LATEST_SNAPSHOT_NAME = "latest_snapshot.jpg"
LOG_FILE = LOGS / "server.log"

HOST = os.environ.get("P12_SERVER_HOST", "0.0.0.0")
PORT = int(os.environ.get("P12_SERVER_PORT", "8080"))
CAMERA_DEVICE = os.environ.get("P12_CAMERA_DEVICE", "/dev/video0")
CAMERA_RESOLUTION = os.environ.get("P12_CAMERA_RESOLUTION", "640x480")
FSWEBCAM = os.environ.get("P12_FSWEBCAM_BIN", "fswebcam")
CAPTURE_TIMEOUT = int(os.environ.get("P12_CAPTURE_TIMEOUT", "10"))

FONT = {
    "A": ["01110", "10001", "10001", "11111", "10001", "10001", "10001"],
    "B": ["11110", "10001", "10001", "11110", "10001", "10001", "11110"],
    "C": ["01111", "10000", "10000", "10000", "10000", "10000", "01111"],
    "D": ["11110", "10001", "10001", "10001", "10001", "10001", "11110"],
    "E": ["11111", "10000", "10000", "11110", "10000", "10000", "11111"],
    "F": ["11111", "10000", "10000", "11110", "10000", "10000", "10000"],
    "H": ["10001", "10001", "10001", "11111", "10001", "10001", "10001"],
    "I": ["11111", "00100", "00100", "00100", "00100", "00100", "11111"],
    "K": ["10001", "10010", "10100", "11000", "10100", "10010", "10001"],
    "L": ["10000", "10000", "10000", "10000", "10000", "10000", "11111"],
    "N": ["10001", "11001", "10101", "10011", "10001", "10001", "10001"],
    "O": ["01110", "10001", "10001", "10001", "10001", "10001", "01110"],
    "P": ["11110", "10001", "10001", "11110", "10000", "10000", "10000"],
    "Q": ["01110", "10001", "10001", "10001", "10101", "10010", "01101"],
    "R": ["11110", "10001", "10001", "11110", "10100", "10010", "10001"],
    "S": ["01111", "10000", "10000", "01110", "00001", "00001", "11110"],
    "T": ["11111", "00100", "00100", "00100", "00100", "00100", "00100"],
    "U": ["10001", "10001", "10001", "10001", "10001", "10001", "01110"],
    "Y": ["10001", "10001", "01010", "00100", "00100", "00100", "00100"],
    "0": ["01110", "10001", "10011", "10101", "11001", "10001", "01110"],
    "1": ["00100", "01100", "00100", "00100", "00100", "00100", "01110"],
    "2": ["01110", "10001", "00001", "00010", "00100", "01000", "11111"],
    "4": ["00010", "00110", "01010", "10010", "11111", "00010", "00010"],
    "5": ["11111", "10000", "10000", "11110", "00001", "00001", "11110"],
    "8": ["01110", "10001", "10001", "01110", "10001", "10001", "01110"],
    " ": ["00000", "00000", "00000", "00000", "00000", "00000", "00000"],
    ":": ["00000", "00100", "00100", "00000", "00100", "00100", "00000"],
    "-": ["00000", "00000", "00000", "11111", "00000", "00000", "00000"],
}


def ensure_dirs() -> None:
    for path in (UPLOADS, GENERATED, LOGS):
        path.mkdir(parents=True, exist_ok=True)


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def timestamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S_%f")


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


def record_id_from_timestamp(value: str) -> str:
    return value[:15] if len(value) >= 15 else datetime.now().strftime("%Y%m%d_%H%M%S")


def write_current_record_id(record_id: str) -> None:
    ensure_dirs()
    CURRENT_RECORD_FILE.write_text(record_id, encoding="utf-8")


def clear_current_record_id() -> None:
    try:
        CURRENT_RECORD_FILE.unlink()
    except FileNotFoundError:
        pass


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
    value = datetime.now().strftime("%Y%m%d_%H%M%S")
    write_current_record_id(value)
    return value


def append_history_event(event: dict) -> None:
    ensure_dirs()
    with HISTORY_FILE.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")


def record_upload(record_id: str, saved: list[str]) -> None:
    append_history_event({
        "id": record_id,
        "kind": "unknown",
        "upload_time": now_iso(),
        "qr_file": "",
        "filenames": saved,
        "filename": saved[0] if saved else "",
        "source": "upload",
    })
    write_current_record_id(record_id)


def record_complete(record_id: str, kind: str, qr_file: str, qr_mode: str) -> None:
    append_history_event({
        "id": record_id,
        "kind": kind or "unknown",
        "upload_time": "",
        "complete_time": now_iso(),
        "qr_file": qr_file,
        "qr_mode": qr_mode,
        "source": "complete",
    })
    write_current_record_id(record_id)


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
            "qr_file": "",
        })
        record["_order"] = order
        source = event.get("source")
        if source == "upload":
            record["upload_time"] = event.get("upload_time", record.get("upload_time", ""))
            record["kind"] = event.get("kind") or record.get("kind", "unknown")
            record["filename"] = event.get("filename", "")
            if event.get("filenames"):
                record["filenames"] = event.get("filenames")
        elif source == "complete":
            record["kind"] = event.get("kind") or record.get("kind", "unknown")
            record["complete_time"] = event.get("complete_time", "")
            record["qr_file"] = event.get("qr_file", "")
            record["qr_mode"] = event.get("qr_mode", "")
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
        item.setdefault("qr_file", "")
        result.append(item)
    result.sort(key=lambda item: records[item["id"]].get("_order", 0), reverse=True)
    return result[:normalized_limit(limit)]


def parse_multipart(body: bytes, content_type: str) -> list[tuple[str, bytes]]:
    marker = "boundary="
    if marker not in content_type:
        return []
    boundary = content_type.split(marker, 1)[1].split(";", 1)[0].strip().strip('"')
    boundary_bytes = ("--" + boundary).encode("utf-8", errors="replace")
    items = []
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
        match = re.search(r'filename="([^"]*)"', header_text)
        filename = safe_name(match.group(1)) if match else "multipart_part.bin"
        items.append((filename, data))
    return items


def capture_snapshot() -> bytes:
    ensure_dirs()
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


def png_chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def draw_rect(buf: bytearray, width: int, height: int, x0: int, y0: int, w: int, h: int, rgb: tuple[int, int, int]) -> None:
    for y in range(max(0, y0), min(height, y0 + h)):
        for x in range(max(0, x0), min(width, x0 + w)):
            idx = (y * width + x) * 3
            buf[idx:idx + 3] = bytes(rgb)


def draw_text(buf: bytearray, width: int, height: int, x: int, y: int, text: str, scale: int, rgb: tuple[int, int, int]) -> None:
    cursor = x
    for char in text.upper():
        pattern = FONT.get(char, FONT[" "])
        for row, line in enumerate(pattern):
            for col, bit in enumerate(line):
                if bit == "1":
                    draw_rect(buf, width, height, cursor + col * scale, y + row * scale, scale, scale, rgb)
        cursor += 6 * scale


def make_placeholder_png(kind: str) -> bytes:
    width, height = 360, 360
    buf = bytearray([247, 248, 250] * width * height)
    draw_rect(buf, width, height, 0, 0, width, 34, (32, 92, 140))
    draw_rect(buf, width, height, 0, height - 34, width, 34, (32, 92, 140))
    draw_rect(buf, width, height, 42, 58, 276, 276, (255, 255, 255))
    draw_rect(buf, width, height, 58, 74, 86, 86, (24, 32, 42))
    draw_rect(buf, width, height, 216, 74, 86, 86, (24, 32, 42))
    draw_rect(buf, width, height, 58, 232, 86, 86, (24, 32, 42))
    for offset in range(0, 180, 24):
        draw_rect(buf, width, height, 168 + offset % 96, 184 + offset // 3, 12, 12, (24, 32, 42))
        draw_rect(buf, width, height, 188 + offset % 90, 216 + offset // 4, 12, 12, (24, 32, 42))
    draw_text(buf, width, height, 52, 170, "P12 QR", 4, (24, 32, 42))
    draw_text(buf, width, height, 62, 202, "PLACEHOLDER", 3, (178, 42, 42))
    draw_text(buf, width, height, 64, 336, "NOT FINAL QR", 3, (255, 255, 255))
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        row_start = y * width * 3
        raw.extend(buf[row_start:row_start + width * 3])
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", ihdr) + png_chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + png_chunk(b"IEND", b"")


def build_qr_png(kind: str, record_id: str) -> tuple[bytes, str]:
    payload = json.dumps({
        "stage": "P12",
        "id": record_id,
        "kind": kind,
        "time": now_iso(),
    }, ensure_ascii=False, sort_keys=True)
    try:
        import qrcode  # type: ignore

        image = qrcode.make(payload)
        out = BytesIO()
        image.save(out, format="PNG")
        return out.getvalue(), "qrcode-python"
    except Exception as exc:
        log("qrcode Python unavailable, trying qrencode: %s" % exc)

    qrencode = shutil.which("qrencode")
    if qrencode:
        out_path = GENERATED / ("qrencode_%s.png" % timestamp())
        result = subprocess.run(
            [qrencode, "-o", str(out_path), payload],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=8,
            check=False,
        )
        if result.returncode == 0 and out_path.exists() and out_path.stat().st_size > 0:
            return out_path.read_bytes(), "qrencode"
        log("qrencode failed rc=%s output=%s" % (result.returncode, result.stdout[-300:]))

    log("P12 QR placeholder, not final scannable QR")
    return make_placeholder_png(kind), "placeholder"


def save_qr_outputs(png: bytes, record_id: str) -> str:
    ensure_dirs()
    out_name = "qr_%s.png" % record_id
    out = GENERATED / out_name
    out.write_bytes(png)
    (GENERATED / LATEST_QR_NAME).write_bytes(png)
    return "generated/%s" % out_name


class BoardLocalHandler(BaseHTTPRequestHandler):
    server_version = "P12BoardLocal/0.1"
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
            self.send_json(200, {"ok": True, "records": records})
            log("GET /records kind=%s limit=%s count=%d" % (kind, limit, len(records)))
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
            parts = parse_multipart(body, content_type) if "multipart/form-data" in content_type else []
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
            record_upload(record_id, saved)
            self.send_json(200, {"ok": True, "saved": saved})
            log("POST /upload bytes=%d saved=%s" % (len(body), ",".join(saved)))
            return

        if parsed.path == "/complete":
            kind = "unknown"
            try:
                payload = json.loads(body.decode("utf-8")) if body else {}
                kind = str(payload.get("kind", "unknown"))
            except Exception as exc:
                log("POST /complete JSON parse warning: %s" % exc)
            record_id = latest_record_id()
            png, mode = build_qr_png(kind, record_id)
            qr_file = save_qr_outputs(png, record_id)
            record_complete(record_id, kind, qr_file, mode)
            if mode == "placeholder":
                log("POST /complete produced P12 QR placeholder, not final scannable QR")
            else:
                log("POST /complete produced QR mode=%s" % mode)
            self.send_bytes(200, "image/png", png)
            return

        if parsed.path == "/reset":
            clear_current_record_id()
            self.send_bytes(200, "text/plain; charset=utf-8", b"OK")
            log("POST /reset -> OK")
            return

        if parsed.path == "/print":
            payload = {
                "ok": False,
                "stage": "P12",
                "error": "local print not implemented in P12",
            }
            self.send_json(200, payload)
            log("POST /print -> safe placeholder, no DP26 action")
            return

        self.send_text(404, "Not found\n")

    def log_message(self, fmt: str, *args: object) -> None:
        return


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


def main() -> None:
    ensure_dirs()
    log("P12 board local server starting host=%s port=%d base=%s" % (HOST, PORT, BASE))
    log("snapshot uses fswebcam device=%s resolution=%s" % (CAMERA_DEVICE, CAMERA_RESOLUTION))
    server = ReusableThreadingHTTPServer((HOST, PORT), BoardLocalHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log("KeyboardInterrupt, server stopping")
    finally:
        server.server_close()
        log("P12 board local server stopped")


if __name__ == "__main__":
    main()
