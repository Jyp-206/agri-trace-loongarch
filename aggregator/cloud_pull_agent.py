#!/usr/bin/env python3
"""云端 → 板端 拉取式镜像 agent(VPS 侧, 适配线上单隧道 demo 路径)。

运行在 VPS 上, 经板端已有的反向隧道(127.0.0.1:18080 → 板端 07 服务)只读拉取
板端整库, 再喂给本机云端汇聚服务(127.0.0.1:19091)的 /sync。这样云端兜底库随
板端持续更新, 且:
  * 零板端改动、零隧道授权改动: 只用板端 07 已经对外的只读 HTTP 路径
    (/generated/history.jsonl、/uploads/<name>、/api/products、/api/batches)。
  * 板端 tunnel 用户的 reverse-only / permitlisten 锁定保持不变。
  * 纯 Python 标准库 + 复用 07 的 ProductCatalog 重建 products.db(目录刷新)。

环境变量:
  BOARD_BASE_URL    板端 07 服务在 VPS 上的可达地址, 默认 http://127.0.0.1:18080(经反向隧道)
  CLOUD_SYNC_URL    本机云端 /sync, 默认 http://127.0.0.1:19091/sync
  CLOUD_SYNC_TOKEN  与云端 P17_INGEST_TOKEN 一致
  PULL_INTERVAL     轮询秒(默认 60); 0 或 --once 则只拉一次
  PULL_TIMEOUT      单次 HTTP 超时秒(默认 30)
  PULL_CATALOG      "1" 则每轮顺带从 /api/* 重建 products.db 同步目录; 默认 "0"(跳过)。
                    目录极少变动且已在初次部署 seed, 故默认不重建以求稳; 目录变更后
                    可临时置 1 跑一轮, 或用 sqlite backup 直拉 products.db 重新 seed。
  CLOUD_UPLOADS_DIR 云端默认 store 的 uploads 目录(与本 agent 同机)。给定时,
                    已存在的同名照片不再从板端重复拉取 —— 稳态下每轮只传 history +
                    新增照片, 大幅降低对板端隧道的占用。默认自动探测。
  LAPTOP_TRACEABILITY_DIR  07 包父目录(默认探测 /opt/p17-aggregator 与仓库布局)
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


def http_get(url: str, timeout: float) -> bytes:
    with urlopen(Request(url, method="GET"), timeout=timeout) as response:
        return response.read()


def referenced_photo_names(history_bytes: bytes) -> list[str]:
    names: list[str] = []
    seen = set()
    for line in history_bytes.decode("utf-8", errors="replace").splitlines():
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


def build_multipart(parts: list[tuple[str, str, bytes]]) -> tuple[bytes, str]:
    boundary = "----p17-pull-%s" % uuid.uuid4().hex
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


def rebuild_catalog_db(board_base: str, timeout: float) -> bytes | None:
    """Rebuild a products.db snapshot from board 07's /api/products + /api/batches.

    复用 07 的 ProductCatalog: 用板端导出的 products/batches/active_set 重新 upsert
    进一个临时库, 再整体读出。失败则返回 None(本轮不同步目录, 沿用云端已有目录)。
    """
    try:
        from laptop_traceability.product_catalog import ProductCatalog
    except Exception as exc:
        log("catalog rebuild skipped (cannot import ProductCatalog: %s)" % exc)
        return None
    try:
        products = json.loads(http_get(board_base + "/api/products", timeout)).get("products", [])
        batches = json.loads(http_get(board_base + "/api/batches", timeout)).get("batches", [])
    except Exception as exc:
        log("catalog rebuild skipped (board api fetch failed: %s)" % exc)
        return None

    tmp_dir = Path(tempfile.mkdtemp(prefix="p17_pull_cat_"))
    catalog_json = tmp_dir / "products.json"
    catalog_db = tmp_dir / "products.db"
    snapshot_db = tmp_dir / "products.snapshot.db"
    catalog = None
    try:
        catalog_json.write_text(json.dumps({"products": products}, ensure_ascii=False), encoding="utf-8")
        catalog = ProductCatalog(catalog_json)
        for product in products:
            try:
                catalog.upsert_product(product)
            except Exception:
                continue
        for batch in batches:
            try:
                catalog.add_batch(batch)
            except Exception:
                continue
        # ProductCatalog 用 WAL 模式: 提交后的 schema/数据可能仍在 products.db-wal,
        # 直接读 products.db 主文件会得到无 products 表的空库。改用 SQLite backup API
        # 把活动连接整体快照到一个全新单文件库, 得到与 journal 模式无关的完整可分发 db。
        dest = sqlite3.connect(str(snapshot_db))
        try:
            catalog._conn.backup(dest)
            dest.commit()
        finally:
            dest.close()
        return snapshot_db.read_bytes() if snapshot_db.is_file() else None
    except Exception as exc:
        log("catalog rebuild failed (%s)" % exc)
        return None
    finally:
        if catalog is not None:
            try:
                catalog._conn.close()
            except Exception:
                pass
        for p in (catalog_db, catalog_json, snapshot_db,
                  tmp_dir / "products.db-wal", tmp_dir / "products.db-shm"):
            try:
                p.unlink()
            except OSError:
                pass
        try:
            tmp_dir.rmdir()
        except OSError:
            pass


def pull_once(board_base: str, sync_url: str, token: str, timeout: float, pull_catalog: bool,
              cloud_uploads_dir: "Path | None" = None) -> bool:
    try:
        history = http_get(board_base + "/generated/history.jsonl", timeout)
    except Exception as exc:
        log("pull failed: cannot fetch history from board (%s)" % exc)
        return False

    parts: list[tuple[str, str, bytes]] = [("history", "history.jsonl", history)]

    names = referenced_photo_names(history)
    shipped = 0
    skipped_local = 0
    for name in names:
        # 同机优化: 云端已有该照片则不必从板端隧道重复拉取。
        if cloud_uploads_dir is not None:
            existing = cloud_uploads_dir / name
            try:
                if existing.is_file() and existing.stat().st_size > 0:
                    skipped_local += 1
                    continue
            except OSError:
                pass
        try:
            data = http_get(board_base + "/uploads/" + name, timeout)
            parts.append(("photo", name, data))
            shipped += 1
        except Exception:
            # 单张照片拉取失败不阻断整库同步, 下轮再补。
            continue

    if pull_catalog:
        catalog_db = rebuild_catalog_db(board_base, timeout)
        if catalog_db:
            parts.append(("catalog_db", "products.db", catalog_db))

    body, content_type = build_multipart(parts)
    headers = {"Content-Type": content_type}
    if token:
        headers["X-Ingest-Token"] = token
    try:
        with urlopen(Request(sync_url, data=body, headers=headers, method="POST"), timeout=timeout) as resp:
            payload = resp.read().decode("utf-8", errors="replace")
            log("pull→sync OK shipped=%d skipped_local=%d resp=%s" % (shipped, skipped_local, payload[:200]))
            return True
    except Exception as exc:
        log("pull→sync failed (%s); will retry next cycle" % exc)
        return False


def _ensure_package_importable() -> None:
    env_dir = os.environ.get("LAPTOP_TRACEABILITY_DIR", "").strip()
    candidates = []
    if env_dir:
        candidates.append(Path(env_dir))
    candidates.append(Path("/opt/p17-aggregator"))
    here = Path(__file__).resolve().parent
    candidates.append(here)
    candidates.append(here.parent / "07_laptop_traceability_service")
    for base in candidates:
        if (base / "laptop_traceability" / "server.py").is_file():
            if str(base) not in sys.path:
                sys.path.insert(0, str(base))
            return


def main() -> None:
    parser = argparse.ArgumentParser(description="P17 cloud-side pull mirror agent")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()

    _ensure_package_importable()
    board_base = os.environ.get("BOARD_BASE_URL", "http://127.0.0.1:18080").rstrip("/")
    sync_url = os.environ.get("CLOUD_SYNC_URL", "http://127.0.0.1:19091/sync")
    token = os.environ.get("CLOUD_SYNC_TOKEN", "")
    timeout = float(os.environ.get("PULL_TIMEOUT", "30"))
    interval = float(os.environ.get("PULL_INTERVAL", "60"))
    pull_catalog = os.environ.get("PULL_CATALOG", "0").strip() in {"1", "true", "yes", "on"}

    # 云端默认 store 的 uploads 目录: 显式 env 优先, 否则按 AGG_DATA_DIR 推断。
    uploads_env = os.environ.get("CLOUD_UPLOADS_DIR", "").strip()
    if uploads_env:
        cloud_uploads_dir = Path(uploads_env)
    else:
        agg_data = os.environ.get("P17_AGG_DATA_DIR", "/var/lib/p17-aggregator")
        cloud_uploads_dir = Path(agg_data) / "devices" / "_default" / "uploads"

    log("pull agent start board=%s sync=%s interval=%ss catalog=%s uploads=%s"
        % (board_base, sync_url, interval, pull_catalog, cloud_uploads_dir))
    if args.once or interval <= 0:
        ok = pull_once(board_base, sync_url, token, timeout, pull_catalog, cloud_uploads_dir)
        sys.exit(0 if ok else 1)
    while True:
        pull_once(board_base, sync_url, token, timeout, pull_catalog, cloud_uploads_dir)
        time.sleep(interval)


if __name__ == "__main__":
    main()
