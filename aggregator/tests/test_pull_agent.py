"""Tests for the VPS-side cloud_pull_agent (模块A5).

模拟板端 07 服务(只读 /generated/history.jsonl + /uploads/<name>), 起真实
aggregator, 跑 pull_once 验证: 拉取整库 → 喂 /sync → 云端 /view 出页一致。
不依赖真实板端/隧道, 纯本地。
"""

import base64
import json
import sqlite3
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve()
AGG_DIR = HERE.parents[1]
sys.path.insert(0, str(AGG_DIR))

import aggregator_server as agg  # noqa: E402
import cloud_pull_agent as pull  # noqa: E402

PNG_1x1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


def board_history(record_id, photo_name):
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
    return ("\n".join(json.dumps(e, ensure_ascii=False, sort_keys=True) for e in (upload, complete)) + "\n")


class FakeBoardHandler(BaseHTTPRequestHandler):
    record_id = "20260625_200749"
    photo_name = "rec_01.jpg"
    api_products = [
        {
            "product_tag_id": "orange_gannan_c", "display_name": "赣南脐橙",
            "fruit_kind": "橙子", "variety": "脐橙", "origin": "江西赣南",
            "status": "active",
        },
        {
            "product_tag_id": "fuji_apple_yantai_a", "display_name": "烟台红富士苹果",
            "fruit_kind": "苹果", "variety": "红富士", "origin": "山东烟台",
            "status": "active",
        },
    ]

    def do_GET(self):
        if self.path == "/generated/history.jsonl":
            body = board_history(self.record_id, self.photo_name).encode("utf-8")
            self._send(200, "application/json", body)
        elif self.path == "/uploads/" + self.photo_name:
            self._send(200, "image/jpeg", PNG_1x1)
        elif self.path == "/api/products":
            body = json.dumps({"products": self.api_products}, ensure_ascii=False).encode("utf-8")
            self._send(200, "application/json", body)
        elif self.path == "/api/batches":
            body = json.dumps({"batches": []}, ensure_ascii=False).encode("utf-8")
            self._send(200, "application/json", body)
        else:
            self._send(404, "text/plain", b"nope")

    def _send(self, code, ctype, body):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        return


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


class PullAgentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        # fake board
        self.board = ServerThread(ThreadingHTTPServer(("127.0.0.1", 0), FakeBoardHandler))
        # real aggregator
        self.config = agg.AggregatorConfig(
            data_dir=Path(self.tmp.name) / "agg-data",
            host="127.0.0.1", port=0,
            ingest_token="pull-token", admin_password="Str0ng!cloud",
            provision_db=str(Path(self.tmp.name) / "provision.db"),
            public_domain_suffix="example.com",
        )
        self.server = agg.create_server(self.config)
        self.agg_thread = ServerThread(self.server)

    def tearDown(self):
        self.agg_thread.close()
        self.board.close()
        self.tmp.cleanup()

    def test_pull_once_mirrors_board_into_cloud(self):
        ok = pull.pull_once(
            board_base=self.board.url,
            sync_url=self.agg_thread.url + "/sync",
            token="pull-token",
            timeout=10,
            pull_catalog=False,
        )
        self.assertTrue(ok)

        # 云端默认 store 应已落库, /view/<bare_id> 出页含照片 + 产品名。
        req = Request(self.agg_thread.url + f"/view/{FakeBoardHandler.record_id}",
                      headers={"Host": "demo.example.com"})
        with urlopen(req, timeout=10) as resp:
            html = resp.read().decode("utf-8")
        self.assertIn(FakeBoardHandler.record_id, html)
        self.assertIn("data:image/jpeg;base64,", html)
        self.assertIn("赣南", html)

    def test_pull_bad_token_rejected(self):
        ok = pull.pull_once(
            board_base=self.board.url,
            sync_url=self.agg_thread.url + "/sync",
            token="wrong", timeout=10, pull_catalog=False,
        )
        self.assertFalse(ok)

    def test_referenced_photo_names_parsing(self):
        hist = board_history("r1", "p1.jpg").encode("utf-8")
        self.assertEqual(pull.referenced_photo_names(hist), ["p1.jpg"])

    def test_rebuild_catalog_db_returns_complete_single_file(self):
        # F1 回归: ProductCatalog 用 WAL, 重建后必须返回含 products 表且有数据的完整单文件库,
        # 而非只读到主 .db 文件得到的空库(无 products 表)。
        pull._ensure_package_importable()
        try:
            from laptop_traceability.product_catalog import ProductCatalog  # noqa: F401
        except Exception as exc:
            self.skipTest("ProductCatalog 不可导入(缺 07 包): %s" % exc)

        catalog_db = pull.rebuild_catalog_db(self.board.url, timeout=10)
        self.assertIsInstance(catalog_db, (bytes, bytearray))
        self.assertGreater(len(catalog_db), 0)

        # 写成 db 文件后必须能打开, 含 products 表且包含板端 /api/products 的产品。
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "products.db"
            db_path.write_bytes(catalog_db)
            conn = sqlite3.connect(str(db_path))
            try:
                tables = {
                    row[0]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    )
                }
                self.assertIn("products", tables)
                ids = {
                    row[0]
                    for row in conn.execute("SELECT product_tag_id FROM products")
                }
            finally:
                conn.close()
        self.assertIn("orange_gannan_c", ids)
        self.assertIn("fuji_apple_yantai_a", ids)

    def test_pull_skips_locally_present_photos(self):
        # 第一次同步落库照片。
        pull.pull_once(self.board.url, self.agg_thread.url + "/sync", "pull-token", 10, False)
        cloud_uploads = self.config.devices_dir / agg.DEFAULT_DEVICE_SLOT / "uploads"
        self.assertTrue((cloud_uploads / FakeBoardHandler.photo_name).is_file())
        # 第二次带 cloud_uploads_dir: 同名照片应被本地跳过, 不再从板端拉取。
        ok = pull.pull_once(
            self.board.url, self.agg_thread.url + "/sync", "pull-token", 10, False,
            cloud_uploads_dir=cloud_uploads,
        )
        self.assertTrue(ok)
        # /view 仍正常(数据已在云端)。
        req = Request(self.agg_thread.url + f"/view/{FakeBoardHandler.record_id}",
                      headers={"Host": "demo.example.com"})
        with urlopen(req, timeout=10) as resp:
            self.assertIn("data:image/jpeg;base64,", resp.read().decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
