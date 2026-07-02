"""Pure provisioning logic: token hashing, pubkey validation, port allocation.

Kept separate from HTTP/file-system side effects so it can be unit-tested
without a real authorized_keys file or nginx. Stdlib only.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets

from db import PORT_MIN, PORT_MAX, now_ts

_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32,128}$")
_DEVICE_NAME_RE = re.compile(r"^[A-Za-z0-9 ._一-鿿-]{1,64}$")
# Characters that must never appear in a pubkey line (authorized_keys injection)
_PUBKEY_FORBIDDEN = set('\n\r\t"\\;|&`$<>')


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def tokens_match(token: str, stored_hash: str) -> bool:
    return hmac.compare_digest(hash_token(token), stored_hash)


def validate_token_format(token: str) -> None:
    if not isinstance(token, str) or not _TOKEN_RE.match(token):
        raise ValueError("invalid token format")


def validate_device_name(device_name: str) -> str:
    name = str(device_name or "").strip()
    if not _DEVICE_NAME_RE.match(name):
        raise ValueError("invalid device name")
    return name


def validate_pubkey(pubkey: str) -> tuple[str, str]:
    """Return (normalized_pubkey, fingerprint). Raise ValueError if unsafe.

    Only ssh-ed25519 single-line keys are accepted. Any character that could
    inject authorized_keys options or shell metacharacters is rejected.
    """
    raw = str(pubkey or "")
    if any(c in _PUBKEY_FORBIDDEN for c in raw):
        raise ValueError("pubkey contains forbidden characters")
    parts = raw.strip().split()
    if len(parts) < 2:
        raise ValueError("pubkey malformed")
    key_type, key_b64 = parts[0], parts[1]
    if key_type != "ssh-ed25519":
        raise ValueError("only ssh-ed25519 keys are accepted")
    try:
        blob = base64.b64decode(key_b64, validate=True)
    except (ValueError, Exception):
        raise ValueError("pubkey base64 invalid")
    # An ed25519 key blob begins with the algorithm name length-prefixed.
    if b"ssh-ed25519" not in blob[:20]:
        raise ValueError("pubkey blob mismatch")
    digest = hashlib.sha256(blob).digest()
    fingerprint = "SHA256:" + base64.b64encode(digest).decode("ascii").rstrip("=")
    return "ssh-ed25519 " + key_b64, fingerprint


def make_device_id(conn) -> str:
    for _ in range(50):
        candidate = "d" + secrets.token_hex(6)
        row = conn.execute(
            "SELECT 1 FROM devices WHERE device_id=?", (candidate,)
        ).fetchone()
        if not row:
            return candidate
    raise RuntimeError("could not allocate device_id")


def allocate_port(conn) -> int:
    """Allocate a unique port in [PORT_MIN, PORT_MAX]. Caller holds a transaction.

    Scans forward from last_port+1, wraps around, skips ports already used by
    active/disabled devices. Updates settings.last_port.
    """
    used = {
        r["assigned_port"]
        for r in conn.execute(
            "SELECT assigned_port FROM devices WHERE status IN ('active','disabled')"
        ).fetchall()
    }
    row = conn.execute("SELECT value FROM settings WHERE key='last_port'").fetchone()
    last_port = int(row["value"]) if row else (PORT_MIN - 1)
    span = PORT_MAX - PORT_MIN + 1
    for offset in range(1, span + 1):
        candidate = PORT_MIN + ((last_port - PORT_MIN + offset) % span)
        if candidate not in used:
            conn.execute(
                "INSERT INTO settings(key,value) VALUES('last_port',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(candidate),),
            )
            return candidate
    raise RuntimeError("no ports available")
