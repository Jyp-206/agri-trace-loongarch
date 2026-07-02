import json
import os
import tempfile
import threading
import unittest
from base64 import b64encode
from datetime import datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPErrorProcessor, Request, build_opener, urlopen

import laptop_traceability.server as server_module
from laptop_traceability.product_catalog import ProductCatalog
from laptop_traceability.server import TraceabilityConfig, create_http_server


PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def multipart_body(files, fields=None):
    boundary = "----p17-test-boundary"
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
                f'Content-Disposition: form-data; name="{field}"; '
                f'filename="{filename}"\r\n'
                f"Content-Type: {content_type}\r\n\r\n"
            ).encode("utf-8")
        )
        chunks.append(data)
        chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


class NoRedirectProcessor(HTTPErrorProcessor):
    def http_response(self, request, response):
        return response

    https_response = http_response


class BrokenPipeWriter:
    def write(self, data):
        raise BrokenPipeError("client disconnected")


class HeaderCaptureHandler:
    def __init__(self):
        self.responses = []
        self.headers = []
        self.ended = False
        self.close_connection = False
        self.wfile = BrokenPipeWriter()

    def send_response(self, status):
        self.responses.append(status)

    def send_header(self, key, value):
        self.headers.append((key, value))

    def end_headers(self):
        self.ended = True


class ServerFixture:
    def __init__(self, admin_password=""):
        self.tmp = tempfile.TemporaryDirectory()
        self.config = TraceabilityConfig(
            data_dir=Path(self.tmp.name),
            public_base_url="https://trace.example.test",
            host="127.0.0.1",
            port=0,
            admin_password=admin_password,
            product_catalog_file=Path(self.tmp.name) / "products.json",
        )
        self.httpd = create_http_server(self.config)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        host, port = self.httpd.server_address
        self.base_url = f"http://{host}:{port}"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        # Release the store's long-lived log handle before removing the temp
        # dir, otherwise the open server.log surfaces as a ResourceWarning.
        store = getattr(self.httpd, "store", None)
        if store is not None:
            store.close()
        self.tmp.cleanup()

    def request(self, method, path, body=None, headers=None):
        req = Request(
            self.base_url + path,
            data=body,
            headers=headers or {},
            method=method,
        )
        with urlopen(req, timeout=5) as response:
            return response.status, dict(response.headers), response.read()

    def request_no_redirect(self, method, path, body=None, headers=None):
        req = Request(
            self.base_url + path,
            data=body,
            headers=headers or {},
            method=method,
        )
        opener = build_opener(NoRedirectProcessor)
        with opener.open(req, timeout=5) as response:
            return response.status, dict(response.headers), response.read()

    def json_request(self, method, path, payload=None):
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        headers = {}
        if payload is not None:
            headers["Content-Type"] = "application/json"
        status, response_headers, data = self.request(method, path, body, headers)
        return status, response_headers, json.loads(data.decode("utf-8"))


class EnvironmentFunctionTest(unittest.TestCase):
    def setUp(self):
        server_module.ENVIRONMENT_CACHE.clear()

    def test_send_bytes_treats_client_disconnect_as_closed_connection(self):
        handler = HeaderCaptureHandler()

        server_module.TraceabilityHandler.send_bytes(
            handler,
            200,
            "application/json; charset=utf-8",
            b'{"ok": true}',
        )

        self.assertEqual(handler.responses, [200])
        self.assertTrue(handler.ended)
        self.assertTrue(handler.close_connection)
        self.assertIn(("Content-Length", "12"), handler.headers)

    def test_weather_mode_skips_reverse_geocode_lookup(self):
        calls = []

        def fake_weather_transport(url, timeout):
            calls.append(url)
            if "api.open-meteo.com" in url:
                return {
                    "current": {
                        "time": "2026-05-19T10:45",
                        "temperature_2m": 21.5,
                        "relative_humidity_2m": 68,
                    }
                }
            if "nominatim.openstreetmap.org" in url or "restapi.amap.com" in url:
                return {"address": {"city": "不应调用"}, "display_name": "不应调用"}
            raise AssertionError(url)

        payload = server_module.current_environment_from_coordinates(
            "34.1065",
            "108.6432",
            transport=fake_weather_transport,
            mode="weather",
        )

        self.assertTrue(payload["weather_ok"])
        self.assertEqual(payload["temperature_c"], 21.5)
        self.assertFalse(payload["city_ok"])
        self.assertEqual(
            [url for url in calls if "api.open-meteo.com" not in url],
            [],
        )

    def test_config_from_env_reads_deepseek_max_attempts(self):
        previous = {
            name: os.environ.get(name)
            for name in ("P17_AI_ADVICE_ENABLED", "DEEPSEEK_API_KEY", "DEEPSEEK_MAX_ATTEMPTS")
        }
        os.environ["P17_AI_ADVICE_ENABLED"] = "1"
        os.environ["DEEPSEEK_API_KEY"] = "secret"
        os.environ["DEEPSEEK_MAX_ATTEMPTS"] = "2"
        try:
            config = server_module.config_from_env()
            self.assertEqual(config.advice_config.max_attempts, 2)

            os.environ["DEEPSEEK_MAX_ATTEMPTS"] = "not-a-number"
            config = server_module.config_from_env()
            self.assertEqual(config.advice_config.max_attempts, 1)
        finally:
            for name, value in previous.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value

    def test_require_strong_admin_password_guard(self):
        # 模块4 板端守卫: 由 P17_REQUIRE_STRONG_ADMIN 开关控制, 默认关 → 完全无影响。
        previous = os.environ.get("P17_REQUIRE_STRONG_ADMIN")
        weak = TraceabilityConfig(
            data_dir=Path("/tmp/p17-guard-test"),
            public_base_url="https://example.invalid",
            admin_password="admin123",
        )
        strong = TraceabilityConfig(
            data_dir=Path("/tmp/p17-guard-test"),
            public_base_url="https://example.invalid",
            admin_password="Str0ng!pass",
        )
        try:
            # 开关关(默认): 即使 admin123 也不拦, 保持单板演示/现有测试行为。
            os.environ.pop("P17_REQUIRE_STRONG_ADMIN", None)
            server_module.require_strong_admin_password(weak)  # no raise
            # 开关开 + 弱口令: 拒绝启动。
            os.environ["P17_REQUIRE_STRONG_ADMIN"] = "1"
            with self.assertRaises(SystemExit):
                server_module.require_strong_admin_password(weak)
            # 开关开 + 强口令: 放行。
            server_module.require_strong_admin_password(strong)  # no raise
        finally:
            if previous is None:
                os.environ.pop("P17_REQUIRE_STRONG_ADMIN", None)
            else:
                os.environ["P17_REQUIRE_STRONG_ADMIN"] = previous


class LaptopTraceabilityServerTest(unittest.TestCase):
    def setUp(self):
        server_module.ENVIRONMENT_CACHE.clear()
        self.fixture = ServerFixture()

    def tearDown(self):
        self.fixture.close()

    def upload_record_with_bytes(self, front=b"front-image-bytes", back=b"back-image-bytes"):
        body, content_type = multipart_body(
            [
                ("file", "front.jpg", "image/jpeg", front),
                ("file", "back.jpg", "image/jpeg", back),
            ],
            {"kind": "apple"},
        )
        status, _, data = self.fixture.request(
            "POST", "/api/upload", body, {"Content-Type": content_type}
        )
        self.assertEqual(status, 200)
        return json.loads(data.decode("utf-8"))["record_id"]

    def upload_and_complete_product_record(self):
        record_id = self.upload_record_with_bytes()
        status, headers, qr_png = self.fixture.request(
            "POST",
            "/api/complete",
            json.dumps(
                {
                    "record_id": record_id,
                    "kind": "apple",
                    "product_tag_id": "fuji_apple_yantai_a",
                    "product_confirmed": True,
                    "product_confirmed_by": "operator",
                }
            ).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
        self.assertEqual(status, 200)
        self.assertIn("image/png", headers["Content-Type"])
        self.assertTrue(qr_png.startswith(PNG_SIGNATURE))
        return record_id

    def test_admin_records_api_paginates_and_filters(self):
        ids = [self.upload_and_complete_product_record() for _ in range(3)]
        upload_only_id = self.upload_record_with_bytes(
            b"upload-only-front", b"upload-only-back"
        )
        generated_id = self.upload_and_complete_product_record()
        scanned_id = self.upload_and_complete_product_record()
        status, _, _ = self.fixture.request("GET", f"/view/{scanned_id}")
        self.assertEqual(status, 200)

        # 默认分页：page_size=2 时 3 条记录分 2 页
        status, _, data = self.fixture.json_request(
            "GET", "/api/admin/records?page=1&page_size=2"
        )
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["pagination"]["total"], 6)
        self.assertEqual(data["pagination"]["pages"], 3)
        self.assertEqual(len(data["records"]), 2)

        # search 命中具体记录ID
        target = ids[0]
        status, _, data = self.fixture.json_request(
            "GET", f"/api/admin/records?search={target}"
        )
        self.assertEqual(data["pagination"]["total"], 1)
        self.assertEqual(data["records"][0]["id"], target)

        # stage=uploaded / generated / scanned 按记录生命周期筛选
        status, _, data = self.fixture.json_request(
            "GET", "/api/admin/records?stage=uploaded&page_size=0"
        )
        self.assertEqual(data["pagination"]["total"], 1)
        self.assertEqual(data["records"][0]["id"], upload_only_id)
        self.assertEqual(data["records"][0]["record_stage"], "uploaded")
        self.assertEqual(data["records"][0]["record_stage_label"], "已上传")

        status, _, data = self.fixture.json_request(
            "GET", "/api/admin/records?stage=generated&page_size=0"
        )
        self.assertEqual(data["pagination"]["total"], 4)
        generated_ids = {rec["id"] for rec in data["records"]}
        self.assertTrue(set(ids + [generated_id]).issubset(generated_ids))
        self.assertNotIn(upload_only_id, generated_ids)
        self.assertNotIn(scanned_id, generated_ids)
        for rec in data["records"]:
            self.assertEqual(rec["record_stage"], "generated")
            self.assertEqual(rec["record_stage_label"], "已生成")

        status, _, data = self.fixture.json_request(
            "GET", "/api/admin/records?stage=scanned&page_size=0"
        )
        self.assertEqual(data["pagination"]["total"], 1)
        self.assertEqual(data["records"][0]["id"], scanned_id)
        self.assertEqual(data["records"][0]["record_stage"], "scanned")
        self.assertEqual(data["records"][0]["record_stage_label"], "已扫码")
        self.assertTrue(data["records"][0]["product_confirmed"])

        # product_tag_id 过滤
        status, _, data = self.fixture.json_request(
            "GET", "/api/admin/records?product_tag_id=fuji_apple_yantai_a&page_size=0"
        )
        self.assertEqual(data["pagination"]["total"], 6)

        # 不存在的产品过滤返回 0 条
        status, _, data = self.fixture.json_request(
            "GET", "/api/admin/records?product_tag_id=nonexistent_xyz"
        )
        self.assertEqual(data["pagination"]["total"], 0)
        self.assertEqual(data["records"], [])

    def test_admin_record_detail_returns_record_and_events(self):
        record_id = self.upload_and_complete_product_record()

        status, _, data = self.fixture.json_request(
            "GET", f"/api/admin/records/{record_id}"
        )
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["record"]["id"], record_id)
        self.assertEqual(data["record"]["product_tag_id"], "fuji_apple_yantai_a")
        self.assertIsInstance(data["events"], list)
        self.assertTrue(len(data["events"]) >= 1)

    def test_admin_record_detail_missing_returns_404(self):
        with self.assertRaises(HTTPError) as raised:
            self.fixture.json_request("GET", "/api/admin/records/NO_SUCH_ID")
        self.assertEqual(raised.exception.code, 404)

    def test_merged_records_cache_reuses_until_history_changes(self):
        self.upload_and_complete_product_record()
        store = self.fixture.httpd.store
        first = store._merged_records()
        second = store._merged_records()
        # 文件未变：返回同一缓存对象（identity 相同）
        self.assertIs(first, second)
        # 新增记录后文件签名变化，缓存重建（identity 不同）
        self.upload_and_complete_product_record()
        third = store._merged_records()
        self.assertIsNot(first, third)
        self.assertEqual(len(third), len(first) + 1)

    def test_merged_records_cache_invalidates_on_catalog_change(self):
        record_id = self.upload_and_complete_product_record()
        store = self.fixture.httpd.store
        first = store._merged_records()
        # 改产品名（catalog revision 递增）后，缓存应重建，enrich 出新 display_name
        product = store.catalog.get_product("fuji_apple_yantai_a")
        product["display_name"] = "改名后的苹果XYZ"
        store.catalog.upsert_product(product)
        rebuilt = store._merged_records()
        self.assertIsNot(first, rebuilt)
        match = [r for r in rebuilt if r["id"] == record_id]
        self.assertTrue(match)
        self.assertEqual(match[0]["display_name"], "改名后的苹果XYZ")

    def test_admin_records_api_requires_login_when_password_set(self):
        fixture = ServerFixture(admin_password="secret")
        try:
            with self.assertRaises(HTTPError) as raised:
                fixture.json_request("GET", "/api/admin/records")
            self.assertEqual(raised.exception.code, 401)
            with self.assertRaises(HTTPError) as raised2:
                fixture.json_request("GET", "/api/admin/records/anything")
            self.assertEqual(raised2.exception.code, 401)
        finally:
            fixture.close()

    def test_api_upload_complete_records_and_public_view_round_trip(self):
        body, content_type = multipart_body(
            [
                ("file", "front.jpg", "image/jpeg", b"front-image-bytes"),
                ("file", "back.jpg", "image/jpeg", b"back-image-bytes"),
            ],
            {"kind": "apple"},
        )

        with self.assertRaises(HTTPError) as raised:
            self.fixture.json_request("POST", "/api/upload", None)
        self.assertEqual(raised.exception.code, 400)

        status, _, data = self.fixture.request(
            "POST", "/api/upload", body, {"Content-Type": content_type}
        )
        upload = json.loads(data.decode("utf-8"))
        self.assertEqual(status, 200)
        self.assertTrue(upload["ok"])
        self.assertEqual(upload["photo_count"], 2)
        record_id = upload["record_id"]

        status, headers, qr_png = self.fixture.request(
            "POST",
            "/api/complete",
            json.dumps(
                {
                    "record_id": record_id,
                    "kind": "apple",
                    "product_tag_id": "fuji_apple_yantai_a",
                    "product_confirmed": True,
                    "product_confirmed_by": "operator",
                }
            ).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
        self.assertEqual(status, 200)
        self.assertIn("image/png", headers["Content-Type"])
        self.assertTrue(qr_png.startswith(PNG_SIGNATURE))

        status, _, records = self.fixture.json_request("GET", "/api/records")
        self.assertEqual(status, 200)
        self.assertTrue(records["ok"])
        self.assertEqual(records["records"][0]["id"], record_id)
        self.assertEqual(records["records"][0]["kind"], "apple")
        self.assertEqual(records["records"][0]["product_tag_id"], "fuji_apple_yantai_a")
        self.assertTrue(records["records"][0]["product_confirmed"])
        self.assertEqual(records["records"][0]["product"]["origin"], "山东烟台")
        self.assertEqual(records["records"][0]["product"]["variety"], "红富士")
        self.assertEqual(records["records"][0]["photo_count"], 2)
        self.assertEqual(
            records["records"][0]["qr_payload"],
            f"https://trace.example.test/view/{record_id}",
        )

        status, headers, html = self.fixture.request("GET", f"/view/{record_id}")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["Content-Type"])
        page = html.decode("utf-8")
        self.assertIn(record_id, page)
        self.assertIn("apple", page)
        self.assertIn("front.jpg", page)
        self.assertIn("back.jpg", page)
        self.assertIn("https://trace.example.test/view/", page)
        self.assertIn("<span>扫码次数</span><strong>1</strong>", page)
        self.assertIn("烟台红富士苹果", page)
        self.assertIn("山东烟台", page)
        self.assertIn("A20260518", page)
        self.assertIn("扫码时间", page)
        self.assertIn("运输时长", page)
        self.assertIn("补充环境", page)
        self.assertIn("食用建议", page)
        self.assertIn("建议来源", page)
        self.assertIn('id="advice-source"', page)
        self.assertIn('data-record-id="%s"' % record_id, page)
        self.assertIn('id="consumer-context-form"', page)
        self.assertIn('name="city"', page)
        self.assertIn('name="temperature_c"', page)
        self.assertIn('name="humidity_percent"', page)
        self.assertIn('name="manual_environment"', page)
        self.assertIn('name="location_display"', page)
        self.assertIn('id="use-location"', page)
        self.assertIn("saveAndRefreshAdvice(formPayload())", page)
        self.assertIn("/api/environment/current", page)
        self.assertIn("fetchWeatherForLocation", page)
        self.assertIn("fetchCityForLocation", page)
        self.assertIn("requestEnvironmentFastPath", page)
        self.assertIn("refreshFromPhoneLocation(true)", page)
        self.assertIn("renderPendingEnvironmentTip", page)
        self.assertIn("storageAdviceList", page)
        self.assertIn("riskNotesList", page)
        self.assertNotIn("transportDuration", page)
        self.assertIn("正在结合当前位置和天气刷新增量食用建议", page)
        self.assertIn("正在自动获取当前位置和当地环境", page)
        self.assertIn("正在保存环境并刷新建议", page)
        self.assertIn("temperature_c.value", page)
        self.assertIn("humidity_percent.value", page)
        self.assertIn("city.value", page)
        self.assertIn("buildEnvironmentNote", page)
        self.assertIn("当地温度偏高", page)
        self.assertIn("湿度偏高", page)
        self.assertIn("自动获取位置、天气并刷新建议", page)
        self.assertIn("已获取温湿度，城市正在补齐", page)
        self.assertIn("城市待补充", page)
        self.assertIn("也可手动修正后刷新", page)
        self.assertNotIn('form.elements.city.value = "手机定位"', page)
        self.assertNotIn("手机定位：纬度", page)
        self.assertIn(f"/api/records/{record_id}/consumer-context", page)
        self.assertIn(f"/api/records/{record_id}/ai-advice", page)
        self.assertIn('id="advice-summary"', page)

    def test_public_view_refreshes_advice_before_slow_city_lookup_completes(self):
        record_id = self.upload_and_complete_product_record()

        status, _, html = self.fixture.request("GET", f"/view/{record_id}")
        self.assertEqual(status, 200)
        page = html.decode("utf-8")
        fast_path = page.split(
            "function requestEnvironmentFastPath(latitude, longitude) {", 1
        )[1].split("var locationButton", 1)[0]

        self.assertIn("saveAndRefreshAdvice(weatherPayload", fast_path)
        self.assertLess(
            fast_path.index("saveAndRefreshAdvice(weatherPayload"),
            fast_path.index("fetchCityForLocation(latitude, longitude)"),
        )
        city_branch = fast_path.split(
            "fetchCityForLocation(latitude, longitude)", 1
        )[1]
        self.assertNotIn("saveAndRefreshAdvice(cityPayload", city_branch)
        self.assertNotIn("城市已补齐，正在更新建议", fast_path)
        self.assertIn("saveConsumerContext(cityPayload", city_branch)

    def test_environment_current_endpoint_fetches_weather_without_api_key(self):
        def fake_weather_transport(url, timeout):
            if "api.open-meteo.com" in url:
                self.assertIn("temperature_2m", url)
                self.assertIn("relative_humidity_2m", url)
                return {
                    "current": {
                        "time": "2026-05-18T12:00",
                        "temperature_2m": 29.4,
                        "relative_humidity_2m": 72,
                    }
                }
            if "nominatim.openstreetmap.org" in url:
                return {
                    "address": {
                        "city": "上海市",
                        "state": "上海市",
                        "country": "中国",
                    },
                    "display_name": "上海市, 中国",
                }
            raise AssertionError(url)

        previous = server_module.WEATHER_TRANSPORT
        server_module.WEATHER_TRANSPORT = fake_weather_transport
        try:
            query = urlencode({"latitude": "31.2304", "longitude": "121.4737"})
            status, _, payload = self.fixture.json_request(
                "GET", f"/api/environment/current?{query}"
            )
        finally:
            server_module.WEATHER_TRANSPORT = previous

        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["source"], "open_meteo")
        self.assertEqual(payload["temperature_c"], 29.4)
        self.assertEqual(payload["humidity_percent"], 72)
        self.assertEqual(payload["city"], "上海市")
        self.assertIn("nominatim", payload["location_source"])

    def test_environment_current_preserves_weather_when_city_lookup_fails(self):
        def fake_weather_transport(url, timeout):
            if "api.open-meteo.com" in url:
                return {
                    "current": {
                        "time": "2026-05-19T10:45",
                        "temperature_2m": 20.8,
                        "relative_humidity_2m": 73,
                    }
                }
            if "nominatim.openstreetmap.org" in url:
                raise TimeoutError("reverse geocode timed out")
            raise AssertionError(url)

        previous = server_module.WEATHER_TRANSPORT
        server_module.WEATHER_TRANSPORT = fake_weather_transport
        try:
            query = urlencode({"latitude": "34.1065", "longitude": "108.6432"})
            status, _, payload = self.fixture.json_request(
                "GET", f"/api/environment/current?{query}"
            )
        finally:
            server_module.WEATHER_TRANSPORT = previous

        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["weather_ok"])
        self.assertFalse(payload["city_ok"])
        self.assertEqual(payload["temperature_c"], 20.8)
        self.assertEqual(payload["humidity_percent"], 73)
        self.assertEqual(payload["city"], "")
        self.assertEqual(payload["city_error"], "reverse_geocode_failed")

    def test_environment_current_uses_display_name_when_city_field_is_missing(self):
        def fake_weather_transport(url, timeout):
            if "api.open-meteo.com" in url:
                return {
                    "current": {
                        "time": "2026-05-19T10:45",
                        "temperature_2m": 20.8,
                        "relative_humidity_2m": 73,
                    }
                }
            if "nominatim.openstreetmap.org" in url:
                return {
                    "address": {"country": "中国"},
                    "display_name": "鄠邑区, 西安市, 陕西省, 中国",
                }
            raise AssertionError(url)

        previous = server_module.WEATHER_TRANSPORT
        server_module.WEATHER_TRANSPORT = fake_weather_transport
        try:
            query = urlencode({"latitude": "34.1065", "longitude": "108.6432"})
            status, _, payload = self.fixture.json_request(
                "GET", f"/api/environment/current?{query}"
            )
        finally:
            server_module.WEATHER_TRANSPORT = previous

        self.assertEqual(status, 200)
        self.assertTrue(payload["city_ok"])
        self.assertEqual(payload["city"], "西安市")
        self.assertIn("display_name", payload["city_source_detail"])

    def test_environment_current_uses_amap_reverse_geocoder_when_key_configured(self):
        calls = []

        def fake_weather_transport(url, timeout):
            calls.append(url)
            if "restapi.amap.com" in url:
                self.assertIn("key=test-amap-key", url)
                self.assertIn("location=", url)
                return {
                    "status": "1",
                    "info": "OK",
                    "regeocode": {
                        "formatted_address": "陕西省西安市鄠邑区某地",
                        "addressComponent": {
                            "province": "陕西省",
                            "city": "西安市",
                            "district": "鄠邑区",
                        },
                    },
                }
            if "nominatim.openstreetmap.org" in url:
                raise AssertionError("Nominatim should not run when AMap succeeds")
            raise AssertionError(url)

        previous = server_module.WEATHER_TRANSPORT
        previous_key = os.environ.get("P17_AMAP_KEY")
        os.environ["P17_AMAP_KEY"] = "test-amap-key"
        server_module.WEATHER_TRANSPORT = fake_weather_transport
        try:
            query = urlencode({"mode": "city", "latitude": "34.1065", "longitude": "108.6432"})
            status, _, payload = self.fixture.json_request(
                "GET", f"/api/environment/current?{query}"
            )
        finally:
            server_module.WEATHER_TRANSPORT = previous
            if previous_key is None:
                os.environ.pop("P17_AMAP_KEY", None)
            else:
                os.environ["P17_AMAP_KEY"] = previous_key

        self.assertEqual(status, 200)
        self.assertTrue(payload["city_ok"])
        self.assertEqual(payload["city"], "西安市")
        self.assertIn("amap", payload["location_source"])
        self.assertNotIn("test-amap-key", json.dumps(payload, ensure_ascii=False))
        self.assertEqual(len(calls), 1)

    def test_environment_current_falls_back_to_nominatim_when_amap_fails(self):
        calls = []

        def fake_weather_transport(url, timeout):
            calls.append(url)
            if "restapi.amap.com" in url:
                return {"status": "0", "info": "INVALID_USER_KEY"}
            if "nominatim.openstreetmap.org" in url:
                return {
                    "address": {"city": "西安市", "state": "陕西省"},
                    "display_name": "西安市, 陕西省, 中国",
                }
            raise AssertionError(url)

        previous = server_module.WEATHER_TRANSPORT
        previous_key = os.environ.get("P17_AMAP_KEY")
        os.environ["P17_AMAP_KEY"] = "bad-amap-key"
        server_module.WEATHER_TRANSPORT = fake_weather_transport
        try:
            query = urlencode({"mode": "city", "latitude": "34.1065", "longitude": "108.6432"})
            status, _, payload = self.fixture.json_request(
                "GET", f"/api/environment/current?{query}"
            )
        finally:
            server_module.WEATHER_TRANSPORT = previous
            if previous_key is None:
                os.environ.pop("P17_AMAP_KEY", None)
            else:
                os.environ["P17_AMAP_KEY"] = previous_key

        self.assertEqual(status, 200)
        self.assertTrue(payload["city_ok"])
        self.assertEqual(payload["city"], "西安市")
        self.assertIn("nominatim", payload["location_source"])
        self.assertTrue(any("restapi.amap.com" in call for call in calls))
        self.assertTrue(any("nominatim.openstreetmap.org" in call for call in calls))

    def test_environment_current_reports_provider_errors_without_leaking_keys(self):
        def fake_weather_transport(url, timeout):
            if "restapi.amap.com" in url:
                self.assertIn("key=bad-amap-key", url)
                return {"status": "0", "info": "INVALID_USER_KEY"}
            if "nominatim.openstreetmap.org" in url:
                raise TimeoutError("nominatim timed out")
            raise AssertionError(url)

        previous = server_module.WEATHER_TRANSPORT
        previous_key = os.environ.get("P17_AMAP_KEY")
        os.environ["P17_AMAP_KEY"] = "bad-amap-key"
        server_module.WEATHER_TRANSPORT = fake_weather_transport
        try:
            query = urlencode({"mode": "city", "latitude": "34.1065", "longitude": "108.6432"})
            status, _, payload = self.fixture.json_request(
                "GET", f"/api/environment/current?{query}"
            )
        finally:
            server_module.WEATHER_TRANSPORT = previous
            if previous_key is None:
                os.environ.pop("P17_AMAP_KEY", None)
            else:
                os.environ["P17_AMAP_KEY"] = previous_key

        self.assertEqual(status, 200)
        self.assertFalse(payload["city_ok"])
        self.assertEqual(payload["city_error"], "reverse_geocode_failed")
        self.assertIn("amap", payload["city_provider_errors"][0])
        self.assertIn("reverse_geocode_failed", payload["city_provider_errors"])
        self.assertIn("amap_web_service", payload["city_attempted_providers"])
        self.assertIn("nominatim_openstreetmap", payload["city_attempted_providers"])
        self.assertNotIn("bad-amap-key", json.dumps(payload, ensure_ascii=False))

    def test_start_scripts_autoload_local_deepseek_config_files(self):
        service_dir = Path(__file__).resolve().parents[1]
        bat = (service_dir / "start_p17_laptop_server.bat").read_text(encoding="utf-8")
        sh = (service_dir / "run_p17_laptop_server.sh").read_text(encoding="utf-8")

        self.assertIn("p17_local_config.cmd", bat)
        self.assertIn('call "%P17_LOCAL_CONFIG_FILE%"', bat)
        self.assertIn("P17_AI_ADVICE_ENABLED", bat)
        self.assertIn("DEEPSEEK_API_KEY", bat)

        self.assertIn("p17_local_config.sh", sh)
        self.assertIn('source "$P17_LOCAL_CONFIG_FILE"', sh)
        self.assertIn("P17_AI_ADVICE_ENABLED", sh)
        self.assertIn("DEEPSEEK_API_KEY", sh)

        cmd_example = service_dir / "p17_local_config.example.cmd"
        sh_example = service_dir / "p17_local_config.example.sh"
        self.assertTrue(cmd_example.is_file())
        self.assertTrue(sh_example.is_file())
        self.assertNotIn("sk-", cmd_example.read_text(encoding="utf-8"))
        self.assertNotIn("sk-", sh_example.read_text(encoding="utf-8"))

    def test_complete_preserves_selected_product_and_batch_metadata(self):
        from datetime import datetime
        recent_harvest = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        status, _, added = self.fixture.json_request(
            "POST",
            "/api/batches",
            {
                "batch_id": "D20260518",
                "product_tag_id": "fuping_persimmon_d",
                "quantity": 10,
                "harvest_time": recent_harvest,
            },
        )
        self.assertEqual(status, 200)
        self.assertTrue(added["ok"])

        record_id = self.upload_record_with_bytes()
        status, _, _ = self.fixture.request(
            "POST",
            "/api/complete",
            json.dumps(
                {
                    "record_id": record_id,
                    "kind": "persimmon",
                    "product_tag_id": "fuping_persimmon_d",
                    "batch_id": "D20260518",
                    "product_confirmed": True,
                    "product_confirmed_by": "operator",
                }
            ).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
        self.assertEqual(status, 200)

        _, _, records = self.fixture.json_request("GET", "/api/records")
        record = records["records"][0]
        self.assertEqual(record["product_tag_id"], "fuping_persimmon_d")
        self.assertEqual(record["product"]["origin"], "陕西富平")
        self.assertEqual(record["product"]["batch_id"], "D20260518")
        self.assertEqual(record["batch_id"], "D20260518")

    def test_upload_harvest_time_is_preserved_and_complete_sets_package_time_to_now(self):
        previous_now_iso = server_module.now_iso
        server_module.now_iso = lambda: "2026-05-19T12:34:56"
        try:
            body, content_type = multipart_body(
                [
                    ("file", "front.jpg", "image/jpeg", b"front-image-bytes"),
                    ("file", "back.jpg", "image/jpeg", b"back-image-bytes"),
                ],
                {"kind": "apple", "harvest_time": "2026-05-19 07:15:00"},
            )
            status, _, upload_raw = self.fixture.request(
                "POST", "/api/upload", body, {"Content-Type": content_type}
            )
            self.assertEqual(status, 200)
            record_id = json.loads(upload_raw.decode("utf-8"))["record_id"]

            status, _, _ = self.fixture.request(
                "POST",
                "/api/complete",
                json.dumps(
                    {
                        "record_id": record_id,
                        "kind": "apple",
                        "product_tag_id": "fuji_apple_yantai_a",
                        "product_confirmed": True,
                    }
                ).encode("utf-8"),
                {"Content-Type": "application/json"},
            )
            self.assertEqual(status, 200)
        finally:
            server_module.now_iso = previous_now_iso

        status, _, records = self.fixture.json_request("GET", "/api/records")
        self.assertEqual(status, 200)
        record = records["records"][0]
        self.assertEqual(record["harvest_time"], "2026-05-19 07:15:00")
        self.assertEqual(record["package_time"], "2026-05-19T12:34:56")
        self.assertEqual(record["complete_time"], "2026-05-19T12:34:56")
        self.assertNotEqual(record["package_time"], record["product"]["package_time"])

    def test_public_view_shows_harvest_elapsed_time_separate_from_transport_duration(self):
        record_id = "R-HARVEST-TIME"
        store = self.fixture.httpd.store
        store.append_event(
            {
                "id": record_id,
                "kind": "apple",
                "upload_time": "2026-05-19T09:00:00",
                "harvest_time": "2026-05-19 07:15:00",
                "photos": [],
                "source": "upload",
            }
        )
        store.append_event(
            {
                "id": record_id,
                "kind": "apple",
                "complete_time": "2026-05-19T10:45:00",
                "package_time": "2026-05-19T10:45:00",
                "qr_file": "",
                "qr_payload": f"https://trace.example.test/view/{record_id}",
                "public_url": f"https://trace.example.test/view/{record_id}",
                "product_tag_id": "fuji_apple_yantai_a",
                "product_confirmed": True,
                "source": "complete",
            }
        )

        previous_now_iso = server_module.now_iso
        server_module.now_iso = lambda: "2026-05-19T13:15:00"
        try:
            status, _, html = self.fixture.request("GET", f"/view/{record_id}")
        finally:
            server_module.now_iso = previous_now_iso

        self.assertEqual(status, 200)
        page = html.decode("utf-8")
        self.assertIn("采收时间", page)
        self.assertIn("2026-05-19 07:15:00", page)
        core_grid = page.split('<div class="core-grid">', 1)[1].split(
            '<section class="tip-panel"', 1
        )[0]
        trace_details = page.split('<details class="trace-details">', 1)[1]
        self.assertNotIn("打包时间", core_grid)
        self.assertNotIn("采后时长", core_grid)
        self.assertNotIn("运输时间", core_grid)
        self.assertIn("打包时间", page)
        self.assertIn("2026-05-19T10:45:00", page)
        self.assertIn("采后时长", page)
        self.assertIn("约 6 小时", page)
        self.assertIn("运输时间 / 运输时长", page)
        self.assertIn("约 2 小时 30 分钟", page)
        self.assertIn("打包时间", trace_details)
        self.assertIn("采后时长", trace_details)
        self.assertIn("运输时间 / 运输时长", trace_details)

    def test_public_view_leads_with_product_freshness_and_storage_answers(self):
        record_id = self.upload_and_complete_product_record()

        status, _, html = self.fixture.request("GET", f"/view/{record_id}")
        self.assertEqual(status, 200)
        page = html.decode("utf-8")

        self.assertIn('class="quick-answer"', page)
        self.assertIn("先看这三件事", page)
        self.assertIn("这是什么产品", page)
        self.assertIn("新鲜程度", page)
        self.assertIn("怎么保存", page)
        quick_answer = page.split('<section class="quick-answer"', 1)[1].split("</section>", 1)[0]
        self.assertNotIn("<em>", quick_answer)
        self.assertNotIn("采后", quick_answer)
        self.assertNotIn("运输", quick_answer)
        self.assertNotIn("0-4", quick_answer)
        self.assertIn("先检查是否变质", quick_answer)
        self.assertIn("冷藏", page)

    def test_public_view_uses_simplified_copy_and_structured_consumer_tips(self):
        record_id = self.upload_and_complete_product_record()
        self.fixture.json_request(
            "POST",
            f"/api/records/{record_id}/consumer-context",
            {
                "scan_time": "2026-05-19T13:30:00",
                "city": "西安市",
                "temperature_c": 21,
                "humidity_percent": 69,
            },
        )
        self.fixture.json_request("POST", f"/api/records/{record_id}/ai-advice", {})

        status, _, html = self.fixture.request("GET", f"/view/{record_id}")
        self.assertEqual(status, 200)
        page = html.decode("utf-8")

        self.assertIn('<h2 class="section-title">扫码结果</h2>', page)
        self.assertIn('<h2 class="section-title">食用建议</h2>', page)
        self.assertIn('id="storage-advice-list"', page)
        self.assertIn('id="risk-notes-list"', page)
        self.assertNotIn('id="advice-list"', page)
        self.assertNotIn('id="consumer-tip-sections"', page)
        self.assertNotIn('data-tip-title="先看产品"', page)
        self.assertNotIn('data-tip-title="看时间"', page)
        self.assertNotIn('data-tip-title="保存方式"', page)
        self.assertIn("冷藏可保存约", page)
        self.assertIn("补充环境", page)
        tip_panel = page.split('<section class="tip-panel"', 1)[1].split("</section>", 1)[0]
        self.assertNotIn("烟台红富士苹果 A 批次", tip_panel)
        self.assertNotIn("采后时长", tip_panel)
        self.assertNotIn("运输时间", tip_panel)
        self.assertNotIn("温度 21", tip_panel)
        self.assertNotIn("湿度 69", tip_panel)
        self.assertNotIn("产品核心信息", page)
        self.assertNotIn("友情提示", page)
        self.assertNotIn("食用与储藏建议", page)
        self.assertNotIn("食用完毕", page)
        self.assertNotIn("保质期", page)

    def test_public_view_is_consumer_first_and_hides_technical_fields_by_default(self):
        record_id = self.upload_and_complete_product_record()
        status, _, html = self.fixture.request("GET", f"/view/{record_id}")
        self.assertEqual(status, 200)
        page = html.decode("utf-8")

        self.assertIn('class="consumer-hero"', page)
        self.assertIn("扫码结果", page)
        self.assertIn("食用建议", page)
        self.assertIn("采收时间", page)
        self.assertIn("打包时间", page)
        self.assertIn("运输时间", page)
        self.assertIn("<details", page)
        self.assertIn("追溯详情", page)
        hero = page.split('<section class="consumer-hero"', 1)[1].split("</section>", 1)[0]
        core_grid = page.split('<div class="core-grid">', 1)[1].split(
            '<section class="tip-panel"', 1
        )[0]
        self.assertNotIn("公网地址", hero)
        self.assertNotIn("记录编号", hero)
        self.assertNotIn("front.jpg", hero)
        self.assertNotIn("打包时间", core_grid)
        self.assertNotIn("采后时长", core_grid)
        self.assertNotIn("运输时间", core_grid)

    def test_public_view_labels_uploaded_photos_as_package_layers(self):
        body, content_type = multipart_body(
            [
                ("file", "20260520_134703_layer_01.jpg", "image/jpeg", b"layer-1"),
                ("file", "20260520_134706_layer_02.jpg", "image/jpeg", b"layer-2"),
                ("file", "20260520_134708_layer_03.jpg", "image/jpeg", b"layer-3"),
            ],
            {"kind": "apple"},
        )
        status, _, data = self.fixture.request(
            "POST", "/api/upload", body, {"Content-Type": content_type}
        )
        self.assertEqual(status, 200)
        record_id = json.loads(data.decode("utf-8"))["record_id"]

        self.fixture.request(
            "POST",
            "/api/complete",
            json.dumps({"record_id": record_id, "kind": "apple"}).encode("utf-8"),
            {"Content-Type": "application/json"},
        )

        status, _, html = self.fixture.request("GET", f"/view/{record_id}")
        self.assertEqual(status, 200)
        page = html.decode("utf-8")
        self.assertIn("<strong>第一层</strong>", page)
        self.assertIn("<strong>第二层</strong>", page)
        self.assertIn("<strong>第三层</strong>", page)
        hero = page.split('<section class="consumer-hero"', 1)[1].split("</section>", 1)[0]
        self.assertNotIn("正面", hero)
        self.assertNotIn("反面", hero)

    def test_trace_debug_page_shows_event_timeline_and_field_checks(self):
        record_id = self.upload_and_complete_product_record()
        self.fixture.json_request(
            "POST",
            f"/api/records/{record_id}/consumer-context",
            {
                "scan_time": "2026-05-19T13:30:00",
                "city": "西安市",
                "temperature_c": 21,
                "humidity_percent": 69,
            },
        )
        self.fixture.json_request("POST", f"/api/records/{record_id}/ai-advice", {})

        status, headers, html = self.fixture.request("GET", f"/debug/records/{record_id}")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["Content-Type"])
        page = html.decode("utf-8")

        self.assertIn("追溯调试台", page)
        self.assertIn(record_id, page)
        self.assertIn("事件时间线", page)
        self.assertIn("upload", page)
        self.assertIn("product_confirmation", page)
        self.assertIn("complete", page)
        self.assertIn("consumer_context", page)
        self.assertIn("ai_advice", page)
        self.assertIn("最终合成记录", page)
        self.assertIn("字段检查", page)
        self.assertIn("harvest_time", page)
        self.assertIn("package_time", page)
        self.assertIn("PASS", page)

    def test_demo_health_endpoint_reports_latest_record_readiness(self):
        record_id = self.upload_and_complete_product_record()
        self.fixture.json_request(
            "POST",
            f"/api/records/{record_id}/consumer-context",
            {
                "scan_time": "2026-05-19T13:30:00",
                "city": "西安市",
                "temperature_c": 21,
                "humidity_percent": 69,
            },
        )
        self.fixture.json_request("POST", f"/api/records/{record_id}/ai-advice", {})

        status, _, payload = self.fixture.json_request(
            "GET", f"/api/demo-health?record_id={record_id}"
        )
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["record_id"], record_id)
        self.assertEqual(payload["public_view_url"], f"https://trace.example.test/view/{record_id}")
        self.assertIn("checks", payload)
        checks = {item["name"]: item for item in payload["checks"]}
        self.assertTrue(checks["record_exists"]["ok"])
        self.assertTrue(checks["public_base_url"]["ok"])
        self.assertTrue(checks["harvest_time"]["ok"])
        self.assertTrue(checks["package_time"]["ok"])
        self.assertTrue(checks["advice_has_incremental_consumer_tip"]["ok"])
        self.assertTrue(checks["advice_avoids_repeated_harvest_elapsed"]["ok"])
        self.assertTrue(checks["advice_avoids_repeated_transport_time"]["ok"])

    def test_demo_operational_scripts_are_available(self):
        root = Path(__file__).resolve().parents[2]
        service_dir = Path(__file__).resolve().parents[1]
        health_script = service_dir / "check_p17_demo_health.sh"
        deploy_script = root / "deploy_demo.sh"

        self.assertTrue(health_script.is_file())
        self.assertTrue(os.access(health_script, os.X_OK))
        self.assertTrue(deploy_script.is_file())
        self.assertTrue(os.access(deploy_script, os.X_OK))

        health = health_script.read_text(encoding="utf-8")
        deploy = deploy_script.read_text(encoding="utf-8")
        self.assertIn("/api/demo-health", health)
        self.assertIn("P17_BASE_URL", health)
        self.assertIn("BOARD_TARGET", deploy)
        self.assertIn("P17_BASE_URL", deploy)
        self.assertIn("cold_start_check.sh", deploy)
        self.assertIn("run_p17_laptop_server.sh", deploy)
        self.assertIn("--apply", deploy)

    def test_existing_qt_compatibility_endpoints_return_expected_shapes(self):
        body, content_type = multipart_body(
            [
                ("file", "front.jpg", "image/jpeg", b"front-image-bytes"),
                ("file", "back.jpg", "image/jpeg", b"back-image-bytes"),
            ]
        )
        status, _, data = self.fixture.request(
            "POST", "/upload", body, {"Content-Type": content_type}
        )
        upload = json.loads(data.decode("utf-8"))
        self.assertEqual(status, 200)
        self.assertTrue(upload["ok"])

        status, headers, qr_png = self.fixture.request(
            "POST",
            "/complete",
            json.dumps({"kind": "orange"}).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
        self.assertEqual(status, 200)
        self.assertIn("image/png", headers["Content-Type"])
        self.assertTrue(qr_png.startswith(PNG_SIGNATURE))

        query = urlencode({"kind": "orange", "limit": "50"})
        status, _, records = self.fixture.json_request("GET", f"/records?{query}")
        self.assertEqual(status, 200)
        self.assertTrue(records["ok"])
        self.assertEqual(records["records"][0]["kind"], "orange")
        self.assertTrue(records["records"][0]["upload_time"])
        self.assertTrue(records["records"][0]["qr_file"])

        record_id = records["records"][0]["id"]
        status, _, html = self.fixture.request("GET", f"/view?id={record_id}")
        self.assertEqual(status, 200)
        self.assertIn(record_id, html.decode("utf-8"))

    def test_public_view_inlines_images_for_mobile_webview_compatibility(self):
        body, content_type = multipart_body(
            [
                ("file", "front.jpg", "image/jpeg", b"front-image-bytes"),
                ("file", "back.jpg", "image/jpeg", b"back-image-bytes"),
            ],
            {"kind": "apple"},
        )
        status, _, data = self.fixture.request(
            "POST", "/api/upload", body, {"Content-Type": content_type}
        )
        self.assertEqual(status, 200)
        record_id = json.loads(data.decode("utf-8"))["record_id"]

        self.fixture.request(
            "POST",
            "/api/complete",
            json.dumps({"record_id": record_id, "kind": "apple"}).encode("utf-8"),
            {"Content-Type": "application/json"},
        )

        status, _, html = self.fixture.request("GET", f"/view/{record_id}")
        self.assertEqual(status, 200)
        page = html.decode("utf-8")
        self.assertIn(
            'src="data:image/jpeg;base64,%s"'
            % b64encode(b"front-image-bytes").decode("ascii"),
            page,
        )
        self.assertIn(
            'src="data:image/jpeg;base64,%s"'
            % b64encode(b"back-image-bytes").decode("ascii"),
            page,
        )
        self.assertIn('class="qr" src="data:image/png;base64,', page)
        self.assertNotIn('src="/uploads/', page)
        self.assertNotIn('src="/generated/', page)

    def test_reset_clears_current_task_but_preserves_completed_history(self):
        body, content_type = multipart_body(
            [("file", "front.jpg", "image/jpeg", b"front-image-bytes")]
        )
        _, _, data = self.fixture.request(
            "POST", "/upload", body, {"Content-Type": content_type}
        )
        record_id = json.loads(data.decode("utf-8"))["record_id"]
        self.fixture.request(
            "POST",
            "/complete",
            json.dumps({"record_id": record_id, "kind": "tomato"}).encode("utf-8"),
            {"Content-Type": "application/json"},
        )

        status, _, reset = self.fixture.json_request("POST", "/api/reset", {})
        self.assertEqual(status, 200)
        self.assertTrue(reset["ok"])

        status, _, records = self.fixture.json_request("GET", "/api/records")
        self.assertEqual(status, 200)
        self.assertEqual(records["records"][0]["id"], record_id)

        with self.assertRaises(HTTPError) as raised:
            self.fixture.request(
                "POST",
                "/api/complete",
                json.dumps({"kind": "missing-current"}).encode("utf-8"),
                {"Content-Type": "application/json"},
            )
        self.assertEqual(raised.exception.code, 400)

    def test_product_catalog_endpoints_return_current_demo_set(self):
        status, _, products = self.fixture.json_request("GET", "/api/products")
        self.assertEqual(status, 200)
        self.assertTrue(products["ok"])
        self.assertGreaterEqual(len(products["products"]), 3)
        self.assertTrue(
            all(product.get("status") == "active" for product in products["products"])
        )
        self.assertTrue(
            all("record_count" in product for product in products["products"])
        )

        status, _, current = self.fixture.json_request("GET", "/api/product-sets/current")
        self.assertEqual(status, 200)
        self.assertTrue(current["ok"])
        self.assertEqual(
            current["active_product_set"]["default_product_tag_id"],
            "fuji_apple_yantai_a",
        )

    def test_products_endpoint_counts_records_without_materializing_full_history(self):
        first = self.upload_and_complete_product_record()
        second = self.upload_and_complete_product_record()
        self.assertNotEqual(first, second)

        store = self.fixture.httpd.store
        original_records = store.records

        def guarded_records(kind="", limit=50):
            if int(limit) > 500:
                raise AssertionError("product counts should not request full record payloads")
            return original_records(kind, limit)

        store.records = guarded_records
        try:
            status, _, products = self.fixture.json_request("GET", "/api/products")
        finally:
            store.records = original_records

        self.assertEqual(status, 200)
        by_id = {
            product["product_tag_id"]: product
            for product in products["products"]
        }
        self.assertEqual(by_id["fuji_apple_yantai_a"]["record_count"], 2)

    def test_product_set_update_endpoint_persists_current_demo_set(self):
        payload = {
            "active_set_id": "demo_pear_only",
            "name": "梨演示批次",
            "product_tag_ids": ["pear_zhaoxian_b"],
            "default_product_tag_id": "pear_zhaoxian_b",
        }

        status, _, updated = self.fixture.json_request(
            "POST", "/api/product-sets/current", payload
        )
        self.assertEqual(status, 200)
        self.assertTrue(updated["ok"])
        self.assertEqual(
            updated["active_product_set"]["default_product_tag_id"],
            "pear_zhaoxian_b",
        )

        status, _, current = self.fixture.json_request("GET", "/api/product-sets/current")
        self.assertEqual(status, 200)
        self.assertEqual(
            current["active_product_set"]["product_tag_ids"],
            ["pear_zhaoxian_b"],
        )
        reloaded_catalog = ProductCatalog(self.fixture.config.product_catalog_file)
        self.assertEqual(reloaded_catalog.current_set()["active_set_id"], "demo_pear_only")

    def test_product_entry_endpoint_upserts_operator_product_tag(self):
        payload = {
            "product_tag_id": "kiwi_zhouzhi_d",
            "display_name": "周至猕猴桃",
            "fruit_kind": "猕猴桃",
            "variety": "徐香",
            "origin": "陕西周至",
            "storage_profile": {
                "room_temp_hours": 24,
                "cold_storage_days": 6,
                "ideal_temperature_c": "0-4",
                "humidity_note": "硬果可常温催熟，成熟后冷藏",
            },
            "visual_profile": {
                "dominant_color": "green",
                "shape": "oval",
                "size_class": "medium",
                "kind_aliases": ["kiwi", "猕猴桃", "徐香"],
            },
            "activate": True,
            "default_for_active_set": True,
        }

        try:
            status, _, data = self.fixture.request(
                "POST",
                "/api/products",
                json.dumps(payload).encode("utf-8"),
                {"Content-Type": "application/json"},
            )
            created = json.loads(data.decode("utf-8"))
        except HTTPError as exc:
            status = exc.code
            created = {"raw": exc.read().decode("utf-8")}

        self.assertEqual(status, 200)
        self.assertTrue(created["ok"])
        self.assertTrue(created["created"])
        self.assertEqual(created["product"]["origin"], "陕西周至")
        self.assertEqual(
            created["active_product_set"]["default_product_tag_id"],
            "kiwi_zhouzhi_d",
        )

        updated_payload = dict(payload)
        updated_payload["origin"] = "陕西省周至县"
        updated_payload["storage_profile"] = dict(payload["storage_profile"])
        updated_payload["storage_profile"]["room_temp_hours"] = 30
        status, _, updated = self.fixture.json_request(
            "POST", "/api/products", updated_payload
        )

        self.assertEqual(status, 200)
        self.assertFalse(updated["created"])
        self.assertEqual(updated["product"]["origin"], "陕西省周至县")
        self.assertEqual(updated["product"]["storage_profile"]["room_temp_hours"], 30)

        status, _, products = self.fixture.json_request("GET", "/api/products")
        matches = [
            product
            for product in products["products"]
            if product["product_tag_id"] == "kiwi_zhouzhi_d"
        ]
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["origin"], "陕西省周至县")

        reloaded_catalog = ProductCatalog(self.fixture.config.product_catalog_file)
        reloaded_products = {"products": reloaded_catalog.products()}
        reloaded_matches = [
            product
            for product in reloaded_products["products"]
            if product["product_tag_id"] == "kiwi_zhouzhi_d"
        ]
        self.assertEqual(len(reloaded_matches), 1)
        self.assertNotIn("batch_id", reloaded_matches[0])
        self.assertNotIn("harvest_time", reloaded_matches[0])
        self.assertNotIn("package_time", reloaded_matches[0])

    def test_products_endpoint_includes_record_counts_by_product_tag_id(self):
        first = self.upload_and_complete_product_record()
        second = self.upload_and_complete_product_record()
        self.assertNotEqual(first, second)

        status, _, products = self.fixture.json_request("GET", "/api/products")
        self.assertEqual(status, 200)

        by_id = {
            product["product_tag_id"]: product
            for product in products["products"]
        }
        self.assertEqual(by_id["fuji_apple_yantai_a"]["record_count"], 2)
        self.assertEqual(by_id["pear_zhaoxian_b"]["record_count"], 0)

    def test_product_status_endpoint_updates_status_and_operation_log(self):
        status, _, updated = self.fixture.json_request(
            "POST", "/api/products/fuji_apple_yantai_a/status", {"status": "archived"}
        )
        self.assertEqual(status, 200)
        self.assertTrue(updated["ok"])
        self.assertEqual(updated["product"]["status"], "archived")

        status, _, products = self.fixture.json_request("GET", "/api/products")
        by_id = {
            product["product_tag_id"]: product
            for product in products["products"]
        }
        self.assertEqual(by_id["fuji_apple_yantai_a"]["status"], "archived")

        with self.assertRaises(HTTPError) as raised:
            self.fixture.json_request(
                "POST",
                "/api/products/fuji_apple_yantai_a/status",
                {"status": "shipped"},
            )
        self.assertEqual(raised.exception.code, 400)

        status, _, log = self.fixture.json_request("GET", "/api/products/log")
        self.assertEqual(status, 200)
        self.assertTrue(log["ok"])
        self.assertEqual(log["operation_log"][-1]["action"], "status_change")
        self.assertEqual(
            log["operation_log"][-1]["product_tag_id"],
            "fuji_apple_yantai_a",
        )

    def test_product_season_endpoint_marks_products_on_and_off_season(self):
        status, _, off_season = self.fixture.json_request(
            "POST",
            "/api/products/fuji_apple_yantai_a/season",
            {"seasonal": False},
        )
        self.assertEqual(status, 200)
        self.assertTrue(off_season["ok"])
        self.assertFalse(off_season["product"]["is_seasonal"])
        self.assertNotIn(
            "fuji_apple_yantai_a",
            off_season["active_product_set"]["product_tag_ids"],
        )

        status, _, on_season = self.fixture.json_request(
            "POST",
            "/api/products/fuji_apple_yantai_a/season",
            {"seasonal": True, "default_for_active_set": True},
        )
        self.assertEqual(status, 200)
        self.assertTrue(on_season["product"]["is_seasonal"])
        self.assertEqual(
            on_season["active_product_set"]["default_product_tag_id"],
            "fuji_apple_yantai_a",
        )

    def test_admin_products_page_contains_status_inventory_and_operation_log_controls(self):
        status, headers, html = self.fixture.request("GET", "/admin/products")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["Content-Type"])
        index_page = html.decode("utf-8")

        # /admin/products 落地到数据看板，含侧边栏分组导航
        self.assertIn("admin-sidebar", index_page)
        self.assertIn("数据看板", index_page)
        self.assertIn("数据源管理", index_page)
        self.assertIn("采集记录管理", index_page)
        self.assertIn("/admin/products/products", index_page)
        self.assertIn("/admin/products/records", index_page)
        self.assertIn("记录查询", index_page)
        self.assertNotIn("管理密码", index_page)
        self.assertNotIn('class="auth"', index_page)

        # 产品管理子页：状态、追溯记录、启停用控件
        _, _, products_html = self.fixture.request("GET", "/admin/products/products")
        products_page = products_html.decode("utf-8")
        self.assertIn("status-badge", products_page)
        self.assertIn("启用产品", products_page)
        self.assertIn("停用产品", products_page)
        self.assertIn("追溯记录", products_page)
        self.assertIn("record_count", products_page)
        self.assertIn("changeStatus", products_page)
        self.assertNotIn("标记出库", products_page)
        self.assertNotIn("总出库份数", products_page)
        self.assertNotIn('value="shipped"', products_page)
        self.assertNotIn('id="f-batch"', products_page)
        self.assertNotIn('id="f-harvest"', products_page)
        self.assertNotIn('id="f-package"', products_page)

        # 操作日志子页
        _, _, log_html = self.fixture.request("GET", "/admin/products/log")
        log_page = log_html.decode("utf-8")
        self.assertIn("/api/products/log", log_page)
        self.assertIn("操作日志", log_page)
        self.assertIn("operation-log", log_page)

    def test_admin_records_page_contains_record_query_table_and_modal(self):
        # 采集记录查询页（只读）：表格 + 筛选 + 详情弹窗，无写操作控件
        _, _, html = self.fixture.request("GET", "/admin/products/records")
        page = html.decode("utf-8")
        self.assertIn("采集记录查询", page)
        self.assertIn("record-table", page)
        self.assertIn("record-modal", page)
        self.assertIn("loadRecordsPage", page)
        self.assertIn("openRecordDetail", page)
        self.assertIn("/api/admin/records", page)
        self.assertIn("记录阶段", page)
        self.assertIn('id="rec-filter-stage"', page)
        self.assertIn('<option value="uploaded">已上传</option>', page)
        self.assertIn('<option value="generated">已生成</option>', page)
        self.assertIn('<option value="scanned">已扫码</option>', page)
        self.assertIn("recStageBadge", page)
        self.assertIn('params.set("stage",stage)', page)
        self.assertIn('modalItem("记录阶段",recStageLabel(rec))', page)
        self.assertIn('modalItem("产品确认状态",conf)', page)
        self.assertNotIn('id="rec-filter-confirmed"', page)
        self.assertNotIn("recConfirmBadge", page)
        # 只读：不应出现编辑/删除/写接口
        self.assertNotIn("deleteRecord", page)
        self.assertNotIn("editRecord", page)

    def test_admin_pages_use_safe_json_fetch_for_html_error_responses(self):
        admin_paths = [
            "/admin/products/dashboard",
            "/admin/products/products",
            "/admin/products/batches",
            "/admin/products/log",
            "/admin/products/records",
        ]
        for path in admin_paths:
            with self.subTest(path=path):
                status, headers, html = self.fixture.request("GET", path)
                self.assertEqual(status, 200)
                self.assertIn("text/html", headers["Content-Type"])
                page = html.decode("utf-8")
                self.assertIn("function fetchJson(url,options)", page)
                self.assertIn("服务返回了非 JSON 响应", page)
                self.assertNotIn(".then(r=>r.json())", page)

    def test_admin_pages_retry_transient_gateway_errors_and_show_failed_url(self):
        _, _, html = self.fixture.request("GET", "/admin/products/batches")
        page = html.decode("utf-8")
        self.assertIn("function fetchJsonWithRetry(url,options,attempt)", page)
        self.assertIn("isTransientApiError", page)
        self.assertIn("attempt>=2", page)
        self.assertIn("setTimeout", page)
        self.assertIn("url:url", page)
        self.assertIn("apiErrorMessage(e)", page)

    def test_unknown_api_paths_return_json_not_html(self):
        with self.assertRaises(HTTPError) as raised:
            self.fixture.request("GET", "/api/does-not-exist")
        self.assertEqual(raised.exception.code, 404)
        self.assertIn("application/json", raised.exception.headers["Content-Type"])
        payload = json.loads(raised.exception.read().decode("utf-8"))
        self.assertEqual(payload, {"ok": False, "error": "not found"})


    def test_admin_products_requires_separate_login_page_when_password_configured(self):
        fixture = ServerFixture(admin_password="secret")
        try:
            status, headers, _ = fixture.request_no_redirect("GET", "/admin/products")
            self.assertEqual(status, 302)
            self.assertEqual(headers["Location"], "/admin/products/login")

            status, headers, body = fixture.request("GET", "/admin/products/login")
            self.assertEqual(status, 200)
            self.assertIn("text/html", headers["Content-Type"])
            login_page = body.decode("utf-8")
            self.assertIn("warehouse-login", login_page)
            self.assertIn("进入产品仓库管理系统", login_page)
            self.assertIn("/admin/products/login", login_page)
            self.assertNotIn("batch-list", login_page)

            bad_body = json.dumps({"password": "wrong"}).encode("utf-8")
            with self.assertRaises(HTTPError) as raised:
                fixture.request(
                    "POST",
                    "/admin/products/login",
                    bad_body,
                    {"Content-Type": "application/json"},
                )
            self.assertEqual(raised.exception.code, 401)

            good_body = json.dumps({"password": "secret"}).encode("utf-8")
            status, headers, body = fixture.request(
                "POST",
                "/admin/products/login",
                good_body,
                {"Content-Type": "application/json"},
            )
            self.assertEqual(status, 200)
            self.assertTrue(json.loads(body.decode("utf-8"))["ok"])
            cookie = headers["Set-Cookie"]
            self.assertIn("warehouse_admin=", cookie)

            status, headers, body = fixture.request(
                "GET",
                "/admin/products",
                headers={"Cookie": cookie.split(";", 1)[0]},
            )
            self.assertEqual(status, 200)
            page = body.decode("utf-8")
            self.assertIn("产品仓库管理", page)
            self.assertIn("/admin/products/batches", page)
            self.assertNotIn("warehouse-login", page)
            self.assertNotIn("管理密码", page)

            # 登录后可访问批次管理子页
            status, _, batch_body = fixture.request(
                "GET",
                "/admin/products/batches",
                headers={"Cookie": cookie.split(";", 1)[0]},
            )
            self.assertEqual(status, 200)
            self.assertIn("batch-list", batch_body.decode("utf-8"))
        finally:
            fixture.close()

    def test_admin_login_cookie_is_session_only_and_expires_server_side(self):
        fixture = ServerFixture(admin_password="secret")
        original_time = server_module.time.time
        admin_session_seconds = 12 * 60 * 60
        try:
            server_module.time.time = lambda: 1000.0
            good_body = json.dumps({"password": "secret"}).encode("utf-8")
            status, headers, body = fixture.request(
                "POST",
                "/admin/products/login",
                good_body,
                {"Content-Type": "application/json"},
            )
            self.assertEqual(status, 200)
            self.assertTrue(json.loads(body.decode("utf-8"))["ok"])
            cookie = headers["Set-Cookie"]
            self.assertIn("warehouse_admin=", cookie)
            self.assertNotIn("Max-Age=", cookie)
            self.assertNotIn("Expires=", cookie)
            cookie_header = cookie.split(";", 1)[0]

            server_module.time.time = lambda: 1000.0 + admin_session_seconds - 1
            status, _, body = fixture.request(
                "GET",
                "/admin/products",
                headers={"Cookie": cookie_header},
            )
            self.assertEqual(status, 200)
            self.assertIn("产品仓库管理", body.decode("utf-8"))

            server_module.time.time = lambda: 1000.0 + admin_session_seconds + 1
            status, headers, _ = fixture.request_no_redirect(
                "GET",
                "/admin/products",
                headers={"Cookie": cookie_header},
            )
            self.assertEqual(status, 302)
            self.assertEqual(headers["Location"], "/admin/products/login")

            with self.assertRaises(HTTPError) as raised:
                fixture.request(
                    "POST",
                    "/api/products/fuji_apple_yantai_a/season",
                    json.dumps({"seasonal": False}).encode("utf-8"),
                    {"Content-Type": "application/json", "Cookie": cookie_header},
                )
            self.assertEqual(raised.exception.code, 401)
        finally:
            server_module.time.time = original_time
            fixture.close()

    def test_admin_page_does_not_store_or_send_admin_password(self):
        fixture = ServerFixture(admin_password="secret")
        try:
            good_body = json.dumps({"password": "secret"}).encode("utf-8")
            status, headers, _ = fixture.request(
                "POST",
                "/admin/products/login",
                good_body,
                {"Content-Type": "application/json"},
            )
            self.assertEqual(status, 200)
            cookie = headers["Set-Cookie"].split(";", 1)[0]

            status, _, body = fixture.request(
                "GET",
                "/admin/products",
                headers={"Cookie": cookie},
            )
            self.assertEqual(status, 200)
            page = body.decode("utf-8")
            self.assertIn("warehouse_admin_tab", page)
            self.assertIn("/admin/products/logout", page)
            self.assertNotIn("admin_pw", page)
            self.assertNotIn("localStorage", page)
            self.assertNotIn("X-Admin-Password", page)
        finally:
            fixture.close()

    def test_admin_logout_clears_cookie_and_requires_login_again(self):
        fixture = ServerFixture(admin_password="secret")
        try:
            good_body = json.dumps({"password": "secret"}).encode("utf-8")
            status, headers, _ = fixture.request(
                "POST",
                "/admin/products/login",
                good_body,
                {"Content-Type": "application/json"},
            )
            self.assertEqual(status, 200)
            cookie = headers["Set-Cookie"].split(";", 1)[0]

            status, headers, body = fixture.request(
                "POST",
                "/admin/products/logout",
                b"",
                {"Cookie": cookie},
            )
            self.assertEqual(status, 200)
            self.assertTrue(json.loads(body.decode("utf-8"))["ok"])
            cleared = headers["Set-Cookie"]
            self.assertIn("warehouse_admin=", cleared)
            self.assertIn("Max-Age=0", cleared)

            status, headers, _ = fixture.request_no_redirect(
                "GET",
                "/admin/products",
                headers={"Cookie": cookie},
            )
            self.assertEqual(status, 302)
            self.assertEqual(headers["Location"], "/admin/products/login")
        finally:
            fixture.close()

    def test_admin_password_header_does_not_bypass_login_session(self):
        fixture = ServerFixture(admin_password="secret")
        try:
            with self.assertRaises(HTTPError) as raised:
                fixture.request(
                    "POST",
                    "/api/products/fuji_apple_yantai_a/season",
                    json.dumps({"seasonal": False}).encode("utf-8"),
                    {
                        "Content-Type": "application/json",
                        "X-Admin-Password": "secret",
                    },
                )
            self.assertEqual(raised.exception.code, 401)
        finally:
            fixture.close()

    def test_batch_next_id_api_suggests_sequential_ids(self):
        from datetime import datetime
        pid = "fuji_apple_yantai_a"
        day = datetime.now().strftime("%Y-%m-%d")
        compact = day.replace("-", "")
        status, _, data = self.fixture.json_request(
            "GET", f"/api/batches/next-id?product_tag_id={pid}"
        )
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["suggested_batch_id"], f"{compact}-01")
        # 创建该批次后，下一个建议应递增
        self.fixture.json_request("POST", "/api/batches", {
            "batch_id": f"{compact}-01",
            "product_tag_id": pid,
            "quantity": 10,
            "harvest_time": day + " 08:00:00",
        })
        status, _, data2 = self.fixture.json_request(
            "GET", f"/api/batches/next-id?product_tag_id={pid}"
        )
        self.assertEqual(data2["suggested_batch_id"], f"{compact}-02")

    def test_batch_next_id_requires_product_tag_id(self):
        with self.assertRaises(HTTPError) as raised:
            self.fixture.json_request("GET", "/api/batches/next-id")
        self.assertEqual(raised.exception.code, 400)

    def test_create_product_with_blank_id_auto_generates(self):
        status, _, data = self.fixture.json_request("POST", "/api/products", {
            "display_name": "自动ID梨",
            "fruit_kind": "梨",
            "variety": "香梨",
            "origin": "新疆",
            "activate": True,
        })
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        # 拉产品列表确认生成了 prod_ 前缀的 ID
        _, _, plist = self.fixture.json_request("GET", "/api/products")
        ids = [p["product_tag_id"] for p in plist["products"]]
        self.assertTrue(any(i.startswith("prod_") for i in ids))

    def test_bulk_product_archive_and_activate(self):
        pid = "fuji_apple_yantai_a"
        status, _, data = self.fixture.json_request("POST", "/api/products/bulk-action", {
            "action": "archive", "ids": [pid],
        })
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["updated"], 1)
        _, _, plist = self.fixture.json_request("GET", "/api/products")
        p = next(x for x in plist["products"] if x["product_tag_id"] == pid)
        self.assertEqual(p["status"], "archived")
        # activate it back
        status, _, data2 = self.fixture.json_request("POST", "/api/products/bulk-action", {
            "action": "activate", "ids": [pid],
        })
        self.assertTrue(data2["ok"])
        _, _, plist2 = self.fixture.json_request("GET", "/api/products")
        p2 = next(x for x in plist2["products"] if x["product_tag_id"] == pid)
        self.assertEqual(p2["status"], "active")

    def test_bulk_product_delete(self):
        self.fixture.json_request("POST", "/api/products", {
            "product_tag_id": "bulk_del_1", "display_name": "D1",
            "fruit_kind": "苹果", "variety": "a", "origin": "b", "activate": True,
        })
        self.fixture.json_request("POST", "/api/products", {
            "product_tag_id": "bulk_del_2", "display_name": "D2",
            "fruit_kind": "苹果", "variety": "a", "origin": "b", "activate": True,
        })
        status, _, data = self.fixture.json_request("POST", "/api/products/bulk-action", {
            "action": "delete", "ids": ["bulk_del_1", "bulk_del_2"],
        })
        self.assertEqual(status, 200)
        self.assertEqual(data["updated"], 2)
        _, _, plist = self.fixture.json_request("GET", "/api/products")
        ids = [p["product_tag_id"] for p in plist["products"]]
        self.assertNotIn("bulk_del_1", ids)
        self.assertNotIn("bulk_del_2", ids)

    def test_bulk_product_invalid_action_returns_400(self):
        with self.assertRaises(HTTPError) as ctx:
            self.fixture.json_request("POST", "/api/products/bulk-action", {
                "action": "nope", "ids": ["x"],
            })
        self.assertEqual(ctx.exception.code, 400)

    def test_bulk_batch_out_of_stock(self):
        from datetime import datetime
        recent = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.fixture.json_request("POST", "/api/batches", {
            "batch_id": "BULK_B1", "product_tag_id": "fuji_apple_yantai_a",
            "quantity": 20, "harvest_time": recent,
        })
        status, _, data = self.fixture.json_request("POST", "/api/batches/bulk-action", {
            "action": "out_of_stock", "ids": ["BULK_B1"],
        })
        self.assertEqual(status, 200)
        self.assertEqual(data["updated"], 1)
        _, _, blist = self.fixture.json_request("GET", "/api/batches?search=BULK_B1")
        b = blist["batches"][0]
        self.assertEqual(b["status"], "out_of_stock")

    def test_bulk_batch_delete(self):
        from datetime import datetime
        recent = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.fixture.json_request("POST", "/api/batches", {
            "batch_id": "BULK_DEL_B", "product_tag_id": "fuji_apple_yantai_a",
            "quantity": 5, "harvest_time": recent,
        })
        status, _, data = self.fixture.json_request("POST", "/api/batches/bulk-action", {
            "action": "delete", "ids": ["BULK_DEL_B"],
        })
        self.assertEqual(status, 200)
        self.assertEqual(data["updated"], 1)
        _, _, blist = self.fixture.json_request("GET", "/api/batches?search=BULK_DEL_B")
        self.assertEqual(len(blist["batches"]), 0)

    def test_batch_api_crud_returns_expiry_fields_and_logs_operations(self):
        from datetime import datetime
        recent = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        payload = {
            "batch_id": "A20260524",
            "product_tag_id": "fuji_apple_yantai_a",
            "quantity": 50,
            "harvest_time": recent,
            "note": "第一车到货",
        }

        status, _, added = self.fixture.json_request("POST", "/api/batches", payload)
        self.assertEqual(status, 200)
        self.assertTrue(added["ok"])
        self.assertEqual(added["batch"]["batch_id"], "A20260524")
        self.assertEqual(added["batch"]["status"], "in_stock")
        self.assertTrue(added["batch"]["inbound_time"])

        status, _, batches = self.fixture.json_request("GET", "/api/batches")
        self.assertEqual(status, 200)
        self.assertTrue(batches["ok"])
        self.assertEqual(len(batches["batches"]), 1)
        batch = batches["batches"][0]
        self.assertEqual(batch["batch_id"], "A20260524")
        self.assertIn("expiry_time", batch)
        self.assertIn("hours_remaining", batch)
        self.assertFalse(batch["is_expired"])

        status, _, updated = self.fixture.json_request(
            "POST",
            "/api/batches/A20260524/status",
            {"status": "out_of_stock"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(updated["batch"]["status"], "out_of_stock")

        status, _, removed = self.fixture.json_request(
            "POST",
            "/api/batches/A20260524/delete",
            {},
        )
        self.assertEqual(status, 200)
        self.assertTrue(removed["ok"])

        status, _, log = self.fixture.json_request("GET", "/api/products/log")
        self.assertEqual(status, 200)
        self.assertEqual(
            [entry["action"] for entry in log["operation_log"][-3:]],
            ["batch_add", "batch_update", "batch_delete"],
        )

    def test_batch_api_rejects_archived_products_and_excludes_sold_out_from_expiry_counts(self):
        status, _, archived = self.fixture.json_request(
            "POST",
            "/api/products/fuji_apple_yantai_a/status",
            {"status": "archived"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(archived["product"]["status"], "archived")

        with self.assertRaises(HTTPError) as raised:
            self.fixture.json_request(
                "POST",
                "/api/batches",
                {
                    "batch_id": "ARCHIVED20260524",
                    "product_tag_id": "fuji_apple_yantai_a",
                    "quantity": 10,
                    "harvest_time": "2026-05-24 08:00:00",
                },
            )
        self.assertEqual(raised.exception.code, 400)

        self.fixture.json_request(
            "POST",
            "/api/products/fuji_apple_yantai_a/status",
            {"status": "active"},
        )
        self.fixture.json_request(
            "POST",
            "/api/products/fuji_apple_yantai_a/season",
            {"seasonal": True},
        )
        status, _, added = self.fixture.json_request(
            "POST",
            "/api/batches",
            {
                "batch_id": "SOLDOUT20260520",
                "product_tag_id": "fuji_apple_yantai_a",
                "quantity": 10,
                "harvest_time": "2026-05-20 08:00:00",
                "inbound_time": (datetime.now() - timedelta(hours=50)).isoformat(timespec="seconds"),
            },
        )
        self.assertEqual(status, 200)
        self.assertTrue(added["batch"]["is_expired"])

        status, _, updated = self.fixture.json_request(
            "POST",
            "/api/batches/SOLDOUT20260520/status",
            {"status": "out_of_stock"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(updated["batch"]["status"], "out_of_stock")
        self.assertFalse(updated["batch"]["is_expired"])

    def test_off_season_products_are_excluded_from_batch_creation_and_board_feeds(self):
        self.fixture.json_request(
            "POST",
            "/api/product-sets/current",
            {
                "active_set_id": "pear_season",
                "name": "梨应季批次",
                "product_tag_ids": ["pear_zhaoxian_b"],
                "default_product_tag_id": "pear_zhaoxian_b",
            },
        )

        with self.assertRaises(HTTPError) as raised:
            self.fixture.json_request(
                "POST",
                "/api/batches",
                {
                    "batch_id": "APPLE_OFF_SEASON_20260525",
                    "product_tag_id": "fuji_apple_yantai_a",
                    "quantity": 10,
                    "harvest_time": "2026-05-25 08:00:00",
                },
            )
        self.assertEqual(raised.exception.code, 400)
        self.assertIn("product is not seasonal", raised.exception.read().decode("utf-8"))

        status, _, added = self.fixture.json_request(
            "POST",
            "/api/batches",
            {
                "batch_id": "PEAR_SEASON_20260525",
                "product_tag_id": "pear_zhaoxian_b",
                "quantity": 10,
                "harvest_time": "2026-05-25 08:00:00",
            },
        )
        self.assertEqual(status, 200)
        self.assertTrue(added["ok"])

        status, _, products = self.fixture.json_request("GET", "/api/products?seasonal=1")
        self.assertEqual(status, 200)
        self.assertEqual(
            [product["product_tag_id"] for product in products["products"]],
            ["pear_zhaoxian_b"],
        )
        self.assertTrue(products["products"][0]["is_seasonal"])

        status, _, batches = self.fixture.json_request("GET", "/api/batches?seasonal=1")
        self.assertEqual(status, 200)
        self.assertEqual(
            [batch["batch_id"] for batch in batches["batches"]],
            ["PEAR_SEASON_20260525"],
        )

    def test_complete_and_manual_confirmation_reject_off_season_products(self):
        status, _, added = self.fixture.json_request(
            "POST",
            "/api/batches",
            {
                "batch_id": "APPLE_SEASON_20260525",
                "product_tag_id": "fuji_apple_yantai_a",
                "quantity": 10,
                "harvest_time": "2026-05-25 08:00:00",
            },
        )
        self.assertEqual(status, 200)
        self.assertTrue(added["ok"])
        self.fixture.json_request(
            "POST",
            "/api/product-sets/current",
            {
                "active_set_id": "pear_season",
                "name": "梨应季批次",
                "product_tag_ids": ["pear_zhaoxian_b"],
                "default_product_tag_id": "pear_zhaoxian_b",
            },
        )
        record_id = self.upload_record_with_bytes()

        with self.assertRaises(HTTPError) as confirmation_error:
            self.fixture.json_request(
                "POST",
                f"/api/records/{record_id}/product-confirmation",
                {"product_tag_id": "fuji_apple_yantai_a", "confirmed_by": "manual_override"},
            )
        self.assertEqual(confirmation_error.exception.code, 400)

        with self.assertRaises(HTTPError) as complete_error:
            self.fixture.request(
                "POST",
                "/api/complete",
                json.dumps(
                    {
                        "record_id": record_id,
                        "kind": "apple",
                        "product_tag_id": "fuji_apple_yantai_a",
                        "batch_id": "APPLE_SEASON_20260525",
                        "product_confirmed": True,
                        "product_confirmed_by": "operator",
                    }
                ).encode("utf-8"),
                {"Content-Type": "application/json"},
            )
        self.assertEqual(complete_error.exception.code, 400)
        self.assertIn("product is not seasonal", complete_error.exception.read().decode("utf-8"))

    def test_batch_api_filters_by_product_harvest_date_status_and_keyword(self):
        batches = [
            {
                "batch_id": "A20260524",
                "product_tag_id": "fuji_apple_yantai_a",
                "quantity": 50,
                "harvest_time": "2026-05-24 08:00:00",
                "note": "一号冷库",
            },
            {
                "batch_id": "A20260525",
                "product_tag_id": "fuji_apple_yantai_a",
                "quantity": 30,
                "harvest_time": "2026-05-25 09:30:00",
                "note": "精品果",
            },
            {
                "batch_id": "B20260525",
                "product_tag_id": "pear_zhaoxian_b",
                "quantity": 40,
                "harvest_time": "2026-05-25 10:00:00",
                "note": "赵县二号车",
            },
        ]
        for payload in batches:
            status, _, added = self.fixture.json_request("POST", "/api/batches", payload)
            self.assertEqual(status, 200)
            self.assertTrue(added["ok"])

        self.fixture.json_request(
            "POST",
            "/api/batches/A20260524/status",
            {"status": "out_of_stock"},
        )

        query = urlencode({"product_tag_id": "fuji_apple_yantai_a"})
        status, _, filtered = self.fixture.json_request("GET", f"/api/batches?{query}")
        self.assertEqual(status, 200)
        self.assertEqual(
            [item["batch_id"] for item in filtered["batches"]],
            ["A20260524", "A20260525"],
        )

        query = urlencode({"harvest_from": "2026-05-25", "harvest_to": "2026-05-25"})
        status, _, filtered = self.fixture.json_request("GET", f"/api/batches?{query}")
        self.assertEqual(status, 200)
        self.assertEqual(
            [item["batch_id"] for item in filtered["batches"]],
            ["A20260525", "B20260525"],
        )

        query = urlencode({"status": "out_of_stock"})
        status, _, filtered = self.fixture.json_request("GET", f"/api/batches?{query}")
        self.assertEqual(status, 200)
        self.assertEqual([item["batch_id"] for item in filtered["batches"]], ["A20260524"])

        query = urlencode({"search": "赵县"})
        status, _, filtered = self.fixture.json_request("GET", f"/api/batches?{query}")
        self.assertEqual(status, 200)
        self.assertEqual([item["batch_id"] for item in filtered["batches"]], ["B20260525"])

        query = urlencode({"page": "2", "page_size": "2"})
        status, _, paged = self.fixture.json_request("GET", f"/api/batches?{query}")
        self.assertEqual(status, 200)
        self.assertEqual([item["batch_id"] for item in paged["batches"]], ["B20260525"])
        self.assertEqual(
            paged["pagination"],
            {"page": 2, "page_size": 2, "total": 3, "pages": 2},
        )

    def test_admin_products_page_contains_batch_management_and_expiry_dashboard(self):
        # 看板子页：过期统计卡片
        status, headers, html = self.fixture.request("GET", "/admin/products/dashboard")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["Content-Type"])
        dashboard_page = html.decode("utf-8")
        self.assertIn("dash-expiring", dashboard_page)
        self.assertIn("dash-expired-batches", dashboard_page)
        self.assertIn("updateDashboard", dashboard_page)
        self.assertIn("/api/batches", dashboard_page)

        # 批次管理子页：批次控件、筛选、分页
        _, _, batch_html = self.fixture.request("GET", "/admin/products/batches")
        page = batch_html.decode("utf-8")
        self.assertIn("批次管理", page)
        self.assertIn("batch-list", page)
        self.assertIn("addBatch", page)
        self.assertIn("/api/batches", page)
        self.assertIn("updateBatchStatus", page)
        self.assertIn("deleteBatch", page)
        self.assertIn("即将过期", page)
        self.assertIn("剩余保鲜时间", page)
        self.assertIn(
            'products.filter(function(p){return (p.status||"active")==="active"&&isSeasonalProduct(p);})',
            page,
        )
        self.assertIn('aria-label="批次筛选"', page)
        self.assertIn('id="batch-filter-product"', page)
        self.assertIn('id="batch-filter-harvest-from"', page)
        self.assertIn('id="batch-filter-harvest-to"', page)
        self.assertIn("batch-filter-summary", page)
        self.assertIn("applyBatchFilters", page)
        self.assertIn("batch-pagination", page)
        self.assertIn("changeBatchPage", page)
        self.assertIn("page_size", page)
        self.assertIn("initProductId", page)
        self.assertIn("采收日期", page)
        self.assertIn("batch-filter-actions", page)
        self.assertIn("batch-filter-grid button{width:100%", page)

        # 产品页：查看批次按钮跳转到批次子页（带 product_tag_id）
        _, _, products_html = self.fixture.request("GET", "/admin/products/products")
        products_page = products_html.decode("utf-8")
        self.assertIn("viewProductBatches", products_page)
        self.assertIn("查看批次", products_page)
        self.assertIn("/admin/products/batches?product_tag_id=", products_page)
        self.assertIn("应季", products_page)
        self.assertIn("过季", products_page)
        self.assertIn("标记应季", products_page)
        self.assertIn("标记过季", products_page)
        self.assertIn("body.activate=!existingProduct;", products_page)
        self.assertNotIn("不应季", products_page)
        self.assertNotIn("加入活跃", page)
        self.assertNotIn("grid-template-columns:1.3fr 1.7fr 1fr 1fr 1fr auto", page)

    def test_consumer_context_and_ai_advice_endpoints_use_template_without_key(self):
        record_id = self.upload_and_complete_product_record()
        context = {
            "scan_time": "2026-05-18T09:30:00",
            "location_source": "manual",
            "city": "上海",
            "temperature_c": 28,
            "humidity_percent": 75,
            "manual_environment": "常温偏热、室内存放",
        }

        status, _, saved = self.fixture.json_request(
            "POST", f"/api/records/{record_id}/consumer-context", context
        )
        self.assertEqual(status, 200)
        self.assertEqual(saved["consumer_context"]["city"], "上海")

        status, _, advice = self.fixture.json_request(
            "POST", f"/api/records/{record_id}/ai-advice", {}
        )
        self.assertEqual(status, 200)
        self.assertEqual(advice["ai_advice"]["generated_by"], "template_fallback")
        self.assertIn("冷藏", advice["ai_advice"]["consumer_tip"])
        self.assertNotIn("采后时长", advice["ai_advice"]["consumer_tip"])
        self.assertNotIn("运输时间", advice["ai_advice"]["consumer_tip"])
        self.assertNotIn("本次运输时长待确认", advice["ai_advice"]["consumer_tip"])
        self.assertIn("consumer_tip_sections", advice["ai_advice"])
        self.assertEqual([], advice["ai_advice"]["consumer_tip_sections"])
        self.assertTrue(advice["ai_advice"]["storage_advice"])

        status, _, fetched = self.fixture.json_request(
            "GET", f"/api/records/{record_id}/ai-advice"
        )
        self.assertEqual(status, 200)
        self.assertEqual(fetched["ai_advice"]["generated_by"], "template_fallback")

        status, _, html = self.fixture.request("GET", f"/view/{record_id}")
        self.assertEqual(status, 200)
        page = html.decode("utf-8")
        self.assertIn("基础建议", page)
        self.assertIn("template_fallback", page)
        self.assertIn("当前环境偏热", page)

    def test_status_reports_deepseek_enablement_without_secret(self):
        previous_key = os.environ.get("P17_AMAP_KEY")
        os.environ["P17_AMAP_KEY"] = "status-test-amap-key"
        self.addCleanup(
            lambda: (
                os.environ.pop("P17_AMAP_KEY", None)
                if previous_key is None
                else os.environ.__setitem__("P17_AMAP_KEY", previous_key)
            )
        )

        status, _, payload = self.fixture.json_request("GET", "/api/status")

        self.assertEqual(status, 200)
        self.assertIn("ai_advice", payload)
        ai = payload["ai_advice"]
        self.assertFalse(ai["enabled"])
        self.assertFalse(ai["api_key_configured"])
        self.assertFalse(ai["ready_for_live_check"])
        self.assertIn("P17_AI_ADVICE_ENABLED", ai["missing_env_vars"])
        self.assertIn("DEEPSEEK_API_KEY", ai["missing_env_vars"])
        self.assertNotIn("api_key", ai)
        self.assertIn("city_lookup", payload)
        self.assertTrue(payload["city_lookup"]["amap_key_configured"])
        self.assertIn("amap_web_service", payload["city_lookup"]["providers"])
        self.assertNotIn("status-test-amap-key", json.dumps(payload, ensure_ascii=False))

    def test_head_status_endpoint_supports_health_checks_without_body(self):
        status, headers, body = self.fixture.request("HEAD", "/api/status")

        self.assertEqual(status, 200)
        self.assertEqual(body, b"")
        self.assertIn("application/json", headers["Content-Type"])
        self.assertGreater(int(headers["Content-Length"]), 0)

    def test_deepseek_live_check_reports_missing_configuration_without_key(self):
        status, _, result = self.fixture.json_request(
            "POST", "/api/ai-advice/live-check", {}
        )

        self.assertEqual(status, 200)
        self.assertFalse(result["ok"])
        self.assertFalse(result["verified"])
        self.assertEqual(result["reason"], "missing_configuration")
        self.assertIn("DEEPSEEK_API_KEY", result["missing_env_vars"])

    def test_recognize_uses_current_active_products_and_records_result(self):
        record_id = self.upload_record_with_bytes(b"red apple photo bytes", b"back")

        status, _, result = self.fixture.json_request(
            "POST", "/api/recognize", {"record_id": record_id}
        )

        self.assertEqual(status, 200)
        self.assertEqual(result["suggested_product_tag_id"], "fuji_apple_yantai_a")
        self.assertIn("alternatives", result)

        status, _, records = self.fixture.json_request("GET", "/api/records")
        self.assertEqual(status, 200)
        self.assertEqual(
            records["records"][0]["recognition"]["suggested_product_tag_id"],
            "fuji_apple_yantai_a",
        )

    def test_product_confirmation_endpoint_updates_record(self):
        record_id = self.upload_record_with_bytes(b"unknown", b"back")

        status, _, payload = self.fixture.json_request(
            "POST",
            f"/api/records/{record_id}/product-confirmation",
            {"product_tag_id": "pear_zhaoxian_b", "confirmed_by": "manual_override"},
        )

        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])

        status, _, records = self.fixture.json_request("GET", "/api/records")
        self.assertEqual(status, 200)
        self.assertEqual(records["records"][0]["product_tag_id"], "pear_zhaoxian_b")
        self.assertTrue(records["records"][0]["product_confirmed"])
        self.assertEqual(records["records"][0]["product_confirmed_by"], "manual_override")
        self.assertEqual(records["records"][0]["product"]["fruit_kind"], "梨")

    def test_complete_with_batch_decrements_quantity_and_auto_sells_out(self):
        batch_payload = {
            "batch_id": "DEC01",
            "product_tag_id": "fuji_apple_yantai_a",
            "quantity": 2,
            "harvest_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        status, _, _ = self.fixture.json_request("POST", "/api/batches", batch_payload)
        self.assertEqual(status, 200)

        record_id = self.upload_record_with_bytes(b"apple1", b"apple2")
        body = json.dumps({"record_id": record_id, "product_tag_id": "fuji_apple_yantai_a", "batch_id": "DEC01"}).encode()
        status, _, _ = self.fixture.request("POST", "/complete", body, {"Content-Type": "application/json"})
        self.assertEqual(status, 200)

        status, _, batches = self.fixture.json_request("GET", "/api/batches")
        batch = [b for b in batches["batches"] if b["batch_id"] == "DEC01"][0]
        self.assertEqual(batch["quantity"], 1)
        self.assertEqual(batch["status"], "in_stock")

        record_id2 = self.upload_record_with_bytes(b"apple3", b"apple4")
        body2 = json.dumps({"record_id": record_id2, "product_tag_id": "fuji_apple_yantai_a", "batch_id": "DEC01"}).encode()
        status, _, _ = self.fixture.request("POST", "/complete", body2, {"Content-Type": "application/json"})
        self.assertEqual(status, 200)

        status, _, batches = self.fixture.json_request("GET", "/api/batches")
        batch = [b for b in batches["batches"] if b["batch_id"] == "DEC01"][0]
        self.assertEqual(batch["quantity"], 0)
        self.assertEqual(batch["status"], "out_of_stock")

        status, _, log = self.fixture.json_request("GET", "/api/products/log")
        batch_out_entries = [e for e in log["operation_log"] if e["action"] == "batch_out"]
        self.assertEqual(len(batch_out_entries), 2)


    def test_upload_only_record_visible_as_uploaded_not_hidden_by_catalog_defaults(self):
        """Bug1 regression: upload-only record must appear as 已上传 in admin API
        even when catalog provides default package_time (which should not promote
        the record_stage to generated)."""
        # Create an upload-only record (no /complete call)
        upload_only_id = self.upload_record_with_bytes(b"fresh-front", b"fresh-back")

        # Verify it appears in stage=uploaded filter
        status, _, data = self.fixture.json_request(
            "GET", "/api/admin/records?stage=uploaded&page_size=0"
        )
        self.assertEqual(status, 200)
        uploaded_ids = [r["id"] for r in data["records"]]
        self.assertIn(upload_only_id, uploaded_ids)
        rec = [r for r in data["records"] if r["id"] == upload_only_id][0]
        self.assertEqual(rec["record_stage"], "uploaded")
        self.assertEqual(rec["record_stage_label"], "已上传")

        # Verify it does NOT appear under stage=generated
        status, _, data = self.fixture.json_request(
            "GET", "/api/admin/records?stage=generated&page_size=0"
        )
        generated_ids = [r["id"] for r in data["records"]]
        self.assertNotIn(upload_only_id, generated_ids)

        # Verify catalog enrichment set package_time but didn't corrupt record_stage
        status, _, detail = self.fixture.json_request(
            "GET", f"/api/admin/records/{upload_only_id}"
        )
        self.assertEqual(detail["record"]["record_stage"], "uploaded")
        # package_time may be set from catalog default but record_stage must stay uploaded
        self.assertEqual(detail["record"]["record_stage_label"], "已上传")

        # Verify date filter (complete_from) does not hide upload-only records
        # when there's no actual complete_time
        status, _, data = self.fixture.json_request(
            "GET", "/api/admin/records?page_size=0"  # no date filter
        )
        all_ids = [r["id"] for r in data["records"]]
        self.assertIn(upload_only_id, all_ids)

    def test_upload_only_record_does_not_inherit_catalog_batch_or_times(self):
        """Upload-only records should identify the product without showing stale catalog batch metadata."""
        upload_only_id = self.upload_record_with_bytes(b"fresh-front", b"fresh-back")

        status, _, data = self.fixture.json_request(
            "GET", "/api/admin/records?stage=uploaded&page_size=0"
        )
        self.assertEqual(status, 200)
        record = [r for r in data["records"] if r["id"] == upload_only_id][0]

        self.assertEqual(record["record_stage"], "uploaded")
        self.assertEqual(record["product_tag_id"], "fuji_apple_yantai_a")
        self.assertEqual(record["display_name"], "烟台红富士苹果")
        self.assertEqual(record["product"]["batch_id"], "A20260518")
        self.assertEqual(record["batch_id"], "")
        self.assertEqual(record["harvest_time"], "")
        self.assertEqual(record["package_time"], "")

    def test_upload_only_record_uses_uploaded_product_tag_id_before_qr_generation(self):
        body, content_type = multipart_body(
            [
                ("file", "orange-front.jpg", "image/jpeg", b"orange-front"),
                ("file", "orange-back.jpg", "image/jpeg", b"orange-back"),
            ],
            {
                "kind": "unknown",
                "product_tag_id": "orange_gannan_c",
            },
        )
        status, _, data = self.fixture.request(
            "POST", "/api/upload", body, {"Content-Type": content_type}
        )
        self.assertEqual(status, 200)
        upload_only_id = json.loads(data.decode("utf-8"))["record_id"]

        status, _, records = self.fixture.json_request(
            "GET", "/api/admin/records?stage=uploaded&page_size=0"
        )
        self.assertEqual(status, 200)
        record = [r for r in records["records"] if r["id"] == upload_only_id][0]

        self.assertEqual(record["record_stage"], "uploaded")
        self.assertEqual(record["product_tag_id"], "orange_gannan_c")
        self.assertEqual(record["display_name"], "赣南脐橙")
        self.assertEqual(record["product"]["origin"], "江西赣南")
        self.assertEqual(record["batch_id"], "")
        self.assertEqual(record["package_time"], "")

    def test_freshness_judgment_treats_future_harvest_as_just_harvested(self):
        """Bug2 regression: when harvest_time is after scan_time (e.g. operator
        sets harvest '08:00' but scan happens at '00:59' same day), freshness
        must NOT degrade to '采后待确认'. It should treat negative elapsed as
        effectively 0 hours (very fresh)."""
        from laptop_traceability.server import (
            freshness_judgment,
            numeric_elapsed_hours,
            transport_duration_text,
        )

        # Scenario: harvest 08:00, scan 00:59 same day (harvest is future relative to scan)
        harvest = "2026-06-09 08:00:00"
        scan = "2026-06-09T00:59:47"
        room_temp_hours = 36

        elapsed = numeric_elapsed_hours(harvest, scan)
        # Bug: currently returns None for negative elapsed
        # Fix: should return 0 (or a small non-None value) for future harvest
        self.assertIsNotNone(elapsed, "negative elapsed must not return None")
        self.assertGreaterEqual(elapsed, 0)

        fallback = transport_duration_text(harvest, scan)
        freshness = freshness_judgment(harvest, scan, room_temp_hours, fallback)
        # Must NOT be "采后待确认" — should be concrete freshness like "非常新鲜"
        self.assertNotIn("待确认", freshness)
        self.assertIn("新鲜", freshness)

    def test_freshness_judgment_current_harvest_is_not_stale(self):
        """Bug2 regression: harvest_time set to roughly 'now' must yield '非常新鲜',
        not degraded or unknown. Ensures template advice does not claim 采后时间过长."""
        from laptop_traceability.server import freshness_judgment, numeric_elapsed_hours

        harvest = "2026-06-09 08:00:00"
        scan = "2026-06-09T08:05:00"  # 5 minutes after harvest
        room_temp_hours = 24

        elapsed = numeric_elapsed_hours(harvest, scan)
        self.assertIsNotNone(elapsed)
        self.assertAlmostEqual(elapsed, 5 / 60, places=2)

        freshness = freshness_judgment(harvest, scan, room_temp_hours, "约 5 分钟")
        self.assertEqual(freshness, "非常新鲜")

    def test_ai_advice_does_not_claim_stale_for_future_harvest(self):
        """Bug2 regression: when harvest_time > scan_time, the AI advice payload
        must not include harvest_duration suggesting stale produce, and template
        advice must not prepend '采收已超过 X 天' warnings."""
        from laptop_traceability.ai_advice import build_template_advice
        from laptop_traceability.server import record_with_transport_duration

        product = {
            "display_name": "梨",
            "fruit_kind": "梨",
            "variety": "鸭梨",
            "origin": "赵县",
            "storage_profile": {"room_temp_hours": 36, "cold_storage_days": 7},
        }
        record = {
            "id": "test_future_harvest",
            "harvest_time": "2026-06-09 08:00:00",
            "package_time": "2026-06-09T00:57:31",
            "complete_time": "2026-06-09T00:57:31",
            "last_scan_time": "2026-06-09T00:59:47",
            "upload_time": "2026-06-09T00:57:30",
        }
        enriched = record_with_transport_duration(record, product)
        # harvest_duration should not be "待确认" or stale — should be "刚采收"
        self.assertNotIn("待确认", enriched.get("harvest_duration", ""))
        self.assertIn("刚采收", enriched.get("harvest_duration", ""))

        advice = build_template_advice(product, enriched, {})
        tip = advice.get("consumer_tip", "")
        # Must not claim produce is stale
        self.assertNotIn("采收已超过", tip)
        self.assertNotIn("采后时间过长", tip)
        # risk_notes must not mention 采后时间过长
        for note in advice.get("risk_notes", []):
            self.assertNotIn("采后时间过长", note)


if __name__ == "__main__":
    unittest.main()
