"""Tests for the board-side async cloud outbox (实施计划 模块1).

覆盖:
  * CLOUD_AGGREGATOR_URL 未配置 → outbox 整体禁用, /complete 行为零变化, 不建队列。
  * /complete 完成后入队一条 pending(本地 I/O, 不阻塞)。
  * flush 成功 → 推送到云端 /ingest 并移出队列。
  * flush 失败(云端不可达)→ 保留 pending, attempts 递增, 下轮重试。
  * 断网期间多条记录排队, 恢复后一次 flush 全部清空。
"""

import importlib.util
import json
import os
import shutil
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen


def first_existing_path(*paths):
    for path in paths:
        if path.exists():
            return path
    return paths[0]


def board_service_source():
    root = Path(__file__).resolve().parents[1]
    return first_existing_path(
        root / "board_local_server" / "p12_3_board_local_server_qr.py",
        root / "local_service_dev" / "p12_3_board_local_server_qr.py",
    )


def multipart_body(files, fields=None):
    boundary = "----p17-board-test-boundary"
    chunks = []
    for key, value in (fields or {}).items():
        chunks.append(f"--{boundary}\r\n".encode("utf-8"))
        chunks.append(
            f'Content-Disposition: form-data; name="{key}"\r\n\r\n'.encode("utf-8")
        )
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


class MockCloudHandler(BaseHTTPRequestHandler):
    requests = []
    fail = False  # 设 True 模拟云端 500(板端断网/云端故障)。

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0") or "0")
        body = self.rfile.read(length)
        self.__class__.requests.append(
            {
                "path": self.path,
                "content_type": self.headers.get("Content-Type", ""),
                "token": self.headers.get("X-Ingest-Token", ""),
                "body": body,
            }
        )
        if self.__class__.fail:
            self.send_response(500)
            self.end_headers()
            return
        if self.path == "/ingest":
            data = json.dumps({"ok": True}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        self.send_response(404)
        self.end_headers()

    def log_message(self, fmt, *args):
        return


class ServerThread:
    def __init__(self, handler):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        host, port = self.httpd.server_address
        self.url = f"http://{host}:{port}"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)


def load_board_module(board_script, name):
    spec = importlib.util.spec_from_file_location(name, board_script)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class CloudOutboxBaseTest(unittest.TestCase):
    """Shared scaffolding: copy board script into a temp dir, control env, import."""

    cloud_url = ""  # 子类覆盖: "" → outbox 禁用; mock url → 启用。
    extra_env = {}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.mock_cloud = ServerThread(MockCloudHandler)
        MockCloudHandler.requests = []
        MockCloudHandler.fail = False

        source = board_service_source()
        self.board_dir = self.tmp_path / "board"
        self.board_dir.mkdir()
        self.board_script = self.board_dir / "p12_3_board_local_server_qr.py"
        shutil.copy2(source, self.board_script)

        self.old_env = os.environ.copy()
        os.environ["P12_3_SERVER_HOST"] = "127.0.0.1"
        os.environ["P12_3_SERVER_PORT"] = "0"
        os.environ["P12_3_PUBLIC_BASE_URL"] = "http://board.local:8080"
        # 板端不连 07 laptop, 本地出 QR(qr_mode=real), 隔离测 outbox 行为。
        os.environ.pop("P17_LAPTOP_BASE_URL", None)
        os.environ["P17_SYNC_REQUIRED"] = "0"
        if self.cloud_url == "__mock__":
            os.environ["CLOUD_AGGREGATOR_URL"] = self.mock_cloud.url
            os.environ["CLOUD_AGGREGATOR_TOKEN"] = "test-ingest-token"
        else:
            os.environ.pop("CLOUD_AGGREGATOR_URL", None)
            os.environ.pop("CLOUD_AGGREGATOR_TOKEN", None)
        os.environ["CLOUD_OUTBOX_FLUSH_INTERVAL"] = "1"
        os.environ.update(self.extra_env)

        self.module = load_board_module(self.board_script, "board_outbox_under_test")
        self.module.ensure_dirs()
        self.board_server = ServerThread(self.module.BoardLocalHandler)
        self.base_url = self.board_server.url

    def tearDown(self):
        self.board_server.close()
        self.mock_cloud.close()
        os.environ.clear()
        os.environ.update(self.old_env)
        self.tmp.cleanup()

    def request(self, method, path, body=None, headers=None):
        req = Request(self.base_url + path, data=body, headers=headers or {}, method=method)
        with urlopen(req, timeout=10) as response:
            return response.status, dict(response.headers), response.read()

    def upload_one(self, filename="front.jpg", data=b"front-bytes"):
        body, content_type = multipart_body(
            [("file", filename, "image/jpeg", data)],
            {"kind": "orange", "product_tag_id": "orange_gannan_c"},
        )
        status, _, raw = self.request("POST", "/upload", body, {"Content-Type": content_type})
        self.assertEqual(status, 200)
        return json.loads(raw.decode("utf-8"))

    def complete_one(self, kind="orange"):
        status, headers, png = self.request(
            "POST",
            "/complete",
            json.dumps({"kind": kind}).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
        self.assertEqual(status, 200)
        self.assertIn("image/png", headers["Content-Type"])
        return png

    def outbox_path(self):
        return self.board_dir / "generated" / "outbox.jsonl"

    def read_outbox(self):
        path = self.outbox_path()
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


class CloudOutboxDisabledTest(CloudOutboxBaseTest):
    cloud_url = ""

    def test_complete_works_and_creates_no_outbox_when_url_unset(self):
        self.assertFalse(self.module.cloud_outbox_enabled())
        self.upload_one()
        png = self.complete_one()
        # /complete 仍正常出 PNG QR。
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        # outbox 整体禁用: 不建队列文件, 行为零变化。
        self.assertFalse(self.outbox_path().exists())
        # 即便手动调 flush 也无副作用、无网络请求。
        self.assertEqual(self.module.flush_cloud_outbox_once(), 0)
        self.assertEqual(MockCloudHandler.requests, [])


class CloudOutboxEnabledTest(CloudOutboxBaseTest):
    cloud_url = "__mock__"
    # 云端汇聚是多设备场景, 真实部署必设 DEVICE_ID(配网分配)。
    # 设置后 record_id 带前缀且为微秒精度, 保证快速连续记录全局唯一。
    extra_env = {"DEVICE_ID": "dtest00000001"}

    def test_complete_enqueues_pending_without_blocking(self):
        self.assertTrue(self.module.cloud_outbox_enabled())
        upload = self.upload_one()
        record_id = upload["record_id"]
        # 入队前没有云端请求(入队只是本地 append)。
        self.complete_one()
        entries = self.read_outbox()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["record_id"], record_id)
        self.assertEqual(entries[0]["status"], "pending")
        self.assertEqual(entries[0]["attempts"], 0)

    def test_flush_success_pushes_to_cloud_and_clears_queue(self):
        upload = self.upload_one(data=b"front-bytes")
        record_id = upload["record_id"]
        self.complete_one()
        self.assertEqual(len(self.read_outbox()), 1)

        pushed = self.module.flush_cloud_outbox_once()
        self.assertEqual(pushed, 1)
        # 成功项移出队列。
        self.assertEqual(self.read_outbox(), [])
        # 云端确实收到 /ingest, 带 token + 照片字节 + record_id。
        ingest = [r for r in MockCloudHandler.requests if r["path"] == "/ingest"]
        self.assertEqual(len(ingest), 1)
        self.assertEqual(ingest[0]["token"], "test-ingest-token")
        self.assertIn(b"front-bytes", ingest[0]["body"])
        self.assertIn(record_id.encode("utf-8"), ingest[0]["body"])

    def test_flush_failure_retains_pending_for_retry(self):
        upload = self.upload_one()
        record_id = upload["record_id"]
        self.complete_one()

        MockCloudHandler.fail = True
        pushed = self.module.flush_cloud_outbox_once()
        self.assertEqual(pushed, 0)
        entries = self.read_outbox()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["status"], "pending")
        self.assertGreaterEqual(entries[0]["attempts"], 1)
        self.assertTrue(entries[0]["last_error"])

        # 云端恢复 → 下一轮 flush 成功清空。
        MockCloudHandler.fail = False
        pushed = self.module.flush_cloud_outbox_once()
        self.assertEqual(pushed, 1)
        self.assertEqual(self.read_outbox(), [])
        self.assertEqual(record_id, upload["record_id"])

    def test_offline_queues_multiple_records_then_drains_on_reconnect(self):
        MockCloudHandler.fail = True
        ids = []
        for index in range(3):
            self.upload_one(filename=f"p{index}.jpg", data=f"bytes-{index}".encode("utf-8"))
            self.complete_one()
            # reset 当前记录指针, 保证下一条是独立的新记录。
            self.request("POST", "/reset")
        # 断网期间各记录已入队(每条 complete 入一条)。
        self.module.flush_cloud_outbox_once()  # 全失败, 全保留
        pending = self.read_outbox()
        self.assertEqual(len(pending), 3)
        self.assertTrue(all(e["status"] == "pending" for e in pending))

        MockCloudHandler.fail = False
        pushed = self.module.flush_cloud_outbox_once()
        self.assertEqual(pushed, 3)
        self.assertEqual(self.read_outbox(), [])
        del ids


if __name__ == "__main__":
    unittest.main()
