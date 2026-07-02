import json
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from laptop_traceability.product_catalog import ProductCatalog


class ProductCatalogTest(unittest.TestCase):
    def test_catalog_serializes_shared_sqlite_connection_access(self):
        class GuardedConnection:
            def __init__(self, conn):
                self._conn = conn
                self._lock = threading.Lock()
                self._active = 0
                self.max_active = 0

            def execute(self, *args, **kwargs):
                with self._lock:
                    self._active += 1
                    self.max_active = max(self.max_active, self._active)
                    if self._active > 1:
                        self._active -= 1
                        raise AssertionError("sqlite connection entered concurrently")
                try:
                    time.sleep(0.02)
                    return self._conn.execute(*args, **kwargs)
                finally:
                    with self._lock:
                        self._active -= 1

            def __getattr__(self, name):
                return getattr(self._conn, name)

        with tempfile.TemporaryDirectory() as tmp:
            catalog = ProductCatalog(Path(tmp) / "products.json")
            guarded = GuardedConnection(catalog._conn)
            catalog._conn = guarded
            barrier = threading.Barrier(6)
            errors = []

            def read_products():
                try:
                    barrier.wait(timeout=2)
                    for _ in range(3):
                        catalog.products()
                except Exception as exc:
                    errors.append(exc)

            threads = [threading.Thread(target=read_products) for _ in range(6)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=3)

            self.assertEqual([], [repr(error) for error in errors])
            self.assertEqual(guarded.max_active, 1)

    def test_loads_products_and_active_set_from_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            catalog_file = Path(tmp) / "products.json"
            catalog_file.write_text(
                json.dumps(
                    {
                        "product_tags": [
                            {
                                "product_tag_id": "fuji_apple_yantai_a",
                                "display_name": "烟台红富士苹果 A 批次",
                                "fruit_kind": "苹果",
                                "variety": "红富士",
                                "origin": "山东烟台",
                                "batch_id": "A20260517",
                                "package_time": "2026-05-17 20:00:00",
                                "storage_profile": {"room_temp_hours": 48},
                                "visual_profile": {
                                    "dominant_color": "red",
                                    "shape": "round",
                                },
                            }
                        ],
                        "active_product_set": {
                            "active_set_id": "demo_20260517",
                            "name": "最终演示批次",
                            "product_tag_ids": ["fuji_apple_yantai_a"],
                            "default_product_tag_id": "fuji_apple_yantai_a",
                        },
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            catalog = ProductCatalog(catalog_file)

        self.assertEqual(catalog.current_set()["name"], "最终演示批次")
        product = catalog.get_product("fuji_apple_yantai_a")
        self.assertEqual(product["fruit_kind"], "苹果")
        self.assertEqual(product["origin"], "山东烟台")
        self.assertEqual(catalog.default_product_tag_id(), "fuji_apple_yantai_a")

    def test_missing_file_uses_demo_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            catalog = ProductCatalog(Path(tmp) / "missing-products.json")

        self.assertEqual(catalog.default_product_tag_id(), "fuji_apple_yantai_a")
        self.assertEqual(catalog.get_product("fuji_apple_yantai_a")["variety"], "红富士")
        self.assertGreaterEqual(len(catalog.active_products()), 3)

    def test_default_catalog_contains_phase3_demo_products_with_consumer_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            catalog = ProductCatalog(Path(tmp) / "missing-products.json")
            products = catalog.products()
            product_ids = {product["product_tag_id"] for product in products}

            self.assertEqual(
                product_ids,
                {
                    "fuji_apple_yantai_a",
                    "fuping_persimmon_d",
                    "orange_gannan_c",
                    "pear_zhaoxian_b",
                    "kiwi_pujiang_e",
                },
            )
            active_ids = catalog.current_set()["product_tag_ids"]
            self.assertEqual(len(active_ids), 5)
            for product in products:
                self.assertTrue(product["origin"])
                self.assertTrue(product["harvest_time"])
                self.assertTrue(product["package_time"])
                self.assertTrue(product["product_story"])
                self.assertIsInstance(product["consumer_traits"], list)
                self.assertGreaterEqual(len(product["consumer_traits"]), 2)
                self.assertTrue(product["storage_profile"]["ideal_temperature_c"])

    def test_product_for_record_prefers_product_tag_id_then_kind(self):
        with tempfile.TemporaryDirectory() as tmp:
            catalog = ProductCatalog(Path(tmp) / "missing-products.json")

        by_id = catalog.product_for_record({"product_tag_id": "pear_zhaoxian_b", "kind": "苹果"})
        by_kind = catalog.product_for_record({"kind": "orange"})
        fallback = catalog.product_for_record({"kind": "not-in-catalog"})

        self.assertEqual(by_id["fruit_kind"], "梨")
        self.assertEqual(by_kind["product_tag_id"], "orange_gannan_c")
        self.assertEqual(fallback["product_tag_id"], "fuji_apple_yantai_a")

    def test_update_current_set_persists_to_catalog_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            catalog_file = Path(tmp) / "products.json"
            catalog = ProductCatalog(catalog_file)

            updated = catalog.update_current_set(
                {
                    "active_set_id": "demo_pear_only",
                    "name": "梨演示批次",
                    "product_tag_ids": ["pear_zhaoxian_b"],
                    "default_product_tag_id": "pear_zhaoxian_b",
                }
            )

            self.assertEqual(updated["default_product_tag_id"], "pear_zhaoxian_b")
            self.assertEqual(catalog.default_product_tag_id(), "pear_zhaoxian_b")
            self.assertEqual(catalog.active_products()[0]["product_tag_id"], "pear_zhaoxian_b")
            reloaded2 = ProductCatalog(catalog_file)
            self.assertEqual(reloaded2.current_set()["product_tag_ids"], ["pear_zhaoxian_b"])
            reloaded = ProductCatalog(catalog_file)
            self.assertEqual(reloaded.current_set()["active_set_id"], "demo_pear_only")

    def test_products_default_to_active_status_and_status_changes_are_logged(self):
        with tempfile.TemporaryDirectory() as tmp:
            catalog_file = Path(tmp) / "products.json"
            catalog_file.write_text(
                json.dumps(
                    {
                        "product_tags": [
                            {
                                "product_tag_id": "fuji_apple_yantai_a",
                                "display_name": "烟台红富士苹果 A 批次",
                                "fruit_kind": "苹果",
                                "variety": "红富士",
                                "origin": "山东烟台",
                                "batch_id": "A20260517",
                                "harvest_time": "2026-05-17 08:00:00",
                                "package_time": "2026-05-17 20:00:00",
                                "storage_profile": {"room_temp_hours": 48},
                                "visual_profile": {"dominant_color": "red"},
                            }
                        ],
                        "active_product_set": {
                            "active_set_id": "demo_20260517",
                            "name": "最终演示批次",
                            "product_tag_ids": ["fuji_apple_yantai_a"],
                            "default_product_tag_id": "fuji_apple_yantai_a",
                        },
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            catalog = ProductCatalog(catalog_file)

            product = catalog.products()[0]
            self.assertEqual(product["status"], "active")

            updated = catalog.update_product_status("fuji_apple_yantai_a", "archived")
            self.assertEqual(updated["status"], "archived")

            reloaded = ProductCatalog(catalog_file)
            self.assertEqual(reloaded.get_product("fuji_apple_yantai_a")["status"], "archived")
            log = reloaded.operation_log()
            self.assertEqual(log[-1]["action"], "status_change")
            self.assertEqual(log[-1]["product_tag_id"], "fuji_apple_yantai_a")
            self.assertIn("archived", log[-1]["detail"])

    def test_upsert_delete_and_operation_log_keeps_latest_50_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            catalog_file = Path(tmp) / "products.json"
            catalog = ProductCatalog(catalog_file)
            payload = {
                "product_tag_id": "kiwi_zhouzhi_d",
                "display_name": "周至猕猴桃",
                "fruit_kind": "猕猴桃",
                "variety": "徐香",
                "origin": "陕西周至",
                "storage_profile": {"room_temp_hours": 24},
                "visual_profile": {"dominant_color": "green"},
            }

            created, was_created = catalog.upsert_product(payload)
            self.assertTrue(was_created)
            self.assertEqual(created["status"], "active")
            self.assertNotIn("batch_id", created)
            self.assertNotIn("harvest_time", created)
            self.assertNotIn("package_time", created)

            payload["origin"] = "陕西省周至县"
            updated, was_created = catalog.upsert_product(payload)
            self.assertFalse(was_created)
            self.assertEqual(updated["origin"], "陕西省周至县")

            catalog.remove_product("kiwi_zhouzhi_d")
            log = catalog.operation_log()
            self.assertEqual([entry["action"] for entry in log[-3:]], ["add", "update", "delete"])
            self.assertIn("周至猕猴桃", log[-1]["detail"])

            for index in range(60):
                catalog._log_operation("update", f"product_{index}", "bulk test")
            self.assertEqual(len(catalog.operation_log()), 50)
            self.assertEqual(catalog.operation_log()[0]["product_tag_id"], "product_10")

    def test_batches_are_enriched_with_expiry_fields_without_persisting_them(self):
        now = datetime.now()
        near_harvest = (now - timedelta(hours=43)).isoformat(timespec="seconds")
        expired_harvest = (now - timedelta(hours=49)).isoformat(timespec="seconds")
        catalog_payload = {
            "product_tags": [
                {
                    "product_tag_id": "fuji_apple_yantai_a",
                    "display_name": "烟台红富士苹果 A 批次",
                    "fruit_kind": "苹果",
                    "variety": "红富士",
                    "origin": "山东烟台",
                    "batch_id": "A20260517",
                    "harvest_time": "2026-05-17 08:00:00",
                    "package_time": "2026-05-17 20:00:00",
                    "storage_profile": {"room_temp_hours": 48},
                    "visual_profile": {"dominant_color": "red"},
                }
            ],
            "active_product_set": {
                "active_set_id": "demo_20260517",
                "name": "最终演示批次",
                "product_tag_ids": ["fuji_apple_yantai_a"],
                "default_product_tag_id": "fuji_apple_yantai_a",
            },
            "batches": [
                {
                    "batch_id": "A20260524",
                    "product_tag_id": "fuji_apple_yantai_a",
                    "quantity": 50,
                    "harvest_time": near_harvest,
                    "inbound_time": near_harvest,
                    "status": "in_stock",
                    "note": "第一车到货",
                },
                {
                    "batch_id": "A20260520",
                    "product_tag_id": "fuji_apple_yantai_a",
                    "quantity": 12,
                    "harvest_time": expired_harvest,
                    "inbound_time": expired_harvest,
                    "status": "in_stock",
                },
                {
                    "batch_id": "MISSING20260524",
                    "product_tag_id": "missing_product",
                    "quantity": 1,
                    "harvest_time": now.isoformat(timespec="seconds"),
                    "inbound_time": now.isoformat(timespec="seconds"),
                    "status": "in_stock",
                },
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            catalog_file = Path(tmp) / "products.json"
            catalog_file.write_text(json.dumps(catalog_payload, ensure_ascii=False), encoding="utf-8")
            catalog = ProductCatalog(catalog_file)

            batches = {batch["batch_id"]: batch for batch in catalog.batches()}

            self.assertIn("expiry_time", batches["A20260524"])
            self.assertFalse(batches["A20260524"]["is_expired"])
            self.assertTrue(batches["A20260524"]["is_expiring_soon"])
            self.assertLess(batches["A20260524"]["hours_remaining"], 6)
            self.assertTrue(batches["A20260520"]["is_expired"])
            self.assertEqual(batches["A20260520"]["status"], "expired")
            self.assertTrue(batches["MISSING20260524"]["is_expired"])
            self.assertEqual(batches["MISSING20260524"]["hours_remaining"], 0)

            reloaded = ProductCatalog(catalog_file)
            raw_batches = reloaded.batches()
            self.assertIn("expiry_time", raw_batches[0])

    def test_batch_crud_persists_and_writes_operation_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            catalog_file = Path(tmp) / "products.json"
            catalog = ProductCatalog(catalog_file)

            recent = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            added = catalog.add_batch(
                {
                    "batch_id": "A20260524",
                    "product_tag_id": "fuji_apple_yantai_a",
                    "quantity": 50,
                    "harvest_time": recent,
                    "note": "第一车到货",
                }
            )

            self.assertEqual(added["status"], "in_stock")
            self.assertEqual(added["quantity"], 50)
            self.assertTrue(added["inbound_time"])
            with self.assertRaises(ValueError):
                catalog.add_batch(
                    {
                        "batch_id": "A20260524",
                        "product_tag_id": "fuji_apple_yantai_a",
                        "quantity": 1,
                        "harvest_time": recent,
                    }
                )

            updated = catalog.update_batch_status("A20260524", "out_of_stock")
            self.assertEqual(updated["status"], "out_of_stock")
            catalog.remove_batch("A20260524")
            self.assertEqual(catalog.batches(), [])

            log_actions = [entry["action"] for entry in catalog.operation_log()[-3:]]
            self.assertEqual(log_actions, ["batch_add", "batch_update", "batch_delete"])
            reloaded = ProductCatalog(catalog_file)
            self.assertEqual(reloaded.batches(), [])

    def test_catalog_migrates_json_to_sqlite_and_paginates_batches(self):
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with tempfile.TemporaryDirectory() as tmp:
            catalog_file = Path(tmp) / "products.json"
            catalog_file.write_text(
                json.dumps(
                    {
                        "product_tags": [
                            {
                                "product_tag_id": "fuji_apple_yantai_a",
                                "display_name": "烟台红富士苹果 A 批次",
                                "fruit_kind": "苹果",
                                "variety": "红富士",
                                "origin": "山东烟台",
                                "storage_profile": {"room_temp_hours": 48},
                                "visual_profile": {"dominant_color": "red"},
                            }
                        ],
                        "active_product_set": {
                            "active_set_id": "demo_20260517",
                            "name": "最终演示批次",
                            "product_tag_ids": ["fuji_apple_yantai_a"],
                            "default_product_tag_id": "fuji_apple_yantai_a",
                        },
                        "batches": [
                            {
                                "batch_id": "BATCH-001",
                                "product_tag_id": "fuji_apple_yantai_a",
                                "quantity": 1,
                                "harvest_time": now,
                                "status": "in_stock",
                                "note": "first",
                            },
                            {
                                "batch_id": "BATCH-002",
                                "product_tag_id": "fuji_apple_yantai_a",
                                "quantity": 2,
                                "harvest_time": now,
                                "status": "in_stock",
                                "note": "second",
                            },
                            {
                                "batch_id": "BATCH-003",
                                "product_tag_id": "fuji_apple_yantai_a",
                                "quantity": 3,
                                "harvest_time": now,
                                "status": "in_stock",
                                "note": "third",
                            },
                        ],
                        "operation_log": [
                            {
                                "time": now,
                                "action": "batch_add",
                                "product_tag_id": "fuji_apple_yantai_a",
                                "detail": "seed",
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            catalog = ProductCatalog(catalog_file)

            self.assertTrue(catalog_file.with_suffix(".db").is_file())
            self.assertEqual(catalog.batches_count(), 3)
            self.assertEqual(
                [batch["batch_id"] for batch in catalog.batches(page=2, page_size=2)],
                ["BATCH-003"],
            )
            self.assertEqual(catalog.operation_log()[-1]["detail"], "seed")

    def test_archived_products_cannot_receive_batches_and_sold_out_batches_are_not_expiry_risks(self):
        now = datetime.now()
        expired_inbound = (now - timedelta(hours=49)).isoformat(timespec="seconds")
        with tempfile.TemporaryDirectory() as tmp:
            catalog_file = Path(tmp) / "products.json"
            catalog = ProductCatalog(catalog_file)

            catalog.update_product_status("fuji_apple_yantai_a", "archived")
            with self.assertRaises(ValueError):
                catalog.add_batch(
                    {
                        "batch_id": "ARCHIVED20260524",
                        "product_tag_id": "fuji_apple_yantai_a",
                        "quantity": 5,
                        "harvest_time": "2026-05-24 08:00:00",
                    }
                )

            catalog.update_product_status("fuji_apple_yantai_a", "active")
            catalog.set_product_seasonal("fuji_apple_yantai_a", True)
            added = catalog.add_batch(
                {
                    "batch_id": "SOLDOUT20260520",
                    "product_tag_id": "fuji_apple_yantai_a",
                    "quantity": 5,
                    "harvest_time": "2026-05-20 08:00:00",
                    "inbound_time": expired_inbound,
                }
            )
            self.assertTrue(added["is_expired"])

            updated = catalog.update_batch_status("SOLDOUT20260520", "out_of_stock")
            self.assertEqual(updated["status"], "out_of_stock")
            self.assertFalse(updated["is_expired"])
            self.assertFalse(updated["is_expiring_soon"])

    def test_off_season_products_cannot_receive_new_batches(self):
        with tempfile.TemporaryDirectory() as tmp:
            catalog_file = Path(tmp) / "products.json"
            catalog = ProductCatalog(catalog_file)

            catalog.update_current_set(
                {
                    "active_set_id": "summer_pear_only",
                    "name": "夏季梨批次",
                    "product_tag_ids": ["pear_zhaoxian_b"],
                    "default_product_tag_id": "pear_zhaoxian_b",
                }
            )

            with self.assertRaises(ValueError) as raised:
                catalog.add_batch(
                    {
                        "batch_id": "APPLE_OFF_SEASON_20260525",
                        "product_tag_id": "fuji_apple_yantai_a",
                        "quantity": 5,
                        "harvest_time": "2026-05-25 08:00:00",
                    }
                )
            self.assertIn("product is not seasonal", str(raised.exception))

            added = catalog.add_batch(
                {
                    "batch_id": "PEAR_SEASON_20260525",
                    "product_tag_id": "pear_zhaoxian_b",
                    "quantity": 5,
                    "harvest_time": "2026-05-25 08:00:00",
                }
            )
            self.assertEqual(added["batch_id"], "PEAR_SEASON_20260525")

    def test_product_id_auto_generated_when_blank(self):
        with tempfile.TemporaryDirectory() as tmp:
            catalog = ProductCatalog(Path(tmp) / "products.json")
            saved, created = catalog.upsert_product(
                {
                    "display_name": "测试香梨",
                    "fruit_kind": "梨",
                    "variety": "库尔勒香梨",
                    "origin": "新疆",
                },
                activate=True,
            )
            self.assertTrue(created)
            self.assertTrue(saved["product_tag_id"].startswith("prod_"))
            # 再建一个，ID 不应冲突
            saved2, _ = catalog.upsert_product(
                {"display_name": "测试苹果", "fruit_kind": "苹果", "variety": "嘎啦", "origin": "山东"},
                activate=True,
            )
            self.assertNotEqual(saved["product_tag_id"], saved2["product_tag_id"])
            self.assertTrue(saved2["product_tag_id"].startswith("prod_"))

    def test_count_batches_on_date_and_suggest_batch_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            catalog = ProductCatalog(Path(tmp) / "products.json")
            pid = "fuji_apple_yantai_a"
            day = "2026-06-03"
            self.assertEqual(catalog.count_batches_on_date(pid, day), 0)
            self.assertEqual(catalog.suggest_batch_id(pid, day), "20260603-01")
            catalog.add_batch(
                {
                    "batch_id": "20260603-01",
                    "product_tag_id": pid,
                    "quantity": 10,
                    "harvest_time": day + " 08:00:00",
                }
            )
            self.assertEqual(catalog.count_batches_on_date(pid, day), 1)
            # 下一个建议应递增，且不与已存在批次号冲突
            self.assertEqual(catalog.suggest_batch_id(pid, day), "20260603-02")
            # 不同日期独立计数
            self.assertEqual(catalog.suggest_batch_id(pid, "2026-06-04"), "20260604-01")


if __name__ == "__main__":
    unittest.main()
