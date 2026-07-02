from __future__ import annotations

import copy
import json
import secrets
import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path


DEFAULT_CATALOG = {
    "product_tags": [
        {
            "product_tag_id": "fuji_apple_yantai_a",
            "display_name": "烟台红富士苹果",
            "fruit_kind": "苹果",
            "variety": "红富士",
            "origin": "山东烟台",
            "batch_id": "A20260518",
            "harvest_time": "2026-05-18 08:00:00",
            "package_time": "2026-05-18 10:30:00",
            "product_story": "烟台苹果是山东烟台代表性地理标志农产品，红富士口感脆甜，冷藏后更利于保持硬度和香气。",
            "consumer_traits": ["果肉脆甜", "高温下容易软化", "适合冷藏保持口感"],
            "storage_profile": {
                "room_temp_hours": 48,
                "cold_storage_days": 7,
                "ideal_temperature_c": "0-4",
                "humidity_note": "避免高温闷放，保持通风",
            },
            "visual_profile": {
                "dominant_color": "red",
                "shape": "round",
                "size_class": "medium",
                "kind_aliases": ["apple", "苹果", "红富士"],
            },
        },
        {
            "product_tag_id": "pear_zhaoxian_b",
            "display_name": "赵县雪花梨",
            "fruit_kind": "梨",
            "variety": "雪花梨",
            "origin": "河北赵县",
            "batch_id": "B20260518",
            "harvest_time": "2026-05-18 08:20:00",
            "package_time": "2026-05-18 10:45:00",
            "product_story": "赵县雪花梨以汁水充足、皮薄肉厚著称，运输和存放时应减少挤压并保持阴凉。",
            "consumer_traits": ["汁水充足", "受压后容易碰伤", "常温偏热时口感下降较快"],
            "storage_profile": {
                "room_temp_hours": 36,
                "cold_storage_days": 5,
                "ideal_temperature_c": "0-5",
                "humidity_note": "常温放置容易变软，建议冷藏并避免挤压",
            },
            "visual_profile": {
                "dominant_color": "yellow",
                "shape": "round",
                "size_class": "medium",
                "kind_aliases": ["pear", "梨", "雪花梨"],
            },
        },
        {
            "product_tag_id": "orange_gannan_c",
            "display_name": "赣南脐橙",
            "fruit_kind": "橙子",
            "variety": "脐橙",
            "origin": "江西赣南",
            "batch_id": "C20260518",
            "harvest_time": "2026-05-18 08:40:00",
            "package_time": "2026-05-18 11:00:00",
            "product_story": "赣南脐橙是江西赣南特色地理标志产品，果香明显，适合阴凉通风保存。",
            "consumer_traits": ["酸甜多汁", "果皮可保护果肉但怕长时间闷热", "应避免与有异味物品同放"],
            "storage_profile": {
                "room_temp_hours": 72,
                "cold_storage_days": 10,
                "ideal_temperature_c": "3-8",
                "humidity_note": "保持阴凉通风，避免与有异味物品同放",
            },
            "visual_profile": {
                "dominant_color": "orange",
                "shape": "round",
                "size_class": "medium",
                "kind_aliases": ["orange", "橙子", "脐橙"],
            },
        },
        {
            "product_tag_id": "fuping_persimmon_d",
            "display_name": "富平尖柿",
            "fruit_kind": "柿子",
            "variety": "富平尖柿",
            "origin": "陕西富平",
            "batch_id": "D20260518",
            "harvest_time": "2026-05-18 09:00:00",
            "package_time": "2026-05-18 11:20:00",
            "product_story": "富平尖柿来自陕西富平柿子产区，成熟后口感绵甜，常温偏热时更容易软化。",
            "consumer_traits": ["口感绵甜", "成熟度高时容易软化", "高温高湿下需尽快食用或冷藏"],
            "storage_profile": {
                "room_temp_hours": 24,
                "cold_storage_days": 4,
                "ideal_temperature_c": "0-4",
                "humidity_note": "避免挤压和闷热，成熟果建议尽快食用",
            },
            "visual_profile": {
                "dominant_color": "orange-red",
                "shape": "round",
                "size_class": "medium",
                "kind_aliases": ["persimmon", "柿子", "富平尖柿", "富平柿子"],
            },
        },
        {
            "product_tag_id": "kiwi_pujiang_e",
            "display_name": "蒲江猕猴桃",
            "fruit_kind": "猕猴桃",
            "variety": "黄心猕猴桃",
            "origin": "四川蒲江",
            "batch_id": "E20260518",
            "harvest_time": "2026-05-18 09:20:00",
            "package_time": "2026-05-18 11:40:00",
            "product_story": "蒲江猕猴桃来自四川蒲江特色产区，果香浓郁，后熟速度受温度影响明显。",
            "consumer_traits": ["酸甜柔软", "对高温和乙烯较敏感", "冷藏可延缓后熟软化"],
            "storage_profile": {
                "room_temp_hours": 24,
                "cold_storage_days": 7,
                "ideal_temperature_c": "0-4",
                "humidity_note": "避免与苹果、香蕉等催熟水果密闭同放",
            },
            "visual_profile": {
                "dominant_color": "brown-green",
                "shape": "oval",
                "size_class": "small",
                "kind_aliases": ["kiwi", "猕猴桃", "蒲江猕猴桃", "黄心猕猴桃"],
            },
        },
    ],
    "active_product_set": {
        "active_set_id": "demo_20260518_phase3",
        "name": "第三阶段演示批次",
        "product_tag_ids": [
            "fuji_apple_yantai_a",
            "pear_zhaoxian_b",
            "orange_gannan_c",
            "fuping_persimmon_d",
            "kiwi_pujiang_e",
        ],
        "default_product_tag_id": "fuji_apple_yantai_a",
    },
}

PRODUCT_REQUIRED_FIELDS = (
    "product_tag_id",
    "display_name",
    "fruit_kind",
    "variety",
    "origin",
)

PRODUCT_OPTIONAL_SCALAR_FIELDS = ("batch_id", "harvest_time", "package_time", "product_story")
PRODUCT_SCALAR_FIELDS = PRODUCT_REQUIRED_FIELDS + PRODUCT_OPTIONAL_SCALAR_FIELDS
PRODUCT_OBJECT_FIELDS = ("storage_profile", "visual_profile")
PRODUCT_LIST_FIELDS = ("consumer_traits",)
PRODUCT_STATUS_VALUES = ("active", "archived")
LEGACY_PRODUCT_STATUS_VALUES = ("shipped",)
BATCH_STATUS_VALUES = ("in_stock", "out_of_stock", "expired", "archived")
OPERATION_LOG_LIMIT = 50
EXPIRING_SOON_HOURS = 6

_CREATE_TABLES_SQL = """
CREATE TABLE IF NOT EXISTS products (
    product_tag_id  TEXT PRIMARY KEY,
    display_name    TEXT NOT NULL DEFAULT '',
    fruit_kind      TEXT NOT NULL DEFAULT '',
    variety         TEXT NOT NULL DEFAULT '',
    origin          TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'active',
    batch_id        TEXT DEFAULT '',
    harvest_time    TEXT DEFAULT '',
    package_time    TEXT DEFAULT '',
    product_story   TEXT DEFAULT '',
    consumer_traits TEXT DEFAULT '[]',
    storage_profile TEXT NOT NULL DEFAULT '{}',
    visual_profile  TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS batches (
    batch_id        TEXT PRIMARY KEY,
    product_tag_id  TEXT NOT NULL,
    quantity        INTEGER NOT NULL DEFAULT 0,
    harvest_time    TEXT DEFAULT '',
    inbound_time    TEXT DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'in_stock',
    note            TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_batches_product  ON batches(product_tag_id);
CREATE INDEX IF NOT EXISTS idx_batches_status   ON batches(status);
CREATE INDEX IF NOT EXISTS idx_batches_harvest  ON batches(harvest_time);
CREATE TABLE IF NOT EXISTS config (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS operation_log (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    time            TEXT NOT NULL,
    action          TEXT NOT NULL,
    product_tag_id  TEXT NOT NULL DEFAULT '',
    detail          TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_log_id ON operation_log(id);
"""


def normalize_product_status(value: object, allow_legacy: bool = True) -> str:
    status = str(value or "").strip()
    if not status:
        return "active"
    if status in LEGACY_PRODUCT_STATUS_VALUES and allow_legacy:
        return "archived"
    if status not in PRODUCT_STATUS_VALUES:
        raise ValueError("status must be one of: %s" % ", ".join(PRODUCT_STATUS_VALUES))
    return status


def normalize_batch_status(value: object) -> str:
    status = str(value or "").strip()
    if not status:
        return "in_stock"
    if status not in BATCH_STATUS_VALUES:
        raise ValueError("batch status must be one of: %s" % ", ".join(BATCH_STATUS_VALUES))
    return status


def parse_catalog_time(value: object) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    normalized = text.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(normalized)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def catalog_date_key(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    parsed = parse_catalog_time(text)
    if parsed is not None:
        return parsed.date().isoformat()
    prefix = text[:10]
    try:
        datetime.strptime(prefix, "%Y-%m-%d")
    except ValueError:
        return ""
    return prefix


def batch_state_key(batch: dict) -> str:
    if batch.get("status") == "out_of_stock":
        return "out_of_stock"
    if batch.get("is_expired") or batch.get("status") == "expired":
        return "expired"
    if batch.get("is_expiring_soon"):
        return "expiring"
    return "in_stock"


def default_catalog_path() -> Path:
    return Path(__file__).resolve().parent / "data" / "products.json"


class ProductCatalog:
    def __init__(self, path=None):
        self.path = Path(path) if path else default_catalog_path()
        self.db_path = self.path.with_suffix(".db")
        self._lock = threading.RLock()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(_CREATE_TABLES_SQL)
        self._conn.commit()
        if self._is_empty():
            if self.path.is_file():
                self._load_catalog(json.loads(self.path.read_text(encoding="utf-8")))
            else:
                self._load_catalog(DEFAULT_CATALOG)
        self._rebuild_index()

    def products(self) -> list[dict]:
        with self._lock:
            return [self._product_from_row(row) for row in self._conn.execute(
                "SELECT * FROM products ORDER BY product_tag_id"
            )]

    def current_set(self) -> dict:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM config WHERE key = 'active_product_set'"
            ).fetchone()
            if not row:
                return copy.deepcopy(DEFAULT_CATALOG["active_product_set"])
            value = self._json_loads(row["value"], {})
            return value if isinstance(value, dict) else copy.deepcopy(DEFAULT_CATALOG["active_product_set"])

    def seasonal_product_ids(self) -> list[str]:
        with self._lock:
            return [
                str(product_id).strip()
                for product_id in self.current_set().get("product_tag_ids", [])
                if str(product_id).strip()
            ]

    def is_seasonal_product(self, product_tag_id) -> bool:
        with self._lock:
            return str(product_tag_id or "").strip() in set(self.seasonal_product_ids())

    def operation_log(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT time, action, product_tag_id, detail
                FROM (
                    SELECT * FROM operation_log ORDER BY id DESC LIMIT ?
                )
                ORDER BY id ASC
                """,
                (OPERATION_LOG_LIMIT,),
            ).fetchall()
            return [dict(row) for row in rows]

    def batches(
        self,
        product_tag_id="",
        status="",
        harvest_from="",
        harvest_to="",
        search="",
        seasonal=False,
        page=0,
        page_size=0,
    ) -> list[dict]:
        with self._lock:
            rows = self._batch_rows()
            result = []
            for row in rows:
                batch = self._batch_with_expiry(self._batch_from_row(row))
                if self._batch_matches(
                    batch,
                    product_tag_id=product_tag_id,
                    status=status,
                    harvest_from=harvest_from,
                    harvest_to=harvest_to,
                    search=search,
                    seasonal=seasonal,
                ):
                    result.append(batch)
            return self._paginate(result, page, page_size)

    def batches_count(
        self,
        product_tag_id="",
        status="",
        harvest_from="",
        harvest_to="",
        search="",
        seasonal=False,
    ) -> int:
        with self._lock:
            return len(
                self.batches(
                    product_tag_id=product_tag_id,
                    status=status,
                    harvest_from=harvest_from,
                    harvest_to=harvest_to,
                    search=search,
                    seasonal=seasonal,
                )
            )

    def update_current_set(self, active_product_set: dict) -> dict:
        with self._lock:
            updated = self._normalize_current_set(active_product_set)
            self._save_current_set(updated)
            self._rebuild_index()
            return copy.deepcopy(updated)

    def upsert_product(
        self,
        product_tag: dict,
        activate=False,
        default_for_active_set=False,
    ) -> tuple[dict, bool]:
        with self._lock:
            product = self._normalize_product(product_tag, require_all=True)
            product_id = product["product_tag_id"]
            exists = self._conn.execute(
                "SELECT 1 FROM products WHERE product_tag_id = ?",
                (product_id,),
            ).fetchone() is not None
            self._conn.execute(
                """
                INSERT INTO products (
                    product_tag_id, display_name, fruit_kind, variety, origin, status,
                    batch_id, harvest_time, package_time, product_story,
                    consumer_traits, storage_profile, visual_profile
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(product_tag_id) DO UPDATE SET
                    display_name = excluded.display_name,
                    fruit_kind = excluded.fruit_kind,
                    variety = excluded.variety,
                    origin = excluded.origin,
                    status = excluded.status,
                    batch_id = excluded.batch_id,
                    harvest_time = excluded.harvest_time,
                    package_time = excluded.package_time,
                    product_story = excluded.product_story,
                    consumer_traits = excluded.consumer_traits,
                    storage_profile = excluded.storage_profile,
                    visual_profile = excluded.visual_profile
                """,
                self._product_values(product),
            )
            self._conn.commit()
            self._rebuild_index()
            if activate or default_for_active_set:
                current = self.current_set()
                ids = [
                    product_id
                    for product_id in current.get("product_tag_ids", [])
                    if product_id in self._products_by_id
                ]
                if product["product_tag_id"] not in ids:
                    ids.append(product["product_tag_id"])
                current["product_tag_ids"] = ids
                if default_for_active_set or not current.get("default_product_tag_id"):
                    current["default_product_tag_id"] = product["product_tag_id"]
                self._save_current_set(self._normalize_current_set(current))
            action = "add" if not exists else "update"
            self._log_operation(action, product_id, product["display_name"])
            self._rebuild_index()
            return self.get_product(product_id), not exists

    def remove_product(self, product_tag_id: str) -> None:
        with self._lock:
            product_id = str(product_tag_id or "").strip()
            product = self.get_product(product_id)
            if not product:
                raise ValueError("unknown product_tag_id: %s" % product_id)
            self._conn.execute("DELETE FROM batches WHERE product_tag_id = ?", (product_id,))
            self._conn.execute("DELETE FROM products WHERE product_tag_id = ?", (product_id,))
            self._conn.commit()
            current = self.current_set()
            ids = [
                existing_id
                for existing_id in current.get("product_tag_ids", [])
                if existing_id != product_id
            ]
            current["product_tag_ids"] = ids
            if current.get("default_product_tag_id") == product_id:
                current["default_product_tag_id"] = ids[0] if ids else ""
            self._save_current_set(current)
            self._log_operation("delete", product_id, product.get("display_name", ""))
            self._rebuild_index()

    def update_product_status(self, product_tag_id: str, status: str) -> dict:
        with self._lock:
            product_id = str(product_tag_id or "").strip()
            normalized = normalize_product_status(status, allow_legacy=False)
            if product_id not in self._products_by_id:
                raise ValueError("unknown product_tag_id: %s" % product_id)
            self._conn.execute(
                "UPDATE products SET status = ? WHERE product_tag_id = ?",
                (normalized, product_id),
            )
            self._conn.commit()
            if normalized == "archived":
                current = self.current_set()
                current["product_tag_ids"] = [
                    existing_id
                    for existing_id in current.get("product_tag_ids", [])
                    if existing_id != product_id
                ]
                if current.get("default_product_tag_id") == product_id:
                    current["default_product_tag_id"] = (
                        current["product_tag_ids"][0] if current["product_tag_ids"] else ""
                    )
                self._save_current_set(current)
            self._log_operation("status_change", product_id, normalized)
            self._rebuild_index()
            return self.get_product(product_id)

    def set_product_seasonal(
        self,
        product_tag_id: str,
        seasonal: bool,
        default_for_active_set=False,
    ) -> dict:
        with self._lock:
            product_id = str(product_tag_id or "").strip()
            product = self.get_product(product_id)
            if not product:
                raise ValueError("unknown product_tag_id: %s" % product_id)
            if product.get("status") != "active" and seasonal:
                raise ValueError("archived product cannot be seasonal: %s" % product_id)
            current = self.current_set()
            ids = [
                existing_id
                for existing_id in current.get("product_tag_ids", [])
                if existing_id in self._products_by_id and existing_id != product_id
            ]
            if seasonal:
                ids.append(product_id)
            current["product_tag_ids"] = ids
            if seasonal and (default_for_active_set or not current.get("default_product_tag_id")):
                current["default_product_tag_id"] = product_id
            if current.get("default_product_tag_id") == product_id and not seasonal:
                current["default_product_tag_id"] = ids[0] if ids else ""
            self._save_current_set(current)
            self._log_operation(
                "season_change",
                product_id,
                "seasonal=%s" % bool(seasonal),
            )
            self._rebuild_index()
            updated = self.get_product(product_id)
            updated["is_seasonal"] = self.is_seasonal_product(product_id)
            return updated

    def count_batches_on_date(self, product_tag_id: str, date_str: str) -> int:
        """Count batches for a product whose inbound or harvest date matches date_str (YYYY-MM-DD)."""
        with self._lock:
            product_id = str(product_tag_id or "").strip()
            day = str(date_str or "").strip()[:10]
            if not product_id or not day:
                return 0
            row = self._conn.execute(
                """
                SELECT COUNT(*) AS count FROM batches
                WHERE product_tag_id = ?
                  AND (substr(inbound_time, 1, 10) = ? OR substr(harvest_time, 1, 10) = ?)
                """,
                (product_id, day, day),
            ).fetchone()
            return int(row["count"] if row else 0)

    def suggest_batch_id(self, product_tag_id: str, date_str: str = "") -> str:
        """Suggest next batch id 'YYYYMMDD-NN' for a product on a given date (default today)."""
        with self._lock:
            day = str(date_str or "").strip()[:10] or datetime.now().strftime("%Y-%m-%d")
            compact = day.replace("-", "")
            existing = self.count_batches_on_date(product_tag_id, day)
            # find first free sequence so manual gaps do not collide
            seq = existing + 1
            for _ in range(999):
                candidate = "%s-%02d" % (compact, seq)
                taken = self._conn.execute(
                    "SELECT 1 FROM batches WHERE batch_id = ?",
                    (candidate,),
                ).fetchone()
                if not taken:
                    return candidate
                seq += 1
            return "%s-%02d" % (compact, existing + 1)

    def add_batch(self, batch: dict) -> dict:
        with self._lock:
            normalized = self._normalize_batch(batch, require_new=True)
            if normalized["quantity"] <= 0:
                raise ValueError("quantity must be greater than 0")
            if not normalized["harvest_time"]:
                raise ValueError("harvest_time is required")
            product = self.get_product(normalized["product_tag_id"])
            if not product:
                raise ValueError("unknown product_tag_id: %s" % normalized["product_tag_id"])
            if product.get("status") != "active":
                raise ValueError("product is not active: %s" % normalized["product_tag_id"])
            if not self.is_seasonal_product(normalized["product_tag_id"]):
                raise ValueError("product is not seasonal: %s" % normalized["product_tag_id"])
            self._conn.execute(
                """
                INSERT INTO batches (
                    batch_id, product_tag_id, quantity, harvest_time, inbound_time, status, note
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    normalized["batch_id"],
                    normalized["product_tag_id"],
                    normalized["quantity"],
                    normalized["harvest_time"],
                    normalized["inbound_time"],
                    normalized["status"],
                    normalized["note"],
                ),
            )
            self._conn.commit()
            self._log_operation(
                "batch_add",
                normalized["product_tag_id"],
                normalized["batch_id"],
            )
            return self._batch_with_expiry(normalized)

    def update_batch_status(
        self,
        batch_id: str,
        status: str,
        quantity: int | None = None,
    ) -> dict:
        with self._lock:
            batch = self._get_batch(str(batch_id or "").strip())
            normalized_status = normalize_batch_status(status)
            updates = {"status": normalized_status}
            if quantity is not None:
                if quantity < 0:
                    raise ValueError("quantity must be non-negative")
                updates["quantity"] = int(quantity)
            if normalized_status == "in_stock" and quantity is not None and quantity > 0:
                updates["inbound_time"] = datetime.now().isoformat(timespec="seconds")
            sets = ", ".join("%s = ?" % key for key in updates)
            values = list(updates.values()) + [batch["batch_id"]]
            self._conn.execute("UPDATE batches SET %s WHERE batch_id = ?" % sets, values)
            self._conn.commit()
            self._log_operation("batch_update", batch["product_tag_id"], batch["batch_id"])
            return self._get_batch(batch["batch_id"], with_expiry=True)

    def remove_batch(self, batch_id: str) -> None:
        with self._lock:
            batch = self._get_batch(str(batch_id or "").strip())
            self._conn.execute("DELETE FROM batches WHERE batch_id = ?", (batch["batch_id"],))
            self._conn.commit()
            self._log_operation("batch_delete", batch["product_tag_id"], batch["batch_id"])

    def decrement_batch(self, batch_id: str, amount: int = 1) -> dict | None:
        with self._lock:
            batch_value = str(batch_id or "").strip()
            if not batch_value:
                return None
            try:
                batch = self._get_batch(batch_value)
            except ValueError:
                return None
            if batch.get("status") not in ("in_stock", "expired"):
                return None
            decrement = max(1, int(amount or 1))
            quantity = max(0, int(batch.get("quantity") or 0) - decrement)
            status = "out_of_stock" if quantity <= 0 else batch.get("status", "in_stock")
            self._conn.execute(
                "UPDATE batches SET quantity = ?, status = ? WHERE batch_id = ?",
                (quantity, status, batch["batch_id"]),
            )
            self._conn.commit()
            self._log_operation("batch_out", batch["product_tag_id"], batch["batch_id"])
            return self._get_batch(batch["batch_id"], with_expiry=True)

    def default_product_tag_id(self) -> str:
        with self._lock:
            current = self.current_set()
            default_id = str(current.get("default_product_tag_id") or "").strip()
            if default_id in self._products_by_id:
                return default_id
            ids = self.seasonal_product_ids()
            return ids[0] if ids else ""

    def get_product(self, product_tag_id) -> dict:
        with self._lock:
            product_id = str(product_tag_id or "").strip()
            product = self._products_by_id.get(product_id)
            return copy.deepcopy(product) if product else {}

    def active_products(self) -> list[dict]:
        with self._lock:
            return [
                self.get_product(product_id)
                for product_id in self.seasonal_product_ids()
                if self.get_product(product_id).get("status") == "active"
            ]

    def product_for_record(self, record: dict) -> dict:
        with self._lock:
            product_id = str(record.get("product_tag_id") or "").strip()
            if product_id and product_id in self._products_by_id:
                return self.get_product(product_id)
            kind = str(record.get("kind") or "").strip().lower()
            if kind:
                for product in self.active_products() or self.products():
                    aliases = [
                        product.get("product_tag_id", ""),
                        product.get("display_name", ""),
                        product.get("fruit_kind", ""),
                        product.get("variety", ""),
                    ]
                    visual_profile = product.get("visual_profile") or {}
                    aliases.extend(visual_profile.get("kind_aliases") or [])
                    if kind in {str(alias or "").strip().lower() for alias in aliases}:
                        return copy.deepcopy(product)
            default_id = self.default_product_tag_id()
            return self.get_product(default_id) if default_id else {}

    def _log_operation(self, action, product_tag_id, detail="") -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO operation_log (time, action, product_tag_id, detail)
                VALUES (?, ?, ?, ?)
                """,
                (
                    datetime.now().isoformat(timespec="seconds"),
                    str(action or "").strip(),
                    str(product_tag_id or "").strip(),
                    str(detail or ""),
                ),
            )
            self._conn.commit()

    def _persist(self) -> None:
        return None

    def revision(self) -> int:
        """Monotonic catalog version: max operation_log id. Bumps on any product/batch change."""
        with self._lock:
            row = self._conn.execute("SELECT MAX(id) AS rev FROM operation_log").fetchone()
            value = row["rev"] if row else None
            return int(value or 0)

    def _is_empty(self) -> bool:
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) AS count FROM products").fetchone()
            return int(row["count"] if row else 0) == 0

    def _load_catalog(self, payload: dict) -> None:
        with self._lock:
            product_tags = payload.get("product_tags") or payload.get("products") or []
            active_set = payload.get("active_product_set") or copy.deepcopy(
                DEFAULT_CATALOG["active_product_set"]
            )
            batches = payload.get("batches") or []
            operation_log = payload.get("operation_log") or []
            with self._conn:
                for product in product_tags:
                    normalized = self._normalize_product(product, require_all=True)
                    self._conn.execute(
                        """
                        INSERT OR REPLACE INTO products (
                            product_tag_id, display_name, fruit_kind, variety, origin, status,
                            batch_id, harvest_time, package_time, product_story,
                            consumer_traits, storage_profile, visual_profile
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        self._product_values(normalized),
                    )
                self._conn.execute(
                    """
                    INSERT OR REPLACE INTO config (key, value)
                    VALUES ('active_product_set', ?)
                    """,
                    (
                        self._json_dumps(
                            self._normalize_current_set(active_set, known_products=False)
                        ),
                    ),
                )
                for batch in batches:
                    try:
                        normalized_batch = self._normalize_batch(batch, require_new=False)
                    except ValueError:
                        continue
                    self._conn.execute(
                        """
                        INSERT OR REPLACE INTO batches (
                            batch_id, product_tag_id, quantity, harvest_time,
                            inbound_time, status, note
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            normalized_batch["batch_id"],
                            normalized_batch["product_tag_id"],
                            normalized_batch["quantity"],
                            normalized_batch["harvest_time"],
                            normalized_batch["inbound_time"],
                            normalized_batch["status"],
                            normalized_batch["note"],
                        ),
                    )
                for entry in operation_log:
                    self._conn.execute(
                        """
                        INSERT INTO operation_log (time, action, product_tag_id, detail)
                        VALUES (?, ?, ?, ?)
                        """,
                        (
                            str(entry.get("time") or datetime.now().isoformat(timespec="seconds")),
                            str(entry.get("action") or ""),
                            str(entry.get("product_tag_id") or ""),
                            str(entry.get("detail") or ""),
                        ),
                    )

    def _rebuild_index(self) -> None:
        with self._lock:
            self._products_by_id = {
                product["product_tag_id"]: product
                for product in self.products()
            }

    def _product_from_row(self, row: sqlite3.Row) -> dict:
        product = {
            "product_tag_id": row["product_tag_id"],
            "display_name": row["display_name"],
            "fruit_kind": row["fruit_kind"],
            "variety": row["variety"],
            "origin": row["origin"],
            "status": normalize_product_status(row["status"]),
            "consumer_traits": self._json_loads(row["consumer_traits"], []),
            "storage_profile": self._json_loads(row["storage_profile"], {}),
            "visual_profile": self._json_loads(row["visual_profile"], {}),
        }
        for field in PRODUCT_OPTIONAL_SCALAR_FIELDS:
            value = str(row[field] or "")
            if value:
                product[field] = value
        return product

    def _generate_product_id(self) -> str:
        with self._lock:
            for _ in range(20):
                candidate = "prod_" + secrets.token_hex(3)
                exists = self._conn.execute(
                    "SELECT 1 FROM products WHERE product_tag_id = ?",
                    (candidate,),
                ).fetchone()
                if not exists:
                    return candidate
            raise ValueError("failed to generate a unique product_tag_id")

    def _normalize_product(self, product_tag: dict, require_all: bool) -> dict:
        if not isinstance(product_tag, dict):
            raise ValueError("product must be an object")
        normalized = {}
        product_id = str(product_tag.get("product_tag_id") or "").strip()
        if not product_id:
            product_id = self._generate_product_id()
        normalized["product_tag_id"] = product_id
        for field in PRODUCT_REQUIRED_FIELDS:
            if field == "product_tag_id":
                continue
            value = str(product_tag.get(field) or "").strip()
            if require_all and not value:
                raise ValueError("%s is required" % field)
            normalized[field] = value
        for field in PRODUCT_OPTIONAL_SCALAR_FIELDS:
            normalized[field] = str(product_tag.get(field) or "").strip()
        normalized["status"] = normalize_product_status(product_tag.get("status"))
        traits = product_tag.get("consumer_traits", [])
        if isinstance(traits, str):
            traits = [traits] if traits.strip() else []
        normalized["consumer_traits"] = list(traits or [])
        for field in PRODUCT_OBJECT_FIELDS:
            value = product_tag.get(field) or {}
            normalized[field] = value if isinstance(value, dict) else {}
        return normalized

    def _product_values(self, product: dict) -> tuple:
        return (
            product["product_tag_id"],
            product["display_name"],
            product["fruit_kind"],
            product["variety"],
            product["origin"],
            product["status"],
            product.get("batch_id", ""),
            product.get("harvest_time", ""),
            product.get("package_time", ""),
            product.get("product_story", ""),
            self._json_dumps(product.get("consumer_traits", [])),
            self._json_dumps(product.get("storage_profile", {})),
            self._json_dumps(product.get("visual_profile", {})),
        )

    def _normalize_current_set(
        self,
        active_product_set: dict,
        known_products: bool = True,
    ) -> dict:
        if not isinstance(active_product_set, dict):
            raise ValueError("active_product_set must be an object")
        ids = []
        seen = set()
        for product_id in active_product_set.get("product_tag_ids", []):
            value = str(product_id or "").strip()
            if not value or value in seen:
                continue
            if known_products:
                product = self.get_product(value)
                if not product:
                    raise ValueError("unknown product_tag_id: %s" % value)
                if product.get("status") != "active":
                    raise ValueError("product is not active: %s" % value)
            ids.append(value)
            seen.add(value)
        default_id = str(active_product_set.get("default_product_tag_id") or "").strip()
        if default_id and default_id not in ids:
            raise ValueError("default_product_tag_id must be in product_tag_ids")
        if not default_id and ids:
            default_id = ids[0]
        return {
            "active_set_id": str(active_product_set.get("active_set_id") or "").strip(),
            "name": str(active_product_set.get("name") or "").strip(),
            "product_tag_ids": ids,
            "default_product_tag_id": default_id,
        }

    def _save_current_set(self, active_product_set: dict) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO config (key, value)
                VALUES ('active_product_set', ?)
                """,
                (self._json_dumps(active_product_set),),
            )
            self._conn.commit()

    def _batch_rows(self) -> list[sqlite3.Row]:
        with self._lock:
            return list(self._conn.execute("SELECT * FROM batches ORDER BY batch_id"))

    def _batch_from_row(self, row: sqlite3.Row) -> dict:
        return {
            "batch_id": row["batch_id"],
            "product_tag_id": row["product_tag_id"],
            "quantity": int(row["quantity"] or 0),
            "harvest_time": row["harvest_time"] or "",
            "inbound_time": row["inbound_time"] or "",
            "status": normalize_batch_status(row["status"]),
            "note": row["note"] or "",
        }

    def _normalize_batch(self, batch: dict, require_new: bool) -> dict:
        with self._lock:
            if not isinstance(batch, dict):
                raise ValueError("batch must be an object")
            batch_id = str(batch.get("batch_id") or "").strip()
            product_id = str(batch.get("product_tag_id") or "").strip()
            if not batch_id:
                raise ValueError("batch_id is required")
            if not product_id:
                raise ValueError("product_tag_id is required")
            if require_new and self._conn.execute(
                "SELECT 1 FROM batches WHERE batch_id = ?",
                (batch_id,),
            ).fetchone():
                raise ValueError("batch already exists: %s" % batch_id)
            try:
                quantity = int(batch.get("quantity", 0) or 0)
            except (TypeError, ValueError):
                raise ValueError("quantity must be an integer")
            if quantity < 0:
                raise ValueError("quantity must be non-negative")
            inbound_time = str(batch.get("inbound_time") or "").strip()
            if not inbound_time:
                inbound_time = datetime.now().isoformat(timespec="seconds")
            return {
                "batch_id": batch_id,
                "product_tag_id": product_id,
                "quantity": quantity,
                "harvest_time": str(batch.get("harvest_time") or "").strip(),
                "inbound_time": inbound_time,
                "status": normalize_batch_status(batch.get("status")),
                "note": str(batch.get("note") or "").strip(),
            }

    def _get_batch(self, batch_id: str, with_expiry: bool = False) -> dict:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM batches WHERE batch_id = ?",
                (batch_id,),
            ).fetchone()
            if not row:
                raise ValueError("unknown batch_id: %s" % batch_id)
            batch = self._batch_from_row(row)
            return self._batch_with_expiry(batch) if with_expiry else batch

    def _batch_with_expiry(self, batch: dict) -> dict:
        result = dict(batch)
        status = normalize_batch_status(result.get("status"))
        result["status"] = status
        if status in {"out_of_stock", "archived"}:
            result["is_expired"] = False
            result["is_expiring_soon"] = False
            result["hours_remaining"] = 0
            result["expiry_time"] = ""
            return result
        product = self.get_product(result.get("product_tag_id"))
        base_time = parse_catalog_time(result.get("harvest_time")) or parse_catalog_time(
            result.get("inbound_time")
        )
        storage_profile = product.get("storage_profile") if product else {}
        try:
            room_temp_hours = float((storage_profile or {}).get("room_temp_hours") or 0)
        except (TypeError, ValueError):
            room_temp_hours = 0
        if not product or base_time is None or room_temp_hours <= 0:
            result["is_expired"] = True
            result["is_expiring_soon"] = False
            result["hours_remaining"] = 0
            result["expiry_time"] = ""
            if status == "in_stock":
                result["status"] = "expired"
                self._mark_batch_expired(result["batch_id"])
            return result
        expiry_time = base_time + timedelta(hours=room_temp_hours)
        hours_remaining = (expiry_time - datetime.now()).total_seconds() / 3600
        result["expiry_time"] = expiry_time.isoformat(timespec="seconds")
        result["hours_remaining"] = max(0, hours_remaining)
        result["is_expired"] = hours_remaining <= 0
        result["is_expiring_soon"] = (
            not result["is_expired"] and hours_remaining <= EXPIRING_SOON_HOURS
        )
        if result["is_expired"] and status == "in_stock":
            result["status"] = "expired"
            self._mark_batch_expired(result["batch_id"])
        return result

    def _mark_batch_expired(self, batch_id: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE batches SET status = 'expired' WHERE batch_id = ? AND status = 'in_stock'",
                (batch_id,),
            )
            self._conn.commit()

    def _batch_matches(
        self,
        batch: dict,
        product_tag_id="",
        status="",
        harvest_from="",
        harvest_to="",
        search="",
        seasonal=False,
    ) -> bool:
        product_id = str(product_tag_id or "").strip()
        if product_id and batch.get("product_tag_id") != product_id:
            return False
        if seasonal and not self.is_seasonal_product(batch.get("product_tag_id")):
            return False
        status_value = str(status or "").strip()
        if status_value and batch_state_key(batch) != status_value:
            return False
        harvest_key = catalog_date_key(batch.get("harvest_time"))
        from_key = catalog_date_key(harvest_from)
        to_key = catalog_date_key(harvest_to)
        if from_key and (not harvest_key or harvest_key < from_key):
            return False
        if to_key and (not harvest_key or harvest_key > to_key):
            return False
        needle = str(search or "").strip().lower()
        if needle:
            product = self.get_product(batch.get("product_tag_id"))
            haystack = " ".join(
                str(value or "").lower()
                for value in (
                    batch.get("batch_id"),
                    batch.get("product_tag_id"),
                    batch.get("harvest_time"),
                    batch.get("inbound_time"),
                    batch.get("note"),
                    product.get("display_name"),
                    product.get("fruit_kind"),
                    product.get("variety"),
                    product.get("origin"),
                )
            )
            if needle not in haystack:
                return False
        return True

    def _paginate(self, items: list[dict], page: int, page_size: int) -> list[dict]:
        try:
            size = int(page_size or 0)
        except (TypeError, ValueError):
            size = 0
        if size <= 0:
            return items
        try:
            current_page = int(page or 1)
        except (TypeError, ValueError):
            current_page = 1
        current_page = max(1, current_page)
        start = (current_page - 1) * size
        return items[start:start + size]

    def _json_dumps(self, value: object) -> str:
        return json.dumps(value, ensure_ascii=False, sort_keys=True)

    def _json_loads(self, value: object, default):
        try:
            return json.loads(value) if value else copy.deepcopy(default)
        except (TypeError, json.JSONDecodeError):
            return copy.deepcopy(default)
