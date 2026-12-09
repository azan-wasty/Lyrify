import json
import threading
import time
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from src.core.app import AppCoordinator
from src.core.telemetry import (
    CURRENT_TELEMETRY_NOTICE_VERSION,
    build_payload,
    ensure_install_id,
    maybe_send_telemetry,
)
from src.models.settings import AppSettings
from src.version import APP_VERSION


class _CaptureHandler(BaseHTTPRequestHandler):
    received = []

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8")
        self.__class__.received.append(json.loads(raw))
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok":true}')

    def log_message(self, format, *args):
        pass


class TestTelemetry(unittest.TestCase):
    def test_ensure_install_id_generates_and_preserves_uuid(self):
        s = AppSettings()
        first = ensure_install_id(s)
        uuid.UUID(first)
        self.assertEqual(s.install_id, first)
        self.assertEqual(ensure_install_id(s), first)

        s.install_id = "not-a-uuid"
        regenerated = ensure_install_id(s)
        uuid.UUID(regenerated)
        self.assertNotEqual(regenerated, "not-a-uuid")

    def test_waits_for_notice_acknowledgement(self):
        s = AppSettings(telemetry_enabled=True, telemetry_notice_version=0)
        self.assertIsNone(maybe_send_telemetry(s, async_send=False))

    def test_respects_opt_out(self):
        s = AppSettings(
            telemetry_enabled=False,
            telemetry_notice_version=CURRENT_TELEMETRY_NOTICE_VERSION,
        )
        self.assertIsNone(maybe_send_telemetry(s, async_send=False))

    def test_install_and_daily_ping_over_http(self):
        _CaptureHandler.received = []
        server = HTTPServer(("127.0.0.1", 0), _CaptureHandler)
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            url = f"http://127.0.0.1:{port}/api/ping"
            s = AppSettings(
                telemetry_enabled=True,
                telemetry_notice_version=CURRENT_TELEMETRY_NOTICE_VERSION,
            )
            saved = []
            ev1 = maybe_send_telemetry(s, save_fn=lambda: saved.append(True), async_send=False, url=url)
            self.assertEqual(ev1, "install")
            self.assertEqual(len(saved), 1)
            self.assertEqual(len(_CaptureHandler.received), 1)
            self.assertEqual(_CaptureHandler.received[0]["event"], "install")
            self.assertEqual(_CaptureHandler.received[0]["version"], APP_VERSION)

            # Second immediate call should be skipped (same version, < 24h)
            ev2 = maybe_send_telemetry(s, async_send=False, url=url)
            self.assertIsNone(ev2)
            self.assertEqual(len(_CaptureHandler.received), 1)

            # Age last_telemetry_ping by > 24h -> daily ping
            s.last_telemetry_ping = time.time() - 90000
            ev3 = maybe_send_telemetry(s, async_send=False, url=url)
            self.assertEqual(ev3, "ping")
            self.assertEqual(len(_CaptureHandler.received), 2)
            self.assertEqual(_CaptureHandler.received[1]["event"], "ping")
        finally:
            server.shutdown()
            server.server_close()

    def test_payload_contains_no_song_or_personal_fields(self):
        s = AppSettings()
        payload = build_payload(s, "install")
        self.assertEqual(set(payload.keys()), {"install_id", "event", "version", "platform"})

    def test_notice_action_opt_out_and_accept(self):
        with patch("src.core.app.maybe_send_telemetry") as mock_send:
            c1 = AppCoordinator(settings=AppSettings(mock_mode=True, welcomed=True, telemetry_notice_version=0))
            self.assertTrue(c1.telemetry_notice_action("opt_out"))
            self.assertFalse(c1.settings.telemetry_enabled)
            self.assertEqual(c1.settings.telemetry_notice_version, CURRENT_TELEMETRY_NOTICE_VERSION)

            c2 = AppCoordinator(settings=AppSettings(mock_mode=True, welcomed=True, telemetry_notice_version=0))
            self.assertTrue(c2.telemetry_notice_action("accept"))
            self.assertTrue(c2.settings.telemetry_enabled)
            self.assertEqual(c2.settings.telemetry_notice_version, CURRENT_TELEMETRY_NOTICE_VERSION)
            self.assertGreaterEqual(mock_send.call_count, 1)

    def test_welcome_action_marks_notice_seen(self):
        with patch("src.core.app.maybe_send_telemetry"):
            c = AppCoordinator(settings=AppSettings(mock_mode=True, welcomed=False, telemetry_notice_version=0))
            self.assertTrue(c.welcome_action("done"))
            self.assertTrue(c.settings.welcomed)
            self.assertEqual(c.settings.telemetry_notice_version, CURRENT_TELEMETRY_NOTICE_VERSION)

    def test_ui_files_exist_and_wire_telemetry(self):
        root = Path(__file__).resolve().parent.parent
        notice_html = (root / "src" / "ui" / "telemetry_notice.html").read_text(encoding="utf-8")
        self.assertIn("telemetry_notice_action", notice_html)
        settings_html = (root / "src" / "ui" / "settings.html").read_text(encoding="utf-8")
        self.assertIn('data-setting="telemetry_enabled"', settings_html)
        welcome_html = (root / "src" / "ui" / "welcome.html").read_text(encoding="utf-8")
        self.assertIn("telemetryEnabled", welcome_html)


if __name__ == "__main__":
    unittest.main()
