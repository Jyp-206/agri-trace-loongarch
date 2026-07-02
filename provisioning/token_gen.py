#!/usr/bin/env python3
"""Vendor CLI: generate one-time provisioning tokens.

Stores only SHA-256 hashes; prints plaintext tokens once. Stdlib only.

Usage:
  python3 token_gen.py --batch 2026-06-demo --count 10 --days 30
"""
from __future__ import annotations

import argparse
import os
import secrets
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import db as db_mod
import provision_core as core


def generate_tokens(conn, batch: str, count: int, expires_at: int) -> list[str]:
    tokens = []
    created = db_mod.now_ts()
    for _ in range(count):
        token = secrets.token_urlsafe(32)
        token_hash = core.hash_token(token)
        conn.execute(
            "INSERT INTO tokens(token_hash,batch,created_at,expires_at,status) "
            "VALUES(?,?,?,?,'unused')",
            (token_hash, batch, created, expires_at),
        )
        tokens.append(token)
    return tokens


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--batch", required=True)
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--days", type=int, default=30)
    args = parser.parse_args()

    expires_at = db_mod.now_ts() + args.days * 86400
    os.makedirs(os.path.dirname(db_mod.DB_PATH), exist_ok=True)
    conn = db_mod.connect_db()
    db_mod.init_db(conn)
    try:
        tokens = generate_tokens(conn, args.batch, args.count, expires_at)
    finally:
        conn.close()

    expires_iso = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(expires_at))
    sys.stderr.write("Generated %d token(s) for batch %s (expire %s):\n"
                     % (len(tokens), args.batch, expires_iso))
    print("batch,token,expires_at")
    for t in tokens:
        print("%s,%s,%s" % (args.batch, t, expires_iso))


if __name__ == "__main__":
    main()
