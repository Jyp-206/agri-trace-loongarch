#!/usr/bin/env python3
"""Vendor CLI: revoke a provisioned device.

Marks the device revoked, removes its restricted authorized_keys line and
its nginx server block, then reloads nginx.

Usage: python3 revoke_device.py --device-id d1a2b3c4d5e6
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import db as db_mod
import authorized_keys as ak
import nginx_devices as nginx


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--device-id", required=True)
    args = parser.parse_args()
    device_id = args.device_id

    try:
        import pwd
        pw = pwd.getpwnam("tunnel")
        ak.TUNNEL_UID_GID = (pw.pw_uid, pw.pw_gid)
    except Exception:
        ak.TUNNEL_UID_GID = None

    conn = db_mod.connect_db()
    try:
        row = conn.execute(
            "SELECT device_id FROM devices WHERE device_id=?", (device_id,)
        ).fetchone()
        if not row:
            print("Device not found:", device_id)
            return
        conn.execute(
            "UPDATE devices SET status='revoked' WHERE device_id=?", (device_id,)
        )
    finally:
        conn.close()

    removed_key = ak.remove_device_key(device_id)
    removed_nginx = nginx.remove_device_nginx_config(device_id)
    try:
        nginx.nginx_test()
        nginx.nginx_reload()
    except Exception as exc:
        print("nginx reload warning:", exc)

    print("Device %s revoked. authorized_keys removed=%s, nginx removed=%s"
          % (device_id, removed_key, removed_nginx))


if __name__ == "__main__":
    main()
