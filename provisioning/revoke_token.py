#!/usr/bin/env python3
"""Vendor CLI: revoke an unused provisioning token.

Usage: python3 revoke_token.py --token <plaintext-token>
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import db as db_mod
import provision_core as core


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--token", required=True)
    args = parser.parse_args()

    token_hash = core.hash_token(args.token)
    conn = db_mod.connect_db()
    try:
        cur = conn.execute(
            "UPDATE tokens SET status='revoked' WHERE token_hash=? AND status='unused'",
            (token_hash,),
        )
        if cur.rowcount:
            print("Token revoked.")
        else:
            print("No matching unused token (already used/revoked/not found).")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
