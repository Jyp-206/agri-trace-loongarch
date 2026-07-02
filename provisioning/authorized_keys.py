"""Safe atomic updates to the tunnel user's authorized_keys file.

Uses fcntl flock + temp file + os.replace so concurrent provisioning cannot
corrupt the file. Stdlib only.
"""
from __future__ import annotations

import fcntl
import os
import tempfile

AUTHORIZED_KEYS_PATH = "/home/tunnel/.ssh/authorized_keys"
AUTHORIZED_KEYS_LOCK = "/var/lock/p17-authorized-keys.lock"
TUNNEL_UID_GID: tuple[int, int] | None = None  # set at runtime; None = leave as-is


def build_authorized_keys_line(
    pubkey: str, device_id: str, port: int, fingerprint: str
) -> str:
    """Build a restricted authorized_keys line locked to one forward port."""
    opts = (
        'restrict,port-forwarding,no-pty,no-agent-forwarding,'
        'no-X11-forwarding,'
        'permitlisten="127.0.0.1:%d"' % port
    )
    comment = "p17-device=%s port=%d fp=%s" % (device_id, port, fingerprint)
    return "%s %s %s" % (opts, pubkey, comment)


def _get_tunnel_uid_gid() -> tuple[int, int] | None:
    """Resolve tunnel user uid/gid, falling back to module-level override."""
    if TUNNEL_UID_GID is not None:
        return TUNNEL_UID_GID
    try:
        import pwd
        pw = pwd.getpwnam("tunnel")
        return pw.pw_uid, pw.pw_gid
    except Exception:
        return None


def _atomic_write(path: str, content: bytes, lock_dir: str) -> None:
    fd, tmp_path = tempfile.mkstemp(prefix=".authorized_keys.", dir=lock_dir)
    try:
        os.write(fd, content)
        os.fsync(fd)
        os.close(fd)
        ug = _get_tunnel_uid_gid()
        if ug is not None:
            os.chown(tmp_path, ug[0], ug[1])
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, path)
        dir_fd = os.open(lock_dir, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except Exception:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


def install_authorized_key(
    line: str, device_id: str, port: int,
    keys_path: str | None = None,
    lock_path: str | None = None,
) -> bytes:
    """Append a device key line; return previous file bytes for rollback.

    Removes any stale line for the same device_id or port before appending,
    so re-provisioning replaces rather than duplicates.
    """
    keys_path = keys_path or AUTHORIZED_KEYS_PATH
    lock_path = lock_path or AUTHORIZED_KEYS_LOCK
    lock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        previous = b""
        if os.path.exists(keys_path):
            with open(keys_path, "rb") as f:
                previous = f.read()
        text = previous.decode("utf-8") if previous else ""
        kept = []
        marker_dev = "p17-device=%s " % device_id
        marker_port = "port=%d " % port
        for existing in text.splitlines():
            if marker_dev in existing or marker_port in existing:
                continue  # drop stale entry for same device/port
            if existing.strip():
                kept.append(existing)
        kept.append(line)
        new_content = ("\n".join(kept) + "\n").encode("utf-8")
        keys_dir = os.path.dirname(keys_path)
        _atomic_write(keys_path, new_content, keys_dir)
        return previous
    finally:
        fcntl.flock(lock_fd, fcntl.LOCK_UN)
        os.close(lock_fd)


def remove_device_key(
    device_id: str,
    keys_path: str | None = None,
    lock_path: str | None = None,
) -> bool:
    """Remove the authorized_keys line(s) for a device. Return True if removed."""
    keys_path = keys_path or AUTHORIZED_KEYS_PATH
    lock_path = lock_path or AUTHORIZED_KEYS_LOCK
    lock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        if not os.path.exists(keys_path):
            return False
        with open(keys_path, "rb") as f:
            text = f.read().decode("utf-8")
        marker_dev = "p17-device=%s " % device_id
        kept = [ln for ln in text.splitlines() if ln.strip() and marker_dev not in ln]
        removed = len(kept) != len([ln for ln in text.splitlines() if ln.strip()])
        new_content = ("\n".join(kept) + ("\n" if kept else "")).encode("utf-8")
        _atomic_write(keys_path, new_content, os.path.dirname(keys_path))
        return removed
    finally:
        fcntl.flock(lock_fd, fcntl.LOCK_UN)
        os.close(lock_fd)


def restore_authorized_keys(
    previous: bytes,
    keys_path: str | None = None,
    lock_path: str | None = None,
) -> None:
    """Restore a previous authorized_keys snapshot (rollback on failure)."""
    keys_path = keys_path or AUTHORIZED_KEYS_PATH
    lock_path = lock_path or AUTHORIZED_KEYS_LOCK
    lock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        _atomic_write(keys_path, previous, os.path.dirname(keys_path))
    finally:
        fcntl.flock(lock_fd, fcntl.LOCK_UN)
        os.close(lock_fd)
