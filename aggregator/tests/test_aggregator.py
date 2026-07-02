"""Tests for the cloud aggregator service (实施计划 模块2 + 模块4 云端认证).

覆盖(对应 Verification 清单):
  * /ingest 校验 token、按 device 写盘、翻译为 07 事件、幂等去重(重推不膨胀)。
  * Host 子域 → device_id 解析; record_id 前缀回退。
  * render_view 兜底页含 base64 内嵌照片(与板端同一渲染函数)。
  * 跨设备 /admin/records 聚合。
  * provision.db 只读查询(/admin/devices)。
  * 缺/弱 admin 密码 → require_strong_admin_password 拒绝启动。
  * admin 端点鉴权(无口令 401)。
"""

import base64
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError

HERE = Path(__file__).resolve()
AGG_DIR = HERE.parents[1]
sys.path.insert(0, str(AGG_DIR))

import aggregator_server as agg  # noqa: E402


# 1x1 PNG (valid image so is_display_image + image_data_uri produce a data URI).
PNG_1x1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


def multipart_body(files, fields=None):
    boundary = "----p17-agg-test-boundary"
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
        host, port = server.server_address
        self.url = f"http://{host}:{port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


class AggregatorTestBase(unittest.TestCase):
    ingest_token = "test-ingest"
    admin_password = "Str0ng!cloud"
    domain = "example.com"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name) / "agg-data"
        self.provision_db = str(Path(self.tmp.name) / "provision.db")
        self.config = agg.AggregatorConfig(
            data_dir=self.data_dir,
            host="127.0.0.1",
            port=0,
            ingest_token=self.ingest_token,
            admin_password=self.admin_password,
            provision_db=self.provision_db,
            public_domain_suffix=self.domain,
        )
        self.server = agg.create_server(self.config)
        self.thread = ServerThread(self.server)
        self.base_url = self.thread.url

    def tearDown(self):
        self.thread.close()
        self.tmp.cleanup()

    def request(self, method, path, body=None, headers=None):
        req = Request(self.base_url + path, data=body, headers=headers or {}, method=method)
        try:
            with urlopen(req, timeout=10) as response:
                return response.status, dict(response.headers), response.read()
        except HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read()

    def ingest(self, device_id, record_id, photos=None, fields=None, token=None):
        photos = photos if photos is not None else [("file", "front.jpg", "image/jpeg", PNG_1x1)]
        base_fields = {
            "device_id": device_id,
            "record_id": record_id,
            "kind": "orange",
            "product_tag_id": "orange_gannan_c",
            "harvest_time": "2026-06-20 08:00:00",
            "complete_time": "2026-06-20 09:30:00",
            "package_time": "2026-06-20 09:30:00",
            "qr_payload": f"https://device-{device_id}.{self.domain}/view?id={record_id}",
            "qr_mode": "real",
        }
        if fields:
            base_fields.update(fields)
        body, content_type = multipart_body(photos, base_fields)
        headers = {"Content-Type": content_type}
        tok = self.ingest_token if token is None else token
        if tok:
            headers["X-Ingest-Token"] = tok
        return self.request("POST", "/ingest", body, headers)


class IngestTests(AggregatorTestBase):
    def test_ingest_requires_token(self):
        status, _, _ = self.ingest("dabc000001", "dabc000001-20260620_093000_111111", token="")
        self.assertEqual(status, 401)

    def test_ingest_writes_photos_and_events(self):
        device_id = "dabc000001"
        record_id = f"{device_id}-20260620_093000_111111"
        status, _, raw = self.ingest(device_id, record_id)
        self.assertEqual(status, 200)
        payload = json.loads(raw.decode("utf-8"))
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["device_id"], device_id)
        self.assertEqual(payload["photos"], 1)
        self.assertEqual(payload["events_written"], 2)  # upload + complete

        store = self.server.aggregator_registry.get(device_id)
        record = store.find_record(record_id)
        self.assertIsNotNone(record)
        self.assertEqual(record["kind"], "orange")
        self.assertEqual(record["product_tag_id"], "orange_gannan_c")
        self.assertEqual(record["photo_count"], 1)
        # 照片确实落盘到该设备 uploads/。
        uploads = list((self.data_dir / "devices" / device_id / "uploads").iterdir())
        self.assertEqual(len(uploads), 1)

    def test_ingest_is_idempotent_on_repush(self):
        device_id = "dabc000002"
        record_id = f"{device_id}-20260620_093000_222222"
        self.ingest(device_id, record_id)
        status, _, raw = self.ingest(device_id, record_id)  # 重推
        self.assertEqual(status, 200)
        payload = json.loads(raw.decode("utf-8"))
        self.assertEqual(payload["events_written"], 0)  # 去重: 无新行

        store = self.server.aggregator_registry.get(device_id)
        lines = [l for l in store.history_file.read_text(encoding="utf-8").splitlines() if l.strip()]
        self.assertEqual(len(lines), 2)  # 仍只有 upload + complete 两行

    def test_ingest_device_id_from_record_prefix_when_field_missing(self):
        record_id = "dprefix01-20260620_093000_333333"
        status, _, raw = self.ingest("", record_id, fields={"device_id": ""})
        self.assertEqual(status, 200)
        payload = json.loads(raw.decode("utf-8"))
        self.assertEqual(payload["device_id"], "dprefix01")


class ViewTests(AggregatorTestBase):
    def test_view_renders_fallback_page_with_embedded_photo(self):
        device_id = "dview00001"
        record_id = f"{device_id}-20260620_093000_444444"
        self.ingest(device_id, record_id)

        host = f"device-{device_id}.{self.domain}"
        status, headers, body = self.request(
            "GET", f"/view?id={record_id}", headers={"Host": host}
        )
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["Content-Type"])
        html = body.decode("utf-8")
        # render_view 出页应内嵌 base64 照片(data:image/<mime>;base64,...)。
        # MIME 取自文件名后缀(front.jpg → image/jpeg), 与板端行为一致。
        self.assertIn("data:image/jpeg;base64,", html)
        # 产品中文名应来自复用的 catalog(赣南脐橙)。
        self.assertIn("赣南", html)

    def test_view_path_style_and_host_resolution(self):
        device_id = "dview00002"
        record_id = f"{device_id}-20260620_093000_555555"
        self.ingest(device_id, record_id)
        host = f"device-{device_id}.{self.domain}"
        status, _, body = self.request("GET", f"/view/{record_id}", headers={"Host": host})
        self.assertEqual(status, 200)
        self.assertIn(record_id, body.decode("utf-8"))

    def test_view_non_device_host_falls_back_to_default_store(self):
        # 非 device-<id> 子域(如线上 demo.example.com 单隧道路径)→ 落到默认 store。
        # 默认 store 此时无该记录, 复用 render_view 出"记录不存在"页(200), 而非 404。
        status, _, body = self.request(
            "GET", "/view?id=nope", headers={"Host": "demo.example.com"}
        )
        self.assertEqual(status, 200)
        self.assertIn("记录不存在", body.decode("utf-8"))

    def test_view_missing_record_renders_not_found_via_render_view(self):
        device_id = "dview00003"
        # 设备目录存在但无该记录: render_view 返回"记录不存在"页(200)。
        self.ingest(device_id, f"{device_id}-20260620_093000_666666")
        host = f"device-{device_id}.{self.domain}"
        status, _, body = self.request("GET", "/view?id=does-not-exist", headers={"Host": host})
        self.assertEqual(status, 200)
        self.assertIn("记录不存在", body.decode("utf-8"))


class AdminTests(AggregatorTestBase):
    def _seed_provision_db(self):
        import sqlite3
        conn = sqlite3.connect(self.provision_db)
        conn.executescript(
            """
            CREATE TABLE devices (
              device_id TEXT PRIMARY KEY,
              device_name TEXT NOT NULL,
              pubkey_fingerprint TEXT NOT NULL UNIQUE,
              assigned_port INTEGER NOT NULL UNIQUE,
              public_url TEXT NOT NULL UNIQUE,
              status TEXT NOT NULL,
              provisioned_at INTEGER NOT NULL
            );
            """
        )
        conn.execute(
            "INSERT INTO devices VALUES (?,?,?,?,?,?,?)",
            ("dadmin0001", "板A", "fp1", 20001, "https://device-dadmin0001.example.com", "active", 1000),
        )
        conn.execute(
            "INSERT INTO devices VALUES (?,?,?,?,?,?,?)",
            ("dadmin0002", "板B", "fp2", 20002, "https://device-dadmin0002.example.com", "active", 2000),
        )
        conn.commit()
        conn.close()

    def test_admin_records_requires_password(self):
        status, _, _ = self.request("GET", "/admin/records")
        self.assertEqual(status, 401)

    def test_admin_records_aggregates_across_devices(self):
        self.ingest("dagg000001", "dagg000001-20260620_093000_777777")
        self.ingest("dagg000002", "dagg000002-20260620_093000_888888")
        status, _, raw = self.request(
            "GET", "/admin/records", headers={"X-Admin-Password": self.admin_password}
        )
        self.assertEqual(status, 200)
        payload = json.loads(raw.decode("utf-8"))
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["total"], 2)
        device_ids = {r["device_id"] for r in payload["records"]}
        self.assertEqual(device_ids, {"dagg000001", "dagg000002"})

    def test_admin_devices_reads_provision_db_readonly(self):
        self._seed_provision_db()
        status, _, raw = self.request(
            "GET", "/admin/devices", headers={"X-Admin-Password": self.admin_password}
        )
        self.assertEqual(status, 200)
        payload = json.loads(raw.decode("utf-8"))
        self.assertEqual(len(payload["devices"]), 2)
        self.assertEqual(payload["devices"][0]["device_id"], "dadmin0001")

    def test_admin_devices_empty_when_no_db(self):
        status, _, raw = self.request(
            "GET", "/admin/devices", headers={"X-Admin-Password": self.admin_password}
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw.decode("utf-8"))["devices"], [])


class AuthGuardTests(unittest.TestCase):
    def test_empty_password_refuses_start(self):
        with self.assertRaises(SystemExit):
            agg.require_strong_admin_password("")

    def test_default_password_refuses_start(self):
        with self.assertRaises(SystemExit):
            agg.require_strong_admin_password("admin123")

    def test_strong_password_accepted(self):
        self.assertEqual(agg.require_strong_admin_password("Str0ng!cloud"), "Str0ng!cloud")

    def test_require_ingest_token_guard(self):
        # 空 token: 拒绝启动(否则 /ingest、/sync 无鉴权写权威库)。
        with self.assertRaises(SystemExit):
            agg.require_ingest_token("")
        with self.assertRaises(SystemExit):
            agg.require_ingest_token("   ")
        # 部署示例占位符被当真实 token 注入 = 视为未配置, 同样拒绝。
        for placeholder in agg.INGEST_TOKEN_PLACEHOLDERS:
            with self.assertRaises(SystemExit):
                agg.require_ingest_token(placeholder)
        # 有效 token: 通过并原样返回(去除首尾空白)。
        self.assertEqual(agg.require_ingest_token("s3cret-ingest"), "s3cret-ingest")
        self.assertEqual(agg.require_ingest_token("  s3cret-ingest  "), "s3cret-ingest")


class HealthTest(AggregatorTestBase):
    def test_health(self):
        status, _, raw = self.request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(raw.decode("utf-8"))["ok"])


class SyncDefaultStoreTests(AggregatorTestBase):
    """模块A: 单隧道整库镜像 /sync + 默认 store 渲染(适配线上 demo 路径)。"""

    def _board_history(self, record_id, photo_name):
        # 模拟板端 07 服务的 history.jsonl: upload + complete 两条事件。
        upload = {
            "id": record_id, "kind": "桃子", "upload_time": "2026-06-25T20:07:18",
            "harvest_time": "2026-06-24 11:41:00", "product_tag_id": "orange_gannan_c",
            "photos": [{"name": photo_name, "original_name": photo_name, "role": "front",
                        "content_type": "image/jpeg", "size": len(PNG_1x1)}],
            "source": "upload",
        }
        complete = {
            "id": record_id, "kind": "桃子", "complete_time": "2026-06-25T20:07:49",
            "package_time": "2026-06-25T20:07:49", "harvest_time": "2026-06-24 11:41:00",
            "qr_file": "", "qr_mode": "real",
            "qr_payload": f"https://demo.{self.domain}/view/{record_id}",
            "public_url": f"https://demo.{self.domain}/view/{record_id}",
            "product_tag_id": "orange_gannan_c", "product_confirmed": True,
            "product_confirmed_by": "operator", "source": "complete",
        }
        return ("\n".join(json.dumps(e, ensure_ascii=False, sort_keys=True) for e in (upload, complete)) + "\n")

    def sync_bundle(self, record_id, photo_name, token=None):
        history = self._board_history(record_id, photo_name).encode("utf-8")
        files = [
            ("history", "history.jsonl", "application/json", history),
            ("photo", photo_name, "image/jpeg", PNG_1x1),
        ]
        body, content_type = multipart_body(files, {})
        headers = {"Content-Type": content_type}
        tok = self.ingest_token if token is None else token
        if tok:
            headers["X-Ingest-Token"] = tok
        return self.request("POST", "/sync", body, headers)

    def test_sync_requires_token(self):
        status, _, _ = self.sync_bundle("20260625_200749", "p01.jpg", token="")
        self.assertEqual(status, 401)

    def test_sync_then_view_via_default_store(self):
        record_id = "20260625_200749"
        photo_name = f"{record_id}_01_layer_01.jpg"
        status, _, raw = self.sync_bundle(record_id, photo_name)
        self.assertEqual(status, 200)
        payload = json.loads(raw.decode("utf-8"))
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["history_written"])
        self.assertEqual(payload["photos_written"], 1)
        self.assertEqual(payload["record_count"], 1)

        # 线上单隧道路径: Host=demo.<domain>, /view/<bare_id>(无 device 前缀)。
        status, headers, body = self.request(
            "GET", f"/view/{record_id}", headers={"Host": f"demo.{self.domain}"}
        )
        self.assertEqual(status, 200)
        html = body.decode("utf-8")
        self.assertIn(record_id, html)
        self.assertIn("data:image/jpeg;base64,", html)  # 照片 base64 内嵌
        self.assertIn("赣南", html)  # 产品名来自复用 catalog

    def test_sync_is_idempotent_full_replace(self):
        record_id = "20260625_200749"
        photo_name = f"{record_id}_01_layer_01.jpg"
        self.sync_bundle(record_id, photo_name)
        # 重传整库 → 覆盖式, 记录数不翻倍, 照片已存在则 skip。
        status, _, raw = self.sync_bundle(record_id, photo_name)
        self.assertEqual(status, 200)
        payload = json.loads(raw.decode("utf-8"))
        self.assertEqual(payload["record_count"], 1)
        self.assertEqual(payload["photos_skipped"], 1)
        self.assertEqual(payload["photos_written"], 0)

    def test_sync_replaces_history_on_update(self):
        # 第一次同步 1 条记录, 第二次同步含 2 条 → 默认 store 反映最新整库。
        r1 = "20260625_200749"
        self.sync_bundle(r1, f"{r1}_01.jpg")
        r2 = "20260625_200800"
        # 构造含两条记录的 history。
        h = (self._board_history(r1, f"{r1}_01.jpg") + self._board_history(r2, f"{r2}_01.jpg")).encode("utf-8")
        files = [
            ("history", "history.jsonl", "application/json", h),
            ("photo", f"{r2}_01.jpg", "image/jpeg", PNG_1x1),
        ]
        body, content_type = multipart_body(files, {})
        status, _, raw = self.request(
            "POST", "/sync", body,
            {"Content-Type": content_type, "X-Ingest-Token": self.ingest_token},
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw.decode("utf-8"))["record_count"], 2)


class CatalogPathTests(AggregatorTestBase):
    """生产沙箱可写性: catalog 的 .json/.db 必须落在可写 data_dir 内, 不能写 07 只读包目录。

    生产 systemd 单元 ProtectSystem=full + ReadWritePaths=/var/lib/p17-aggregator,
    若 catalog 默认指向随包 ship 的 07 default_catalog_path()(/opt 只读), 则
    ProductCatalog 建 .db 或 PULL_CATALOG=1 时 /sync 覆盖 products.db 都会因只读失败。
    """

    def test_default_catalog_file_is_under_data_dir(self):
        # 未显式指定 catalog_file 时, 默认应落在 data_dir/catalog/ 下(可写区)。
        self.assertEqual(self.config.catalog_file, (self.data_dir / "catalog" / "products.json").resolve())
        # 不得指向 07 包的只读默认目录。
        self.assertNotEqual(self.config.catalog_file, agg.default_catalog_path())

    def test_seed_bootstrapped_into_writable_data_dir(self):
        # create_server() 应已把 07 默认目录的 seed 拷入可写区。
        self.assertTrue(self.config.catalog_file.is_file())
        # seed 含赣南脐橙(复用 07 真实目录), 故默认 store 渲染能解析出产品中文名。
        record_id = "20260625_200749"
        photo_name = f"{record_id}_01.jpg"
        history = SyncDefaultStoreTests._board_history(self, record_id, photo_name).encode("utf-8")
        body, content_type = multipart_body(
            [("history", "history.jsonl", "application/json", history),
             ("photo", photo_name, "image/jpeg", PNG_1x1)], {})
        status, _, _ = self.request(
            "POST", "/sync", body,
            {"Content-Type": content_type, "X-Ingest-Token": self.ingest_token})
        self.assertEqual(status, 200)
        _, _, body = self.request("GET", f"/view/{record_id}", headers={"Host": f"demo.{self.domain}"})
        self.assertIn("赣南", body.decode("utf-8"))

    def test_sync_catalog_db_writes_into_writable_data_dir(self):
        # /sync 携带 catalog_db 时, products.db 必须写到 data_dir 下的可写路径。
        catalog_db_path = self.config.catalog_file.with_suffix(".db")
        self.assertTrue(str(catalog_db_path).startswith(str(self.data_dir)))
        record_id = "20260625_200749"
        photo_name = f"{record_id}_01.jpg"
        history = SyncDefaultStoreTests._board_history(self, record_id, photo_name).encode("utf-8")
        # 用一份合法 schema 的 products.db 作为板端目录快照(与生产推送一致)。
        # 若同目录已有运行时 products.db 则直接用; 否则由 products.json 现场构建一份
        # 临时 db(纯标准库, 不依赖运行时数据进包)。
        seed_db = agg.default_catalog_path().with_suffix(".db")
        if seed_db.is_file():
            db_bytes = seed_db.read_bytes()
        else:
            from laptop_traceability.product_catalog import ProductCatalog
            built_json = Path(self.data_dir) / "_seed_products.json"
            built_json.write_bytes(agg.default_catalog_path().read_bytes())
            # 构造 ProductCatalog 即会在同名 .db 落盘并按 products.json 播种。
            ProductCatalog(str(built_json))
            db_bytes = built_json.with_suffix(".db").read_bytes()
        files = [
            ("history", "history.jsonl", "application/json", history),
            ("photo", photo_name, "image/jpeg", PNG_1x1),
            ("catalog_db", "products.db", "application/octet-stream", db_bytes),
        ]
        body, content_type = multipart_body(files, {})
        status, _, raw = self.request(
            "POST", "/sync", body,
            {"Content-Type": content_type, "X-Ingest-Token": self.ingest_token})
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(raw.decode("utf-8"))["catalog_written"])
        # 落盘到可写 data_dir 下, 而非 07 只读包目录。
        self.assertTrue(catalog_db_path.is_file())
        self.assertEqual(catalog_db_path.read_bytes(), db_bytes)


class ConsumerApiTests(AggregatorTestBase):
    """消费者 API 端点: /api/environment/current, /api/records/<id>/ai-advice,
    /api/records/<id>/consumer-context。

    云端保底期间板端不在线, 这三个接口由 aggregator 直接响应, 让扫码页的
    动态交互(天气/城市自动填充、AI 建议刷新)在板端离线时仍可用。
    """

    # --------------------------------------------------------------------------
    # 辅助: 把一条记录通过 /ingest 写入默认设备槽, 返回 record_id。
    # --------------------------------------------------------------------------
    def _seed_default_record(self, record_id="consumer0001-20260630_090000_000001"):
        """通过 /ingest 写一条记录并返回 record_id。device_id 从 record_id 前缀推导。"""
        device_id = record_id.split("-", 1)[0]
        status, _, raw = self.ingest(
            device_id, record_id,
            fields={
                "harvest_time": "2026-06-28 08:00:00",
                "complete_time": "2026-06-28 09:00:00",
                "package_time": "2026-06-28 09:00:00",
                "kind": "orange",
                "product_tag_id": "orange_gannan_c",
            },
        )
        self.assertEqual(status, 200, f"seed ingest failed: {raw}")
        return record_id

    # ------------------------------------------------------------------
    # /api/environment/current
    # ------------------------------------------------------------------

    def test_environment_invalid_coords_returns_error_json(self):
        # 坐标缺失 → 立即返回 JSON 错误, 不崩溃、不 404。
        status, headers, raw = self.request("GET", "/api/environment/current")
        self.assertEqual(status, 200)
        self.assertIn("application/json", headers.get("Content-Type", ""))
        payload = json.loads(raw.decode("utf-8"))
        self.assertFalse(payload.get("ok", True))  # ok=False 或含 error
        self.assertIn("error", payload)

    def test_environment_out_of_range_coords_returns_error_json(self):
        status, _, raw = self.request(
            "GET", "/api/environment/current?latitude=999&longitude=0"
        )
        self.assertEqual(status, 200)
        payload = json.loads(raw.decode("utf-8"))
        self.assertFalse(payload.get("ok", True))

    def test_environment_does_not_require_ingest_token(self):
        # GET /api/environment/current 是消费者端点, 不需要任何鉴权。
        status, _, _ = self.request("GET", "/api/environment/current")
        self.assertNotEqual(status, 401)

    # ------------------------------------------------------------------
    # GET /api/records/<id>/ai-advice
    # ------------------------------------------------------------------

    def test_get_ai_advice_returns_template_when_no_stored_advice(self):
        record_id = self._seed_default_record()
        status, _, raw = self.request("GET", f"/api/records/{record_id}/ai-advice")
        self.assertEqual(status, 200)
        payload = json.loads(raw.decode("utf-8"))
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["record_id"], record_id)
        advice = payload["ai_advice"]
        self.assertIsInstance(advice, dict)
        # 至少有 consumer_tip 或 summary 字段(template_fallback 保证)。
        self.assertTrue(advice.get("consumer_tip") or advice.get("summary"), advice)

    def test_get_ai_advice_404_for_unknown_record(self):
        status, _, raw = self.request("GET", "/api/records/does-not-exist/ai-advice")
        self.assertEqual(status, 404)
        self.assertFalse(json.loads(raw.decode("utf-8"))["ok"])

    def test_get_ai_advice_does_not_require_ingest_token(self):
        record_id = self._seed_default_record("consumer0002-20260630_090000_000002")
        status, _, _ = self.request("GET", f"/api/records/{record_id}/ai-advice")
        self.assertNotEqual(status, 401)

    # ------------------------------------------------------------------
    # POST /api/records/<id>/consumer-context
    # ------------------------------------------------------------------

    def test_post_consumer_context_saves_and_returns_ok(self):
        record_id = self._seed_default_record("consumer0003-20260630_090000_000003")
        ctx = {"city": "赣州", "temperature_c": 26.5, "humidity_percent": 72}
        body = json.dumps(ctx).encode("utf-8")
        status, _, raw = self.request(
            "POST", f"/api/records/{record_id}/consumer-context",
            body, {"Content-Type": "application/json"},
        )
        self.assertEqual(status, 200)
        payload = json.loads(raw.decode("utf-8"))
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["record_id"], record_id)
        saved = payload["consumer_context"]
        self.assertEqual(saved.get("city"), "赣州")
        self.assertAlmostEqual(float(saved.get("temperature_c", 0)), 26.5)

    def test_post_consumer_context_persists_for_subsequent_ai_advice(self):
        # consumer_context 落盘后, GET /ai-advice 应能读到该 context 并生成建议。
        record_id = self._seed_default_record("consumer0004-20260630_090000_000004")
        ctx = {"city": "南昌", "temperature_c": 30.0, "humidity_percent": 80}
        self.request(
            "POST", f"/api/records/{record_id}/consumer-context",
            json.dumps(ctx).encode("utf-8"), {"Content-Type": "application/json"},
        )
        # 再拉 ai-advice, 应含城市名或温度信息(template 会把 city/temp 带入建议)。
        _, _, raw = self.request("GET", f"/api/records/{record_id}/ai-advice")
        advice = json.loads(raw.decode("utf-8"))["ai_advice"]
        self.assertIsInstance(advice, dict)

    def test_post_consumer_context_404_for_unknown_record(self):
        status, _, raw = self.request(
            "POST", "/api/records/ghost-record/consumer-context",
            b"{}", {"Content-Type": "application/json"},
        )
        self.assertEqual(status, 404)
        self.assertFalse(json.loads(raw.decode("utf-8"))["ok"])

    def test_post_consumer_context_does_not_require_ingest_token(self):
        # consumer-context 是消费者端点, 不需要 ingest token。
        record_id = self._seed_default_record("consumer0005-20260630_090000_000005")
        status, _, _ = self.request(
            "POST", f"/api/records/{record_id}/consumer-context",
            b"{}", {"Content-Type": "application/json"},
        )
        self.assertNotEqual(status, 401)

    # ------------------------------------------------------------------
    # POST /api/records/<id>/ai-advice
    # ------------------------------------------------------------------

    def test_post_ai_advice_returns_advice(self):
        record_id = self._seed_default_record("consumer0006-20260630_090000_000006")
        status, _, raw = self.request(
            "POST", f"/api/records/{record_id}/ai-advice",
            b"{}", {"Content-Type": "application/json"},
        )
        self.assertEqual(status, 200)
        payload = json.loads(raw.decode("utf-8"))
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["record_id"], record_id)
        advice = payload["ai_advice"]
        self.assertIsInstance(advice, dict)
        self.assertTrue(advice.get("consumer_tip") or advice.get("summary"), advice)

    def test_post_ai_advice_with_consumer_context_in_payload(self):
        # 前端在同一请求里带 consumer_context 时, aggregator 应先落盘再生成建议。
        record_id = self._seed_default_record("consumer0007-20260630_090000_000007")
        body = json.dumps(
            {"consumer_context": {"city": "赣州", "temperature_c": 25.0, "humidity_percent": 70}}
        ).encode("utf-8")
        status, _, raw = self.request(
            "POST", f"/api/records/{record_id}/ai-advice",
            body, {"Content-Type": "application/json"},
        )
        self.assertEqual(status, 200)
        payload = json.loads(raw.decode("utf-8"))
        self.assertTrue(payload["ok"])
        # consumer_context 已持久化: 再 GET ai-advice 仍能拿到合理建议。
        _, _, raw2 = self.request("GET", f"/api/records/{record_id}/ai-advice")
        self.assertTrue(json.loads(raw2.decode("utf-8"))["ok"])

    def test_post_ai_advice_preserves_deepseek_advice_over_template(self):
        # 若 history.jsonl 已含 deepseek 建议, POST /ai-advice(模板生成)不应降级。
        record_id = self._seed_default_record("consumer0008-20260630_090000_000008")
        # 直接把 deepseek 建议写入 mirror store。
        store = self.server.aggregator_registry.get("consumer0008")
        deep_advice = {
            "consumer_tip": "DeepSeek专属建议", "storage_advice": ["冷藏4°C"],
            "risk_notes": [], "generated_by": "deepseek",
        }
        store.record_ai_advice(record_id, deep_advice)
        # POST /ai-advice 用模板生成, 应返回已有 deepseek 建议而非模板降级。
        status, _, raw = self.request(
            "POST", f"/api/records/{record_id}/ai-advice",
            b"{}", {"Content-Type": "application/json"},
        )
        self.assertEqual(status, 200)
        returned = json.loads(raw.decode("utf-8"))["ai_advice"]
        self.assertEqual(returned.get("consumer_tip"), "DeepSeek专属建议")
        self.assertEqual(returned.get("generated_by"), "deepseek")

    def test_post_ai_advice_404_for_unknown_record(self):
        status, _, raw = self.request(
            "POST", "/api/records/ghost2/ai-advice",
            b"{}", {"Content-Type": "application/json"},
        )
        self.assertEqual(status, 404)
        self.assertFalse(json.loads(raw.decode("utf-8"))["ok"])

    def test_post_ai_advice_does_not_require_ingest_token(self):
        record_id = self._seed_default_record("consumer0009-20260630_090000_000009")
        status, _, _ = self.request(
            "POST", f"/api/records/{record_id}/ai-advice",
            b"{}", {"Content-Type": "application/json"},
        )
        self.assertNotEqual(status, 401)

    # ------------------------------------------------------------------
    # scan_time 规范化(F1/F2): 云端 record_scan() 是 no-op, 所以
    # consumer_context.scan_time 会直接参与运输时长计算, 必须统一成本机
    # naive 串(与板端 now_iso()/package_time 一致), 否则浏览器 toISOString()
    # 的 UTC 串会导致 TypeError(naive-aware 相减)或约一个时区的偏差。
    # ------------------------------------------------------------------

    def _saved_scan_time(self, prefix, record_id):
        """从 mirror store 读回已持久化的 consumer_context.scan_time。"""
        store = self.server.aggregator_registry.get(prefix)
        record = store.find_record(record_id) or {}
        return (record.get("consumer_context") or {}).get("scan_time")

    def _assert_local_naive(self, value):
        """断言是本机 naive 串(无 Z/offset, 可按板端格式解析)。"""
        self.assertIsInstance(value, str)
        self.assertNotIn("Z", value)
        self.assertNotIn("+", value)
        # 板端用 %Y-%m-%dT%H:%M:%S 解析; 解析成功即证明无时区后缀。
        from datetime import datetime as _dt
        parsed = _dt.strptime(value, "%Y-%m-%dT%H:%M:%S")
        self.assertIsNone(parsed.tzinfo)
        return parsed

    def test_consumer_context_normalizes_utc_z_to_local_naive(self):
        # 浏览器 new Date().toISOString() → 带 Z 的 UTC 串; 应转成本机本地 naive。
        from datetime import datetime as _dt, timezone as _tz
        record_id = self._seed_default_record("scantz01-20260630_090000_000001")
        utc_str = "2026-06-30T05:58:52.000Z"
        self.request(
            "POST", f"/api/records/{record_id}/consumer-context",
            json.dumps({"city": "赣州", "scan_time": utc_str}).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
        saved = self._saved_scan_time("scantz01", record_id)
        parsed = self._assert_local_naive(saved)
        # 期望值 = 把该 UTC 瞬间转到本机时区后的墙钟。
        expected = (
            _dt(2026, 6, 30, 5, 58, 52, tzinfo=_tz.utc)
            .astimezone()
            .replace(tzinfo=None, microsecond=0)
        )
        self.assertEqual(parsed, expected)

    def test_consumer_context_normalizes_offset_to_local_naive(self):
        # 带 +HH:MM offset 的 aware 串也应转到本机时区再去 tzinfo。
        from datetime import datetime as _dt, timezone as _tz, timedelta as _td
        record_id = self._seed_default_record("scantz02-20260630_090000_000002")
        self.request(
            "POST", f"/api/records/{record_id}/consumer-context",
            json.dumps({"scan_time": "2026-06-30T13:58:52+08:00"}).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
        saved = self._saved_scan_time("scantz02", record_id)
        parsed = self._assert_local_naive(saved)
        expected = (
            _dt(2026, 6, 30, 13, 58, 52, tzinfo=_tz(_td(hours=8)))
            .astimezone()
            .replace(tzinfo=None, microsecond=0)
        )
        self.assertEqual(parsed, expected)

    def test_consumer_context_preserves_naive_scan_time(self):
        # 已是 naive 串(板端风格)的 scan_time 应原样保留, 不被改写。
        record_id = self._seed_default_record("scantz03-20260630_090000_000003")
        self.request(
            "POST", f"/api/records/{record_id}/consumer-context",
            json.dumps({"scan_time": "2026-06-30T14:00:00"}).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
        saved = self._saved_scan_time("scantz03", record_id)
        self.assertEqual(saved, "2026-06-30T14:00:00")

    def test_consumer_context_empty_scan_time_uses_local_now(self):
        # 缺省 scan_time → 用本机本地时间(与板端 now_iso() 一致, 非 UTC)。
        from datetime import datetime as _dt
        record_id = self._seed_default_record("scantz04-20260630_090000_000004")
        before = _dt.now().replace(microsecond=0)
        self.request(
            "POST", f"/api/records/{record_id}/consumer-context",
            json.dumps({"city": "赣州"}).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
        after = _dt.now().replace(microsecond=0)
        saved = self._saved_scan_time("scantz04", record_id)
        parsed = self._assert_local_naive(saved)
        # 填充值应落在请求前后的本机时间窗口内(证明用的是 localtime 而非 gmtime)。
        self.assertGreaterEqual(parsed, before)
        self.assertLessEqual(parsed, after)

    def test_post_ai_advice_same_body_context_normalizes_scan_time(self):
        # F2: POST /ai-advice 同体携带的 consumer_context.scan_time 也要走规范化,
        # 否则带 Z 的串绕过 consumer-context 端点直接落盘, 计算时 TypeError。
        from datetime import datetime as _dt, timezone as _tz
        record_id = self._seed_default_record("scantz05-20260630_090000_000005")
        body = json.dumps({
            "consumer_context": {"city": "赣州", "scan_time": "2026-06-30T05:58:52Z"}
        }).encode("utf-8")
        status, _, raw = self.request(
            "POST", f"/api/records/{record_id}/ai-advice",
            body, {"Content-Type": "application/json"},
        )
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(raw.decode("utf-8"))["ok"])
        saved = self._saved_scan_time("scantz05", record_id)
        parsed = self._assert_local_naive(saved)
        expected = (
            _dt(2026, 6, 30, 5, 58, 52, tzinfo=_tz.utc)
            .astimezone()
            .replace(tzinfo=None, microsecond=0)
        )
        self.assertEqual(parsed, expected)


if __name__ == "__main__":
    unittest.main()
