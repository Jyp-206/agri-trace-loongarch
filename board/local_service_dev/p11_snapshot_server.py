#!/usr/bin/env python3
"""Minimal P11 snapshot-only HTTP server for the Loongson board.

Scope:
- GET /?action=snapshot only.
- Captures and returns one JPEG using fswebcam by default.
- No upload/complete/print/records/reset endpoints.
- No autostart behavior.
"""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
import os
import subprocess
import time


HOST = os.environ.get("P11_SNAPSHOT_HOST", "0.0.0.0")
PORT = int(os.environ.get("P11_SNAPSHOT_PORT", "8080"))
CAMERA_DEVICE = os.environ.get("P11_CAMERA_DEVICE", "/dev/video0")
RESOLUTION = os.environ.get("P11_CAMERA_RESOLUTION", "640x480")
SNAPSHOT_DIR = Path(os.environ.get("P11_SNAPSHOT_DIR", "/root/project/p11_camera_test"))
FSWEBCAM = os.environ.get("P11_FSWEBCAM_BIN", "fswebcam")
TIMEOUT_SECONDS = int(os.environ.get("P11_CAPTURE_TIMEOUT", "8"))


def latest_existing_jpeg() -> Path | None:
    candidates = sorted(
        SNAPSHOT_DIR.glob("snapshot_*.jpg"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for path in candidates:
        if path.is_file() and path.stat().st_size > 0:
            return path
    return None


def capture_snapshot() -> tuple[Path | None, str]:
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    target = SNAPSHOT_DIR / "latest_http_snapshot.jpg"
    tmp = SNAPSHOT_DIR / f".latest_http_snapshot_{int(time.time())}.jpg"
    cmd = [
        FSWEBCAM,
        "-d",
        CAMERA_DEVICE,
        "-r",
        RESOLUTION,
        "--jpeg",
        "95",
        "--no-banner",
        str(tmp),
    ]
    try:
        result = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=TIMEOUT_SECONDS,
            check=False,
        )
    except Exception as exc:
        fallback = latest_existing_jpeg()
        return fallback, f"capture exception: {exc}"

    if result.returncode == 0 and tmp.exists() and tmp.stat().st_size > 0:
        tmp.replace(target)
        return target, "captured"

    try:
        tmp.unlink(missing_ok=True)
    except Exception:
        pass
    fallback = latest_existing_jpeg()
    return fallback, f"capture failed rc={result.returncode}: {result.stdout[-500:]}"


class SnapshotHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        if parsed.path != "/" or query.get("action", [""])[0] != "snapshot":
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"P11 snapshot server only supports GET /?action=snapshot\n")
            return

        image_path, reason = capture_snapshot()
        if image_path is None or not image_path.exists() or image_path.stat().st_size == 0:
            self.send_response(503)
            self.end_headers()
            self.wfile.write(f"snapshot unavailable: {reason}\n".encode("utf-8", errors="replace"))
            return

        data = image_path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, fmt: str, *args: object) -> None:
        print("%s - %s" % (self.address_string(), fmt % args), flush=True)


def main() -> None:
    print(
        f"P11 snapshot server listening on {HOST}:{PORT}, "
        f"device={CAMERA_DEVICE}, resolution={RESOLUTION}",
        flush=True,
    )
    ThreadingHTTPServer((HOST, PORT), SnapshotHandler).serve_forever()


if __name__ == "__main__":
    main()
