"""Tests for the board-side cloud_mirror_agent (模块A2).

覆盖:
  * referenced_photo_names 只挑 history 引用且为图片的照片(不传整个 uploads)。
  * snapshot_catalog_db 用 sqlite backup 读出一致快照。
  * sync_once 端到端: 起一个真实 aggregator, agent 从合成板端数据目录推送整库,
    云端 /sync 落库后 /view 出页一致。
"""

import base64
import json
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve()
AGG_DIR = HERE.parents[1]
sys.path.insert(0, str(AGG_DIR))

import aggregator_server as agg  # noqa: E402
import cloud_mirror_agent as agent  # noqa: E402

PNG_1x1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


class ServerThread:
    def __init__(self, server):
        self.server = server
        self.thread = threading.Thread(target=server.serve_forever, daemon=True)
        self.thread.start()
        host, port = server.server_address
        self.url = f"http://{host}:{port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


def write_board_data(data_dir: Path, record_id: str, photo_name: str, extra_unreferenced=True):
    """合成一个板端 07 风格的数据目录: generated/history.jsonl + uploads/。"""
    generated = data_dir / "generated"
    uploads = data_dir / "uploads"
    generated.mkdir(parents=True, exist_ok=True)
    uploads.mkdir(parents=True, exist_ok=True)
    upload = {
        "id": record_id, "kind": "桃子", "upload_time": "2026-06-25T20:07:18",
        "harvest_time": "2026-06-24 11:41:00", "product_tag_id": "orange_gannan_c",
        "photos": [{"name": photo_name, "original_name": photo_name, "role": "front",
                    "content_type": "image/jpeg", "size": len(PNG_1x1)}],
        "source": "upload",
    }
    complete = {
        "id": record_id, "kind": "桃子", "complete_time": "2026-06-25T20:07:49",
        "package_time": "2026-06-25T20:07:49", "qr_file": "", "qr_mode": "real",
        "qr_payload": f"https://demo.example.com/view/{record_id}",
        "public_url": f"https://demo.example.com/view/{record_id}",
        "product_tag_id": "orange_gannan_c", "product_confirmed": True, "source": "complete",
    }
    with (generated / "history.jsonl").open("w", encoding="utf-8") as fh:
        fh.write(json.dumps(upload, ensure_ascii=False, sort_keys=True) + "\n")
        fh.write(json.dumps(complete, ensure_ascii=False, sort_keys=True) + "\n")
    (uploads / photo_name).write_bytes(PNG_1x1)
    if extra_unreferenced:
        # 一张未被 history 引用的照片, 不应被 agent 上传。
        (uploads / "orphan_not_referenced.jpg").write_bytes(PNG_1x1)


class MirrorAgentUnitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name) / "zhuisu_shuju"

    def tearDown(self):
        self.tmp.cleanup()

    def test_referenced_photo_names_only_history_images(self):
        write_board_data(self.data_dir, "20260625_200749", "rec_01.jpg")
        names = agent.referenced_photo_names(self.data_dir / "generated" / "history.jsonl")
        self.assertEqual(names, ["rec_01.jpg"])  # orphan 不在内

    def test_snapshot_catalog_db_reads_consistent_copy(self):
        db = Path(self.tmp.name) / "products.db"
        conn = sqlite3.connect(str(db))
        conn.execute("CREATE TABLE products (product_tag_id TEXT, display_name TEXT)")
        conn.execute("INSERT INTO products VALUES ('p1', '桃')")
        conn.commit()
        conn.close()
        snap = agent.snapshot_catalog_db(db)
        self.assertIsInstance(snap, bytes)
        self.assertTrue(snap.startswith(b"SQLite format 3"))

    def test_snapshot_missing_db_returns_none(self):
        self.assertIsNone(agent.snapshot_catalog_db(Path(self.tmp.name) / "nope.db"))


class MirrorAgentEndToEndTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name) / "zhuisu_shuju"
        self.config = agg.AggregatorConfig(
            data_dir=Path(self.tmp.name) / "agg-data",
            host="127.0.0.1", port=0,
            ingest_token="mirror-token", admin_password="Str0ng!cloud",
            provision_db=str(Path(self.tmp.name) / "provision.db"),
            public_domain_suffix="example.com",
        )
        self.server = agg.create_server(self.config)
        self.thread = ServerThread(self.server)
        self.cloud_url = self.thread.url

    def tearDown(self):
        self.thread.close()
        self.tmp.cleanup()

    def test_agent_sync_once_then_cloud_view_consistent(self):
        record_id = "20260625_200749"
        write_board_data(self.data_dir, record_id, "rec_01.jpg")

        ok = agent.sync_once(self.cloud_url + "/sync", "mirror-token", self.data_dir, timeout=10)
        self.assertTrue(ok)

        # 云端默认 store 应已落库, /view/<bare_id> 出页含照片 + 产品名。
        req = Request(self.cloud_url + f"/view/{record_id}", headers={"Host": "demo.example.com"})
        with urlopen(req, timeout=10) as resp:
            html = resp.read().decode("utf-8")
        self.assertIn(record_id, html)
        self.assertIn("data:image/jpeg;base64,", html)
        self.assertIn("赣南", html)

        # 只上传被引用的 1 张照片, orphan 不应出现在云端默认 store uploads。
        cloud_uploads = self.config.devices_dir / agg.DEFAULT_DEVICE_SLOT / "uploads"
        names = sorted(p.name for p in cloud_uploads.iterdir())
        self.assertEqual(names, ["rec_01.jpg"])

    def test_agent_sync_bad_token_rejected(self):
        write_board_data(self.data_dir, "20260625_200749", "rec_01.jpg")
        ok = agent.sync_once(self.cloud_url + "/sync", "wrong-token", self.data_dir, timeout=10)
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
