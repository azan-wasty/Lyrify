"""The tray's quick menu: where it opens, how a click toggles it, and what the page may call."""
import threading
import time
import types
from pathlib import Path

import pytest

from src.core import app as app_module
from src.core.app import AppCoordinator
from src.models.settings import AppSettings

UI = Path(__file__).parent.parent / "src" / "ui"


def test_menu_opens_beside_the_tray_icon_above_a_bottom_taskbar():
    work = (0, 0, 1920, 1040)                                   # 40 px taskbar along the bottom
    x, y, w, h = AppCoordinator._quick_menu_rect((1800, 1060), work, (360, 640))
    assert (x, y, w, h) == (1552, 392, 360, 640)                # clamped to the right edge, bottom sits above the taskbar
    assert y + h <= work[1] + work[3] - 8


def test_menu_stays_on_a_secondary_monitor_and_shrinks_on_a_short_screen():
    work = (1920, 0, 1366, 728)                                 # laptop screen to the right of the main one
    x, y, w, h = AppCoordinator._quick_menu_rect((2000, 740), work, (360, 640))
    assert x >= 1928 and x + w <= 1920 + 1366 - 8
    assert h == 640 and y >= 8
    short = (0, 0, 1280, 560)
    x, y, w, h = AppCoordinator._quick_menu_rect((600, 570), short, (360, 640))
    assert h == 544 and y == 8                                  # never taller than the screen allows


def _fake_window():
    shown = threading.Event()
    shown.set()
    return types.SimpleNamespace(events=types.SimpleNamespace(shown=shown), destroy=lambda: None)


def _coordinator(monkeypatch):
    monkeypatch.setattr(app_module, "HAS_WEBVIEW", True)
    c = AppCoordinator(settings=AppSettings(mock_mode=True))
    created = []
    monkeypatch.setattr(c, "_create_quick_window", lambda: (created.append(1), setattr(c, "_quick_window", _fake_window())))
    return c, created


def test_tray_click_opens_then_closes_the_menu(monkeypatch):
    c, created = _coordinator(monkeypatch)
    c.toggle_quick_menu()
    assert len(created) == 1 and c._quick_window is not None
    c.toggle_quick_menu()
    assert c._quick_window is None


def test_the_click_that_took_focus_away_does_not_reopen_it(monkeypatch):
    c, created = _coordinator(monkeypatch)
    c._quick_window = _fake_window()
    c.close_quick_menu()                                         # focus left: it closed itself
    c.toggle_quick_menu()                                        # ...and the same tray click arrives
    assert created == []
    c._quick_closed_at = time.monotonic() - 1.0
    c.toggle_quick_menu()
    assert len(created) == 1


def test_a_late_closed_event_from_an_old_menu_does_not_drop_a_new_one(monkeypatch):
    c, _ = _coordinator(monkeypatch)
    old, new = _fake_window(), _fake_window()
    c._quick_window = new
    c._forget_quick_window(old)
    assert c._quick_window is new


def test_the_page_can_close_itself_and_read_volume(monkeypatch):
    c, _ = _coordinator(monkeypatch)
    assert "close_quick_menu" in c.bridge.actions and "get_volume" in c.bridge.actions
    c._quick_window = _fake_window()
    assert c.bridge.close_quick_menu() is True and c._quick_window is None


def test_menu_page_uses_only_calls_the_bridge_has():
    import re
    html = (UI / "menu.html").read_text(encoding="utf-8")
    called = set(re.findall(r"call\('([a-z_]+)'", html))
    from src.core.bridge import UIBridge
    missing = {name for name in called if not callable(getattr(UIBridge, name, None))}
    assert not missing, missing
    assert "text-transform: uppercase" not in html


def test_quick_menu_has_wrong_lyrics_picker_and_share_card():
    html = (UI / "menu.html").read_text(encoding="utf-8")
    assert 'id="wrongLyrics"' in html and 'id="altDrawer"' in html
    assert "call('search_lyrics'" in html and "call('use_lyrics'" in html
    assert 'id="shareCard"' in html and "call('export_lyric_card'" in html


def test_tray_left_click_opens_the_menu_on_windows():
    try:
        from src.core import tray
    except Exception:
        pytest.skip("no tray backend here")
    if tray.IS_MACOS:
        pytest.skip("the macOS status item only shows the list")
    c = AppCoordinator(settings=AppSettings(mock_mode=True))
    items = list(tray.TrayApp(c).build_menu().items)
    assert items[0].default and not items[0].visible
