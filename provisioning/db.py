"""SQLite database layer for the P17 provisioning service.

Zero pip dependencies — Python 3.12 stdlib only (sqlite3).
"""
from __future__ import annotations

import sqlite3
import time

DB_PATH = "/var/lib/p17-provision/provision.db"

PORT_MIN = 20000
PORT_MAX = 29999

_SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
  device_id TEXT PRIMARY KEY,
  device_name TEXT NOT NULL,
  pubkey_fingerprint TEXT NOT NULL UNIQUE,
  assigned_port INTEGER NOT NULL UNIQUE CHECK(assigned_port BETWEEN 20000 AND 29999),
  public_url TEXT NOT NULL UNIQUE,
  status TEXT NOT NULL CHECK(status IN ('active','disabled','revoked')),
  provisioned_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS tokens (
  token_hash TEXT PRIMARY KEY,
  batch TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('unused','used','revoked')),
  device_id TEXT,
  used_at INTEGER,
  FOREIGN KEY(device_id) REFERENCES devices(device_id)
);

CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tokens_status_expires ON tokens(status, expires_at);
CREATE INDEX IF NOT EXISTS idx_devices_port ON devices(assigned_port);
"""


def now_ts() -> int:
    return int(time.time())


def connect_db(db_path: str = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(_SCHEMA)
