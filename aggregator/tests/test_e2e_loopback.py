"""本机 loopback 端到端串联(实施计划 模块6 的本地可验证部分)。

真实跑通一条链路, 不打桩云端、不打桩板端:
    板端(04) /upload → /complete(本地出 QR + outbox 入队)
      → 板端 flush_cloud_outbox_once() 推送
      → 云端(11) /ingest 落库
      → GET 云端 /view 出兜底页
并断言: 云端兜底页与板端持有的是同一条记录(record_id / 品类 / 同一张照片字节),
照片以 base64 内嵌(复用 07 render_view), 证明跨模块数据闭环一致。

模块6 的"连真实板 + VPS / nginx 自动切换 / TLS / systemd"部分无法在本机(WSL 无
systemd)模拟, 留待联调窗口。
"""

import base64
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve()
AGG_DIR = HERE.parents[1]
REPO_ROOT = AGG_DIR.parent
sys.path.insert(0, str(AGG_DIR))

import aggregator_server as agg  # noqa: E402


# 一张真实 1x1 PNG(命名为 .jpg, 与板端真实链路一样按后缀判定 MIME)。
TINY_IMAGE = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)
DEVICE_ID = "de2e000001"
DOMAIN = "example.com"


def board_service_source():
    # 端到端回环用到板端采集服务源码。按多种布局回退查找:
    #   1) 代码包布局: 顶层 board/local_service_freeze/(冻结版, 优先)或 local_service_dev/;
    #   2) 仓库布局: 兄弟目录 04_board_local_service/board_local_server/;
    #   3) BOARD_LOCAL_SERVER 环境变量显式指定脚本路径。
    name = "p12_3_board_local_server_qr.py"
    candidates = []
    env_path = os.environ.get("BOARD_LOCAL_SERVER", "").strip()
    if env_path:
        candidates.append(Path(env_path))
    candidates.append(REPO_ROOT / "board" / "local_service_freeze" / name)
    candidates.append(REPO_ROOT / "board" / "local_service_dev" / name)
    candidates.append(REPO_ROOT / "04_board_local_service" / "board_local_server" / name)
    for path in candidates:
        if path.is_file():
            return path
    return candidates[-1]


def multipart_body(files, fields=None):
    boundary = "----p17-e2e-boundary"
    chunks = []
    for key, value in (fields or {}).items():
        chunks.append(f"--{boundary}\r\n".encode("utf-8"))
        chunks.append(f'Content-Disposition: form-data; name="{key}"\r\n\r\n'.encode("utf-8"))
        chunks.append(str(value).encode("utf-8"))
        chunks.append(b"\r\n")
    for field, filename, content_type, data in files:
        chunks.append(f"--{boundary}\r\n".encode("utf-8"))
        chunks.append(
            (
                f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
                f"Content-Type: {content_type}\r\n\r\n"
            ).encode("utf-8")
        )
        chunks.append(data)
        chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


class ServerThread:
    def __init__(self, server):
        self.server = server
        self.thread = threading.Thread(target=server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self):
        host, port = self.server.server_address
        return f"http://{host}:{port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


class EndToEndLoopbackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)

        # ---- 云端汇聚(11)起在 loopback ----
        self.agg_config = agg.AggregatorConfig(
            data_dir=self.tmp_path / "agg-data",
            host="127.0.0.1",
            port=0,
            ingest_token="e2e-ingest-token",
            admin_password="Str0ng!e2e",
            provision_db=str(self.tmp_path / "provision.db"),
            public_domain_suffix=DOMAIN,
        )
        self.agg_server = agg.create_server(self.agg_config)
        self.agg_thread = ServerThread(self.agg_server)
        self.cloud_url = self.agg_thread.url

        # ---- 板端(04)起在 loopback, 指向云端 ----
        source = board_service_source()
        self.board_dir = self.tmp_path / "board"
        self.board_dir.mkdir()
        board_script = self.board_dir / "p12_3_board_local_server_qr.py"
        shutil.copy2(source, board_script)

        self.old_env = os.environ.copy()
        os.environ["P12_3_SERVER_HOST"] = "127.0.0.1"
        os.environ["P12_3_SERVER_PORT"] = "0"
        os.environ["P12_3_PUBLIC_BASE_URL"] = "http://board.local:8080"
        os.environ.pop("P17_LAPTOP_BASE_URL", None)  # 板端本地出 QR, 不连 07 laptop
        os.environ["P17_SYNC_REQUIRED"] = "0"
        os.environ["DEVICE_ID"] = DEVICE_ID
        os.environ["CLOUD_AGGREGATOR_URL"] = self.cloud_url
        os.environ["CLOUD_AGGREGATOR_TOKEN"] = "e2e-ingest-token"
        os.environ["CLOUD_OUTBOX_FLUSH_INTERVAL"] = "1"

        spec = importlib.util.spec_from_file_location("board_e2e_under_test", board_script)
        self.board = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(self.board)
        self.board.ensure_dirs()

        self.board_server = self.board.ReusableThreadingHTTPServer(("127.0.0.1", 0), self.board.BoardLocalHandler)
        self.board_thread = ServerThread(self.board_server)
        self.board_url = self.board_thread.url

    def tearDown(self):
        self.board_thread.close()
        self.agg_thread.close()
        os.environ.clear()
        os.environ.update(self.old_env)
        self.tmp.cleanup()

    def board_request(self, method, path, body=None, headers=None):
        req = Request(self.board_url + path, data=body, headers=headers or {}, method=method)
        with urlopen(req, timeout=10) as response:
            return response.status, dict(response.headers), response.read()

    def cloud_request(self, method, path, headers=None):
        req = Request(self.cloud_url + path, headers=headers or {}, method=method)
        with urlopen(req, timeout=10) as response:
            return response.status, dict(response.headers), response.read()

    def test_board_to_cloud_fallback_page_roundtrip(self):
        # 1. 板端 /upload(带品类 + 真实照片字节)
        body, content_type = multipart_body(
            [("file", "front.jpg", "image/jpeg", TINY_IMAGE)],
            {"kind": "orange", "product_tag_id": "orange_gannan_c", "harvest_time": "2026-06-20 08:00:00"},
        )
        status, _, raw = self.board_request("POST", "/upload", body, {"Content-Type": content_type})
        self.assertEqual(status, 200)
        record_id = json.loads(raw.decode("utf-8"))["record_id"]
        self.assertTrue(record_id.startswith(DEVICE_ID + "-"))  # DEVICE_ID 前缀(唯一性)

        # 2. 板端 /complete → 本地出 QR + outbox 入队(不阻塞)
        status, headers, png = self.board_request(
            "POST", "/complete", json.dumps({"kind": "orange"}).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
        self.assertEqual(status, 200)
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))  # 板端确实出了二维码 PNG

        # outbox 里应有一条 pending(尚未推送)
        outbox = self.board_dir / "generated" / "outbox.jsonl"
        self.assertTrue(outbox.exists())
        entries = [json.loads(l) for l in outbox.read_text(encoding="utf-8").splitlines() if l.strip()]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["status"], "pending")

        # 3. 板端 flush → 真实 POST 到云端 /ingest
        pushed = self.board.flush_cloud_outbox_once()
        self.assertEqual(pushed, 1)
        self.assertEqual(outbox.read_text(encoding="utf-8").strip(), "")  # 队列已清空

        # 4. GET 云端兜底页(按 Host 子域识别设备)
        host = f"device-{DEVICE_ID}.{DOMAIN}"
        status, vheaders, vbody = self.cloud_request("GET", f"/view?id={record_id}", {"Host": host})
        self.assertEqual(status, 200)
        self.assertIn("text/html", vheaders["Content-Type"])
        cloud_html = vbody.decode("utf-8")

        # ---- 一致性断言: 云端兜底页 = 板端推送的同一条记录 ----
        # 同一 record_id
        self.assertIn(record_id, cloud_html)
        # 同一品类(赣南脐橙, 来自复用的 catalog)
        self.assertIn("赣南", cloud_html)
        # 同一张照片字节, base64 内嵌(复用 07 render_view 的 image_data_uri)
        expected_b64 = base64.b64encode(TINY_IMAGE).decode("ascii")
        self.assertIn(expected_b64, cloud_html)

        # 5. 云端权威库与板端各自都能查到这条记录, 且 device_id 归属正确
        store = self.agg_server.aggregator_registry.get(DEVICE_ID)
        cloud_record = store.find_record(record_id)
        self.assertIsNotNone(cloud_record)
        self.assertEqual(cloud_record["kind"], "orange")
        self.assertEqual(cloud_record["photo_count"], 1)

        board_record = self.board.find_record(record_id)
        self.assertIsNotNone(board_record)
        self.assertEqual(board_record["kind"], "orange")
        # 板端与云端持有同一张照片(同名)
        board_names = self.board.record_upload_names(board_record)
        cloud_names = [p["name"] for p in cloud_record.get("photos", [])]
        self.assertEqual(board_names, cloud_names)

    def test_repush_is_idempotent_end_to_end(self):
        body, content_type = multipart_body(
            [("file", "front.jpg", "image/jpeg", TINY_IMAGE)],
            {"kind": "orange", "product_tag_id": "orange_gannan_c"},
        )
        self.board_request("POST", "/upload", body, {"Content-Type": content_type})
        status, _, raw = self.board_request(
            "POST", "/complete", json.dumps({"kind": "orange"}).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
        record_id = self.board.latest_record_id()

        # 第一次 flush 推送成功
        self.assertEqual(self.board.flush_cloud_outbox_once(), 1)
        # 手动再入队同一条 + flush → 云端幂等去重, history 不膨胀
        self.board.enqueue_cloud_outbox(record_id)
        self.board.flush_cloud_outbox_once()

        store = self.agg_server.aggregator_registry.get(DEVICE_ID)
        lines = [l for l in store.history_file.read_text(encoding="utf-8").splitlines() if l.strip()]
        self.assertEqual(len(lines), 2)  # 仍只有 upload + complete 两条事件


if __name__ == "__main__":
    unittest.main()
