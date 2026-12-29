"""Window management helpers for Lyrify (miniplayer, widget, icon, quick menu, geometry).

Extracted from AppCoordinator as a mixin so window lifecycle, DPI scaling,
transparency, topmost stacking, and Win32 interop live in one focused module
while keeping every method and attribute directly on AppCoordinator.
"""
import logging
import sys
import threading
import time

from src.core import system
from src.core.desktop import DesktopPinner, primary_screen_size
from src.models.settings import DisplayMode

log = logging.getLogger("Lyrify")


def _webview_state():
    """Return (has_webview, webview_module), respecting monkeypatches on src.core.app."""
    app_mod = sys.modules.get("src.core.app")
    if app_mod is not None:
        return bool(getattr(app_mod, "HAS_WEBVIEW", False)), getattr(app_mod, "webview", None)
    try:
        import webview as _wv
        return True, _wv
    except ImportError:
        return False, None


class WindowManagerMixin:
    """Manages Lyrify's secondary windows, overlays, quick menu, and window geometry."""

    # window size (in DIPs) and the smallest it may be shrunk to, per mode
    MINI_SIZE = (440, 176)
    MINI_MIN = (280, 140)
    MINI_PRESETS = {"small": (320, 150), "medium": MINI_SIZE, "large": (640, 260)}
    FLOAT_SIZE = (1000, 520)
    WINDOW_MIN = (360, 260)
    WIDGET_SIZE = (720, 220)
    WIDGET_MIN = (220, 90)
    QUICK_SIZE = (360, 640)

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
        has_wv, _ = _webview_state()
        s = self.settings
        s.mini_w, s.mini_h = self.MINI_PRESETS[name]
        windows = [self._mini_window]
        if s.display_mode == DisplayMode.MINIPLAYER:
            windows.append(self.window)
        for win in windows:
            if win is None or not has_wv:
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
        has_wv, _ = _webview_state()
        if not (self.window and has_wv):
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
        has_wv, _ = _webview_state()
        if win is None or not has_wv:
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
        has_wv, _ = _webview_state()
        if not (self.window and has_wv):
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

    # ------------------------------------------------------------------ miniplayer overlay
    def _overlay_wanted(self) -> bool:
        return bool(self.settings.miniplayer_overlay) and not self.screensaver \
            and self.settings.display_mode != DisplayMode.MINIPLAYER

    def _create_miniplayer_window(self, attempt: int = 1):
        _, wv = _webview_state()
        gx, gy, gw, gh = self._mini_rect()
        win = wv.create_window(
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
        has_wv, _ = _webview_state()
        if not (has_wv and self.window):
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
        _, wv = _webview_state()
        gx, gy, gw, gh = self._widget_rect()
        self._quiet_geometry(2.5)
        win = wv.create_window(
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
        has_wv, _ = _webview_state()
        if not (has_wv and self.window):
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

    # ------------------------------------------------------------------ desktop icon window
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
        _, wv = _webview_state()
        gx, gy, gw, gh = self._icon_rect()
        self._quiet_geometry(2.5)
        win = wv.create_window(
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
        has_wv, _ = _webview_state()
        if not (has_wv and self.window):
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

    # ------------------------------------------------------------------ quick menu (tray click)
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
        has_wv, _ = _webview_state()
        if not has_wv or self.screensaver:
            return
        if self._quick_window is not None:
            self.close_quick_menu()
        elif time.monotonic() - self._quick_closed_at > 0.35:      # a click that just closed it by taking focus is not a request to reopen
            self._create_quick_window()

    def _create_quick_window(self):
        _, wv = _webview_state()
        cursor, work = self._cursor_and_work()
        x, y, w, h = self._quick_menu_rect(cursor, work, self.QUICK_SIZE)
        kwargs = dict(js_api=self.bridge, frameless=True, easy_drag=False, resizable=False, on_top=True,
                      x=x, y=y, width=w, height=h, background_color="#000000")
        try:
            win = wv.create_window("Lyrify", self._ui("menu.html"), shadow=True, **kwargs)
        except TypeError:                                          # a pywebview without the shadow option
            win = wv.create_window("Lyrify", self._ui("menu.html"), **kwargs)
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
        hwnd = WindowManagerMixin._native_window(win)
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
            hwnd = WindowManagerMixin._native_window(win)
            if sys.platform == "win32" and hwnd:
                from src.core.desktop import user32
                user32.SetForegroundWindow(hwnd)
        except Exception:
            pass

    # ------------------------------------------------------------------ all displays
    def _extra_monitor_rects(self) -> list:
        """Monitors other than the main one, when "All displays" is on in desktop mode."""
        if self.settings.monitor != -1 or self.settings.display_mode != DisplayMode.DESKTOP_WALLPAPER or self.screensaver:
            return []
        mons = system.list_monitors()
        return [(m["x"], m["y"], m["w"], m["h"]) for m in mons[1:]]

    def _sync_extra_windows(self):
        """One extra lyrics window per extra monitor, each pinned behind that monitor's icons."""
        has_wv, wv = _webview_state()
        if not (has_wv and self.window):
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
            win = wv.create_window(title, self._ui("index.html"), js_api=self.bridge, frameless=True,
                                   x=rect[0], y=rect[1], width=800, height=600, background_color="#000000",
                                   transparent=(sys.platform == "darwin"))
            pin = DesktopPinner()

            def _shown(w=win, p=pin, r=rect):
                if not p.attach(self._native_window(w), r):
                    log.warning("Could not pin lyrics to display at %s", r)
            win.events.shown += _shown
            self.extra_windows.append((win, pin))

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
