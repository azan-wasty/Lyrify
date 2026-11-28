"""macOS platform helpers, tested on any OS with the system calls faked out."""
import plistlib
import sys
import types

import pytest

from src.core import autostart, desktop, system


# ---------------------------------------------------------------- autostart (LaunchAgent)
@pytest.fixture
def mac_autostart(monkeypatch, tmp_path):
    monkeypatch.setattr(autostart.sys, "platform", "darwin")
    monkeypatch.setattr(autostart, "PLIST_PATH", tmp_path / "LaunchAgents" / "com.lyrify.app.plist")
    return autostart.PLIST_PATH


def test_launch_agent_round_trip(mac_autostart):
    assert autostart.is_enabled() is False
    assert autostart.set_enabled(True) is True
    assert autostart.is_enabled() is True
    data = plistlib.loads(mac_autostart.read_bytes())
    assert data["Label"] == "com.lyrify.app"
    assert data["RunAtLoad"] is True
    assert data["ProgramArguments"] == autostart.launch_args()
    assert data["LimitLoadToSessionType"] == "Aqua"
    assert autostart.set_enabled(False) is False
    assert autostart.set_enabled(False) is False           # turning off twice is fine
    assert not mac_autostart.exists()


def test_autostart_never_shells_out_to_launchctl(mac_autostart):
    # bootstrap would start a second copy, bootout would stop the running one
    assert not hasattr(autostart, "subprocess")
    autostart.set_enabled(True)
    autostart.set_enabled(False)


# ---------------------------------------------------------------- AppleScript quoting
def test_applescript_literal_escapes_quotes_backslashes_and_newlines():
    assert system._applescript_literal('say "hi"') == '"say \\"hi\\""'
    assert system._applescript_literal("a\\b") == '"a\\\\b"'
    assert system._applescript_literal("one\ntwo") == '"one" & return & "two"'
    assert system._applescript_literal("one\r\ntwo") == '"one" & return & "two"'


# ---------------------------------------------------------------- hotkeys
def test_every_hotkey_has_a_mac_key_code():
    # kVK_ANSI_L, kVK_ANSI_S, kVK_ANSI_O, kVK_LeftArrow, kVK_RightArrow
    codes = {name: spec[3] for name, spec in system.DEFAULT_HOTKEYS.items()}
    assert codes == {"toggle": 37, "next_style": 1, "settings": 31, "earlier": 123, "later": 124}
    assert len(set(codes.values())) == len(codes)


def test_carbon_constants_are_four_char_codes():
    def fourcc(s):
        return int.from_bytes(s.encode("ascii"), "big")
    assert system.kEventClassKeyboard == fourcc("keyb")
    assert system.kEventParamDirectObject == fourcc("----")
    assert system.typeEventHotKeyID == fourcc("hkid")
    assert system.HOTKEY_SIGNATURE == fourcc("LYRF")
    assert system.MAC_MOD_CMD == 0x0100 and system.MAC_MOD_OPTION == 0x0800


def test_hotkey_handler_errors_are_contained():
    def boom():
        raise RuntimeError("nope")
    system.HotkeyListener._run_handler(boom)            # logs, never raises


# ---------------------------------------------------------------- desktop pinning
def _fake_quartz(level):
    return types.SimpleNamespace(kCGDesktopWindowLevelKey=2, CGWindowLevelForKey=lambda key: level)


def test_desktop_level_is_just_above_the_wallpaper(monkeypatch):
    monkeypatch.setitem(sys.modules, "Quartz", _fake_quartz(-2147483623))
    assert desktop.desktop_window_level() == -2147483622.0       # wallpaper + 1, icons sit at + 20


def test_desktop_level_falls_back_without_quartz(monkeypatch):
    monkeypatch.setitem(sys.modules, "Quartz", None)             # makes `import Quartz` fail
    assert desktop.desktop_window_level() == float(desktop._FALLBACK_DESKTOP_LEVEL + 1)


class FakeNSWindow:
    def __init__(self):
        self._level, self._behavior = 0, 7
        self.mouse_ignored, self.shadow, self.frame, self.fronted = False, True, None, 0

    def level(self): return self._level
    def setLevel_(self, v): self._level = v
    def collectionBehavior(self): return self._behavior
    def setCollectionBehavior_(self, v): self._behavior = v
    def setIgnoresMouseEvents_(self, v): self.mouse_ignored = v
    def setHasShadow_(self, v): self.shadow = v
    def setFrame_display_(self, rect, display): self.frame = rect
    def orderFrontRegardless(self): self.fronted += 1
    def orderFront_(self, sender): self.fronted += 1


@pytest.fixture
def fake_appkit(monkeypatch):
    class Screen:
        def frame(self):
            return types.SimpleNamespace(size=types.SimpleNamespace(width=1440, height=900))
    appkit = types.SimpleNamespace(
        NSMakeRect=lambda *a: a,
        NSWindowCollectionBehaviorCanJoinAllSpaces=1, NSWindowCollectionBehaviorStationary=16,
        NSWindowCollectionBehaviorIgnoresCycle=64, NSNormalWindowLevel=0,
        NSScreen=types.SimpleNamespace(screens=lambda: [Screen()]),
    )
    monkeypatch.setitem(sys.modules, "AppKit", appkit)
    monkeypatch.setitem(sys.modules, "Quartz", _fake_quartz(-100))
    monkeypatch.setattr(desktop, "IS_MACOS", True)
    return appkit


def test_pin_and_unpin_a_window(fake_appkit):
    win, pinner = FakeNSWindow(), desktop.DesktopPinner()
    assert pinner.attach(win, (0, 0, 1440, 900)) is True
    assert win.level() == -99                       # behind the icons, above the wallpaper
    assert win.mouse_ignored is True and win.shadow is False
    assert win.collectionBehavior() == 1 | 16 | 64  # every Space, stays put, skipped by Cmd-Tab
    assert win.frame == (0, 0, 1440, 900)           # top-left rect -> Cocoa's bottom-left origin

    pinner.detach()
    assert win.level() == 0 and win.collectionBehavior() == 7
    assert win.mouse_ignored is False and win.shadow is True
    assert pinner.attached is False and pinner._saved_level is None


def test_pinning_a_second_monitor_converts_coordinates(fake_appkit):
    win, pinner = FakeNSWindow(), desktop.DesktopPinner()
    pinner.attach(win, (1440, 0, 1920, 1080))       # a display to the right, top-aligned
    x, y, w, h = win.frame
    assert (x, w, h) == (1440, 1920, 1080)
    assert y == 900 - (0 + 1080)                    # Cocoa measures from the main screen's bottom


def test_pinning_nothing_fails_cleanly(fake_appkit):
    assert desktop.DesktopPinner().attach(None) is False
