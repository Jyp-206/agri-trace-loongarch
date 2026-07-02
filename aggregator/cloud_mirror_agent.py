#!/usr/bin/env python3
"""板端 → 云端 附加式整库镜像 agent(适配线上单隧道 demo 路径)。

把板端 07 溯源服务的整库快照(history.jsonl + 被引用的照片 + 产品目录 products.db)
打包 POST 到云端汇聚服务的 /sync 端点。云端落到默认 store, 复用同一 render_view
出兜底页, 与板端逐像素一致; 板端/隧道宕机时 nginx 自动切到云端兜底。

关键约束:
  * 纯附加式: 只读板端 07 的数据文件, **不导入、不修改 07 源码**, 因此对 07 的
    107 项单元测试零影响; 作为独立 systemd 服务运行。
  * 零第三方依赖: Python 标准库(urllib + sqlite3)。
  * products.db 用 sqlite3 在线备份 API 读出一致快照(规避 WAL 半写)。
  * 整库覆盖式同步 → 幂等, 重传无害; 失败下轮重试, 不影响板端出页/打印/扫码。

环境变量:
  CLOUD_SYNC_URL        云端 /sync 完整 URL(如 https://demo.<YOUR_DOMAIN>/sync 或经隧道的内网地址)
  CLOUD_SYNC_TOKEN      与云端 P17_INGEST_TOKEN 一致的鉴权 token
  P17_DATA_DIR          板端 07 数据目录(history.jsonl + uploads/), 默认 /root/project/zhuisu_shuju
  P17_CATALOG_DB        产品目录 products.db 路径(可选; 默认在 07 包 data/ 下自动探测)
  CLOUD_SYNC_INTERVAL   同步间隔秒(默认 60); 设 0 或传 --once 则只同步一次后退出
  CLOUD_SYNC_TIMEOUT    单次 HTTP 超时秒(默认 30)
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import tempfile
import time
import uuid
from pathlib import Path
from urllib.request import Request, urlopen


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp"}


def log(message: str) -> None:
    print("%s %s" % (time.strftime("%Y-%m-%dT%H:%M:%S"), message), flush=True)


def referenced_photo_names(history_path: Path) -> list[str]:
    """Collect every uploads/ photo name referenced by the history (upload events)."""
    names: list[str] = []
    seen = set()
    if not history_path.is_file():
        return names
    for line in history_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except Exception:
            continue
        for photo in event.get("photos") or []:
            name = str(photo.get("name") or "").strip()
            if name and name not in seen and Path(name).suffix.lower() in IMAGE_EXTENSIONS:
                seen.add(name)
                names.append(name)
    return names


def snapshot_catalog_db(src: Path) -> bytes | None:
    """Read a consistent snapshot of products.db via sqlite3 online backup.

    板端 07 服务持续写 products.db(WAL 模式), 直接读文件可能拿到半写状态。
    用 sqlite3 backup API 拷到临时库再整体读出, 保证一致性且不锁住源库。
    """
    if not src.is_file():
        return None
    tmp_path = Path(tempfile.gettempdir()) / ("p17_catalog_snap_%s.db" % uuid.uuid4().hex)
    try:
        source = sqlite3.connect("file:%s?mode=ro" % src, uri=True, timeout=10)
        try:
            dest = sqlite3.connect(str(tmp_path))
            try:
                source.backup(dest)
            finally:
                dest.close()
        finally:
            source.close()
        return tmp_path.read_bytes()
    except sqlite3.Error as exc:
        log("catalog snapshot failed (%s); syncing without catalog_db" % exc)
        return None
    finally:
        try:
            tmp_path.unlink()
        except FileNotFoundError:
            pass


def guess_catalog_db(data_dir: Path) -> Path | None:
    explicit = os.environ.get("P17_CATALOG_DB", "").strip()
    if explicit:
        return Path(explicit)
    # 07 包默认: laptop_traceability/data/products.db。尝试常见相对位置。
    candidates = [
        data_dir.parent / "zhuisu_fuwu" / "laptop_traceability" / "data" / "products.db",
        Path("/root/project/zhuisu_fuwu/laptop_traceability/data/products.db"),
    ]
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            # 探测路径可能不可访问(权限/不存在), 跳过即可。
            continue
    return None


def build_multipart(parts: list[tuple[str, str, bytes]]) -> tuple[bytes, str]:
    """parts: list of (field, filename, data). filename '' → plain field."""
    boundary = "----p17-mirror-%s" % uuid.uuid4().hex
    chunks: list[bytes] = []
    for field, filename, data in parts:
        chunks.append(("--%s\r\n" % boundary).encode("utf-8"))
        if filename:
            chunks.append((
                'Content-Disposition: form-data; name="%s"; filename="%s"\r\n'
                "Content-Type: application/octet-stream\r\n\r\n" % (field, filename)
            ).encode("utf-8"))
        else:
            chunks.append(('Content-Disposition: form-data; name="%s"\r\n\r\n' % field).encode("utf-8"))
        chunks.append(data)
        chunks.append(b"\r\n")
    chunks.append(("--%s--\r\n" % boundary).encode("utf-8"))
    return b"".join(chunks), "multipart/form-data; boundary=%s" % boundary


def sync_once(sync_url: str, token: str, data_dir: Path, timeout: float) -> bool:
    history_path = data_dir / "generated" / "history.jsonl"
    uploads_dir = data_dir / "uploads"
    if not history_path.is_file():
        log("no history.jsonl at %s; nothing to sync" % history_path)
        return False

    parts: list[tuple[str, str, bytes]] = [
        ("history", "history.jsonl", history_path.read_bytes()),
    ]

    photo_names = referenced_photo_names(history_path)
    shipped = 0
    for name in photo_names:
        path = uploads_dir / name
        if path.is_file():
            parts.append(("photo", name, path.read_bytes()))
            shipped += 1

    catalog_db = guess_catalog_db(data_dir)
    if catalog_db:
        snapshot = snapshot_catalog_db(catalog_db)
        if snapshot:
            parts.append(("catalog_db", "products.db", snapshot))

    body, content_type = build_multipart(parts)
    headers = {"Content-Type": content_type}
    if token:
        headers["X-Ingest-Token"] = token
    request = Request(sync_url, data=body, headers=headers, method="POST")
    try:
        with urlopen(request, timeout=timeout) as response:
            payload = response.read().decode("utf-8", errors="replace")
            log("sync OK photos=%d resp=%s" % (shipped, payload[:200]))
            return True
    except Exception as exc:
        log("sync failed (%s); will retry next cycle" % exc)
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description="P17 board→cloud mirror agent")
    parser.add_argument("--once", action="store_true", help="sync a single time then exit")
    args = parser.parse_args()

    sync_url = os.environ.get("CLOUD_SYNC_URL", "").strip()
    token = os.environ.get("CLOUD_SYNC_TOKEN", "")
    data_dir = Path(os.environ.get("P17_DATA_DIR", "/root/project/zhuisu_shuju"))
    timeout = float(os.environ.get("CLOUD_SYNC_TIMEOUT", "30"))
    interval = float(os.environ.get("CLOUD_SYNC_INTERVAL", "60"))

    if not sync_url:
        log("CLOUD_SYNC_URL not set; mirror agent disabled (board behavior unchanged)")
        return

    log("mirror agent start url=%s data_dir=%s interval=%ss" % (sync_url, data_dir, interval))
    if args.once or interval <= 0:
        ok = sync_once(sync_url, token, data_dir, timeout)
        sys.exit(0 if ok else 1)

    while True:
        sync_once(sync_url, token, data_dir, timeout)
        time.sleep(interval)


if __name__ == "__main__":
    main()
