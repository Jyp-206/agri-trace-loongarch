"""Unit tests for provisioning core logic + authorized_keys file routine.

Stdlib unittest only. Uses in-memory sqlite and tempfile so no real
authorized_keys or nginx is touched.

Run: python3 -m unittest discover -s tests -v
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db as db_mod
import provision_core as core
import authorized_keys as ak

# A real ssh-ed25519 public key (generated for tests; not used anywhere live)
VALID_ED25519 = (
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIPoJ2qcjWwQEoWXDDiUABg9gViGXxPiroLrqCxHYL9f4"
)


class PubkeyValidationTests(unittest.TestCase):
    def test_accepts_real_ed25519(self):
        norm, fp = core.validate_pubkey(VALID_ED25519)
        self.assertTrue(norm.startswith("ssh-ed25519 "))
        self.assertTrue(fp.startswith("SHA256:"))

    def test_accepts_with_comment(self):
        norm, fp = core.validate_pubkey(VALID_ED25519 + " someuser@host")
        self.assertEqual(norm, VALID_ED25519)

    def test_rejects_newline(self):
        with self.assertRaises(ValueError):
            core.validate_pubkey(VALID_ED25519 + "\nmalicious")

    def test_rejects_ssh_rsa(self):
        with self.assertRaises(ValueError):
            core.validate_pubkey("ssh-rsa AAAAB3NzaC1yc2E")

    def test_rejects_quotes_and_metachars(self):
        for bad in ['"', "\\", ";", "|", "&", "`", "$", "<", ">"]:
            with self.assertRaises(ValueError):
                core.validate_pubkey(VALID_ED25519 + bad)

    def test_rejects_authorized_keys_options_prefix(self):
        with self.assertRaises(ValueError):
            core.validate_pubkey('restrict,command="x" ' + VALID_ED25519)


class TokenTests(unittest.TestCase):
    def test_hash_and_compare(self):
        token = "abc123_-ABCDEFGHIJKLMNOPQRSTUVWXYZ012345"
        h = core.hash_token(token)
        self.assertTrue(core.tokens_match(token, h))
        self.assertFalse(core.tokens_match("wrong" + token, h))

    def test_plaintext_not_recoverable(self):
        token = "x" * 40
        h = core.hash_token(token)
        self.assertNotIn(token, h)
        self.assertEqual(len(h), 64)  # sha256 hex

    def test_token_format_validation(self):
        core.validate_token_format("a" * 32)
        with self.assertRaises(ValueError):
            core.validate_token_format("short")
        with self.assertRaises(ValueError):
            core.validate_token_format("has spaces " + "a" * 30)


class PortAllocationTests(unittest.TestCase):
    def setUp(self):
        self.conn = db_mod.connect_db(":memory:")
        db_mod.init_db(self.conn)

    def tearDown(self):
        self.conn.close()

    def _add_device(self, did, port):
        self.conn.execute(
            "INSERT INTO devices(device_id,device_name,pubkey_fingerprint,"
            "assigned_port,public_url,status,provisioned_at) "
            "VALUES(?,?,?,?,?,'active',?)",
            (did, did, "fp-" + did, port, "https://%s.x" % did, db_mod.now_ts()),
        )

    def test_empty_db_returns_min(self):
        self.assertEqual(core.allocate_port(self.conn), db_mod.PORT_MIN)

    def test_increments(self):
        p1 = core.allocate_port(self.conn)
        self._add_device("d1", p1)
        p2 = core.allocate_port(self.conn)
        self.assertEqual(p2, db_mod.PORT_MIN + 1)

    def test_skips_used_ports(self):
        # occupy MIN and MIN+1, last_port pointer at MIN-1 forces scan
        self._add_device("d1", db_mod.PORT_MIN)
        self._add_device("d2", db_mod.PORT_MIN + 1)
        p = core.allocate_port(self.conn)
        self.assertEqual(p, db_mod.PORT_MIN + 2)

    def test_full_range_raises(self):
        # Shrink range artificially by occupying everything via monkeypatch
        original_max = db_mod.PORT_MAX
        try:
            core.PORT_MAX = db_mod.PORT_MIN  # single slot
            self._add_device("d1", db_mod.PORT_MIN)
            with self.assertRaises(RuntimeError):
                core.allocate_port(self.conn)
        finally:
            core.PORT_MAX = original_max


class AuthorizedKeysTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.keys = os.path.join(self.dir, "authorized_keys")
        self.lock = os.path.join(self.dir, "ak.lock")
        # simulate the layer-1 demo line already present
        self.demo_line = (
            'restrict,port-forwarding,no-pty,no-agent-forwarding,'
            'no-X11-forwarding,command="/bin/false",permitlisten="127.0.0.1:18080" '
            + VALID_ED25519 + " p17-demo-board"
        )
        with open(self.keys, "w") as f:
            f.write(self.demo_line + "\n")
        ak.TUNNEL_UID_GID = None  # don't chown in tests

    def _line(self, did, port):
        return ak.build_authorized_keys_line(VALID_ED25519, did, port, "SHA256:fp")

    def _read(self, binary=False):
        mode = "rb" if binary else "r"
        with open(self.keys, mode) as f:
            return f.read()

    def test_demo_line_preserved_on_append(self):
        ak.install_authorized_key(self._line("dabc", 20000), "dabc", 20000,
                                  keys_path=self.keys, lock_path=self.lock)
        content = self._read()
        self.assertIn("p17-demo-board", content)
        self.assertIn("p17-device=dabc", content)

    def test_reprovision_replaces_same_device(self):
        ak.install_authorized_key(self._line("dabc", 20000), "dabc", 20000,
                                  keys_path=self.keys, lock_path=self.lock)
        ak.install_authorized_key(self._line("dabc", 20005), "dabc", 20005,
                                  keys_path=self.keys, lock_path=self.lock)
        content = self._read()
        self.assertEqual(content.count("p17-device=dabc"), 1)
        self.assertIn("127.0.0.1:20005", content)
        self.assertNotIn("127.0.0.1:20000", content)

    def test_file_ends_with_single_newline(self):
        ak.install_authorized_key(self._line("dabc", 20000), "dabc", 20000,
                                  keys_path=self.keys, lock_path=self.lock)
        content = self._read(binary=True)
        self.assertTrue(content.endswith(b"\n"))
        self.assertFalse(content.endswith(b"\n\n"))

    def test_permissions_0600(self):
        ak.install_authorized_key(self._line("dabc", 20000), "dabc", 20000,
                                  keys_path=self.keys, lock_path=self.lock)
        mode = os.stat(self.keys).st_mode & 0o777
        self.assertEqual(mode, 0o600)

    def test_remove_device_key(self):
        ak.install_authorized_key(self._line("dabc", 20000), "dabc", 20000,
                                  keys_path=self.keys, lock_path=self.lock)
        removed = ak.remove_device_key("dabc", keys_path=self.keys, lock_path=self.lock)
        self.assertTrue(removed)
        content = self._read()
        self.assertNotIn("p17-device=dabc", content)
        self.assertIn("p17-demo-board", content)  # demo still safe

    def test_rollback_restore(self):
        prev = ak.install_authorized_key(self._line("dabc", 20000), "dabc", 20000,
                                         keys_path=self.keys, lock_path=self.lock)
        ak.restore_authorized_keys(prev, keys_path=self.keys, lock_path=self.lock)
        content = self._read()
        self.assertNotIn("p17-device=dabc", content)
        self.assertIn("p17-demo-board", content)


class NginxFailoverTemplateTests(unittest.TestCase):
    """模块3: nginx 故障转移模板。板端为主上游, 云端汇聚为 backup。"""

    def setUp(self):
        import nginx_devices as nginx
        self.nginx = nginx

    def test_legacy_block_unchanged_without_fallback(self):
        block = self.nginx.render_device_server_block("dabc123", 20001)
        # 不给 fallback_port → 保持原单上游, 不引入 upstream/backup/next_upstream。
        self.assertIn("proxy_pass http://127.0.0.1:20001;", block)
        self.assertNotIn("upstream ", block)
        self.assertNotIn("backup", block)
        self.assertNotIn("proxy_next_upstream", block)

    def test_fallback_block_has_upstream_with_backup(self):
        block = self.nginx.render_device_server_block("dabc123", 20001, 19091)
        # upstream 块在文件顶部, 板端为主、云端 backup。
        self.assertIn("upstream device_dabc123 {", block)
        self.assertIn("server 127.0.0.1:20001;", block)
        self.assertIn("server 127.0.0.1:19091 backup;", block)
        # location 走 upstream 名, 而非直连端口。
        self.assertIn("proxy_pass http://device_dabc123;", block)
        # 故障自动转移指令齐全。
        self.assertIn("proxy_next_upstream error timeout http_502 http_503;", block)
        self.assertIn("proxy_next_upstream_tries 2;", block)
        # upstream 出现在 server 之前(nginx 要求 upstream 在 http 上下文顶层)。
        self.assertLess(block.index("upstream device_dabc123"), block.index("server {"))

    def test_upstream_name_sanitizes_hyphens(self):
        # nginx upstream 名不应含连字符; device-1 → device_device_1。
        block = self.nginx.render_device_server_block("device-1", 20002, 19091)
        self.assertIn("upstream device_device_1 {", block)
        self.assertIn("proxy_pass http://device_device_1;", block)

    def test_aggregator_fallback_port_from_env(self):
        old = os.environ.get("P17_AGGREGATOR_PORT")
        try:
            os.environ["P17_AGGREGATOR_PORT"] = "19091"
            self.assertEqual(self.nginx.aggregator_fallback_port(), 19091)
            os.environ["P17_AGGREGATOR_PORT"] = ""
            self.assertIsNone(self.nginx.aggregator_fallback_port())
            os.environ["P17_AGGREGATOR_PORT"] = "not-a-number"
            self.assertIsNone(self.nginx.aggregator_fallback_port())
        finally:
            if old is None:
                os.environ.pop("P17_AGGREGATOR_PORT", None)
            else:
                os.environ["P17_AGGREGATOR_PORT"] = old

    def test_install_uses_env_fallback_port(self):
        import tempfile as _tf
        old_dir = self.nginx.NGINX_DEVICES_DIR
        old_port = os.environ.get("P17_AGGREGATOR_PORT")
        tmp = _tf.mkdtemp()
        try:
            self.nginx.NGINX_DEVICES_DIR = tmp
            os.environ["P17_AGGREGATOR_PORT"] = "19091"
            path = self.nginx.install_device_nginx_config("dabc123", 20001)
            content = open(path, encoding="utf-8").read()
            self.assertIn("server 127.0.0.1:19091 backup;", content)
            self.assertIn("proxy_pass http://device_dabc123;", content)
        finally:
            self.nginx.NGINX_DEVICES_DIR = old_dir
            if old_port is None:
                os.environ.pop("P17_AGGREGATOR_PORT", None)
            else:
                os.environ["P17_AGGREGATOR_PORT"] = old_port
            import shutil as _sh
            _sh.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
