"""Central application coordinator connecting UI, media providers, lyrics, tray and settings."""
import asyncio
import logging
import os
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Dict, Optional

from src.core import autostart, volume
from src.core.bridge import UIBridge
from src.core.config import ConfigStore, coerce, settings_to_dict
from src.core.desktop import DesktopPinner, primary_screen_size
from src.core.telemetry import CURRENT_TELEMETRY_NOTICE_VERSION, maybe_send_telemetry
from src.core.palette import PaletteExtractor
from src.core.power import PowerManager
from src.core import system
from src.core.mood import MOODS, MOOD_LABELS, GenreTags, classify, word_rate
from src.audio.capture import AudioAnalyzer
from src.lyrics.artwork import ArtworkFinder
import queue
from src.lyrics.service import LyricsService
from src.media.gsmtc_provider import GSMTCMediaProvider
from src.media.macos_provider import MacOSMediaProvider
from src.media.mock_provider import MockMediaProvider
from src.models.lyrics import LyricLine, LyricsDocument, LyricWord
from src.models.settings import AppSettings, DisplayMode, DisplayStyle
from src.models.theme import PaletteTheme
from src.models.track import PlaybackStatus, TrackInfo
from src.version import APP_VERSION
from src.core.artist_theme import (get_artist_theme, theme_by_style, theme_options, suggest_themes,
                                   theme_to_runtime, EMPTY_RUNTIME, clean_custom_theme, CUSTOM_PREFIX)
from src.core.updates import idle_status

try:
    import webview
    HAS_WEBVIEW = True
except ImportError:
    HAS_WEBVIEW = False

log = logging.getLogger("Lyrify")
UI_DIR = Path(__file__).parent.parent / "ui"

STYLE_LABELS = {
    "SHIP": "Ship", "FISHEYE": "Fisheye", "FISHEYE_VISUAL": "Fisheye Visual", "VISUAL": "Visual",
    "POP": "Pop", "STAMP": "Stamp", "LINE": "Line", "ORBIT": "Orbit",
    "INKBLOT": "Inkblot", "SQUEEZE": "Squeeze", "REMOLD": "Remold",
    "CONSTELLATION": "Constellation", "BRANCHES": "Branches", "WEB": "Web",
    "CODE": "Code", "CODE_VISUAL": "Code Visual",
    "MESSAGES": "Messages", "SCROLL": "Scroll", "NOTES": "Notes", "EDITORIAL": "Editorial",
    "BASE": "Base",
}
FONTS = ["Segoe UI Variable Display", "Segoe UI", "Bahnschrift", "Arial Black", "Impact",
         "Georgia", "Cascadia Code", "Trebuchet MS", "Verdana", "Comic Sans MS"]
if sys.platform == "darwin":
    FONTS = ["SF Pro Display", "SF Pro Text", "Helvetica Neue", "Avenir Next", "Futura", "Georgia",
             "Menlo", "Monaco", "Optima", "Trebuchet MS", "Verdana"]

INSTAGRAM_URL = "https://www.instagram.com/lyrify.app/"
PRIVACY_POLICY_URL = "https://github.com/azan-wasty/Lyrify/blob/main/PRIVACY.md"


class AppCoordinator:
    """Coordinates lifecycle, polling loops, media synchronization, settings and UI."""

    def __init__(self, settings: Optional[AppSettings] = None, config: Optional[ConfigStore] = None,
                 screensaver: bool = False):
        self.config = config                      # None in tests: nothing is written to disk
        self.settings = settings or AppSettings()
        self.screensaver = screensaver
        self.bridge = UIBridge()
        self.palette_extractor = PaletteExtractor()
        self.power_manager = PowerManager()
        self.lyrics_service = LyricsService(online_lookup_enabled=True)

        self.mock_provider = MockMediaProvider()
        self.gsmtc_provider = MacOSMediaProvider() if sys.platform == "darwin" else GSMTCMediaProvider()
        self._apply_player_prefs()

        self.current_track: Optional[TrackInfo] = None
        self.current_doc: Optional[LyricsDocument] = None
        self.current_palette: Optional[PaletteTheme] = None

        # live state the page needs besides settings
        self.runtime = {"hidden": False, "on_battery": False, "song_offset_ms": 0,
                        "mood": "", "mood_reason": "", "mood_bpm": 0, "mood_source": "", "audio": "off",
                        "debug": bool(os.environ.get("Lyrify_DEBUG")), "art_hd": "",
                        "platform": "macos" if sys.platform == "darwin" else "windows",
                        "system_reduce_motion": system.system_reduce_motion(), "screensaver": screensaver,
                        **EMPTY_RUNTIME}
        self.dnd = False
        self._paused_since: Optional[float] = None
        self.known_players: list = []
        self._players_at = 0.0
        self.on_status: Optional[Callable[[str], None]] = None   # tray tooltip
        self.on_notify: Optional[Callable[[str, str], None]] = None  # tray balloon
        self.hotkeys: Optional[system.HotkeyListener] = None
        self.log_dir: Optional[Path] = None

        self.is_running = False
        self._poll_thread: Optional[threading.Thread] = None
        self.window = None
        self.settings_window = None
        self._sync_window = None
        self.pinner = DesktopPinner()
        self.extra_windows: list = []      # (window, pinner) per extra monitor in "All displays"
        self._mini_window = None           # floating miniplayer shown over the other modes
        self._widget_window = None         # the transparent lyrics widget (display mode "Lyrics widget")
        self._main_hidden_for_widget = False
        self._mode_before_widget = DisplayMode.FULLSCREEN_AMBIENT
        self._icon_window = None           # transparent desktop icon + mode dock for Desktop Wallpaper / None modes
        self._main_hidden_for_icon = False
        self._quick_window = None          # the quick menu the tray icon opens
        self._quick_closed_at = 0.0
        self._geom_saved_at = 0.0
        self._geom_quiet_until = 0.0       # window events before this are our own moves/resizes, not the user's
        self.audio = AudioAnalyzer()
        self.genre = GenreTags(config.dir / "genre_tags.json" if config else None)
        self.artwork = ArtworkFinder(config.dir / "artwork.json" if config else None)
        self._commands: "queue.Queue[object]" = queue.Queue()
        self._mood_started = 0.0
        self._tags: list = []
        self.bridge.beat_source = self._beat_snapshot
        self._update_lock = threading.Lock()
        self._update_cancel = threading.Event()
        self._update = idle_status(APP_VERSION)
        self._update_thread: Optional[threading.Thread] = None
        self._update_payload: Optional[Path] = None

        self._setup_bridge_handlers()
        self.push()

    # ------------------------------------------------------------------ plumbing
    @property
    def media_provider(self):
        return self.mock_provider if self.settings.mock_mode else self.gsmtc_provider

    def _setup_bridge_handlers(self):
        b = self.bridge
        b.on_style_change = self.set_display_style
        b.on_mode_change = self.set_display_mode
        b.on_always_on_top = self.set_always_on_top
        b.on_mock_toggle = self.toggle_mock_mode
        b.on_seek = self.seek
        b.on_toggle_playback = self.toggle_playback
        b.on_next_track = self.next_track
        b.on_prev_track = self.prev_track
        b.on_timing_offset_change = self.adjust_song_offset
        b.on_save_tapped = self.save_tapped_timings
        b.on_reset_tapped = self.reset_tapped_timings
        b.actions.update({
            "set_setting": self.set_setting,
            "settings_payload": self.settings_payload,
            "open_sync": self.open_sync_window,
            "search_lyrics": self.search_lyrics,
            "use_lyrics": self.use_lyrics,
            "import_lyrics": self.import_lyrics,
            "open_logs": self.open_logs,
            "check_updates": self.check_updates,
            "start_update": self.start_update,
            "apply_update": self.apply_update,
            "cancel_update": self.cancel_update,
            "update_status": self.update_status,
            "song_offset": self.adjust_song_offset,
            "reset_song_offset": self.reset_song_offset,
            "exit_screensaver": self.quit,
            "close_settings": self.close_settings_window,
            "open_settings": self.open_settings_window,
            "song_mood": self.set_song_mood,
            "artist_theme": self.set_artist_theme,
            "artist_rule": self.set_artist_rule,
            "save_custom_theme": self.save_custom_theme,
            "delete_custom_theme": self.delete_custom_theme,
            "open_instagram": self.open_instagram,
            "open_privacy_policy": self.open_privacy_policy,
            "welcome": self.welcome_action,
            "welcome_info": self.welcome_info,
            "open_welcome": self.open_welcome_window,
            "telemetry_notice_action": self.telemetry_notice_action,
            "resize_window": self.resize_window,
            "resize_miniplayer": self.resize_miniplayer,
            "miniplayer_size": self.set_miniplayer_size,
            "close_miniplayer": self.close_miniplayer_overlay,
            "resize_widget": self.resize_widget,
            "close_widget": self.close_widget,
            "close_quick_menu": self.close_quick_menu,
            "begin_drag": self.begin_drag,
            "get_volume": volume.get_volume,
            "set_volume": volume.set_volume,
        })

    def push(self):
        self.bridge.push_settings(self.settings, self.runtime)

    def save(self):
        if self.config:
            self.config.save_soon(self.settings)

    def _apply_player_prefs(self):
        self.gsmtc_provider.preferred_player = self.settings.preferred_player
        self.gsmtc_provider.ignore_browsers = self.settings.ignore_browsers
        if hasattr(self.gsmtc_provider, "allow_remote_artwork"):
            self.gsmtc_provider.allow_remote_artwork = True

    # ------------------------------------------------------------------ settings
    def set_setting(self, name: str, value):
        """One entry point for every change from the settings window or tray."""
        if name == "start_with_windows":
            try:
                self.settings.start_with_windows = autostart.set_enabled(bool(value))
            except OSError:
                log.exception("Could not change start-with-Windows")
            return self.settings_payload()
        if not hasattr(self.settings, name):
            raise ValueError(f"unknown setting {name}")
        value = coerce(name, value, getattr(self.settings, name))

        if name == "display_mode":
            self.set_display_mode(value)
        elif name == "display_style":
            self.set_display_style(value)
        elif name == "always_on_top":
            self.set_always_on_top(value)
        else:
            setattr(self.settings, name, value)
            if name == "monitor":
                self._reposition()
                self._sync_extra_windows()
            elif name == "miniplayer_overlay":
                self._sync_miniplayer_window()
            elif name in ("preferred_player", "ignore_browsers"):
                self._apply_player_prefs()
                self.current_track = None          # re-pick the session on the next poll
            elif name == "hotkeys_enabled":
                self._start_hotkeys() if value else self._stop_hotkeys()
            elif name == "icon_scale" and self._icon_window is not None:
                try:
                    _, _, gw, gh = self._icon_rect()
                    self._quiet_geometry(1.0)
                    self._icon_window.resize(gw, gh)
                    self._make_transparent(self._icon_window)
                except Exception:
                    log.debug("Resizing desktop icon window failed", exc_info=True)
            elif name == "interlude_always_on":
                self._sync_icon_window()
            elif name in ("emojis_enabled", "emoji_custom"):
                self.bridge.refresh_emojis(self.settings)
            elif name == "auto_theme" and self.current_track:
                self._refresh_palette()
            elif name == "artist_themes" and self.current_track:
                override = self.config.get_song_mood(self.current_track.title, self.current_track.artist) if self.config else ""
                self._apply_artist_theme(self.current_track, override)
            self.push()
        self.save()
        return self.settings_payload()

    def set_display_style(self, style: DisplayStyle):
        self.settings.display_style = style
        self.push()
        self.save()

    def next_style(self):
        styles = list(DisplayStyle)
        i = styles.index(self.settings.display_style)
        self.set_display_style(styles[(i + 1) % len(styles)])

    def set_always_on_top(self, enable: bool):
        self.settings.always_on_top = enable
        self.push()
        self.save()
        if self.window and HAS_WEBVIEW and self.settings.display_mode != DisplayMode.DESKTOP_WALLPAPER:
            self._set_on_top(enable)

    def toggle_dnd(self):
        self.dnd = not self.dnd
        self._update_hidden()

    def _set_on_top(self, enable: bool, win=None):
        """Always-on-top, set on the window's own thread."""
        win = self.window if win is None else win
        if win is None:
            return
        if sys.platform == "darwin":
            try:
                win.on_top = bool(enable)
            except Exception:
                log.exception("Setting always-on-top on macOS failed")
            return
        form = getattr(win, "native", None)
        if form is None:
            return

        def _apply():
            form.TopMost = bool(enable)
        try:
            if form.InvokeRequired:
                from System import Action
                form.Invoke(Action(_apply))
            else:
                _apply()
        except Exception:
            log.exception("Setting always-on-top failed")

    def _raise_on_top(self, win):
        """Puts a topmost window back above the other topmost windows. `form.TopMost = True` does nothing
        when it is already set, so a miniplayer that another topmost window (or the taskbar, at sign-in)
        has covered would stay covered until it was turned off and on again."""
        if sys.platform != "win32" or win is None:
            return
        hwnd = self._native_window(win)
        if not hwnd:
            return
        try:
            from src.core.desktop import user32
            # HWND_TOPMOST; SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE (never steals focus)
            user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
        except Exception:
            log.debug("Raising a window failed", exc_info=True)

    def _topmost_keeper(self):
        """A miniplayer that is meant to be on top stays on top, however the stacking changes."""
        while self.is_running:
            time.sleep(2.0)
            if self.runtime.get("hidden") or self.screensaver:
                continue
            try:
                if self._mini_window is not None:
                    self._raise_on_top(self._mini_window)
                if self._widget_window is not None:
                    self._raise_on_top(self._widget_window)
                    self._make_transparent(self._widget_window)
                if self._icon_window is not None:
                    self._make_transparent(self._icon_window)
                if self.settings.display_mode == DisplayMode.MINIPLAYER and self.window is not None:
                    self._raise_on_top(self.window)
            except Exception:
                log.debug("Keeping the miniplayer on top failed", exc_info=True)

    def _window_hwnd(self):
        return self._native_window(self.window) if self.window else None

    @staticmethod
    def _native_window(win):
        """The OS window handle: an HWND on Windows, an NSWindow on macOS."""
        native = getattr(win, "native", None)
        if native is None:
            return None
        if sys.platform == "win32":
            try:
                return int(native.Handle.ToInt64())
            except Exception:
                from src.core.desktop import user32
                return user32.FindWindowW(None, getattr(win, "title", "")) or 0
        return native

    # window size (in DIPs) and the smallest it may be shrunk to, per mode
    MINI_SIZE = (440, 176)
    MINI_MIN = (280, 140)
    MINI_PRESETS = {"small": (320, 150), "medium": MINI_SIZE, "large": (640, 260)}
    FLOAT_SIZE = (1000, 520)
    WINDOW_MIN = (360, 260)
    WIDGET_SIZE = (720, 220)
    WIDGET_MIN = (220, 90)

    def _set_min_size(self, size, win=None):
        """Smallest size the user may drag the window to (Windows only; set on the window's own thread)."""
        if sys.platform != "win32":
            return
        win = self.window if win is None else win
        form = getattr(win, "native", None) if win else None
        if form is None:
            return
        k = self._dpi_scale()

        def _apply():
            from System.Drawing import Size
            form.MinimumSize = Size(int(size[0] * k), int(size[1] * k))
        try:
            if form.InvokeRequired:
                from System import Action
                form.Invoke(Action(_apply))
            else:
                _apply()
        except Exception:
            log.exception("Setting the minimum window size failed")

    def _monitor_rect(self):
        return system.monitor_rect(self.settings.monitor)

    @staticmethod
    def _dpi_scale() -> float:
        if sys.platform != "win32":
            return 1.0            # macOS works in points, so pywebview's move/resize match the monitor list
        try:
            import ctypes
            return ctypes.windll.user32.GetDpiForSystem() / 96.0
        except Exception:
            return 1.0

    def _monitor_rect_dip(self):
        """The chosen monitor in pywebview's logical pixels, the space window.move/resize use."""
        x, y, w, h = self._monitor_rect()
        k = self._dpi_scale()
        return int(x / k), int(y / k), int(w / k), int(h / k)

    @staticmethod
    def _fit_rect(rect, area, min_size):
        """Keeps a remembered window rect usable: inside the screen, above the minimum, and
        never so far off it that there's no way to drag the window back."""
        x, y, w, h = (int(v) for v in rect)
        ax, ay, aw, ah = area
        min_w, min_h = min_size
        w = max(min_w, min(w, aw))
        h = max(min_h, min(h, ah))
        x = min(max(x, ax - w + 90), ax + aw - 90)
        y = min(max(y, ay), ay + ah - 48)
        return x, y, w, h

    def _mini_rect(self):
        """Where the miniplayer goes: its remembered spot, or (first run) bottom-right, clear of the taskbar."""
        s = self.settings
        x, y, w, h = self._monitor_rect_dip()
        if self._is_screen_sized(s.mini_w, s.mini_h):
            s.mini_x, s.mini_y = -1, -1
            s.mini_w, s.mini_h = self.MINI_SIZE
        if s.mini_x >= 0 and s.mini_y >= 0:
            rect = (s.mini_x, s.mini_y, s.mini_w, s.mini_h)
            return self._fit_rect(rect, self._area_holding(rect, (x, y, w, h)), self.MINI_MIN)
        mw = max(self.MINI_MIN[0], min(int(s.mini_w), w))
        mh = max(self.MINI_MIN[1], min(int(s.mini_h), h - 72))
        return max(x, x + w - mw - 24), max(y, y + h - mh - 72), mw, mh

    def _area_holding(self, rect, fallback):
        """The monitor (logical pixels) a remembered window was left on, so it isn't pulled back to another."""
        monitors = system.list_monitors()
        if len(monitors) > 1:
            k = self._dpi_scale()
            cx, cy = rect[0] + rect[2] / 2, rect[1] + rect[3] / 2
            for m in monitors:
                x, y, w, h = (int(m[n] / k) for n in ("x", "y", "w", "h"))
                if x <= cx < x + w and y <= cy < y + h:
                    return x, y, w, h
        return fallback

    def set_miniplayer_size(self, name: str):
        """A preset size from Settings, for when dragging the edges is fiddly."""
        if name not in self.MINI_PRESETS:
            raise ValueError("size")
        s = self.settings
        s.mini_w, s.mini_h = self.MINI_PRESETS[name]
        windows = [self._mini_window]
        if s.display_mode == DisplayMode.MINIPLAYER:
            windows.append(self.window)
        for win in windows:
            if win is None or not HAS_WEBVIEW:
                continue
            try:
                x, y, w, h = self._mini_rect()
                ax, ay, aw, ah = self._area_holding((x, y, w, h), self._monitor_rect_dip())
                x, y = max(ax, min(x, ax + aw - w)), max(ay, min(y, ay + ah - h))
                if s.mini_x >= 0 and s.mini_y >= 0:
                    s.mini_x, s.mini_y = x, y
                self._quiet_geometry()
                win.resize(w, h)
                win.move(x, y)
            except Exception:
                log.exception("Resizing the miniplayer failed")
        self.save()
        return self.settings_payload()

    def _float_rect(self):
        """The floating window's saved size and position, or centred on first run."""
        s = self.settings
        x, y, w, h = self._monitor_rect_dip()
        if s.float_x >= 0 and s.float_y >= 0:
            return self._fit_rect((s.float_x, s.float_y, s.float_w, s.float_h), (x, y, w, h), self.WINDOW_MIN)
        fw = max(self.WINDOW_MIN[0], min(int(s.float_w), w))
        fh = max(self.WINDOW_MIN[1], min(int(s.float_h), h))
        return x + (w - fw) // 2, y + (h - fh) // 2, fw, fh

    def _widget_rect(self):
        """The lyrics widget's saved spot, or (first run) centred near the bottom of the chosen monitor."""
        s = self.settings
        x, y, w, h = self._monitor_rect_dip()
        if not (s.widget_x == -1 and s.widget_y == -1):
            rect = (s.widget_x, s.widget_y, s.widget_w, s.widget_h)
            return self._fit_rect(rect, self._area_holding(rect, (x, y, w, h)), self.WIDGET_MIN)
        ww = max(self.WIDGET_MIN[0], min(int(s.widget_w), w))
        wh = max(self.WIDGET_MIN[1], min(int(s.widget_h), h))
        return x + (w - ww) // 2, max(y, y + h - wh - 140), ww, wh

    def _reposition(self):
        """Moves (and fits) the lyrics to the chosen monitor in whatever mode we're in."""
        if not (self.window and HAS_WEBVIEW):
            return
        mode = self.settings.display_mode
        if mode == DisplayMode.DESKTOP_WIDGET:
            win = self._widget_window
            if win is not None:
                try:
                    gx, gy, gw, gh = self._widget_rect()
                    win.resize(gw, gh)
                    win.move(gx, gy)
                except Exception:
                    log.exception("Moving the lyrics widget failed")
            return
        try:
            if mode == DisplayMode.DESKTOP_WALLPAPER:
                self.pinner.attach(self._window_hwnd(), self._monitor_rect())
                return
            x, y, w, h = self._monitor_rect_dip()
            was_full = bool(self.window.fullscreen)
            if was_full:
                self.window.toggle_fullscreen()
            if mode == DisplayMode.FULLSCREEN_AMBIENT:
                self.window.move(x + 40, y + 40)
                self.window.toggle_fullscreen()
            elif mode == DisplayMode.MINIPLAYER:
                gx, gy, gw, gh = self._mini_rect()
                self.window.resize(gw, gh)
                self.window.move(gx, gy)
            else:
                gx, gy, gw, gh = self._float_rect()
                self.window.resize(gw, gh)
                self.window.move(gx, gy)
        except Exception:
            log.exception("Moving to monitor failed")

    def _fix_point(self, anchor: str):
        """Which corner of the window stays put while it is resized from the opposite edge."""
        from webview.window import FixPoint
        anchor = str(anchor or "nw").lower()
        fix = FixPoint(0)
        if "n" in anchor:
            fix |= FixPoint.NORTH
        if "s" in anchor:
            fix |= FixPoint.SOUTH
        if "w" in anchor:
            fix |= FixPoint.WEST
        if "e" in anchor:
            fix |= FixPoint.EAST
        return fix

    def _resize_to(self, win, width, height, anchor="nw"):
        """Sizes a frameless window from a drag on one of its edges (called from the page)."""
        if win is None or not HAS_WEBVIEW:
            return False
        mini = win is self._mini_window or self.settings.display_mode == DisplayMode.MINIPLAYER
        if win is self._widget_window and win is not None:
            min_w, min_h = self.WIDGET_MIN
        else:
            min_w, min_h = self.MINI_MIN if mini else self.WINDOW_MIN
        _, _, max_w, max_h = self._monitor_rect_dip()
        width = max(min_w, min(int(width), max_w))
        height = max(min_h, min(int(height), max_h))
        try:
            win.resize(width, height, self._fix_point(anchor))
        except Exception:
            log.exception("Resizing the window failed")
            return False
        return True

    def resize_window(self, width, height, anchor="nw"):
        return self._resize_to(self.window, width, height, anchor)

    def resize_miniplayer(self, width, height, anchor="nw"):
        return self._resize_to(self._mini_window, width, height, anchor)

    def resize_widget(self, width, height, anchor="nw"):
        if self.settings.widget_locked:
            return False
        return self._resize_to(self._widget_window, width, height, anchor)

    def _quiet_geometry(self, seconds: float = 1.5):
        self._geom_quiet_until = max(self._geom_quiet_until, time.monotonic() + seconds)

    def _is_screen_sized(self, w, h) -> bool:
        if w is None or h is None:
            return False
        try:
            _, _, mw, mh = self._monitor_rect_dip()
            return int(w) >= mw * 0.9 and int(h) >= mh * 0.9
        except Exception:
            return False

    def _remember_geometry(self, kind: str, **values):
        """Stores a window rectangle the user just dragged/resized (debounced save)."""
        s = self.settings
        if time.monotonic() < self._geom_quiet_until or self.runtime.get("hidden"):
            return
        # Windows sends -32000 when a window is minimized or transitioning; never save that
        if any(int(values[k]) <= -10000 for k in ("x", "y") if k in values):
            return
        if kind == "mini" and self._is_screen_sized(values.get("w"), values.get("h")):
            values = {k: v for k, v in values.items() if k not in ("w", "h")}
        fields = ("x", "y", "w", "h")
        changed = False
        for name in fields:
            if name not in values:
                continue
            key = f"{kind}_{name}"
            if not hasattr(s, key):
                continue
            v = int(values[name])
            if getattr(s, key) != v:
                setattr(s, key, v)
                changed = True
        if not changed:
            return
        now = time.monotonic()
        if now - self._geom_saved_at > 1.0:      # don't rewrite the file on every drag pixel
            self._geom_saved_at = now
            self.save()

    def _on_main_moved(self, x, y):
        mode = self.settings.display_mode
        if mode == DisplayMode.MINIPLAYER:
            self._remember_geometry("mini", x=x, y=y)
        elif mode == DisplayMode.DESKTOP_OVERLAY:
            self._remember_geometry("float", x=x, y=y)

    def _on_main_resized(self, w, h):
        mode = self.settings.display_mode
        if mode == DisplayMode.MINIPLAYER:
            self._remember_geometry("mini", w=w, h=h)
        elif mode == DisplayMode.DESKTOP_OVERLAY:
            self._remember_geometry("float", w=w, h=h)

    def _on_main_restored(self):
        """Back from minimised: cover the monitor again and make the webview draw itself again."""
        threading.Timer(0.15, self._refresh_after_restore).start()

    def _refresh_after_restore(self):
        if not (self.window and HAS_WEBVIEW):
            return
        try:
            if self.settings.display_mode == DisplayMode.FULLSCREEN_AMBIENT:
                from src.core.desktop import cover_monitor
                hwnd, (x, y, w, h) = self._window_hwnd(), self._monitor_rect()
                # a one-pixel size change makes WebView2 repaint instead of leaving a black surface
                cover_monitor(hwnd, (x, y, w, h - 1), topmost=self.screensaver)
                cover_monitor(hwnd, (x, y, w, h), topmost=self.screensaver)
            self.window.evaluate_js("window.lyrifyRestored && window.lyrifyRestored()")
        except Exception:
            log.debug("Refreshing after restore failed", exc_info=True)

    def _overlay_wanted(self) -> bool:
        return bool(self.settings.miniplayer_overlay) and not self.screensaver \
            and self.settings.display_mode != DisplayMode.MINIPLAYER

    def _create_miniplayer_window(self, attempt: int = 1):
        gx, gy, gw, gh = self._mini_rect()
        win = webview.create_window(
            "Lyrify Miniplayer", self._ui("index.html") + "#view=mini", js_api=self.bridge,
            frameless=True, easy_drag=True, resizable=True, on_top=True,
            min_size=self.MINI_MIN, x=gx, y=gy, width=gw, height=gh,
            background_color="#0b0b0d", transparent=(sys.platform == "darwin"),
        )
        self._mini_window = win

        def _shown():
            self._set_min_size(self.MINI_MIN, win)
            self._set_on_top(True, win)
            if self.runtime.get("hidden"):
                try:
                    win.hide()
                except Exception:
                    pass
        loaded = threading.Event()

        def _loaded():
            loaded.set()
            self._set_on_top(True, win)
            self._raise_on_top(win)          # the page is up: make sure nothing sits on top of it
        win.events.shown += _shown
        win.events.loaded += _loaded
        win.events.moved += lambda x, y: self._remember_geometry("mini", x=x, y=y)
        win.events.resized += lambda w, h: self._remember_geometry("mini", w=w, h=h)
        win.events.closed += lambda w=win: self._forget_miniplayer_window(w)
        # at sign-in the system is busy and the page can fail to come up: look again, and start over once or twice
        timer = threading.Timer(12.0, self._check_miniplayer_loaded, args=(win, loaded, attempt))
        timer.daemon = True
        timer.start()

    def _check_miniplayer_loaded(self, win, loaded, attempt):
        if loaded.is_set() or self._mini_window is not win or not self._overlay_wanted():
            return
        log.warning("The miniplayer page did not load (attempt %d); creating it again", attempt)
        self._mini_window = None
        threading.Thread(target=self._destroy_window, args=(win,), daemon=True, name="miniplayer-close").start()
        if attempt < 3:
            try:
                self._create_miniplayer_window(attempt + 1)
            except Exception:
                log.exception("Re-creating the miniplayer overlay failed")
                self._mini_window = None

    def _forget_miniplayer_window(self, win=None):
        # only the window that closed: a late 'closed' from an old window must not drop a newer one
        if win is None or self._mini_window is win:
            self._mini_window = None

    def _sync_miniplayer_window(self):
        """Shows, creates or closes the always-on-top miniplayer that floats over the other modes."""
        if not (HAS_WEBVIEW and self.window):
            return
        if not self._overlay_wanted():
            win, self._mini_window = self._mini_window, None
            if win is not None:
                # destroy() waits for the window to have been shown; never block a settings
                # click or the tray on that, and never on a window that is still starting up
                threading.Thread(target=self._destroy_window, args=(win,), daemon=True,
                                 name="miniplayer-close").start()
            return
        if self._mini_window is None:
            try:
                self._create_miniplayer_window()
            except Exception:
                log.exception("Creating the miniplayer overlay failed")
                self._mini_window = None
        else:
            try:
                self._mini_window.show()
            except Exception:
                log.exception("Showing the miniplayer overlay failed")

    @staticmethod
    def _destroy_window(win):
        try:
            win.events.shown.wait(5)
            win.destroy()
        except Exception:
            log.exception("Closing a window failed")

    def _sync_miniplayer_visibility(self):
        hidden = bool(self.runtime.get("hidden"))
        for kind, win in (("mini", self._mini_window), ("widget", self._widget_window), ("icon", self._icon_window)):
            if win is None:
                continue
            try:
                if hidden:
                    win.hide()
                else:
                    win.show()
                    if kind in ("widget", "icon"):
                        self._make_transparent(win)
                    if kind in ("mini", "widget"):
                        self._raise_on_top(win)
                    elif kind == "icon":
                        self._send_to_desktop_base(win)
            except Exception:
                log.exception("Hiding or showing an overlay window failed")

    def close_miniplayer_overlay(self):
        self.settings.miniplayer_overlay = False
        self._sync_miniplayer_window()
        self.push()
        self.save()
        return True

    # ------------------------------------------------------------------ lyrics widget
    # A transparent, frameless, always-on-top window of its own. A window's transparency can only be
    # chosen when it is created, so (like the miniplayer overlay) this is a separate window rather than a
    # restyled main window. While the mode is on the main window is just hidden.
    def _create_widget_window(self, attempt: int = 1):
        gx, gy, gw, gh = self._widget_rect()
        self._quiet_geometry(2.5)
        win = webview.create_window(
            "Lyrify Widget", self._ui("index.html") + "#view=widget", js_api=self.bridge,
            frameless=True, easy_drag=sys.platform == "win32" or not self.settings.widget_locked,
            resizable=True, on_top=True,
            min_size=self.WIDGET_MIN, x=gx, y=gy, width=gw, height=gh,
            background_color="#000000", transparent=True,
        )
        self._widget_window = win

        def _shown():
            self._quiet_geometry(2.0)
            try:
                win.resize(gw, gh)
                win.move(gx, gy)
            except Exception:
                pass
            self._set_min_size(self.WIDGET_MIN, win)
            self._set_on_top(True, win)
            self._make_transparent(win)
            if self.runtime.get("hidden"):
                try:
                    win.hide()
                except Exception:
                    pass
        loaded = threading.Event()

        def _loaded():
            loaded.set()
            self._set_on_top(True, win)
            self._raise_on_top(win)
            self._make_transparent(win)

        def _resized(w, h):
            self._remember_geometry("widget", w=w, h=h)
            self._make_transparent(win)               # resizing is what brought the white box back
        win.events.shown += _shown
        win.events.loaded += _loaded
        win.events.moved += lambda x, y: self._remember_geometry("widget", x=x, y=y)
        win.events.resized += _resized
        win.events.closed += lambda w=win: self._forget_widget_window(w)
        timer = threading.Timer(12.0, self._check_widget_loaded, args=(win, loaded, attempt))
        timer.daemon = True
        timer.start()

    def _make_transparent(self, win):
        """Keeps the widget see-through on Windows.

        pywebview only starts a transparent window hidden and shows it late; the moment the form is painted
        again (clicked, resized, activated) its default light BackColor shows through as a white box. Painting
        the form black and extending the DWM glass frame over the whole client area turns that black into
        transparent glass, so the page's own alpha is what you see.
        """
        if sys.platform != "win32" or win is None:
            return
        form = getattr(win, "native", None)
        hwnd = self._native_window(win)
        if form is None or not hwnd:
            return

        def _apply():
            try:
                from System.Drawing import Color
                if form.BackColor.ToArgb() != Color.Black.ToArgb():
                    form.BackColor = Color.Black
            except Exception:
                log.debug("Setting the widget's back colour failed", exc_info=True)
            try:
                import ctypes

                class _Margins(ctypes.Structure):
                    _fields_ = [("l", ctypes.c_int), ("r", ctypes.c_int), ("t", ctypes.c_int), ("b", ctypes.c_int)]
                m = _Margins(-1, -1, -1, -1)
                ctypes.windll.dwmapi.DwmExtendFrameIntoClientArea(ctypes.c_void_p(hwnd), ctypes.byref(m))
            except Exception:
                log.debug("Extending the glass frame failed", exc_info=True)
        try:
            if form.InvokeRequired:
                from System import Action
                form.Invoke(Action(_apply))
            else:
                _apply()
        except Exception:
            log.debug("Making the widget transparent failed", exc_info=True)

    def _check_widget_loaded(self, win, loaded, attempt):
        if loaded.is_set() or self._widget_window is not win or self.settings.display_mode != DisplayMode.DESKTOP_WIDGET:
            return
        log.warning("The lyrics widget page did not load (attempt %d); creating it again", attempt)
        self._widget_window = None
        threading.Thread(target=self._destroy_window, args=(win,), daemon=True, name="widget-close").start()
        if attempt < 3:
            try:
                self._create_widget_window(attempt + 1)
            except Exception:
                log.exception("Re-creating the lyrics widget failed")
                self._widget_window = None

    def _forget_widget_window(self, win=None):
        if win is None or self._widget_window is win:
            self._widget_window = None

    def _sync_widget_window(self):
        """Creates or shows the widget while its mode is on, closes it otherwise; keeps the main window out of the way."""
        if not (HAS_WEBVIEW and self.window):
            return
        wanted = self.settings.display_mode == DisplayMode.DESKTOP_WIDGET and not self.screensaver
        if not wanted:
            win, self._widget_window = self._widget_window, None
            if win is not None:
                threading.Thread(target=self._destroy_window, args=(win,), daemon=True, name="widget-close").start()
            if self._main_hidden_for_widget:
                self._main_hidden_for_widget = False
                try:
                    self.window.show()
                except Exception:
                    log.exception("Showing the main window again failed")
            return
        if not self._main_hidden_for_widget:
            self._main_hidden_for_widget = True
            try:
                self.window.hide()
            except Exception:
                log.exception("Hiding the main window failed")
        if self._widget_window is None:
            try:
                self._create_widget_window()
            except Exception:
                log.exception("Creating the lyrics widget failed")
                self._widget_window = None
        elif not self.runtime.get("hidden"):
            try:
                self._widget_window.show()
            except Exception:
                log.exception("Showing the lyrics widget failed")

    def _icon_rect(self):
        mx, my, mw, mh = self._monitor_rect_dip()
        scale = max(0.6, min(1.8, float(getattr(self.settings, "icon_scale", 1.0) or 1.0)))
        iw = max(144, round(224 * scale))
        ih = max(156, round(244 * scale))
        s = self.settings
        if not (s.icon_x == -1 and s.icon_y == -1):
            rect = (s.icon_x, s.icon_y, iw, ih)
            area = self._area_holding(rect, (mx, my, mw, mh))
            fx, fy, _, _ = self._fit_rect(rect, area, (iw, ih))
            return (fx, fy, iw, ih)
        x = mx + 24
        y = my + max(24, mh - ih - 64)
        return (x, y, iw, ih)

    @staticmethod
    def _apply_tool_exstyle(hwnd: int) -> None:
        """Apply WS_EX_TOOLWINDOW and clear WS_EX_APPWINDOW so borderless widgets stay out of Alt+Tab."""
        if sys.platform != "win32" or not hwnd:
            return
        import ctypes
        GWL_EXSTYLE = -20
        WS_EX_TOOLWINDOW = 0x00000080
        WS_EX_APPWINDOW = 0x00040000
        SWP_FLAGS = 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020  # NOSIZE | NOMOVE | NOZORDER | NOACTIVATE | FRAMECHANGED
        user32 = ctypes.windll.user32
        get_long = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
        set_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        get_long.argtypes = [ctypes.c_void_p, ctypes.c_int]
        get_long.restype = ctypes.c_ssize_t
        set_long.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
        set_long.restype = ctypes.c_ssize_t
        ex = get_long(ctypes.c_void_p(hwnd), GWL_EXSTYLE)
        next_ex = (ex & ~WS_EX_APPWINDOW) | WS_EX_TOOLWINDOW
        if next_ex != ex:
            set_long(ctypes.c_void_p(hwnd), GWL_EXSTYLE, next_ex)
        user32.SetWindowPos(ctypes.c_void_p(hwnd), None, 0, 0, 0, 0, SWP_FLAGS)

    def _make_tool_window(self, win):
        """Hide the window from the taskbar and Windows Alt+Tab without disturbing WinForms transparency."""
        if sys.platform != "win32" or win is None:
            return
        form = getattr(win, "native", None)
        if form is None:
            return

        def _apply():
            try:
                if getattr(form, "ShowInTaskbar", True):
                    form.ShowInTaskbar = False
            except Exception:
                log.debug("Hiding icon window from taskbar failed", exc_info=True)
            try:
                handle = getattr(form, "Handle", None)
                hwnd = int(handle.ToInt64()) if handle is not None and hasattr(handle, "ToInt64") else int(handle)
                self._apply_tool_exstyle(hwnd)
            except Exception:
                log.debug("Applying WS_EX_TOOLWINDOW failed", exc_info=True)

        try:
            if getattr(form, "InvokeRequired", False):
                from System import Action
                form.Invoke(Action(_apply))
            else:
                _apply()
        except Exception:
            log.debug("Setting tool window style failed", exc_info=True)

    @staticmethod
    def _desktop_insert_after(hwnd: int) -> int:
        """HWND to pass to SetWindowPos so `hwnd` sits immediately above the desktop wallpaper/icons
        (never behind Progman) and below normal app windows."""
        import ctypes
        from src.core.desktop import user32
        GW_HWNDPREV = 3
        progman = user32.FindWindowW("Progman", None)
        if not progman:
            return 1  # HWND_BOTTOM fallback only if Progman does not exist
        buf = ctypes.create_unicode_buffer(64)
        cur = progman
        for _ in range(128):
            prev = user32.GetWindow(cur, GW_HWNDPREV)
            if not prev:
                return 0  # HWND_TOP: no windows above the desktop
            if prev == hwnd:
                cur = prev
                continue
            ctypes.windll.user32.GetClassNameW(ctypes.c_void_p(prev), buf, 64)
            if buf.value in ("Progman", "WorkerW"):
                cur = prev
                continue
            return prev
        return 0

    def _send_to_desktop_base(self, win):
        """Place the icon window at the bottom of the normal window stack (above wallpaper, behind app windows)."""
        if sys.platform != "win32" or win is None:
            return
        hwnd = self._native_window(win)
        if not hwnd:
            return
        try:
            import ctypes
            SWP_NOSIZE = 0x0001
            SWP_NOMOVE = 0x0002
            SWP_NOACTIVATE = 0x0010
            after = self._desktop_insert_after(hwnd)
            ctypes.windll.user32.SetWindowPos(
                ctypes.c_void_p(hwnd), ctypes.c_void_p(after),
                0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
            )
        except Exception:
            log.debug("Sending icon window to desktop base failed", exc_info=True)

    def begin_drag(self, target: str = "icon") -> bool:
        """Starts a native OS window drag on Windows (avoids stuck JS easy_drag outside small windows)."""
        if target == "widget" and self.settings.widget_locked:
            return False
        win = {"icon": self._icon_window, "widget": self._widget_window, "mini": self._mini_window}.get(target, self.window)
        if sys.platform != "win32" or win is None:
            return False
        form = getattr(win, "native", None)
        hwnd = self._native_window(win)
        if form is None or not hwnd:
            return False

        def _drag():
            try:
                import ctypes
                ctypes.windll.user32.ReleaseCapture()
                ctypes.windll.user32.SendMessageW(ctypes.c_void_p(hwnd), 0x00A1, 2, 0)
            except Exception:
                log.debug("Native window drag failed", exc_info=True)
        try:
            if form.InvokeRequired:
                from System import Action
                form.BeginInvoke(Action(_drag))
            else:
                _drag()
            return True
        except Exception:
            log.debug("Dispatching window drag failed", exc_info=True)
            return False

    def _create_icon_window(self, attempt: int = 1):
        gx, gy, gw, gh = self._icon_rect()
        self._quiet_geometry(2.5)
        win = webview.create_window(
            "Lyrify Icon", self._ui("index.html") + "#view=icon", js_api=self.bridge,
            frameless=True, easy_drag=(sys.platform == "darwin"), resizable=False, on_top=False,
            min_size=(130, 140), x=gx, y=gy, width=gw, height=gh,
            background_color="#000000", transparent=True,
        )
        self._icon_window = win
        loaded = threading.Event()

        def _shown():
            self._quiet_geometry(2.0)
            try:
                win.resize(gw, gh)
                win.move(gx, gy)
            except Exception:
                pass
            self._set_min_size((130, 140), win)
            self._make_transparent(win)
            self._make_tool_window(win)
            self._send_to_desktop_base(win)
            if self.runtime.get("hidden"):
                try:
                    win.hide()
                except Exception:
                    pass

        def _loaded():
            loaded.set()
            self._make_transparent(win)
            self._make_tool_window(win)
            self._send_to_desktop_base(win)

        win.events.shown += _shown
        win.events.loaded += _loaded
        win.events.moved += lambda x, y: self._remember_geometry("icon", x=x, y=y)
        win.events.closed += lambda w=win: self._forget_icon_window(w)
        timer = threading.Timer(12.0, self._check_icon_loaded, args=(win, loaded, attempt))
        timer.daemon = True
        timer.start()

    def _check_icon_loaded(self, win, loaded, attempt):
        wanted = self.settings.display_mode in (DisplayMode.DESKTOP_WALLPAPER, DisplayMode.NONE) and not self.screensaver
        if loaded.is_set() or self._icon_window is not win or not wanted:
            return
        log.warning("The desktop icon page did not load (attempt %d); creating it again", attempt)
        self._icon_window = None
        threading.Thread(target=self._destroy_window, args=(win,), daemon=True, name="icon-close").start()
        if attempt < 3:
            try:
                self._create_icon_window(attempt + 1)
            except Exception:
                log.exception("Re-creating desktop icon window failed")
                self._icon_window = None

    def _forget_icon_window(self, win=None):
        if win is None or self._icon_window is win:
            self._icon_window = None

    def _sync_icon_window(self):
        """Shows the clickable, movable desktop icon + mode switcher in Desktop Wallpaper and None modes."""
        if not (HAS_WEBVIEW and self.window):
            return
        mode = self.settings.display_mode
        wanted = mode in (DisplayMode.DESKTOP_WALLPAPER, DisplayMode.NONE) and not self.screensaver
        if not wanted:
            win, self._icon_window = self._icon_window, None
            if win is not None:
                threading.Thread(target=self._destroy_window, args=(win,), daemon=True, name="icon-close").start()
            if self._main_hidden_for_icon:
                self._main_hidden_for_icon = False
                if not self._main_hidden_for_widget:
                    try:
                        self.window.show()
                    except Exception:
                        log.exception("Showing main window after None mode failed")
            return
        if mode == DisplayMode.NONE:
            if not self._main_hidden_for_icon:
                self._main_hidden_for_icon = True
                try:
                    self.window.hide()
                except Exception:
                    log.exception("Hiding main window for None mode failed")
        elif self._main_hidden_for_icon:
            self._main_hidden_for_icon = False
            try:
                self.window.show()
            except Exception:
                log.exception("Showing main window failed")
        if self._icon_window is None:
            try:
                self._create_icon_window()
            except Exception:
                log.exception("Creating desktop icon window failed")
                self._icon_window = None
        elif not self.runtime.get("hidden"):
            try:
                self._icon_window.show()
            except Exception:
                log.exception("Showing desktop icon window failed")

    def close_widget(self):
        """The widget's own close button: back to the mode that was showing before it."""
        back = self._mode_before_widget
        if back in (DisplayMode.DESKTOP_WIDGET, None):
            back = DisplayMode.FULLSCREEN_AMBIENT
        self.set_display_mode(back)
        return True

    def set_display_mode(self, mode: DisplayMode):
        if mode == DisplayMode.DESKTOP_WIDGET and self.settings.display_mode != DisplayMode.DESKTOP_WIDGET:
            self._mode_before_widget = self.settings.display_mode
        self._quiet_geometry()
        self.settings.display_mode = mode
        self.push()
        self.save()
        if not (self.window and HAS_WEBVIEW):
            self._sync_miniplayer_window()
            return
        try:
            if mode == DisplayMode.DESKTOP_WIDGET:
                if self.window.fullscreen:
                    self.window.toggle_fullscreen()
                if self.pinner.attached:
                    self.pinner.detach()
                self._sync_extra_windows()
                self._sync_icon_window()
                self._sync_widget_window()
                self._sync_miniplayer_window()
                return
            if self._widget_window is not None or self._main_hidden_for_widget:
                self._sync_widget_window()          # leaving the widget: close it, bring the main window back
            if mode == DisplayMode.NONE:
                if self.window.fullscreen:
                    self.window.toggle_fullscreen()
                if self.pinner.attached:
                    self.pinner.detach()
                self._sync_extra_windows()
                self._sync_icon_window()
                self._sync_miniplayer_window()
                return
            if mode == DisplayMode.DESKTOP_WALLPAPER:
                if self.window.fullscreen:
                    self.window.toggle_fullscreen()
                self.pinner.attach(self._window_hwnd(), self._monitor_rect())
                self._sync_extra_windows()
                self._sync_icon_window()
                self._sync_miniplayer_window()
                return
            self._sync_icon_window()
            if self.pinner.attached:
                self.pinner.detach()
            self._sync_extra_windows()
            want_fullscreen = (mode == DisplayMode.FULLSCREEN_AMBIENT)
            mini = (mode == DisplayMode.MINIPLAYER)
            if not want_fullscreen:
                if self.window.fullscreen:
                    self.window.toggle_fullscreen()
                # lower the floor before shrinking, raise it after growing
                self._set_min_size(self.MINI_MIN if mini else self.WINDOW_MIN)
            else:
                self._set_min_size(self.WINDOW_MIN)
            self._reposition()
            self._quiet_geometry()
            # a miniplayer is only useful if it stays visible
            self._set_on_top(True if mini else self.settings.always_on_top)
            self._sync_miniplayer_window()
        except Exception:
            log.exception("Display mode switch failed")

    def toggle_mock_mode(self, is_mock: bool):
        self.settings.mock_mode = is_mock
        self.push()
        self.current_track = None  # Force refresh

    def seek(self, position_sec: float):
        try:
            pos = max(0.0, float(position_sec))
        except (TypeError, ValueError):
            return
        t = self.current_track
        if t and t.duration > 0:
            pos = min(pos, t.duration)
        if self.settings.mock_mode:
            self.mock_provider.seek(pos)
        else:
            # The media session only exists on the polling thread, so hand the jump over to it.
            self._commands.put(("seek", pos))

    # playback controls: the demo player directly, real apps through Windows' media controls
    # (run on the polling thread, where the media session lives)
    def toggle_playback(self):
        if self.settings.mock_mode:
            self.mock_provider.toggle_playback()
        else:
            self._commands.put("play_pause")

    def next_track(self):
        if self.settings.mock_mode:
            self.mock_provider.next_track()
        else:
            self._commands.put("next")

    def prev_track(self):
        if self.settings.mock_mode:
            self.mock_provider.prev_track()
        else:
            self._commands.put("previous")

    # ------------------------------------------------------------------ timing
    def set_timing_offset(self, offset_ms: int):
        self.settings.timing_offset_ms = int(offset_ms)
        self.push()
        self.save()

    def adjust_timing_offset(self, delta_ms: int):
        self.set_timing_offset(self.settings.timing_offset_ms + int(delta_ms))

    def adjust_song_offset(self, delta_ms: int):
        """Nudges timing for the song that's playing; remembered for next time."""
        t = self.current_track
        if not t:
            return self.adjust_timing_offset(delta_ms)
        current = self.runtime["song_offset_ms"]
        new = current + int(delta_ms)
        if self.config:
            new = self.config.set_song_offset(t.title, t.artist, new)
        self.runtime["song_offset_ms"] = new
        self.push()
        return new

    def reset_song_offset(self):
        t = self.current_track
        if t and self.config:
            self.config.set_song_offset(t.title, t.artist, 0)
        self.runtime["song_offset_ms"] = 0
        self.push()
        return 0

    # ------------------------------------------------------------------ lyrics actions
    def _snapshot(self):
        if self.current_track and self.current_doc:
            self.bridge.update_snapshot(self.current_track, self.current_doc,
                                        self.current_palette or PaletteTheme.default_theme(), self.settings)
            self.push()
            self._emit_status()

    def save_tapped_timings(self, lines: list) -> bool:
        from src.lyrics.tapsync import build_enhanced_lrc, tapped_count
        track = self.current_track
        if not track or not lines or tapped_count(lines) == 0:
            return False
        doc = self.lyrics_service.save_tapped_lrc(track.title, track.artist, build_enhanced_lrc(lines))
        if doc:
            self.current_doc = doc
            self._snapshot()
        return bool(doc)

    def reset_tapped_timings(self) -> bool:
        track = self.current_track
        if not track:
            return False
        self.lyrics_service.delete_tapped(track.title, track.artist)
        self.current_doc = self.lyrics_service.get_lyrics(track.title, track.artist, track.duration)
        self._snapshot()
        return True

    def search_lyrics(self, query: str = "") -> list:
        t = self.current_track
        if not t and not query:
            return []
        return self.lyrics_service.search_alternatives(t.title if t else "", t.artist if t else "", query)

    def use_lyrics(self, lrclib_id: int) -> bool:
        t = self.current_track
        if not t:
            return False
        doc = self.lyrics_service.use_alternative(t.title, t.artist, lrclib_id)
        if doc:
            self.current_doc = doc
            self._snapshot()
        return bool(doc)

    def import_lyrics(self, text: str) -> bool:
        t = self.current_track
        if not t:
            return False
        doc = self.lyrics_service.import_lyrics(t.title, t.artist, text)
        if doc:
            self.current_doc = doc
            self._snapshot()
        return bool(doc)

    # ------------------------------------------------------------------ windows
    def _ui(self, name: str) -> str:
        return (UI_DIR / name).resolve().as_uri()

    def open_sync_window(self):
        """Opens the tap-to-sync window for the song that's playing."""
        if not HAS_WEBVIEW:
            return
        if self._sync_window is not None:
            try:
                self._sync_window.show()
                self._sync_window.restore()
                return
            except Exception:
                self._sync_window = None
        self._sync_window = webview.create_window(
            "Lyrify — Sync words", self._ui("sync.html"), js_api=self.bridge,
            width=980, height=600, min_size=(720, 460), background_color="#0b0b0d", on_top=True,
        )
        self._sync_window.events.closed += lambda: setattr(self, "_sync_window", None)

    # ------------------------------------------------------------------ quick menu (tray click)
    QUICK_SIZE = (360, 640)

    @staticmethod
    def _quick_menu_rect(cursor, work, size):
        """Where the quick menu opens: by the tray icon, inside the usable part of that screen (never behind the taskbar)."""
        (cx, cy), (wx, wy, ww, wh), (w, h) = cursor, work, size
        w, h = min(w, ww - 16), min(h, wh - 16)
        x = max(wx + 8, min(cx - w // 2, wx + ww - w - 8))
        y = max(wy + 8, min(cy - h - 12, wy + wh - h - 8))
        return int(x), int(y), int(w), int(h)

    def _cursor_and_work(self):
        """Mouse position and the work area (screen minus taskbar) of the monitor it is on."""
        cx = cy = 0
        if sys.platform == "win32":
            try:
                import ctypes
                from ctypes import wintypes
                pt = wintypes.POINT()
                ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
                cx, cy = pt.x, pt.y
            except Exception:
                pass
        mons = system.list_monitors()
        pick = next((m for m in mons if m["x"] <= cx < m["x"] + m["w"] and m["y"] <= cy < m["y"] + m["h"]), None)
        pick = pick or (mons[0] if mons else None)
        work = tuple(pick["work"]) if pick else (0, 0, *primary_screen_size())
        if not pick:
            cx, cy = work[2] - 40, work[3]
        return (cx, cy), work

    def toggle_quick_menu(self):
        """Tray click: opens the quick menu, or closes it if it is already open."""
        if not HAS_WEBVIEW or self.screensaver:
            return
        if self._quick_window is not None:
            self.close_quick_menu()
        elif time.monotonic() - self._quick_closed_at > 0.35:      # a click that just closed it by taking focus is not a request to reopen
            self._create_quick_window()

    def _create_quick_window(self):
        cursor, work = self._cursor_and_work()
        x, y, w, h = self._quick_menu_rect(cursor, work, self.QUICK_SIZE)
        kwargs = dict(js_api=self.bridge, frameless=True, easy_drag=False, resizable=False, on_top=True,
                      x=x, y=y, width=w, height=h, background_color="#000000")
        try:
            win = webview.create_window("Lyrify", self._ui("menu.html"), shadow=True, **kwargs)
        except TypeError:                                          # a pywebview without the shadow option
            win = webview.create_window("Lyrify", self._ui("menu.html"), **kwargs)
        self._quick_window = win

        def _shown():
            self._set_on_top(True, win)
            self._round_corners(win)
            self._focus_window(win)
            threading.Thread(target=self._watch_quick_focus, args=(win,), daemon=True, name="quick-menu-focus").start()
        win.events.shown += _shown
        win.events.closed += lambda w=win: self._forget_quick_window(w)

    def _forget_quick_window(self, win=None):
        if win is None or self._quick_window is win:
            self._quick_window = None

    def close_quick_menu(self):
        win, self._quick_window = self._quick_window, None
        self._quick_closed_at = time.monotonic()
        if win is not None:
            threading.Thread(target=self._destroy_window, args=(win,), daemon=True, name="quick-menu-close").start()
        return True

    def _watch_quick_focus(self, win):
        """Like any tray panel: it goes away when you click somewhere else."""
        if sys.platform != "win32":
            return
        from src.core.desktop import user32
        time.sleep(0.7)                                            # let it take focus first
        while self._quick_window is win and self.is_running:
            hwnd = self._native_window(win)
            if hwnd and user32.GetForegroundWindow() != hwnd:
                if self._quick_window is win:
                    self.close_quick_menu()
                return
            time.sleep(0.12)

    @staticmethod
    def _round_corners(win):
        """Rounded corners on Windows 11 (ignored on Windows 10)."""
        if sys.platform != "win32":
            return
        hwnd = AppCoordinator._native_window(win)
        if not hwnd:
            return
        try:
            import ctypes
            pref = ctypes.c_int(2)                                 # DWMWCP_ROUND
            ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 33, ctypes.byref(pref), ctypes.sizeof(pref))
        except Exception:
            pass

    @staticmethod
    def _focus_window(win):
        try:
            hwnd = AppCoordinator._native_window(win)
            if sys.platform == "win32" and hwnd:
                from src.core.desktop import user32
                user32.SetForegroundWindow(hwnd)
        except Exception:
            pass

    def open_settings_window(self):
        """Small settings window; closing it just goes back to the tray."""
        if not HAS_WEBVIEW:
            return
        win = self.settings_window
        if win is not None:
            try:
                win.show()
                win.restore()
                # a window that was fading out when it was last "closed" must not come back invisible
                win.evaluate_js("window.lyrifyReopen && window.lyrifyReopen();")
                self._focus_window(win)
                return
            except Exception:
                self.settings_window = None
        win = webview.create_window(
            "Lyrify Settings", self._ui("settings.html"), js_api=self.bridge,
            width=880, height=680, min_size=(640, 520), background_color="#0e0e11",
        )
        self.settings_window = win
        loaded = threading.Event()
        win.events.loaded += loaded.set
        # only the window that closed clears the reference: a late 'closed' from an old window must not
        # drop a newer one (that left a second, blank window behind on the next open)
        win.events.closed += lambda w=win: self._forget_settings_window(w)
        timer = threading.Timer(10.0, self._check_settings_loaded, args=(win, loaded))
        timer.daemon = True
        timer.start()

    def _forget_settings_window(self, win=None):
        if win is None or self.settings_window is win:
            self.settings_window = None

    def _check_settings_loaded(self, win, loaded):
        """A settings page that never came up (blank window) is closed and opened again, once."""
        if loaded.is_set() or self.settings_window is not win:
            return
        log.warning("The settings page did not load; opening it again")
        self.settings_window = None
        threading.Thread(target=self._destroy_window, args=(win,), daemon=True, name="settings-close").start()
        try:
            self.open_settings_window()
        except Exception:
            log.exception("Re-opening settings failed")

    def open_welcome_window(self):
        """First-run tour, or replay from Settings."""
        if not HAS_WEBVIEW:
            return
        if getattr(self, "welcome_window", None):
            return
        self.welcome_window = webview.create_window(
            "Welcome to Lyrify", self._ui("welcome.html"), js_api=self.bridge,
            width=720, height=700, resizable=False, background_color="#121212", on_top=True,
        )
        self.welcome_window.events.closed += lambda: setattr(self, "welcome_window", None)

    def welcome_info(self) -> Dict[str, object]:
        """Copy, theme previews and current prefs for the first-run tour."""
        from src.core.artist_theme import list_themes
        themes = list_themes()
        return {
            "platform": "macos" if sys.platform == "darwin" else "windows",
            "platform_name": system.PLATFORM_NAME,
            "tray_name": "menu bar" if sys.platform == "darwin" else "tray",
            "hotkey_mods": system.HOTKEY_MODS_LABEL,
            "style": self.settings.display_style.value,
            "artist_themes": self.settings.artist_themes,
            "telemetry_enabled": self.settings.telemetry_enabled,
            "styles": [{"id": k, "label": v} for k, v in STYLE_LABELS.items()],
            "themes": themes[:18],
            "theme_count": len(themes),
        }

    def welcome_action(self, name: str):
        if name == "settings":
            self.open_settings_window()
        elif name == "demo":
            self.toggle_mock_mode(True)
        self.settings.welcomed = True
        self.settings.telemetry_notice_version = max(
            self.settings.telemetry_notice_version,
            CURRENT_TELEMETRY_NOTICE_VERSION,
        )
        self.save()
        maybe_send_telemetry(self.settings, save_fn=self.save)
        w = getattr(self, "welcome_window", None)
        if w is not None:
            try:
                w.destroy()
            except Exception:
                pass
            self.welcome_window = None
        return True

    def open_telemetry_notice_window(self):
        """One-time first-boot notice for this version explaining the anonymous usage count."""
        if not HAS_WEBVIEW:
            return
        if getattr(self, "telemetry_notice_window", None):
            return
        self.telemetry_notice_window = webview.create_window(
            "A quick note from Lyrify", self._ui("telemetry_notice.html"), js_api=self.bridge,
            width=540, height=430, resizable=False, background_color="#121212", on_top=True,
        )
        self.telemetry_notice_window.events.closed += lambda: setattr(self, "telemetry_notice_window", None)

    def telemetry_notice_action(self, choice: str):
        if choice == "opt_out":
            self.settings.telemetry_enabled = False
        elif choice == "accept":
            self.settings.telemetry_enabled = True
        self.settings.telemetry_notice_version = max(
            self.settings.telemetry_notice_version,
            CURRENT_TELEMETRY_NOTICE_VERSION,
        )
        self.save()
        self.push()
        maybe_send_telemetry(self.settings, save_fn=self.save)
        w = getattr(self, "telemetry_notice_window", None)
        if w is not None:
            try:
                w.destroy()
            except Exception:
                pass
            self.telemetry_notice_window = None
        return True

    def _daily_update_check(self):
        """At most once a day, when enabled: a tray notification if a newer release is out."""
        self._report_update_result()
        if not self.settings.check_updates or time.time() - self.settings.last_update_check < 86400:
            return
        self.settings.last_update_check = time.time()
        self.save()
        result = self.check_updates()
        if result.get("available") and self.on_notify:
            self.on_notify("Lyrify update available",
                           f"Version {result['latest']} is out. Settings › About to install.")

    def close_settings_window(self):
        win, self.settings_window = self.settings_window, None
        if win is not None:
            # off this thread: the call comes from the settings page itself, and destroy() can wait on it
            threading.Thread(target=self._destroy_window, args=(win,), daemon=True, name="settings-close").start()
        return True

    # ------------------------------------------------------------------ all displays
    def _extra_monitor_rects(self) -> list:
        """Monitors other than the main one, when "All displays" is on in desktop mode."""
        if self.settings.monitor != -1 or self.settings.display_mode != DisplayMode.DESKTOP_WALLPAPER or self.screensaver:
            return []
        mons = system.list_monitors()
        return [(m["x"], m["y"], m["w"], m["h"]) for m in mons[1:]]

    def _sync_extra_windows(self):
        """One extra lyrics window per extra monitor, each pinned behind that monitor's icons."""
        if not (HAS_WEBVIEW and self.window):
            return
        wanted = self._extra_monitor_rects()
        while len(self.extra_windows) > len(wanted):      # close ones we no longer need
            win, pin = self.extra_windows.pop()
            try:
                pin.detach()
                win.destroy()
            except Exception:
                pass
        for i, rect in enumerate(wanted):
            if i < len(self.extra_windows):
                win, pin = self.extra_windows[i]
                try:
                    pin.attach(pin.hwnd, rect)
                except Exception:
                    log.exception("Re-pinning extra display failed")
                continue
            title = f"Lyrify {i + 2}"
            win = webview.create_window(title, self._ui("index.html"), js_api=self.bridge, frameless=True,
                                        x=rect[0], y=rect[1], width=800, height=600, background_color="#000000",
                                        transparent=(sys.platform == "darwin"))
            pin = DesktopPinner()

            def _shown(w=win, p=pin, r=rect):
                if not p.attach(self._native_window(w), r):
                    log.warning("Could not pin lyrics to display at %s", r)
            win.events.shown += _shown
            self.extra_windows.append((win, pin))

    def open_logs(self):
        if self.log_dir:
            if sys.platform == "win32":
                os.startfile(str(self.log_dir))
            elif sys.platform == "darwin":
                import subprocess
                subprocess.Popen(["open", str(self.log_dir)])
        return str(self.log_dir or "")

    def update_status(self) -> dict:
        with self._update_lock:
            return dict(self._update)

    def _set_update(self, **fields):
        with self._update_lock:
            self._update.update(fields)
            return dict(self._update)

    def _report_update_result(self):
        """After an update: say whether it landed (and why not) instead of staying silent."""
        from src.core.updates import read_applied, read_last_error
        base = self.config.dir if self.config else None
        err = read_last_error(base)
        if err:
            self._set_update(state="error", error=err)
            if self.on_notify:
                self.on_notify("Update failed", err)
            return
        if read_applied(base):
            self._set_update(state="idle", error="")
            if self.on_notify:
                self.on_notify("Lyrify updated", f"You're on version {APP_VERSION}.")

    def check_updates(self, notify: bool = False):
        from src.core.updates import check_for_update, frozen_app_path
        self._set_update(state="checking", error="")
        result = check_for_update(self.settings.update_repo, APP_VERSION)
        frozen = frozen_app_path() is not None
        asset = result.get("asset") or {}
        available = bool(result.get("available"))
        error = result.get("error") or ""
        status = self._set_update(
            state="error" if error else ("available" if available else "idle"),
            current=result.get("current") or APP_VERSION,
            latest=result.get("latest") or "",
            url=result.get("url") or "",
            notes=result.get("notes") or "",
            available=available,
            can_install=bool(available and asset and frozen),
            error=error,
            asset_name=asset.get("name") or "",
            kind=asset.get("kind") or "",
            progress=0.0,
            bytes=0,
            total=int(asset.get("size") or 0),
            asset=asset,
        )
        if notify and self.on_notify:
            if error:
                self.on_notify("Update check", error)
            elif available:
                self.on_notify("Update available", f"Version {result.get('latest')} is out.")
            else:
                self.on_notify("Up to date", f"You have the latest version ({APP_VERSION}).")
        return status

    def start_update(self):
        """Download and verify the installer, then apply it (packaged builds only)."""
        from src.core.updates import frozen_app_path
        info = self.update_status()
        if not info.get("available") or not (info.get("asset") or {}).get("url"):
            info = self.check_updates()
        if info.get("error"):
            return info
        if not info.get("available"):
            return info
        if not frozen_app_path():
            return self._open_release_page(info)
        if info.get("state") in ("downloading", "verifying", "installing"):
            return info
        if info.get("state") == "ready" and self._update_payload:
            return self.apply_update()
        self._update_cancel.clear()
        self._update_thread = threading.Thread(target=self._download_and_apply, daemon=True)
        self._update_thread.start()
        return self.update_status()

    def cancel_update(self):
        self._update_cancel.set()
        return self._set_update(state="idle", error="", progress=0.0, bytes=0)

    def apply_update(self):
        from src.core.updates import frozen_app_path, updates_dir
        payload = self._update_payload
        target = frozen_app_path()
        info = self.update_status()
        if not payload or not payload.is_file() or not target:
            return self._open_release_page(info)
        kind = info.get("kind") or "installer"
        base = self.config.dir if self.config else None
        directory = updates_dir(base)
        self._set_update(state="installing", error="")
        threading.Thread(target=self._launch_update_helper,
                         args=(payload, target, kind, directory, base), daemon=True).start()
        return self.update_status()

    def _launch_update_helper(self, payload: Path, target: Path, kind: str, directory: Path, base):
        """Start the helper (PowerShell first, then a plain cmd.exe script) and close once it is running.

        Lyrify only closes after a helper has reported in, so a helper that Windows refuses to run
        (policy, antivirus, a console host that exits at once) can never leave the user with neither
        the app nor the update.
        """
        from src.core.updates import read_helper_output, spawn_installer, started_path
        started = started_path(base)
        flavors = ["ps1", "cmd"] if sys.platform == "win32" else ["ps1"]
        problem = ""
        for flavor in flavors:
            try:
                proc = spawn_installer(payload, target, kind, directory, flavor=flavor)
            except Exception as e:
                log.exception("Could not start the %s update helper", flavor)
                problem = f"{e.__class__.__name__}: {e}"
                continue
            if self._wait_for_helper(proc, started):
                log.info("Update helper (%s) is running; closing Lyrify", flavor)
                threading.Timer(0.6, self.quit).start()
                return
            output = read_helper_output(base)
            code = proc.poll()
            log.error("Update helper (%s) did not start (exit code %s)%s", flavor, code,
                      f": {output}" if output else "")
            problem = f"{flavor} helper exited with code {code}" if code is not None else f"{flavor} helper never answered"
            if output:
                problem += f" ({output.splitlines()[-1][:160]})"
            try:
                if code is None:
                    proc.kill()
            except Exception:
                pass
        self._set_update(state="error",
                         error=f"The update helper didn't start ({problem}). Lyrify is still open, so you can try again. "
                               f"Details are in {directory}.")

    @staticmethod
    def _wait_for_helper(proc, started: Path, timeout: float = 15.0) -> bool:
        """True once the helper has written its 'I am running' file."""
        deadline = time.time() + timeout
        exited_at = None
        while time.time() < deadline:
            try:
                if started.is_file():
                    return True
            except OSError:
                pass
            if proc.poll() is not None:
                # exited without reporting: give the file system a moment, then give up on it
                exited_at = exited_at or time.time()
                if time.time() - exited_at > 1.5:
                    return False
            time.sleep(0.2)
        try:
            return started.is_file()
        except OSError:
            return False

    def _open_release_page(self, info: Optional[dict] = None):
        import webbrowser
        info = info or self.update_status()
        url = info.get("url") or ""
        if url:
            try:
                webbrowser.open(url)
            except Exception:
                log.exception("Could not open the release page")
                return self._set_update(state="error", error="Could not open the release page.")
        return {**info, "opened": bool(url)}

    def _download_and_apply(self):
        from src.core.updates import download_asset, updates_dir
        info = self.update_status()
        asset = info.get("asset") or {}
        url = asset.get("url") or ""
        name = Path(str(asset.get("name") or "Lyrify-update.bin")).name
        dest = updates_dir(self.config.dir if self.config else None) / name
        self._set_update(state="downloading", error="", progress=0.0, bytes=0, total=int(asset.get("size") or 0))

        def progress(done: int, total: int):
            pct = (done / total) if total else 0.0
            self._set_update(state="downloading", bytes=done, total=total, progress=min(1.0, pct))

        try:
            path = download_asset(
                url, dest,
                expected_size=int(asset.get("size") or 0),
                expected_digest=str(asset.get("digest") or ""),
                progress=progress,
                cancel=self._update_cancel,
            )
            if self._update_cancel.is_set():
                self._set_update(state="idle", error="", progress=0.0)
                return
            self._update_payload = path
            self._set_update(state="ready", progress=1.0, error="")
            self.apply_update()
        except InterruptedError:
            self._set_update(state="idle", error="", progress=0.0)
        except Exception as e:
            log.exception("Update download failed")
            self._set_update(state="error", error=str(e) or e.__class__.__name__, progress=0.0)

    def settings_payload(self) -> dict:
        """Everything the settings window shows."""
        t, doc = self.current_track, self.current_doc
        source = getattr(doc, "source", "") if doc else ""
        try:
            self.settings.start_with_windows = autostart.is_enabled()
        except Exception:
            pass
        return {
            "settings": settings_to_dict(self.settings),
            "runtime": dict(self.runtime, dnd=self.dnd),
            "meta": {
                "version": APP_VERSION,
                "platform": "macos" if sys.platform == "darwin" else "windows",
                "platform_name": system.PLATFORM_NAME,
                "hotkey_mods": system.HOTKEY_MODS_LABEL,
                "login_label": "Start at Login" if sys.platform == "darwin" else "Start with Windows",
                "hotkeys_note": f"Work anywhere in {system.PLATFORM_NAME}.",
                "tray_name": "menu bar" if sys.platform == "darwin" else "tray",
                "players_note": ("Whatever Spotify or Music is playing" if sys.platform == "darwin"
                                 else "Whatever Windows says is playing"),
                "styles": [{"id": k, "label": v} for k, v in STYLE_LABELS.items()],
                "monitors": [m["label"] for m in system.list_monitors()],
                "players": self.known_players,
                "fonts": FONTS,
                "moods": [{"id": m, "label": MOOD_LABELS[m]} for m in MOODS],
                "song_mood": (self.config.get_song_mood(t.title, t.artist) if (self.config and t) else ""),
                **self._theme_meta(),
                "audio_device": self.audio.device_name,
                "beat": self._beat_snapshot(),
                "hotkeys": system.hotkey_labels(),
                "hotkeys_failed": self.hotkeys.failed if self.hotkeys else [],
                "log_dir": str(self.log_dir or ""),
                "save_failed": bool(self.config and getattr(self.config, "save_failed", False)),
                "update": self.update_status(),
                "track": {"title": t.title, "artist": t.artist} if t else None,
                "lyrics": {
                    "source": source,
                    "word_sync": bool(doc and doc.has_word_sync),
                    "synced": bool(doc and doc.is_synced),
                    "lines": len(doc.lines) if doc else 0,
                },
            },
        }

    # ------------------------------------------------------------------ always-on health
    def _check_display(self, now: float):
        """Resolution changed or a monitor came / went: refit the lyrics (checked every 5 s)."""
        if now - getattr(self, "_display_at", 0) < 5 or not (self.window and HAS_WEBVIEW):
            return
        self._display_at = now
        rect = self._monitor_rect()
        mode = self.settings.display_mode
        if mode == DisplayMode.DESKTOP_WALLPAPER and self.pinner.attached and tuple(self.pinner.rect or ()) != tuple(rect):
            log.info("Display changed to %s; refitting the lyrics", rect)
            self.pinner.attach(self._window_hwnd(), rect)
            self._sync_extra_windows()
        elif mode == DisplayMode.FULLSCREEN_AMBIENT and rect != getattr(self, "_covered_rect", rect):
            from src.core.desktop import cover_monitor
            cover_monitor(self._window_hwnd(), rect, topmost=self.screensaver)
        self._covered_rect = rect

    def _wallpaper_tick(self, now: float):
        """Follows wallpaper changes (slideshow or a new picture), checked every second.

        The page paints a copy of the wallpaper behind the lyrics, so it needs the new one;
        and Explorer re-stacks its wallpaper window on top of ours when it changes.
        """
        from src.core.desktop import wallpaper_signature
        if not (self.window and HAS_WEBVIEW):
            return
        on_desktop = self.settings.display_mode == DisplayMode.DESKTOP_WALLPAPER
        if on_desktop:
            for pin in [self.pinner] + [p for _, p in self.extra_windows]:
                if pin.is_covered():
                    log.info("Wallpaper window moved over the lyrics; restacking")
                    pin.restack()
        if not on_desktop and self.settings.fullscreen_bg != "wallpaper":
            return
        if now - getattr(self, "_wall_checked_at", 0) < 2:
            return
        self._wall_checked_at = now
        sig = wallpaper_signature()
        seen, last = getattr(self, "_wall_sig", None), getattr(self, "_wall_last", None)
        self._wall_last = sig
        if seen is None:
            self._wall_sig = sig
        elif sig != seen and sig == last:         # changed, and settled (Explorer has finished writing it)
            self._wall_sig = sig
            log.info("Wallpaper changed; refreshing the background")
            self.bridge.forget_wallpaper()
            self.runtime["wallpaper_rev"] = self.runtime.get("wallpaper_rev", 0) + 1
            self.push()

    @staticmethod
    def woke_from_sleep(last_wall: float, now_wall: float, limit: float = 8.0) -> bool:
        """The poll loop normally turns every 0.25-0.6 s; a long wall-clock gap means the PC slept."""
        return last_wall > 0 and now_wall - last_wall > limit

    def _on_resume(self):
        """After sleep, hibernate or a long freeze: re-check everything that can go stale."""
        log.info("Resumed after a pause; refreshing displays, audio, shortcuts and the page")
        mono = time.monotonic()
        self.bridge.last_poll = mono               # the page's timers were paused too; don't call that a crash
        self._last_reload = mono
        self._display_at = 0                       # re-measure monitors on the next housekeeping turn
        self._wall_checked_at = 0
        self._offline_retry = 0                    # lyrics that failed offline: try again now
        self._players_at = 0
        try:
            self.audio.restart()                   # the output device may have changed while asleep
        except Exception:
            log.exception("Restarting audio after resume failed")
        try:
            if self.settings.display_mode == DisplayMode.DESKTOP_WALLPAPER and self.window and HAS_WEBVIEW:
                self.pinner.reattach()
                self._sync_extra_windows()
        except Exception:
            log.exception("Re-pinning after resume failed")
        try:
            if self.hotkeys and self.settings.hotkeys_enabled:
                self._stop_hotkeys()
                self._start_hotkeys()
        except Exception:
            log.exception("Re-registering shortcuts after resume failed")
        self.push()

    @staticmethod
    def page_stalled(last_poll: float, now: float, started: float, limit: float = 20.0) -> bool:
        """The page polls several times a second; a long silence means it crashed or hung."""
        reference = last_poll or started
        return now - reference > limit

    def _watchdog(self, _now: float):
        """Reload the lyrics page if it stops talking to us (renderer crash, hang)."""
        if not (self.window and HAS_WEBVIEW):
            return
        mono = time.monotonic()
        started = getattr(self, "_started_mono", mono)
        if not self.page_stalled(self.bridge.last_poll, mono, started):
            return
        if mono - getattr(self, "_last_reload", 0) < 120:      # at most one reload every 2 minutes
            return
        self._last_reload = mono
        log.warning("Lyrics page stopped responding; reloading it")
        try:
            self.window.load_url(self._ui("index.html"))
            self.bridge.last_poll = mono                         # give it time to come back
        except Exception:
            log.exception("Reloading the lyrics page failed")

    def _fetch_artwork(self, track: TrackInfo):
        self.runtime["art_hd"] = ""
        if not self.settings.hd_artwork or self.settings.mock_mode:
            return
        tid = track.track_id

        def _get():
            url = self.artwork.lookup(track.title, track.artist, track.album)
            if not (url and self.current_track and self.current_track.track_id == tid):
                return
            self.runtime["art_hd"] = url
            self.push()
            # Windows hands us the cover with the media session; Spotify and Music on
            # macOS don't, so fill the thumbnail from the same lookup for the palette
            # and the album background.
            if not self.current_track.thumbnail_base64:
                data = self.artwork.fetch_base64(url)
                if data and self.current_track and self.current_track.track_id == tid:
                    self.current_track.thumbnail_base64 = data
                    if self.settings.auto_theme:
                        self.current_palette = self.palette_extractor.extract_from_base64(data)
                    self._snapshot()
        threading.Thread(target=_get, daemon=True).start()

    def _retry_if_offline(self, now: float):
        """Lyrics failed because we were offline: try again every 45 s until they load."""
        doc, t = self.current_doc, self.current_track
        if not (doc and t and getattr(doc, "source", "") == "Offline") or now - getattr(self, "_offline_retry", 0) < 45:
            return
        self._offline_retry = now
        tid = t.track_id

        def _again():
            new = self.lyrics_service.get_lyrics(t.title, t.artist, t.duration)
            if getattr(new, "source", "") != "Offline" and self.current_track and self.current_track.track_id == tid:
                log.info("Back online: lyrics loaded for %s", t.title)
                self.current_doc = new
                self._snapshot()
        threading.Thread(target=_again, daemon=True).start()

    # ------------------------------------------------------------------ mood
    def _beat_snapshot(self) -> dict:
        fake = os.environ.get("Lyrify_FAKE_BPM")      # developer switch: test beat effects without audio
        if fake:
            period = 60.0 / float(fake)
            now = time.monotonic()
            return {"bpm": float(fake), "confidence": 0.9, "beat_age": now % period, "period": period,
                    "energy": 0.7, "harshness": 0.1, "brightness": 0.3, "drop_age": None,
                    "status": "listening", "listened_s": 30.0}
        return self.audio.snapshot()

    def _start_mood(self, track: TrackInfo):
        """New song: forget the old tempo and look the artist up in the background."""
        self.audio.reset()
        self._mood_started = time.time()
        self._tags = self.genre.get(track.artist) or []
        override = self.config.get_song_mood(track.title, track.artist) if self.config else ""
        self.runtime.update(mood=override, mood_source="you" if override else "", mood_reason="",
                            mood_bpm=0)
        self._apply_artist_theme(track, override)
        self.push()
        if not self._tags and not self.settings.mock_mode:
            artist = track.artist

            def _fetch():
                tags = self.genre.fetch(artist)
                if self.current_track and self.current_track.artist == artist:
                    self._tags = tags
            threading.Thread(target=_fetch, daemon=True).start()

    def _artist_override(self, artist: str) -> str:
        return self.config.get_artist_theme(artist) if self.config else ""

    def _apply_artist_theme(self, track: TrackInfo, override: str = ""):
        """Give a known artist their own look (colours, font, effects) and mood.

        A look you picked by hand for this artist always applies ("none" = the plain look);
        otherwise the automatic match applies, unless "Artist themes" is off. A mood you
        picked yourself for this song (`override`) always wins over the theme's mood.
        """
        picked = self._artist_override(track.artist)
        if picked == "none":
            theme = None
        elif picked:
            theme = self._find_theme(picked, track.album)
        else:
            theme = get_artist_theme(track.artist, track.album) if self.settings.artist_themes else None
        if theme:
            self.runtime.update(theme_to_runtime(theme))
            if theme.get("mood") and not override:
                self.runtime.update(mood=theme["mood"], mood_source="artist", mood_reason="")
        else:
            self.runtime.update(EMPTY_RUNTIME)
        if not (theme and theme.get("mood")) and self.runtime.get("mood_source") == "artist":
            self.runtime.update(mood="", mood_source="", mood_reason="", mood_bpm=0)
            self._mood_started = time.time() - 10

    def set_artist_theme(self, style: str):
        """Your choice of look for the artist that's playing ("" = automatic, "none" = plain)."""
        style = self._check_style(style)
        t = self.current_track
        if t:
            if self.config:
                self.config.set_artist_theme(t.artist, style)
            self._refresh_artist_theme()
        return self.settings_payload()

    def set_artist_rule(self, artist: str, style: str):
        """The same choice for any artist by name, whether or not they're playing."""
        style = self._check_style(style)
        artist = str(artist or "").strip()[:200]
        if not self.config or not self.config.artist_key(artist):
            raise ValueError("Type an artist's name")
        self.config.set_artist_theme(artist, style)
        self._refresh_artist_theme()
        return self.settings_payload()

    def save_custom_theme(self, data: dict):
        """Create a theme, or update the one whose id is in data["style"]."""
        theme = clean_custom_theme(data, FONTS)
        if not self.config:
            raise ValueError("Themes can't be saved right now")
        if theme["style"]:
            if theme["style"] not in self.config.custom_themes:
                raise ValueError("That theme no longer exists")
        else:
            if len(self.config.custom_themes) >= 100:
                raise ValueError("That's 100 themes; delete one first")
            theme["style"] = CUSTOM_PREFIX + uuid.uuid4().hex[:10]
        self.config.save_custom_theme(theme)
        self._refresh_artist_theme()
        return dict(self.settings_payload(), saved_theme=theme["style"])

    def delete_custom_theme(self, style: str):
        if self.config:
            self.config.delete_custom_theme(str(style or ""))
            self._refresh_artist_theme()
        return self.settings_payload()

    def open_instagram(self) -> bool:
        import webbrowser
        try:
            return bool(webbrowser.open(INSTAGRAM_URL))
        except Exception:
            log.exception("Could not open Instagram")
            return False

    def open_privacy_policy(self) -> bool:
        import webbrowser
        try:
            return bool(webbrowser.open(PRIVACY_POLICY_URL))
        except Exception:
            log.exception("Could not open the privacy policy")
            return False

    def _find_theme(self, style: str, album: str = "") -> Optional[dict]:
        custom = self.config.custom_themes.get(style) if self.config else None
        return custom or theme_by_style(style, album)

    def _check_style(self, style: str) -> str:
        style = str(style or "").strip()
        if style and style != "none" and not self._find_theme(style):
            raise ValueError("theme")
        return style

    def _refresh_artist_theme(self):
        """Re-apply the playing song's look after a theme or rule changed."""
        t = self.current_track
        if not t:
            return
        mood_pick = self.config.get_song_mood(t.title, t.artist) if self.config else ""
        self._apply_artist_theme(t, mood_pick)
        self.push()
        self._emit_status()

    def _custom_options(self) -> list:
        themes = self.config.custom_themes.values() if self.config else []
        return [{"id": t["style"], "label": t["label"], "hl": t["hl"]}
                for t in sorted(themes, key=lambda t: t["label"].lower())]

    def _theme_library(self) -> dict:
        """Your own themes and per-artist choices, for the Themes page."""
        config = self.config
        return {
            "custom_themes": sorted(config.custom_themes.values(), key=lambda t: t["label"].lower()) if config else [],
            "artist_rules": [{"artist": k, "style": v} for k, v in sorted(config.artist_themes.items())]
            if config else [],
        }

    def _theme_meta(self) -> dict:
        """What the settings window needs to offer a manual theme pick."""
        t = self.current_track
        if not t:
            return {"artist_theme": "", "artist_theme_auto": "",
                    "artist_theme_options": self._custom_options() + theme_options(),
                    "artist_theme_suggestions": [], **self._theme_library()}
        auto = get_artist_theme(t.artist, t.album)
        picked = self._artist_override(t.artist)
        shown = self.runtime.get("artist_style", "")
        return {
            "artist_theme": picked,
            "artist_theme_auto": auto["style"] if auto else "",
            "artist_theme_options": self._custom_options() + theme_options(),
            **self._theme_library(),
            # no theme of its own and none picked: offer themes with the same mood as the song
            "artist_theme_suggestions": [] if (auto or picked) else
                suggest_themes(self.runtime.get("mood", ""), exclude=shown),
        }

    def _mood_tick(self, track: Optional[TrackInfo]):
        """Once a second: run capture only while music plays; settle on a mood ~10 s into a song."""
        playing = bool(track and track.status == PlaybackStatus.PLAYING)
        want_audio = (playing and (self.settings.auto_mood != "off" or bool(self.runtime.get("artist_pitch")))
                      and not self.settings.mock_mode and not self.runtime["hidden"])
        self.audio.active = want_audio
        status = self.audio.status if self.audio.available else "unavailable"
        if status != self.runtime["audio"]:
            self.runtime["audio"] = status
            self.push()
        if not track or self.settings.auto_mood == "off" or self.runtime["mood_source"] in ("you", "auto", "artist"):
            return
        beat = self.audio.snapshot()
        listened = beat.get("listened_s", 0)
        lyrics_ready = bool(self.current_doc and getattr(self.current_doc, "source", "") not in ("Loading",))
        elapsed = time.time() - self._mood_started
        audio_ok = self.audio.available and not self.settings.mock_mode and status == "listening"
        ready = (audio_ok and listened >= 10 and (beat["confidence"] >= 0.2 or listened >= 20)) or \
                (not audio_ok and lyrics_ready and elapsed >= 3) or elapsed >= 30
        if not ready:
            return
        mood, eff, reason = classify(beat["bpm"], beat["confidence"], beat["energy"], beat["harshness"],
                                     word_rate(self.current_doc), self._tags)
        self.runtime.update(mood=mood, mood_bpm=round(eff), mood_reason=reason, mood_source="auto")
        log.info("Mood for %s: %s (%s)", track.title, mood, reason)
        self.push()
        self._emit_status()

    def set_song_mood(self, mood: str):
        """Your choice of mood for the song that's playing ("" = automatic)."""
        mood = (mood or "").upper()
        if mood and mood not in MOODS:
            raise ValueError("mood")
        t = self.current_track
        if t and self.config:
            self.config.set_song_mood(t.title, t.artist, mood)
        if mood:
            self.runtime.update(mood=mood, mood_source="you")
        else:
            self.runtime.update(mood="", mood_source="", mood_reason="")
            self._mood_started = time.time() - 10        # re-decide straight away
        self.push()
        return self.settings_payload()

    # ------------------------------------------------------------------ hotkeys
    def _start_hotkeys(self):
        if self.hotkeys or self.screensaver:
            return
        self.hotkeys = system.HotkeyListener({
            "toggle": self.toggle_dnd,
            "next_style": self.next_style,
            "settings": self.open_settings_window,
            "earlier": lambda: self.adjust_song_offset(-100),
            "later": lambda: self.adjust_song_offset(100),
        })
        self.hotkeys.start()

    def _stop_hotkeys(self):
        if self.hotkeys:
            self.hotkeys.stop()
            self.hotkeys = None

    # ------------------------------------------------------------------ status / hiding
    def _emit_status(self):
        if not self.on_status:
            return
        t, doc = self.current_track, self.current_doc
        if not t:
            self.on_status("Lyrify — waiting for music")
            return
        src = getattr(doc, "source", "") if doc else ""
        kind = ("your taps" if src == "Tapped" else "loading…" if src == "Loading" else "offline" if src == "Offline"
                else "instrumental" if src == "Instrumental" else "not found" if src == "None" else "word timing" if doc and doc.has_word_sync
                else "estimated timing" if doc and doc.is_synced else "no timing")
        text = f"{t.title} — {t.artist}"
        mood = self.runtime.get("mood")
        extra = f" · {MOOD_LABELS.get(mood, mood)}" + (f" {self.runtime['mood_bpm']} BPM" if self.runtime.get("mood_bpm") else "") if mood else ""
        self.on_status(f"Lyrify\n{text[:70]}\nLyrics: {kind}{extra}")

    _KEEP = object()

    def _update_hidden(self, track=_KEEP):
        """track: the latest poll (None = nothing playing at all); omitted = re-check without new playback info."""
        s, now = self.settings, time.time()
        if track is not AppCoordinator._KEEP:
            # paused, stopped and "no music app" all count as not playing for the hide timer
            playing = bool(track and track.status == PlaybackStatus.PLAYING)
            self._paused_since = None if playing else (self._paused_since or now)
        hidden = self.dnd
        if s.hide_on_fullscreen and s.display_mode != DisplayMode.FULLSCREEN_AMBIENT and not self.screensaver \
                and system.fullscreen_app_running():
            hidden = True
        if s.hide_when_paused_s and self._paused_since and now - self._paused_since > s.hide_when_paused_s:
            hidden = True
        if hidden != self.runtime["hidden"]:
            self.runtime["hidden"] = hidden
            self.push()
            self._sync_miniplayer_visibility()

    def _refresh_palette(self):
        t = self.current_track
        if self.settings.auto_theme and t and t.thumbnail_base64:
            self.current_palette = self.palette_extractor.extract_from_base64(t.thumbnail_base64)
        else:
            self.current_palette = PaletteTheme.default_theme()
        self._snapshot()

    # ------------------------------------------------------------------ media loop
    async def tick_media_update(self) -> Optional[TrackInfo]:
        """Polls current media state, checks for track changes, and updates UI."""
        provider = self.media_provider
        track = await provider.get_current_track()

        if not track:
            if self.power_manager.is_inhibited:
                self.power_manager.prevent_sleep(False)
            # the music app closed or ended its session: tell the page it's stopped so the words
            # stop moving (otherwise its clock would carry on as if the song were still playing)
            if self.current_track is not None and self.bridge._current_status != "STOPPED":
                self.bridge.update_playback_position(self.bridge._current_position, "STOPPED",
                                                     self.current_track.track_id)
            return None

        if self.settings.keep_awake and track.status == PlaybackStatus.PLAYING:
            if not self.power_manager.is_inhibited:
                self.power_manager.prevent_sleep(True)
        elif self.power_manager.is_inhibited:
            self.power_manager.prevent_sleep(False)

        is_new_track = (
            self.current_track is None or
            self.current_track.title != track.title or
            self.current_track.artist != track.artist
        )

        if is_new_track:
            self.current_track = track
            expected_id = track.track_id
            self.runtime["song_offset_ms"] = self.config.get_song_offset(track.title, track.artist) if self.config else 0
            self._start_mood(track)
            self._fetch_artwork(track)

            if self.settings.auto_theme and track.thumbnail_base64:
                self.current_palette = self.palette_extractor.extract_from_base64(track.thumbnail_base64)
            else:
                self.current_palette = PaletteTheme.default_theme()

            cached_doc = self.lyrics_service.get_cached_lyrics(track.title, track.artist)
            if cached_doc:
                self.current_doc = cached_doc
                self._snapshot()
            else:
                placeholder_line = LyricLine(text="", start_time=0.0, end_time=999.0,
                                             words=[LyricWord(text="…", start_time=0.0, end_time=999.0)])
                self.current_doc = LyricsDocument(track_title=track.title, artist=track.artist,
                                                  lines=[placeholder_line], is_synced=False,
                                                  has_word_sync=False, source="Loading")
                self._snapshot()

                def _bg_fetch(title=track.title, artist=track.artist, dur=track.duration, tid=expected_id):
                    if dur <= 0:                 # browsers send the title before the song length
                        time.sleep(1.2)
                        if self.current_track and self.current_track.track_id == tid:
                            dur = self.current_track.duration
                    try:
                        doc = self.lyrics_service.get_lyrics(title, artist, dur)
                    except Exception:
                        log.exception("Lyrics fetch failed")
                        return
                    if self.current_track and self.current_track.track_id == tid:
                        self.current_doc = doc
                        self._snapshot()

                threading.Thread(target=_bg_fetch, daemon=True).start()
        else:
            changed = False
            if track.thumbnail_base64 and track.thumbnail_base64 != (self.current_track.thumbnail_base64 if self.current_track else ""):
                self.current_track.thumbnail_base64 = track.thumbnail_base64
                if self.settings.auto_theme:
                    self.current_palette = self.palette_extractor.extract_from_base64(track.thumbnail_base64)
                changed = True
            # browsers publish the title first and the song length a moment later
            if track.duration > 0 and abs(track.duration - self.current_track.duration) > 0.5:
                self.current_track.duration = track.duration
                changed = True
            if changed:
                self._snapshot()
            self.bridge.update_playback_position(track.position, track.status.value, track.track_id)

        return track

    def _polling_worker(self):
        """Background thread: media every 0.25s, housekeeping less often."""
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        last_slow = last_battery = 0.0
        last_turn = time.time()
        while self.is_running:
            track = None
            if self.woke_from_sleep(last_turn, time.time()):
                try:
                    self._on_resume()
                except Exception:
                    log.exception("Resume handling failed")
            last_turn = time.time()
            while not self._commands.empty():
                try:
                    cmd = self._commands.get_nowait()
                    if isinstance(cmd, tuple) and cmd[0] == "seek":
                        loop.run_until_complete(self.gsmtc_provider.seek(float(cmd[1])))
                    else:
                        loop.run_until_complete(self.gsmtc_provider.control(str(cmd)))
                except Exception:
                    log.exception("Media control failed")
            try:
                track = loop.run_until_complete(self.tick_media_update())
            except Exception:
                log.exception("Media poll failed")
            now = time.time()
            if now - last_slow > 1.0:
                last_slow = now
                try:
                    self._update_hidden(track)
                    self._mood_tick(track)
                    self._retry_if_offline(now)
                    self._check_display(now)
                    self._watchdog(now)
                    if self.settings.display_mode == DisplayMode.DESKTOP_WALLPAPER and not self.pinner.is_healthy():
                        log.warning("Desktop host changed (Explorer restarted?); reattaching")
                        self.pinner.reattach()
                    self._wallpaper_tick(now)
                    # the app list only feeds the settings window; refresh it every 10 s
                    if not self.settings.mock_mode and (now - self._players_at > 10 or self.settings_window is not None and now - self._players_at > 2):
                        self._players_at = now
                        self.known_players = loop.run_until_complete(self.gsmtc_provider.list_players())
                except Exception:
                    log.exception("Housekeeping failed")
            if now - last_battery > 30:
                last_battery = now
                batt = system.on_battery()
                if batt != self.runtime["on_battery"]:
                    self.runtime["on_battery"] = batt
                    self.push()
            # poll quickly while music plays; relax while paused or nothing is open
            time.sleep(0.25 if (track and track.status == PlaybackStatus.PLAYING) else 0.6)
        loop.close()

    def start(self):
        if not self.is_running:
            self.is_running = True
            self._started_mono = time.monotonic()
            self._poll_thread = threading.Thread(target=self._polling_worker, daemon=True)
            self._poll_thread.start()
            if self.settings.hotkeys_enabled:
                self._start_hotkeys()
            self.audio.start()
            if sys.platform == "win32":
                threading.Thread(target=self._topmost_keeper, daemon=True, name="topmost-keeper").start()
            threading.Thread(target=self.lyrics_service.prune_cache, daemon=True).start()
            if not self.screensaver:
                threading.Timer(5, maybe_send_telemetry, args=(self.settings, self.save)).start()
                threading.Timer(20, self._daily_update_check).start()

    def stop(self):
        self.is_running = False
        self._stop_hotkeys()
        self.audio.stop()
        if self.power_manager.is_inhibited:
            self.power_manager.prevent_sleep(False)

    def quit(self):
        try:
            self.stop()
        except Exception:
            log.exception("Stopping cleanly failed; exiting anyway")
        if self.config:
            try:
                self.config.save(self.settings)
            except Exception:
                log.exception("Saving settings on exit failed")
        try:
            self.pinner.detach()
            for win, pin in self.extra_windows:
                pin.detach()
        except Exception:
            pass
        windows = [self._quick_window, self._mini_window, self._widget_window, self._icon_window, self.settings_window, self._sync_window, self.window] + [win for win, _ in self.extra_windows]
        self._fade_out(windows)
        for w in windows:
            if w is not None:
                try:
                    w.destroy()
                except Exception:
                    pass
        os._exit(0)

    @staticmethod
    def _fade_out(windows, wait: float = 0.22):
        """Lets the pages fade out before the windows are destroyed (a quit that fades, not one that blinks)."""
        faded = False
        for w in windows:
            if w is None:
                continue
            try:
                w.evaluate_js("window.lyrifyClosing && window.lyrifyClosing(); "
                              "document.body.classList.add('closing', 'leaving');")
                faded = True
            except Exception:
                pass
        if faded:
            time.sleep(wait)

    def launch_window(self):
        """Launches the WebView2 window and starts application."""
        if not HAS_WEBVIEW:
            print("pywebview is required to launch the UI window.")
            return

        mode = self.settings.display_mode
        is_fullscreen = (mode == DisplayMode.FULLSCREEN_AMBIENT)
        on_desktop = (mode == DisplayMode.DESKTOP_WALLPAPER)
        screen_w, screen_h = primary_screen_size()
        if on_desktop:
            size = dict(width=screen_w, height=screen_h, x=0, y=0)
        elif is_fullscreen:
            size = dict(width=1280, height=720)
        elif mode == DisplayMode.MINIPLAYER:
            gx, gy, gw, gh = self._mini_rect()
            size = dict(width=gw, height=gh, x=gx, y=gy)
        elif mode in (DisplayMode.DESKTOP_WIDGET, DisplayMode.NONE):
            size = dict(width=1280, height=720)       # never seen: it is hidden as soon as it exists
        else:
            gx, gy, gw, gh = self._float_rect()
            size = dict(width=gw, height=gh, x=gx, y=gy)
        self.window = webview.create_window(
            title="Lyrify",
            url=self._ui("index.html"),
            js_api=self.bridge,
            fullscreen=is_fullscreen,
            on_top=self.screensaver or ((self.settings.always_on_top or mode == DisplayMode.MINIPLAYER) and not on_desktop),  # screensaver covers the taskbar
            frameless=True,
            hidden=(mode in (DisplayMode.DESKTOP_WIDGET, DisplayMode.NONE)),
            easy_drag=sys.platform == "win32" or not on_desktop,
            resizable=True,
            min_size=self.MINI_MIN if mode == DisplayMode.MINIPLAYER else self.WINDOW_MIN,
            # see-through only for the floating window; it costs smoothness elsewhere.
            # macOS keeps it transparent everywhere so desktop mode can be switched on
            # later without recreating the window (the page paints its own background).
            transparent=(mode == DisplayMode.DESKTOP_OVERLAY or sys.platform == "darwin"),
            background_color="#000000",
            **size,
        )

        def _on_shown():
            self._quiet_geometry(2.5)
            if self.settings.display_mode == DisplayMode.DESKTOP_WIDGET:
                self._mode_before_widget = DisplayMode.FULLSCREEN_AMBIENT
                self._sync_widget_window()
            elif self.settings.display_mode == DisplayMode.DESKTOP_WALLPAPER:
                if not self.pinner.attach(self._window_hwnd(), self._monitor_rect()):
                    log.warning("Could not attach to the desktop; falling back to a fullscreen window.")
                    self.set_display_mode(DisplayMode.FULLSCREEN_AMBIENT)
                else:
                    self._sync_extra_windows()
                    threading.Timer(0.6, self._sync_icon_window).start()
            elif self.settings.display_mode == DisplayMode.NONE:
                threading.Timer(0.4, self._sync_icon_window).start()
            elif self.settings.display_mode == DisplayMode.FULLSCREEN_AMBIENT:
                # pywebview's fullscreen stops at the taskbar; cover the whole monitor ourselves
                from src.core.desktop import cover_monitor
                cover_monitor(self._window_hwnd(), self._monitor_rect(), topmost=self.screensaver)
            elif self.settings.monitor or self.settings.display_mode in (DisplayMode.MINIPLAYER, DisplayMode.DESKTOP_OVERLAY):
                self._reposition()
            # not inside the main window's own 'shown' handler, and not while Windows is still busy signing
            # in: a window created that early could come up blank or underneath
            threading.Timer(1.2, self._sync_miniplayer_window).start()
            open_on_start = getattr(self, "_open_on_start", None)
            if open_on_start == "settings":
                threading.Timer(0.4, self.open_settings_window).start()
            elif open_on_start == "welcome":
                threading.Timer(0.4, self.open_welcome_window).start()
            elif open_on_start == "telemetry_notice" and not self.screensaver:
                threading.Timer(0.4, self.open_telemetry_notice_window).start()

        self.window.events.shown += _on_shown
        self.window.events.moved += self._on_main_moved
        self.window.events.resized += self._on_main_resized
        self.window.events.restored += self._on_main_restored
        self.window.events.maximized += self._on_main_restored
        self.window.events.closed += lambda: self.pinner.detach()
        self.bridge.set_window(self.window)

        self.start()
        webview.start(debug=False, private_mode=True)