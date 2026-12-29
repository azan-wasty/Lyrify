"""The lyrics widget mode, plus the album-blur, fullscreen-cover and wrapped-button fixes."""
import re
from pathlib import Path

from src.core.config import coerce
from src.models.settings import AppSettings, DisplayMode

ROOT = Path(__file__).parent.parent
UI = ROOT / "src" / "ui"
CSS = (UI / "style.css").read_text(encoding="utf-8")
JS = (UI / "app.js").read_text(encoding="utf-8")
HTML = (UI / "index.html").read_text(encoding="utf-8")
SETTINGS_HTML = (UI / "settings.html").read_text(encoding="utf-8")
MENU_HTML = (UI / "menu.html").read_text(encoding="utf-8")


def _rule(css, selector):
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        if " ".join(m.group(1).split()) == selector:
            return m.group(2)
    raise AssertionError(selector)


def test_album_blur_is_a_setting_not_a_constant():
    s = AppSettings()
    assert 0 <= s.album_blur <= 80
    assert coerce("album_blur", 500, s.album_blur) == 80.0
    assert coerce("album_blur", -3, s.album_blur) == 0.0
    assert "--album-blur" in JS and 'data-setting="album_blur"' in SETTINGS_HTML
    assert "blur(44px)" not in CSS


def test_fullscreen_cover_is_not_shifted_out_of_its_container():
    rule = _rule(CSS, "body.mode-fullscreen .cover-full")
    # translate(-50%, -50%) on a flex child (which ignores left/top) pushed the cover up and left
    assert "translate" not in rule and "100vw" not in rule and "100vh" not in rule
    assert "aspect-ratio" in rule and "min-height: 0" in rule


def test_segmented_buttons_wrap_inside_their_container():
    rule = _rule(CSS, ".seg") if ".seg {" in CSS else None
    seg = _rule(SETTINGS_HTML, ".seg")
    assert "flex-wrap: wrap" in seg and "max-width: 100%" in seg
    btn = _rule(SETTINGS_HTML, ".seg button")
    assert not re.search(r"(?<!min-)height: 24px", btn) and "min-height" in btn
    assert rule is None or "wrap" in rule


def test_widget_is_a_display_mode_everywhere():
    assert DisplayMode.DESKTOP_WIDGET.value == "DESKTOP_WIDGET"
    assert coerce("display_mode", "DESKTOP_WIDGET", DisplayMode.FULLSCREEN_AMBIENT) == DisplayMode.DESKTOP_WIDGET
    assert 'value="DESKTOP_WIDGET"' in SETTINGS_HTML
    assert "'DESKTOP_WIDGET'" in MENU_HTML and "'DESKTOP_WIDGET'" in JS
    assert "Lyrics Widget" in (ROOT / "src" / "core" / "tray.py").read_text(encoding="utf-8")


def test_widget_settings_are_clamped():
    s = AppSettings()
    assert coerce("widget_opacity", 0.0, s.widget_opacity) == 0.2
    assert coerce("widget_backdrop", 5, s.widget_backdrop) == 0.85
    assert coerce("widget_w", 5, s.widget_w) == 220
    assert coerce("widget_h", 5, s.widget_h) == 90
    assert s.widget_x == -1 and s.widget_y == -1 and not s.widget_locked


def test_widget_page_is_transparent_and_lyrics_only():
    wm_src = (ROOT / "src" / "core" / "window_manager.py").read_text(encoding="utf-8")
    assert "mode-widget" in JS and "forcedWidget" in JS and "#view=widget" in wm_src
    hidden = _rule(CSS, "body.mode-widget .bg-wall, body.mode-widget .bg-blur, body.mode-widget .bg-overlay, body.mode-widget .now-bar, "
                        "body.mode-widget .cover-view, body.mode-widget .mini, body.mode-widget .idle-msg")
    assert "display: none" in hidden
    assert "background: transparent" in _rule(CSS, "html:has(body.mode-widget), body.mode-widget")
    assert 'id="wgUi"' in HTML and 'id="wgClose"' in HTML


def test_widget_window_is_transparent_topmost_and_resizable():
    src = (ROOT / "src" / "core" / "window_manager.py").read_text(encoding="utf-8")
    body = src[src.index("def _create_widget_window"):src.index("def _check_widget_loaded")]
    assert "transparent=True" in body and "on_top=True" in body and "frameless=True" in body and "resizable=True" in body


# ---- window lifecycle (no real windows: the pywebview calls are faked) ----
import threading
import types

import pytest

from src.core import app as app_module
from src.core.app import AppCoordinator


class _Ev:
    def __iadd__(self, fn):
        return self


def _win(fullscreen=False):
    calls = []
    w = types.SimpleNamespace(
        calls=calls, fullscreen=fullscreen,
        events=types.SimpleNamespace(shown=threading.Event(), loaded=_Ev(), moved=_Ev(), resized=_Ev(), closed=_Ev()),
        hide=lambda: calls.append("hide"), show=lambda: calls.append("show"),
        resize=lambda *a: calls.append(("resize",) + a), move=lambda *a: calls.append(("move",) + a),
        toggle_fullscreen=lambda: calls.append("fs"), destroy=lambda: calls.append("destroy"))
    return w


@pytest.fixture
def coordinator(monkeypatch):
    monkeypatch.setattr(app_module, "HAS_WEBVIEW", True)
    c = AppCoordinator(settings=AppSettings(mock_mode=True))
    c.window = _win()
    made = []
    monkeypatch.setattr(c, "_create_widget_window", lambda attempt=1: setattr(c, "_widget_window", made.append(1) or _win()))
    monkeypatch.setattr(c, "_destroy_window", lambda w: w.destroy())
    monkeypatch.setattr(c, "_monitor_rect_dip", lambda: (0, 0, 1920, 1080))
    monkeypatch.setattr(c, "_sync_miniplayer_window", lambda: None)
    monkeypatch.setattr(c, "_sync_extra_windows", lambda: None)
    monkeypatch.setattr(c, "_set_min_size", lambda *a, **k: None)
    monkeypatch.setattr(c, "_set_on_top", lambda *a, **k: None)
    c._made = made
    return c


def test_widget_mode_opens_the_widget_and_hides_the_main_window(coordinator):
    c = coordinator
    c.set_display_mode(DisplayMode.DESKTOP_WIDGET)
    assert c._made == [1] and c._widget_window is not None
    assert "hide" in c.window.calls and c._main_hidden_for_widget


def test_leaving_widget_mode_closes_it_and_brings_the_main_window_back(coordinator):
    c = coordinator
    c.settings.display_mode = DisplayMode.FULLSCREEN_AMBIENT
    c.set_display_mode(DisplayMode.DESKTOP_WIDGET)
    widget = c._widget_window
    c.window.calls.clear()
    c.close_widget()                                  # the widget's own X button: back to where we were
    assert c.settings.display_mode == DisplayMode.FULLSCREEN_AMBIENT
    assert c._widget_window is None and "destroy" in widget.calls
    assert "show" in c.window.calls and not c._main_hidden_for_widget


def test_widget_follows_the_hide_when_paused_logic(coordinator):
    c = coordinator
    c.set_display_mode(DisplayMode.DESKTOP_WIDGET)
    widget = c._widget_window
    c.runtime["hidden"] = True
    c._sync_miniplayer_visibility()
    c.runtime["hidden"] = False
    c._sync_miniplayer_visibility()
    assert widget.calls[-2:] == ["hide", "show"]


def test_locked_widget_refuses_resize_but_unlocked_clamps_to_its_minimum(coordinator, monkeypatch):
    c = coordinator
    monkeypatch.setattr(c, "_fix_point", lambda anchor: anchor)       # webview's FixPoint isn't installed off Windows
    c.set_display_mode(DisplayMode.DESKTOP_WIDGET)
    c.settings.widget_locked = True
    assert c.resize_widget(500, 300) is False
    c.settings.widget_locked = False
    assert c.resize_widget(50, 20) is True
    assert ("resize", 220, 90, "nw") in c._widget_window.calls


def test_widget_first_run_spot_is_bottom_centre_and_on_screen(coordinator):
    x, y, w, h = coordinator._widget_rect()
    assert (w, h) == (720, 220) and x == (1920 - 720) // 2 and 0 <= y and y + h <= 1080


# ---- settings window: reopening must never give a blank window ----
def test_settings_page_resets_its_fade_out_when_shown_again():
    assert "window.lyrifyReopen" in SETTINGS_HTML
    assert "classList.remove('leaving')" in SETTINGS_HTML


def test_reopening_an_existing_settings_window_resets_it_and_a_late_close_cannot_drop_a_new_one(coordinator, monkeypatch):
    c = coordinator
    js = []
    old, new = _win(), _win()
    old.restore = new.restore = lambda: None
    new.evaluate_js = lambda code: js.append(code)
    c.settings_window = new
    monkeypatch.setattr(c, "_focus_window", lambda w: None)
    c.open_settings_window()
    assert js and "lyrifyReopen" in js[0] and c.settings_window is new
    c._forget_settings_window(old)                     # a late 'closed' from a previous window
    assert c.settings_window is new
    c._forget_settings_window(new)
    assert c.settings_window is None


def test_closing_settings_clears_the_reference_at_once_and_destroys_off_thread(coordinator):
    c = coordinator
    w = _win()
    c.settings_window = w
    assert c.close_settings_window() is True and c.settings_window is None
    for t in threading.enumerate():
        if t.name == "settings-close":
            t.join(2)
    assert "destroy" in w.calls


def test_settings_page_that_never_loads_is_reopened(coordinator, monkeypatch):
    c = coordinator
    w, opened = _win(), []
    c.settings_window = w
    monkeypatch.setattr(c, "open_settings_window", lambda: opened.append(1))
    c._check_settings_loaded(w, threading.Event())
    assert opened == [1] and c.settings_window is None


def test_widget_is_kept_transparent_when_it_is_resized_or_shown():
    src = (ROOT / "src" / "core" / "window_manager.py").read_text(encoding="utf-8")
    body = src[src.index("def _create_widget_window"):src.index("def _check_widget_loaded")]
    assert body.count("_make_transparent(win)") >= 3 and "DwmExtendFrameIntoClientArea" in src
