"""Anonymous usage count for Lyrify (unique installs and app version only).

No song titles, artists, audio, hardware IDs, or personal information are ever
collected or sent. Users see a one-time notice on first boot of this version
and can opt out at any time in Settings -> Behaviour -> Privacy.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from typing import Callable, Optional
from urllib.parse import urlparse

from src.version import APP_NAME, APP_VERSION

log = logging.getLogger(__name__)

CURRENT_TELEMETRY_NOTICE_VERSION = 1
DEFAULT_TELEMETRY_URL = "https://lyrify-nine.vercel.app/api/ping"
DAILY_INTERVAL_S = 86400
VALID_EVENTS = frozenset({"install", "ping"})


def telemetry_url() -> str:
    return (os.environ.get("LYRIFY_TELEMETRY_URL") or DEFAULT_TELEMETRY_URL).strip()


def is_valid_endpoint(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except Exception:
        return False
    if parsed.scheme == "https" and parsed.netloc:
        return True
    host = (parsed.hostname or "").lower()
    return parsed.scheme == "http" and host in ("localhost", "127.0.0.1")


def platform_name() -> str:
    if sys.platform == "darwin":
        return "macos"
    if sys.platform.startswith("win"):
        return "windows"
    return sys.platform


def ensure_install_id(settings) -> str:
    """Return the existing random install UUID or generate a new one."""
    existing = str(getattr(settings, "install_id", "") or "").strip()
    if existing:
        try:
            uuid.UUID(existing)
            return existing
        except ValueError:
            pass
    new_id = str(uuid.uuid4())
    settings.install_id = new_id
    return new_id


def build_payload(settings, event: str) -> dict:
    return {
        "install_id": ensure_install_id(settings),
        "event": event,
        "version": APP_VERSION,
        "platform": platform_name(),
    }


def send_event(settings, event: str, url: Optional[str] = None, timeout: float = 5.0) -> bool:
    """Send one anonymous usage event. Never raises."""
    if not getattr(settings, "telemetry_enabled", True):
        return False
    if event not in VALID_EVENTS:
        return False
    endpoint = (url or telemetry_url()).strip()
    if not is_valid_endpoint(endpoint):
        log.debug("Skipping telemetry: invalid endpoint %r", endpoint)
        return False

    body = json.dumps(build_payload(settings, event)).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "User-Agent": f"{APP_NAME}/{APP_VERSION}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= getattr(resp, "status", 200) < 300
    except (urllib.error.URLError, OSError, ValueError) as exc:
        log.debug("Telemetry ping skipped (%s)", exc)
        return False


def maybe_send_telemetry(
    settings,
    save_fn: Optional[Callable[[], None]] = None,
    async_send: bool = True,
    url: Optional[str] = None,
) -> Optional[str]:
    """Send an 'install' (once per version) or daily 'ping' when enabled and acknowledged."""
    if not getattr(settings, "telemetry_enabled", True):
        return None
    if getattr(settings, "telemetry_notice_version", 0) < CURRENT_TELEMETRY_NOTICE_VERSION:
        return None
    if url is None and (os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS")):
        return None

    ensure_install_id(settings)
    now = time.time()
    last_version = str(getattr(settings, "last_telemetry_version", "") or "")
    last_ping = float(getattr(settings, "last_telemetry_ping", 0.0) or 0.0)

    if last_version != APP_VERSION:
        event = "install"
    elif now - last_ping >= DAILY_INTERVAL_S:
        event = "ping"
    else:
        return None

    settings.last_telemetry_version = APP_VERSION
    settings.last_telemetry_ping = now
    if save_fn is not None:
        try:
            save_fn()
        except Exception:
            log.debug("Saving telemetry state failed", exc_info=True)

    if async_send:
        threading.Thread(
            target=send_event,
            args=(settings, event, url),
            daemon=True,
            name="telemetry-ping",
        ).start()
    else:
        send_event(settings, event, url=url)
    return event
