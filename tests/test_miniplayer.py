"""Miniplayer: system volume backend, bridge methods, and the overlay window's start-up safety nets."""
import subprocess
import sys
import threading
import types

from src.core import volume
from src.core.app import AppCoordinator
from src.core.bridge import UIBridge
from src.models.settings import AppSettings


# ---------------------------------------------------------------- volume backend
def test_volume_is_clamped_to_0_100():
    assert volume._clamp(-5) == 0 and volume._clamp(140) == 100 and volume._clamp(42.6) == 43


def test_mac_volume_uses_osascript(monkeypatch):
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd[-1])
        return types.SimpleNamespace(stdout="37\n")

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(subprocess, "run", fake_run)
    assert volume.get_volume() == 37
    assert volume.set_volume(250) is True
    assert calls[-1] == "set volume output volume 100"


def test_windows_volume_via_pycaw_endpoint(monkeypatch):
    class Endpoint:
        level, muted = 0.5, 1

        def GetMasterVolumeLevelScalar(self):
            return self.level

        def SetMasterVolumeLevelScalar(self, v, ctx):
            self.level = v

        def SetMute(self, m, ctx):
            self.muted = m

    ep = Endpoint()
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(volume, "_win_endpoint", lambda: ep)
    assert volume.get_volume() == 50
    assert volume.set_volume(80) is True
    assert ep.level == 0.8 and ep.muted == 0          # raising the volume also unmutes
    assert volume.set_volume(0) is True and ep.muted == 0


def test_volume_is_unavailable_not_an_error_when_the_audio_api_fails(monkeypatch):
    def boom():
        raise OSError("no audio device")

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(volume, "_win_endpoint", boom)
    assert volume.get_volume() is None
    assert volume.set_volume(10) is False


def test_bridge_volume_methods():
    b = UIBridge()
    assert b.get_volume() is None                      # nothing wired: the slider hides itself
    b.actions["get_volume"] = lambda: 64
    b.actions["set_volume"] = lambda level: level == 30
    assert b.get_volume() == 64
    assert b.set_volume(30) is True and b.set_volume(31) is False
    b.actions["get_volume"] = lambda: 1 / 0            # a failing action comes back as {"error": ...}
    assert b.get_volume() is None


def test_volume_actions_are_registered():
    c = AppCoordinator(settings=AppSettings(mock_mode=True))
    assert c.bridge.actions["get_volume"] is volume.get_volume
    assert c.bridge.actions["set_volume"] is volume.set_volume


# ---------------------------------------------------------------- overlay window safety nets
class _Event:
    def __iadd__(self, fn):
        return self


def _fake_window():
    return types.SimpleNamespace(events=types.SimpleNamespace(
        shown=threading.Event(), loaded=_Event(), moved=_Event(), resized=_Event(), closed=_Event()))


def _app(**settings):
    c = AppCoordinator(settings=AppSettings(mock_mode=True, miniplayer_overlay=True, **settings))
    return c


def test_a_late_closed_event_from_an_old_window_does_not_drop_the_new_one():
    c = _app()
    old, new = _fake_window(), _fake_window()
    c._mini_window = new
    c._forget_miniplayer_window(old)
    assert c._mini_window is new
    c._forget_miniplayer_window(new)
    assert c._mini_window is None


def test_overlay_that_never_loaded_is_recreated(monkeypatch):
    c = _app()
    win, created, destroyed = _fake_window(), [], []
    c._mini_window = win
    monkeypatch.setattr(c, "_create_miniplayer_window", lambda attempt=1: created.append(attempt))
    monkeypatch.setattr(c, "_destroy_window", lambda w: destroyed.append(w))
    c._check_miniplayer_loaded(win, threading.Event(), 1)
    for t in threading.enumerate():
        if t.name == "miniplayer-close":
            t.join(2)
    assert created == [2] and destroyed == [win]


def test_overlay_that_loaded_or_was_switched_off_is_left_alone(monkeypatch):
    c = _app()
    win, created = _fake_window(), []
    monkeypatch.setattr(c, "_create_miniplayer_window", lambda attempt=1: created.append(attempt))
    loaded = threading.Event()
    loaded.set()
    c._mini_window = win
    c._check_miniplayer_loaded(win, loaded, 1)                       # it loaded
    c._mini_window = _fake_window()
    c._check_miniplayer_loaded(win, threading.Event(), 1)            # a different window now
    c._mini_window = win
    c.settings.miniplayer_overlay = False
    c._check_miniplayer_loaded(win, threading.Event(), 1)            # switched off meanwhile
    assert created == []


def test_overlay_gives_up_after_three_attempts(monkeypatch):
    c = _app()
    win, created = _fake_window(), []
    c._mini_window = win
    monkeypatch.setattr(c, "_create_miniplayer_window", lambda attempt=1: created.append(attempt))
    monkeypatch.setattr(c, "_destroy_window", lambda w: None)
    c._check_miniplayer_loaded(win, threading.Event(), 3)
    assert created == []


def test_raise_on_top_is_a_no_op_off_windows(monkeypatch):
    c = _app()
    monkeypatch.setattr(sys, "platform", "linux")
    c._raise_on_top(_fake_window())      # must not touch ctypes / user32
    c._raise_on_top(None)


def test_first_miniplayer_is_small_and_bottom_right(monkeypatch):
    c = _app()
    monkeypatch.setattr(c, "_monitor_rect_dip", lambda: (0, 0, 1920, 1080))
    x, y, w, h = c._mini_rect()
    assert (w, h) == AppCoordinator.MINI_SIZE
    assert x + w <= 1920 and y + h <= 1080 and x > 1920 // 2 and y > 1080 // 2


def test_a_screen_sized_saved_miniplayer_is_replaced_by_the_default(monkeypatch):
    c = _app(mini_x=0, mini_y=0, mini_w=1920, mini_h=1080)
    monkeypatch.setattr(c, "_monitor_rect_dip", lambda: (0, 0, 1920, 1080))
    _, _, w, h = c._mini_rect()
    assert (w, h) == AppCoordinator.MINI_SIZE
    assert (c.settings.mini_x, c.settings.mini_y) == (-1, -1)


def test_resize_echoes_while_switching_modes_are_not_remembered(monkeypatch):
    c = _app()
    monkeypatch.setattr(c, "_monitor_rect_dip", lambda: (0, 0, 1920, 1080))
    c._quiet_geometry()
    c._remember_geometry("mini", w=1920, h=1080, x=0, y=0)
    assert (c.settings.mini_w, c.settings.mini_h) == AppCoordinator.MINI_SIZE
    assert (c.settings.mini_x, c.settings.mini_y) == (-1, -1)


def test_a_real_miniplayer_resize_is_remembered_and_a_screen_sized_one_is_not(monkeypatch):
    c = _app()
    monkeypatch.setattr(c, "_monitor_rect_dip", lambda: (0, 0, 1920, 1080))
    c._remember_geometry("mini", w=600, h=240)
    assert (c.settings.mini_w, c.settings.mini_h) == (600, 240)
    c._remember_geometry("mini", w=1920, h=1080)
    assert (c.settings.mini_w, c.settings.mini_h) == (600, 240)


def test_size_presets_change_the_saved_miniplayer_size():
    c = _app()
    c.set_miniplayer_size("large")
    assert (c.settings.mini_w, c.settings.mini_h) == AppCoordinator.MINI_PRESETS["large"]
    assert "error" in c.bridge.set_miniplayer_size("huge")


def test_miniplayer_stays_on_the_monitor_it_was_left_on(monkeypatch):
    from src.core import system
    monkeypatch.setattr(system, "list_monitors",
                        lambda: [{"x": 0, "y": 0, "w": 1920, "h": 1080}, {"x": 1920, "y": 0, "w": 1920, "h": 1080}])
    c = _app(mini_x=2500, mini_y=300)
    monkeypatch.setattr(c, "_monitor_rect_dip", lambda: (0, 0, 1920, 1080))
    monkeypatch.setattr(c, "_dpi_scale", lambda: 1.0)
    assert c._mini_rect()[:2] == (2500, 300)
