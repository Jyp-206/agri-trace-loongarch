import importlib.util
import json
import os
import shutil
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen


PNG_BYTES = b"\x89PNG\r\n\x1a\np17-public-qr"
PUBLIC_URL = "https://YOUR-STABLE-PUBLIC-URL/view/mock-record"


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


class MockLaptopHandler(BaseHTTPRequestHandler):
    requests = []

    def do_GET(self):
        self.__class__.requests.append(
            {
                "method": "GET",
                "path": self.path,
                "content_type": self.headers.get("Content-Type", ""),
                "body": b"",
            }
        )
        if self.path == "/api/products":
            payload = {
                "ok": True,
                "products": [
                    {
                        "product_tag_id": "orange_gannan_c",
                        "display_name": "赣南脐橙",
                        "status": "active",
                    }
                ],
            }
            data = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if self.path.startswith("/api/batches"):
            payload = {
                "ok": True,
                "batches": [
                    {
                        "batch_id": "C20260524",
                        "product_tag_id": "orange_gannan_c",
                        "status": "in_stock",
                        "harvest_time": "2026-05-24 08:00:00",
                        "is_expired": False,
                    }
                ],
            }
            data = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0") or "0")
        body = self.rfile.read(length)
        self.__class__.requests.append(
            {
                "path": self.path,
                "content_type": self.headers.get("Content-Type", ""),
                "body": body,
            }
        )
        if self.path == "/api/upload":
            payload = {
                "ok": True,
                "record_id": "mock-record",
                "public_url": PUBLIC_URL,
                "photo_count": body.count(b'filename="'),
            }
            data = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if self.path == "/api/complete":
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("X-Public-Url", PUBLIC_URL)
            self.send_header("Content-Length", str(len(PNG_BYTES)))
            self.end_headers()
            self.wfile.write(PNG_BYTES)
            return
        if self.path == "/api/recognize":
            payload = {
                "ok": True,
                "record_id": "mock-record",
                "suggested_product_tag_id": "pear_zhaoxian_b",
                "confidence": 0.66,
                "requires_operator_confirmation": True,
                "alternatives": [
                    {"product_tag_id": "pear_zhaoxian_b", "confidence": 0.66},
                    {"product_tag_id": "fuji_apple_yantai_a", "confidence": 0.21},
                ],
            }
            data = json.dumps(payload).encode("utf-8")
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


class BoardServerModuleImportTest(unittest.TestCase):
    def test_import_does_not_change_process_working_directory(self):
        source = board_service_source()
        original_cwd = Path.cwd()
        with tempfile.TemporaryDirectory() as tmp:
            board_dir = Path(tmp) / "board"
            board_dir.mkdir()
            board_script = board_dir / "p12_3_board_local_server_qr.py"
            shutil.copy2(source, board_script)

            spec = importlib.util.spec_from_file_location("board_import_under_test", board_script)
            module = importlib.util.module_from_spec(spec)
            assert spec.loader is not None
            try:
                spec.loader.exec_module(module)
                cwd_after_import = Path.cwd()
            finally:
                os.chdir(original_cwd)

        self.assertEqual(cwd_after_import, original_cwd)


class BoardP17LaptopSyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.mock_laptop = ServerThread(MockLaptopHandler)
        MockLaptopHandler.requests = []

        source = board_service_source()
        self.board_dir = self.tmp_path / "board"
        self.board_dir.mkdir()
        self.board_script = self.board_dir / "p12_3_board_local_server_qr.py"
        shutil.copy2(source, self.board_script)

        self.old_env = os.environ.copy()
        os.environ["P12_3_SERVER_HOST"] = "127.0.0.1"
        os.environ["P12_3_SERVER_PORT"] = "0"
        os.environ["P12_3_PUBLIC_BASE_URL"] = "http://board.local:8080"
        os.environ["P17_LAPTOP_BASE_URL"] = self.mock_laptop.url
        os.environ["P17_SYNC_REQUIRED"] = "1"
        os.environ["P17_SYNC_TIMEOUT"] = "5"

        spec = importlib.util.spec_from_file_location("board_p17_under_test", self.board_script)
        self.module = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(self.module)
        self.module.ensure_dirs()

        self.board_server = ServerThread(self.module.BoardLocalHandler)
        self.base_url = self.board_server.url

    def tearDown(self):
        self.board_server.close()
        self.mock_laptop.close()
        os.environ.clear()
        os.environ.update(self.old_env)
        self.tmp.cleanup()

    def request(self, method, path, body=None, headers=None):
        req = Request(self.base_url + path, data=body, headers=headers or {}, method=method)
        with urlopen(req, timeout=10) as response:
            return response.status, dict(response.headers), response.read()

    def test_complete_syncs_uploaded_photos_to_laptop_and_returns_public_qr(self):
        body, content_type = multipart_body(
            [
                ("file", "front.jpg", "image/jpeg", b"front-bytes"),
                ("file", "back.jpg", "image/jpeg", b"back-bytes"),
            ],
            {
                "harvest_time": "2026-05-19 07:15:00",
                "kind": "orange",
                "product_tag_id": "orange_gannan_c",
            },
        )
        status, _, data = self.request("POST", "/upload", body, {"Content-Type": content_type})
        self.assertEqual(status, 200)
        upload = json.loads(data.decode("utf-8"))
        self.assertTrue(upload["ok"])

        self.assertEqual([item["path"] for item in MockLaptopHandler.requests], ["/api/upload"])
        uploaded_record = self.module.find_record(upload["record_id"])
        self.assertEqual(uploaded_record["p17_remote_record_id"], "mock-record")

        status, headers, qr = self.request(
            "POST",
            "/complete",
            json.dumps(
                {
                    "kind": "apple",
                    "product_tag_id": "fuji_apple_yantai_a",
                    "batch_id": "A20260518",
                    "product_confirmed": True,
                    "product_confirmed_by": "operator",
                }
            ).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
        self.assertEqual(status, 200)
        self.assertIn("image/png", headers["Content-Type"])
        self.assertEqual(qr, PNG_BYTES)

        paths = [item["path"] for item in MockLaptopHandler.requests]
        self.assertEqual(paths, ["/api/upload", "/api/complete"])
        upload_request = MockLaptopHandler.requests[0]
        self.assertIn(b'filename="', upload_request["body"])
        self.assertIn(b"front-bytes", upload_request["body"])
        self.assertIn(b"back-bytes", upload_request["body"])
        self.assertIn(b'name="kind"', upload_request["body"])
        self.assertIn(b"orange", upload_request["body"])
        self.assertIn(b'name="product_tag_id"', upload_request["body"])
        self.assertIn(b"orange_gannan_c", upload_request["body"])
        self.assertIn(b'name="harvest_time"', upload_request["body"])
        self.assertIn(b"2026-05-19 07:15:00", upload_request["body"])
        complete_payload = json.loads(MockLaptopHandler.requests[1]["body"].decode("utf-8"))
        self.assertEqual(complete_payload["product_tag_id"], "fuji_apple_yantai_a")
        self.assertEqual(complete_payload["batch_id"], "A20260518")
        self.assertEqual(complete_payload["harvest_time"], "2026-05-19 07:15:00")
        self.assertNotIn("package_time", complete_payload)
        self.assertTrue(complete_payload["product_confirmed"])
        self.assertEqual(complete_payload["product_confirmed_by"], "operator")

        latest_payload = (self.board_dir / "generated" / "latest_qr_payload.txt").read_text(
            encoding="utf-8"
        ).strip()
        self.assertEqual(latest_payload, PUBLIC_URL)

        query = urlencode({"kind": "apple", "limit": "5"})
        _, _, records_raw = self.request("GET", f"/records?{query}")
        records = json.loads(records_raw.decode("utf-8"))
        self.assertEqual(records["records"][0]["qr_payload"], PUBLIC_URL)
        self.assertEqual(records["records"][0]["qr_mode"], "p17-laptop")
        self.assertEqual(records["records"][0]["product_tag_id"], "fuji_apple_yantai_a")
        self.assertEqual(records["records"][0]["batch_id"], "A20260518")
        self.assertEqual(records["records"][0]["harvest_time"], "2026-05-19 07:15:00")
        self.assertTrue(records["records"][0]["package_time"])

    def test_recognize_proxy_syncs_upload_then_returns_p17_suggestion(self):
        body, content_type = multipart_body(
            [
                ("file", "front.jpg", "image/jpeg", b"front-bytes"),
                ("file", "back.jpg", "image/jpeg", b"back-bytes"),
            ]
        )
        status, _, data = self.request("POST", "/upload", body, {"Content-Type": content_type})
        self.assertEqual(status, 200)
        upload = json.loads(data.decode("utf-8"))
        self.assertTrue(upload["ok"])
        self.assertIn("record_id", upload)
        self.assertEqual([item["path"] for item in MockLaptopHandler.requests], ["/api/upload"])

        status, _, data = self.request(
            "POST",
            "/api/recognize",
            json.dumps({"record_id": upload["record_id"]}).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
        self.assertEqual(status, 200)
        result = json.loads(data.decode("utf-8"))
        self.assertTrue(result["ok"])
        self.assertEqual(result["suggested_product_tag_id"], "pear_zhaoxian_b")
        self.assertTrue(result["requires_operator_confirmation"])
        self.assertEqual(result["remote_record_id"], "mock-record")

        paths = [item["path"] for item in MockLaptopHandler.requests]
        self.assertEqual(paths, ["/api/upload", "/api/recognize"])

    def test_product_and_batch_catalog_gets_proxy_to_laptop_p17(self):
        status, _, data = self.request("GET", "/api/products")
        self.assertEqual(status, 200)
        products = json.loads(data.decode("utf-8"))
        self.assertEqual(products["products"][0]["product_tag_id"], "orange_gannan_c")

        query = urlencode({"product_tag_id": "orange_gannan_c", "status": "in_stock"})
        status, _, data = self.request("GET", f"/api/batches?{query}")
        self.assertEqual(status, 200)
        batches = json.loads(data.decode("utf-8"))
        self.assertEqual(batches["batches"][0]["batch_id"], "C20260524")

        paths = [item["path"] for item in MockLaptopHandler.requests]
        self.assertEqual(paths, ["/api/products", f"/api/batches?{query}"])


if __name__ == "__main__":
    unittest.main()
