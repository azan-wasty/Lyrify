"""System tray / menu bar integration for Lyrify using pystray."""
import sys
import threading
from typing import Callable, Optional
from PIL import Image, ImageDraw
import pystray
from pystray import MenuItem as item, Menu
from src.core import autostart, system
from src.models.settings import DisplayMode, DisplayStyle

IS_MACOS = sys.platform == "darwin"


def create_tray_image(width: int = 64, height: int = 64) -> Image.Image:
    """Generates the Lyrify icon: a black squircle with a violet lyric-wave circle."""
    img = Image.new("RGBA", (width, height), color=(0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    s = width / 64
    # Pure black squircle with the accent-coloured circle
    draw.rounded_rectangle(
        [2 * s, 2 * s, width - 2 * s, height - 2 * s],
        radius=16 * s,
        fill=(18, 18, 18, 255),
        outline=(167, 139, 250, 220),
        width=max(1, int(round(2 * s))),
    )
    draw.ellipse([10 * s, 10 * s, width - 10 * s, height - 10 * s], fill=(167, 139, 250, 255))
    # Crisp black audio/lyric wave bars inside the circle
    for x0, y0, y1 in [(19, 28, 36), (26, 22, 42), (33, 25, 39), (40, 20, 44)]:
        draw.rounded_rectangle([x0 * s, y0 * s, (x0 + 4) * s, y1 * s], radius=2 * s, fill=(18, 18, 18, 255))

    return img


class TrayApp:
    """Manages the notification-area icon (Windows) or menu bar item (macOS)."""

    def __init__(self, coordinator):
        self.coordinator = coordinator
        self.icon: Optional[pystray.Icon] = None
        self._thread: Optional[threading.Thread] = None

    def _on_style_selected(self, style: DisplayStyle):
        def _handler(icon, item):
            self.coordinator.set_display_style(style)
        return _handler

    def _on_mode_selected(self, mode: DisplayMode):
        def _handler(icon, item):
            self.coordinator.set_display_mode(mode)
        return _handler

    def _toggle_demo(self, icon, item):
        self.coordinator.toggle_mock_mode(not self.coordinator.settings.mock_mode)

    def _toggle(self, name):
        def _handler(icon, item):
            self.coordinator.set_setting(name, not getattr(self.coordinator.settings, name))
        return _handler

    def _toggle_autostart(self, icon, item):
        self.coordinator.set_setting("start_with_windows", not autostart.is_enabled())

    def _on_quit(self, icon, item):
        if self.icon:
            self.icon.stop()
        self.coordinator.quit()

    def _item(self, text, action=None, **kwargs):
        """A menu entry whose click runs off the main thread on macOS (see _off_main_thread)."""
        if callable(action) and not isinstance(action, Menu):
            action = self._off_main_thread(action)
        return item(text, action, **kwargs)

    def _style_item(self, style: DisplayStyle):
        from src.core.app import STYLE_LABELS
        return self._item(STYLE_LABELS.get(style.value, style.value.title()), self._on_style_selected(style),
                    checked=lambda i, st=style: self.coordinator.settings.display_style == st, radio=True)

    @staticmethod
    def _off_main_thread(action: Callable) -> Callable:
        """On macOS, menu clicks arrive on the Cocoa main thread; window calls that wait for
        that thread would freeze the menu bar, so run the click's action on its own thread."""
        if not IS_MACOS or action is None:
            return action

        def _run(icon, menu_item):
            threading.Thread(target=action, args=(icon, menu_item), daemon=True, name="menu-action").start()
        return _run

    def build_menu(self) -> Menu:
        c = self.coordinator
        style_menu = Menu(*[self._style_item(st) for st in DisplayStyle])
        labels = system.hotkey_labels()
        login_label = "Start at Login" if IS_MACOS else "Start with Windows"

        mode_menu = Menu(
            self._item("On the Desktop (behind icons)", self._on_mode_selected(DisplayMode.DESKTOP_WALLPAPER),
                 checked=lambda i: c.settings.display_mode == DisplayMode.DESKTOP_WALLPAPER, radio=True),
            self._item("Fullscreen", self._on_mode_selected(DisplayMode.FULLSCREEN_AMBIENT),
                 checked=lambda i: c.settings.display_mode == DisplayMode.FULLSCREEN_AMBIENT, radio=True),
            self._item("Floating Window", self._on_mode_selected(DisplayMode.DESKTOP_OVERLAY),
                 checked=lambda i: c.settings.display_mode == DisplayMode.DESKTOP_OVERLAY, radio=True),
            self._item("Miniplayer", self._on_mode_selected(DisplayMode.MINIPLAYER),
                 checked=lambda i: c.settings.display_mode == DisplayMode.MINIPLAYER, radio=True),
            self._item("Lyrics Widget", self._on_mode_selected(DisplayMode.DESKTOP_WIDGET),
                 checked=lambda i: c.settings.display_mode == DisplayMode.DESKTOP_WIDGET, radio=True),
        )

        offset_menu = Menu(
            self._item(lambda i: f"This song: {c.runtime.get('song_offset_ms', 0):+d} ms", None, enabled=False),
            self._item(f"Earlier 100 ms  ({labels[3]})", lambda icon, it: c.adjust_song_offset(-100)),
            self._item(f"Later 100 ms  ({labels[4]})", lambda icon, it: c.adjust_song_offset(100)),
            self._item("Earlier 500 ms", lambda icon, it: c.adjust_song_offset(-500)),
            self._item("Later 500 ms", lambda icon, it: c.adjust_song_offset(500)),
            self._item("Reset this song", lambda icon, it: c.reset_song_offset()),
        )

        # Windows: a left click opens the quick menu (hidden entry); right click shows this list.
        # macOS: the status item only ever shows the list, so Settings stays the default there.
        quick = [] if IS_MACOS else [self._item("Quick menu", lambda icon, it: c.toggle_quick_menu(), default=True, visible=False)]
        return Menu(
            *quick,
            self._item("Settings…", lambda icon, it: c.open_settings_window(), default=IS_MACOS),
            Menu.SEPARATOR,
            self._item("Display Style", style_menu),
            self._item("Display Mode", mode_menu),
            self._item("Miniplayer Over Everything", self._toggle("miniplayer_overlay"),
                 checked=lambda i: c.settings.miniplayer_overlay),
            self._item("Timing", offset_menu),
            self._item("Sync Words for This Song…", lambda icon, it: c.open_sync_window(),
                 enabled=lambda i: c.current_track is not None),
            Menu.SEPARATOR,
            self._item("Play / Pause", lambda icon, it: c.toggle_playback()),
            self._item("Next Track", lambda icon, it: c.next_track()),
            self._item("Previous Track", lambda icon, it: c.prev_track()),
            Menu.SEPARATOR,
            self._item(f"Hide Lyrics  ({labels[0]})", lambda icon, it: c.toggle_dnd(), checked=lambda i: c.dnd),
            self._item("Keep Display Awake", self._toggle("keep_awake"), checked=lambda i: c.settings.keep_awake),
            self._item(login_label, self._toggle_autostart, checked=lambda i: autostart.is_enabled()),
            self._item("Demo Songs", self._toggle_demo, checked=lambda i: c.settings.mock_mode),
            Menu.SEPARATOR,
            self._item("Open Logs Folder", lambda icon, it: c.open_logs()),
            self._item("Check for Updates", lambda icon, it: threading.Thread(target=c.check_updates, args=(True,), daemon=True).start()),
            self._item("Quit Lyrify", self._on_quit),
        )

    def set_status(self, text: str):
        if self.icon:
            try:
                self.icon.title = text[:127]   # Windows tooltips stop at 128 characters
            except Exception:
                pass

    def notify(self, title: str, message: str):
        if self.icon:
            try:
                self.icon.notify(message, title)
            except Exception:
                pass

    def start(self):
        """Adds the icon. macOS needs it on the app's own run loop, Windows on its own thread."""
        img = create_tray_image()
        self.icon = pystray.Icon("Lyrify", img, "Lyrify", menu=self.build_menu())
        self.coordinator.on_status = self.set_status
        self.coordinator.on_notify = self.notify
        if IS_MACOS:
            # pystray's Cocoa backend only creates the status item here; pywebview
            # then runs NSApplication, which services it. Do not run a second loop.
            self.icon.run_detached(setup=lambda _icon: None)
            self.icon.visible = True
        else:
            self._thread = threading.Thread(target=self.icon.run, daemon=True)
            self._thread.start()

    def stop(self):
        if self.icon:
            try:
                self.icon.stop()
            except Exception:
                pass