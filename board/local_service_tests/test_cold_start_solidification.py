import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def first_existing_path(*paths: Path) -> Path:
    for path in paths:
        if path.exists():
            return path
    return paths[0]


DEMO = first_existing_path(
    ROOT / "04_board_local_service" / "board_local_demo_freeze",
    ROOT / "board" / "local_service_freeze",
)


class BoardColdStartSolidificationTest(unittest.TestCase):
    def read_demo_script(self, name: str) -> str:
        return (DEMO / name).read_text(encoding="utf-8")

    def test_installer_creates_qt_client_systemd_unit(self):
        script = self.read_demo_script("install_board_local_systemd_service.sh")

        self.assertIn("CLIENT_UNIT=/etc/systemd/system/board-local-client.service", script)
        self.assertIn("Description=Board local Qt capture client", script)
        self.assertIn("After=board-local-demo.service", script)
        self.assertIn("Requires=board-local-demo.service", script)
        self.assertIn("http://127.0.0.1:8080/status", script)
        self.assertIn("ExecStart=/root/project/preView_board_local_demo_freeze/run_board_local_client.sh", script)
        self.assertIn("Restart=always", script)
        self.assertIn("client_stdout.log", script)
        self.assertIn("systemctl enable board-local-client.service", script)

    def test_uninstaller_removes_qt_client_systemd_unit(self):
        script = self.read_demo_script("uninstall_board_local_systemd_service.sh")

        self.assertIn("CLIENT_UNIT=/etc/systemd/system/board-local-client.service", script)
        self.assertIn("systemctl stop board-local-client.service", script)
        self.assertIn("systemctl disable board-local-client.service", script)
        self.assertIn("board-local-client.service.removed_", script)
        self.assertIn('rm -f "$CLIENT_UNIT"', script)

    def test_cold_start_check_covers_board_readiness(self):
        script_path = DEMO / "cold_start_check.sh"
        self.assertTrue(script_path.is_file(), "cold_start_check.sh must exist")
        script = script_path.read_text(encoding="utf-8")

        required_patterns = [
            "COLD_START_STATUS=PASS",
            "COLD_START_STATUS=FAIL",
            "board-local-demo.service",
            "board-local-client.service",
            "http://127.0.0.1:8080/status",
            "p17_sync_configured",
            "p17_sync_required",
            "p17_laptop_base_url",
            "time_valid",
            "/dev/video0",
            "/dev/usb/lp0",
            "run_board_local_client.sh",
            "preView",
            "logs/cold_start_check.log",
        ]
        for pattern in required_patterns:
            self.assertIn(pattern, script)

    def test_cold_start_check_is_packaged_in_staging(self):
        staging_script = first_existing_path(
            ROOT
            / "_task_workflow"
            / "staging"
            / "p17_coldstart_systemd_fix_20260517_1940"
            / "cold_start_check.sh",
            DEMO / "cold_start_check.sh",
        )
        self.assertTrue(staging_script.is_file(), "staging package must include cold_start_check.sh")

    def test_snapshot_capture_is_serialized_for_single_camera_device(self):
        service = self.read_demo_script("p12_3_board_local_server_qr.py")

        self.assertIn("import threading", service)
        self.assertIn("SNAPSHOT_LOCK = threading.Lock()", service)
        self.assertIn("with SNAPSHOT_LOCK:", service)
        self.assertLess(service.index("with SNAPSHOT_LOCK:"), service.index("subprocess.run("))

    def test_print_rejects_stale_latest_qr_for_different_record(self):
        service = self.read_demo_script("p12_3_board_local_server_qr.py")

        self.assertIn("expected_record_id", service)
        self.assertIn("latest QR payload does not match current record", service)
        self.assertIn('request_payload.get("record_id")', service)


if __name__ == "__main__":
    unittest.main()
