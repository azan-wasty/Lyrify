"""Shared pytest configuration for Lyrify tests."""
from urllib.parse import urlparse

import pytest

from src.core import telemetry


@pytest.fixture(autouse=True)
def disable_live_telemetry(monkeypatch):
    """Prevent any test run from sending analytics pings to the live endpoint.

    Localhost/127.0.0.1 URLs remain allowed so HTTP integration tests in
    test_telemetry.py can verify the client against an in-process test server.
    """
    monkeypatch.setenv("CI", "1")
    real_send_event = telemetry.send_event

    def _safe_send_event(settings, event, url=None, timeout=5.0):
        endpoint = (url or telemetry.telemetry_url()).strip()
        host = (urlparse(endpoint).hostname or "").lower()
        if host not in ("localhost", "127.0.0.1"):
            return False
        return real_send_event(settings, event, url=url, timeout=timeout)

    monkeypatch.setattr(telemetry, "send_event", _safe_send_event)
