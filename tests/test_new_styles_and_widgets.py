"""Tests for new competitor-inspired lyric styles and music/lyrics widget fixes."""
import re
import threading
import types
from pathlib import Path

from src.core import app as app_module
from src.core.app import AppCoordinator, STYLE_LABELS
from src.core.bridge import UIBridge
from src.models.settings import AppSettings, DisplayMode, DisplayStyle

ROOT = Path(__file__).parent.parent
UI = ROOT / "src" / "ui"
CSS = (UI / "style.css").read_text(encoding="utf-8")
JS = (UI / "app.js").read_text(encoding="utf-8")


def test_new_styles_are_registered_across_python_js_and_css():
    for name, css_cls in (
        ("MESSAGES", "style-messages"),
        ("SCROLL", "style-scroll"),
        ("NOTES", "style-notes"),
        ("EDITORIAL", "style-editorial"),
    ):
        assert hasattr(DisplayStyle, name)
        assert name in STYLE_LABELS
        assert f"{name}: '{css_cls}'" in JS
        assert f"case '{name}':" in JS
        assert f".{css_cls} " in CSS


def test_icon_rect_remembers_negative_monitor_coords_and_clamps_offscreen(monkeypatch):
    c = AppCoordinator(settings=AppSettings(mock_mode=True))
    # Two monitors: left secondary (-1920..0) and primary (0..1920)
    monkeypatch.setattr(app_module.system, "list_monitors", lambda: [
        {"x": -1920, "y": 0, "w": 1920, "h": 1080, "label": "Left"},
        {"x": 0, "y": 0, "w": 1920, "h": 1080, "label": "Main"},
    ])
    monkeypatch.setattr(c, "_dpi_scale", lambda: 1.0)
    monkeypatch.setattr(c, "_monitor_rect_dip", lambda: (0, 0, 1920, 1080))

    # Default (-1, -1) places at bottom-left of chosen monitor
    x0, y0, w0, h0 = c._icon_rect()
    assert (x0, w0, h0) == (24, 224, 244) and 0 < y0 < 1080

    # Remembered position on negative-x monitor is preserved
    c.settings.icon_x, c.settings.icon_y = -1800, 120
    x1, y1, w1, h1 = c._icon_rect()
    assert (x1, y1, w1, h1) == (-1800, 120, 224, 244)

    # Wildly off-screen position is clamped back on screen
    c.settings.icon_x, c.settings.icon_y = 9999, 9999
    x2, y2, _, _ = c._icon_rect()
    assert x2 <= 1920 - 90 and y2 <= 1080 - 48


def test_widget_rect_preserves_negative_monitor_coords(monkeypatch):
    c = AppCoordinator(settings=AppSettings(mock_mode=True))
    monkeypatch.setattr(app_module.system, "list_monitors", lambda: [
        {"x": -1920, "y": 0, "w": 1920, "h": 1080, "label": "Left"},
        {"x": 0, "y": 0, "w": 1920, "h": 1080, "label": "Main"},
    ])
    monkeypatch.setattr(c, "_dpi_scale", lambda: 1.0)
    monkeypatch.setattr(c, "_monitor_rect_dip", lambda: (0, 0, 1920, 1080))
    c.settings.widget_x, c.settings.widget_y = -1500, 200
    wx, wy, _, _ = c._widget_rect()
    assert (wx, wy) == (-1500, 200)


def test_remember_geometry_ignores_minimized_sentinels_and_hidden_state():
    c = AppCoordinator(settings=AppSettings(mock_mode=True, icon_x=100, icon_y=200))
    c._geom_quiet_until = 0.0
    c._remember_geometry("icon", x=-32000, y=-32000)
    assert (c.settings.icon_x, c.settings.icon_y) == (100, 200)

    c.runtime["hidden"] = True
    c._remember_geometry("icon", x=400, y=500)
    assert (c.settings.icon_x, c.settings.icon_y) == (100, 200)


def test_icon_watchdog_retries_when_page_fails_to_load(monkeypatch):
    monkeypatch.setattr(app_module, "HAS_WEBVIEW", True)
    c = AppCoordinator(settings=AppSettings(mock_mode=True, display_mode=DisplayMode.NONE))
    created = []
    fake_win = types.SimpleNamespace(
        events=types.SimpleNamespace(shown=threading.Event()),
        destroy=lambda: None,
    )
    c._icon_window = fake_win
    monkeypatch.setattr(c, "_destroy_window", lambda w: None)
    monkeypatch.setattr(c, "_create_icon_window", lambda attempt=1: created.append(attempt))

    c._check_icon_loaded(fake_win, threading.Event(), attempt=1)
    assert created == [2]

    # Once loaded is set, watchdog does nothing
    created.clear()
    c._icon_window = fake_win
    loaded = threading.Event()
    loaded.set()
    c._check_icon_loaded(fake_win, loaded, attempt=1)
    assert created == []


def test_widget_and_icon_interaction_css_and_bridge_fixes():
    assert callable(getattr(UIBridge, "begin_drag", None))
    # .wg-bar sits above .rz-layer (z-index 60) so corner resize grips don't block close/settings buttons
    wg_bar = re.search(r"\.wg-bar\s*\{([^}]*)\}", CSS).group(1)
    assert "z-index: 70" in wg_bar
    # Transparent icon window keeps a hit surface but no visible panel/fill/window chrome
    overlay = re.search(r"body\.icon-overlay::before\s*\{([^}]*)\}", CSS).group(1)
    assert "background: transparent" in overlay
    assert "body.icon-overlay:hover::before" not in CSS
    assert "rgba(12, 12, 18, .28)" not in CSS
    # Icon controls are hidden until hover; the default widget is just cover art + progress ring
    assert "body.icon-overlay .desk-icon:hover .di-ctl" in CSS
    assert "conic-gradient(var(--hl) var(--di-prog" in CSS
    # Icon seek bar hit box is tightened so it doesn't overlap play/prev/next buttons above it
    assert ".di-seek .nb-track::before" in CSS and "inset: -5px 0" in CSS
    # Native drag hook used by #view=icon in app.js
    assert "begin_drag" in JS


def test_scroll_layout_has_local_word_span_for_wipe():
    scroll = JS[JS.index("function scrollLayout"):JS.index("function notesLayout")]
    assert "const wordSpan =" in scroll
    assert "wordSpan(c.k)" in scroll


def test_style_layouts_measure_with_forced_fonts_and_force_messages_font():
    # Notes / Editorial / Messages render in their own typography, so layout widths must use
    # the same metrics instead of the artist theme's font.
    notes = JS[JS.index("function notesLayout"):JS.index("function editorialLayout")]
    assert "NOTES_METRICS" in notes
    editorial = JS[JS.index("const editorialSerif"):JS.index("function enterState")]
    assert "EDITORIAL_METRICS" in editorial and "EDITORIAL_SERIF_METRICS" in editorial
    messages = JS[JS.index("function messagesLayout"):JS.index("function scrollLayout")]
    assert "MESSAGES_METRICS" in messages
    # Messages style forces its chat/sans font over any artist theme font.
    msg_rule = re.search(r"\.style-messages \.w \.t\s*\{([^}]*)\}", CSS).group(1)
    assert "font-family:" in msg_rule and "!important" in msg_rule
    assert "Segoe UI Variable Text" in msg_rule
    assert "letter-spacing: -.01em !important" in msg_rule
    assert "font-weight: 500 !important" in msg_rule
    # Notes/Editorial keep their measured fonts/tracking even over artist active-state rules.
    notes_rule = re.search(r"\.style-notes \.w \.t\s*\{([^}]*)\}", CSS).group(1)
    assert 'font-family: "Georgia"' in notes_rule and "!important" in notes_rule
    edit_rule = re.search(r"\.style-editorial \.w \.t\s*\{([^}]*)\}", CSS).group(1)
    assert "letter-spacing: -.04em !important" in edit_rule
