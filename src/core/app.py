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
from src.core.romanize import TranslationService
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
from src.core.window_manager import WindowManagerMixin

try:
    import webview
    HAS_WEBVIEW = True
except ImportError:
    HAS_WEBVIEW = False

log = logging.getLogger("Lyrify")
UI_DIR = Path(__file__).parent.parent / "ui"

STYLE_LABELS = {
    "SHIP": "Ship", "FISHEYE": "Fisheye", "FISHEYE_VISUAL": "Fisheye Visual", "VISUAL": "Stack",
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


class AppCoordinator(WindowManagerMixin):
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
        self.translation_service = TranslationService()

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
            "export_lrc": self.export_tapped_lrc,
            "publish_lyrics": self.publish_tapped_lyrics,
            "export_lyric_card": self.export_lyric_card,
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
            elif name in ("show_romanization", "show_translation", "translation_lang"):
                self.bridge.refresh_sublines(self.settings)
                if self.settings.show_translation and self.current_track and self.current_doc:
                    self._fetch_translations(self.current_track, self.current_doc)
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
            if self.settings.show_translation:
                cached_tr = self.translation_service.get_cached(
                    self.current_track.title, self.current_track.artist, self.settings.translation_lang
                )
                self.bridge._translations = dict(cached_tr)
            else:
                self.bridge._translations = {}
            self.bridge.update_snapshot(self.current_track, self.current_doc,
                                        self.current_palette or PaletteTheme.default_theme(), self.settings)
            self.push()
            self._emit_status()
            if self.settings.show_translation and self.current_doc.lines:
                self._fetch_translations(self.current_track, self.current_doc)

    def _fetch_translations(self, track: TrackInfo, doc: LyricsDocument):
        """Translate non-Latin lyric lines in the background when opted in."""
        if not self.settings.show_translation or not doc or not doc.lines:
            return
        tid = track.track_id
        lang = self.settings.translation_lang or "en"
        texts = [ln.text for ln in doc.lines if ln.text]

        def _work():
            tr = self.translation_service.translate_lines(track.title, track.artist, texts, target_lang=lang)
            if tr and self.settings.show_translation and self.current_track and self.current_track.track_id == tid:
                self.bridge.set_translations(tr, self.settings)
                self.push()

        threading.Thread(target=_work, daemon=True, name="translate-lyrics").start()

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

    def _lines_from_current_doc(self) -> list:
        doc = self.current_doc
        if not doc or not doc.lines:
            return []
        return [{
            "text": line.text,
            "start_time": line.start_time,
            "words": [{"text": w.text, "start_time": w.start_time, "tapped": True} for w in line.words],
        } for line in doc.lines if line.words]

    def export_tapped_lrc(self, lines: Optional[list] = None, dest_path: Optional[str] = None) -> dict:
        """Save tapped (or current) synchronized lyrics as a portable .lrc file."""
        from src.lyrics.tapsync import build_lrc_with_headers, sanitize_lrc_filename
        track = self.current_track
        use_lines = lines if lines else self._lines_from_current_doc()
        if not track or not use_lines:
            return {"ok": False, "error": "No lyrics to export."}
        lrc_text = build_lrc_with_headers(
            use_lines,
            title=track.title,
            artist=track.artist,
            album=track.album or "",
            duration=track.duration or 0.0,
        )
        target = Path(dest_path) if dest_path else None
        if target is None and HAS_WEBVIEW and self._sync_window is not None:
            try:
                fname = sanitize_lrc_filename(track.artist, track.title)
                picked = self._sync_window.create_file_dialog(
                    webview.FileDialog.SAVE,
                    save_filename=fname,
                    file_types=("LRC files (*.lrc)", "All files (*.*)"),
                )
                if not picked:
                    return {"ok": False, "cancelled": True}
                target = Path(picked[0] if isinstance(picked, (list, tuple)) else picked)
            except Exception:
                log.debug("Save dialog failed; falling back to Downloads", exc_info=True)
        if target is None:
            downloads = Path.home() / "Downloads"
            out_dir = downloads if downloads.is_dir() else Path.home()
            target = out_dir / sanitize_lrc_filename(track.artist, track.title)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(lrc_text, encoding="utf-8")
            return {"ok": True, "path": str(target)}
        except OSError as exc:
            return {"ok": False, "error": str(exc)}

    def publish_tapped_lyrics(self, lines: Optional[list] = None) -> dict:
        """Opt-in submission of user-tapped lyrics to LRCLIB."""
        from src.lyrics.tapsync import build_enhanced_lrc, build_plain_lyrics, publish_to_lrclib
        track = self.current_track
        if not track:
            return {"ok": False, "error": "No song is currently playing."}
        use_lines = lines if lines else self._lines_from_current_doc()
        if not use_lines:
            return {"ok": False, "error": "No lyrics to publish."}
        if not self.lyrics_service.online_lookup_enabled:
            return {"ok": False, "error": "Online lookups are disabled."}
        synced = build_enhanced_lrc(use_lines)
        plain = build_plain_lyrics(use_lines)
        return publish_to_lrclib(
            title=track.title,
            artist=track.artist,
            album=track.album or "",
            duration=track.duration or 0.0,
            plain_lyrics=plain,
            synced_lyrics=synced,
        )

    def _current_lyric_for_card(self):
        """Return (line_text, active_word_index, romanized_subline) for the active playback position."""
        doc = self.current_doc
        if not doc or not doc.lines:
            return "", -1, ""
        pos = self.bridge._current_position
        if self.bridge._current_status == "PLAYING":
            pos += time.monotonic() - self.bridge._measured_at
        pos += (self.settings.timing_offset_ms + int(self.runtime.get("song_offset_ms") or 0)) / 1000.0
        li, wi = doc.get_active_indices(pos)
        if li < 0:
            li = 0
            wi = 0
        line = doc.lines[li]
        sub = ""
        if self.settings.show_romanization:
            from src.core.romanize import romanize_line
            sub = romanize_line(line.text)
        return line.text, wi, sub

    def export_lyric_card(self, line_text: Optional[str] = None, dest_path: Optional[str] = None) -> dict:
        """Export the current lyric line as a styled PNG card matching the active theme."""
        from src.core.lyric_card import render_lyric_card, sanitize_card_filename
        track = self.current_track
        if not track:
            return {"ok": False, "error": "No song is currently playing."}
        cur_text, active_wi, subline = self._current_lyric_for_card()
        text = (line_text or cur_text or track.title).strip()
        if not text:
            return {"ok": False, "error": "No lyric line available."}
        if line_text and line_text.strip() != cur_text.strip():
            active_wi = -1
        palette = self.current_palette or PaletteTheme.default_theme()
        artist_style = bool(self.runtime.get("artist_style"))
        hl = (self.runtime.get("artist_hl") if artist_style else "") or (
            palette.highlight if self.settings.auto_theme else self.settings.highlight_color
        )
        lyric_col = (self.runtime.get("artist_lyric") if artist_style else "") or self.settings.lyric_color
        font_fam = (self.runtime.get("artist_font") if artist_style else "") or self.settings.font_family
        slab = (self.runtime.get("artist_slab") if artist_style else "") or self.settings.slab_shape
        upper = bool(self.settings.uppercase or (artist_style and self.runtime.get("artist_upper")))
        tilt = float(self.runtime.get("artist_tilt") or 0.0) if artist_style else -2.0
        style_label = STYLE_LABELS.get(self.settings.display_style.value, self.settings.display_style.value)

        img = render_lyric_card(
            line_text=text,
            title=track.display_title or track.title,
            artist=track.display_artist or track.artist,
            highlight_color=hl,
            lyric_color=lyric_col,
            font_family=font_fam,
            slab_shape=slab,
            uppercase=upper,
            style_label=style_label,
            active_word_index=active_wi,
            subline=subline,
            thumbnail_base64=track.thumbnail_base64 or "",
            tilt_deg=tilt,
        )

        target = Path(dest_path) if dest_path else None
        if target is None and HAS_WEBVIEW:
            host = self.settings_window or self._quick_window or self.window
            if host is not None:
                try:
                    fname = sanitize_card_filename(track.artist, track.title)
                    picked = host.create_file_dialog(
                        webview.FileDialog.SAVE,
                        save_filename=fname,
                        file_types=("PNG image (*.png)", "All files (*.*)"),
                    )
                    if not picked:
                        return {"ok": False, "cancelled": True}
                    target = Path(picked[0] if isinstance(picked, (list, tuple)) else picked)
                except Exception:
                    log.debug("Card save dialog failed; falling back to Downloads", exc_info=True)
        if target is None:
            downloads = Path.home() / "Downloads"
            out_dir = downloads if downloads.is_dir() else Path.home()
            target = out_dir / sanitize_card_filename(track.artist, track.title)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            img.save(str(target), format="PNG")
            return {"ok": True, "path": str(target)}
        except OSError as exc:
            return {"ok": False, "error": str(exc)}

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