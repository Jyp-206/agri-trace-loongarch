#!/usr/bin/env python3
"""P17 one-time-token provisioning API.

Listens only on 127.0.0.1; nginx terminates HTTPS and proxies here.
POST /api/provision {token, pubkey, device_name} -> registers a device:
  validates token + pubkey, allocates a unique port, writes a restricted
  authorized_keys line, generates an nginx server block, returns the
  device's public URL and tunnel parameters.

Zero pip — Python 3.12 stdlib only.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import db as db_mod
import provision_core as core
import authorized_keys as ak
import nginx_devices as nginx
from rate_limit import check_rate_limit

VPS_HOST = os.environ.get("P17_VPS_HOST", "<YOUR_VPS_IP>")
TUNNEL_USER = os.environ.get("P17_TUNNEL_USER", "tunnel")
VENDOR_SECRET = os.environ.get("P17_VENDOR_SECRET", "")

MAX_BODY = 8192

# --- PLACEHOLDER_HANDLER ---


def provision_device(payload: dict, conn) -> dict:
    """Core transactional provisioning. Returns response dict or raises ValueError.

    On any failure after authorized_keys/nginx mutation, rolls back fully.
    """
    token = payload.get("token", "")
    pubkey_raw = payload.get("pubkey", "")
    device_name_raw = payload.get("device_name", "")

    core.validate_token_format(token)
    device_name = core.validate_device_name(device_name_raw)
    normalized_pubkey, fingerprint = core.validate_pubkey(pubkey_raw)
    token_hash = core.hash_token(token)

    conn.execute("BEGIN IMMEDIATE")
    prev_keys = None
    device_id = None
    nginx_path = None
    try:
        row = conn.execute(
            "SELECT token_hash, status, expires_at FROM tokens WHERE token_hash=?",
            (token_hash,),
        ).fetchone()
        if not row:
            raise ValueError("token not found")
        if row["status"] != "unused":
            raise ValueError("token already used or revoked")
        if row["expires_at"] <= db_mod.now_ts():
            raise ValueError("token expired")

        # Reject a pubkey already registered to another ACTIVE/DISABLED device.
        dup = conn.execute(
            "SELECT device_id FROM devices WHERE pubkey_fingerprint=? AND status!='revoked'",
            (fingerprint,),
        ).fetchone()
        if dup:
            raise ValueError("pubkey already registered")
        # A revoked device may hold the same fingerprint (UNIQUE column). Free it
        # by nulling the stale fingerprint so re-enrollment of a reused key works.
        conn.execute(
            "UPDATE devices SET pubkey_fingerprint='revoked:'||device_id "
            "WHERE pubkey_fingerprint=? AND status='revoked'",
            (fingerprint,),
        )

        device_id = core.make_device_id(conn)
        assigned_port = core.allocate_port(conn)
        public_url = nginx.device_public_url(device_id)

        conn.execute(
            "INSERT INTO devices(device_id,device_name,pubkey_fingerprint,"
            "assigned_port,public_url,status,provisioned_at) "
            "VALUES(?,?,?,?,?,'active',?)",
            (device_id, device_name, fingerprint, assigned_port,
             public_url, db_mod.now_ts()),
        )
        conn.execute(
            "UPDATE tokens SET status='used', device_id=?, used_at=? "
            "WHERE token_hash=? AND status='unused'",
            (device_id, db_mod.now_ts(), token_hash),
        )

        # Side effects: authorized_keys + nginx. Keep rollback handles.
        line = ak.build_authorized_keys_line(
            normalized_pubkey, device_id, assigned_port, fingerprint
        )
        prev_keys = ak.install_authorized_key(line, device_id, assigned_port)
        nginx_path = nginx.install_device_nginx_config(device_id, assigned_port)
        nginx.nginx_test()
        nginx.nginx_reload()

        conn.execute("COMMIT")
        return {
            "ok": True,
            "device_id": device_id,
            "assigned_port": assigned_port,
            "public_url": public_url,
            "tunnel_user": TUNNEL_USER,
            "vps_host": VPS_HOST,
        }
    except Exception:
        conn.execute("ROLLBACK")
        # Undo side effects in reverse order
        if nginx_path and device_id:
            try:
                nginx.remove_device_nginx_config(device_id)
                nginx.nginx_reload()
            except Exception:
                pass
        if prev_keys is not None:
            try:
                ak.restore_authorized_keys(prev_keys)
            except Exception:
                pass
        raise


class ProvisionHandler(BaseHTTPRequestHandler):
    server_version = "P17Provision/1.0"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.client_address[0], fmt % args))

    def _json(self, code: int, data: dict):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _client_ip(self) -> str:
        # behind nginx; trust X-Real-IP if present
        return self.headers.get("X-Real-IP", self.client_address[0])

    def do_POST(self):
        if self.path == "/api/provision":
            self._handle_provision()
        elif self.path == "/api/revoke-device":
            self._handle_revoke()
        else:
            self._json(404, {"ok": False, "error": "not found"})

    def _handle_provision(self):
        if not check_rate_limit(self._client_ip()):
            self._json(429, {"ok": False, "error": "rate limited"})
            return
        length = int(self.headers.get("Content-Length", 0))
        if length <= 0 or length > MAX_BODY:
            self._json(400, {"ok": False, "error": "invalid body size"})
            return
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            self._json(400, {"ok": False, "error": "invalid JSON"})
            return
        conn = db_mod.connect_db()
        try:
            result = provision_device(payload, conn)
            self._json(200, result)
        except ValueError as exc:
            msg = str(exc)
            code = 409 if "already" in msg else 400
            self._json(code, {"ok": False, "error": msg})
        except Exception as exc:
            self.log_message("provision error: %s", exc)
            self._json(500, {"ok": False, "error": "internal error"})
        finally:
            conn.close()

    def _handle_revoke(self):
        """Revoke a device by device_id. Requires vendor_secret in body."""
        import hmac as _hmac
        length = int(self.headers.get("Content-Length", 0))
        if length <= 0 or length > 512:
            self._json(400, {"ok": False, "error": "invalid body"}); return
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw)
        except Exception:
            self._json(400, {"ok": False, "error": "invalid JSON"}); return
        # Authenticate vendor secret (required when configured)
        if VENDOR_SECRET:
            secret = str(payload.get("vendor_secret", ""))
            if not _hmac.compare_digest(secret, VENDOR_SECRET):
                self._json(401, {"ok": False, "error": "unauthorized"}); return
        device_id = str(payload.get("device_id", "")).strip()
        if not device_id:
            self._json(400, {"ok": False, "error": "device_id required"}); return
        try:
            import revoke_device as rd
            rd.ak = ak
            rd.nginx = nginx
            # 不重置 TUNNEL_UID_GID，保持 main() 设置的值
            # update DB
            conn = db_mod.connect_db()
            row = conn.execute("SELECT device_id FROM devices WHERE device_id=?",
                               (device_id,)).fetchone()
            if not row:
                conn.close()
                self._json(404, {"ok": False, "error": "device not found"}); return
            conn.execute("UPDATE devices SET status='revoked' WHERE device_id=?",
                         (device_id,))
            conn.close()
            ak.remove_device_key(device_id)
            nginx.remove_device_nginx_config(device_id)
            nginx.nginx_test()
            nginx.nginx_reload()
            self._json(200, {"ok": True, "device_id": device_id})
            self.log_message("revoked device %s", device_id)
        except Exception as exc:
            self.log_message("revoke error: %s", exc)
            self._json(500, {"ok": False, "error": str(exc)})

    def do_GET(self):
        if self.path == "/api/health":
            self._json(200, {"ok": True})
            return
        self._json(404, {"ok": False, "error": "not found"})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=19090)
    args = parser.parse_args()

    # Resolve tunnel user uid/gid so authorized_keys is chowned correctly
    try:
        import pwd
        pw = pwd.getpwnam(TUNNEL_USER)
        ak.TUNNEL_UID_GID = (pw.pw_uid, pw.pw_gid)
    except Exception:
        ak.TUNNEL_UID_GID = None

    os.makedirs(os.path.dirname(db_mod.DB_PATH), exist_ok=True)
    conn = db_mod.connect_db()
    db_mod.init_db(conn)
    conn.close()

    httpd = ThreadingHTTPServer((args.host, args.port), ProvisionHandler)
    sys.stderr.write("P17 provisioning API on %s:%d\n" % (args.host, args.port))
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    httpd.server_close()


if __name__ == "__main__":
    main()
