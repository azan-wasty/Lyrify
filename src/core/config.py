"""Saving and loading settings (and per-song timing) between runs.

Files live in %APPDATA%\\Lyrify on Windows and
~/Library/Application Support/Lyrify on macOS:
  settings.json        - everything in AppSettings except runtime-only fields
  song_offsets.json    - {"artist - title": offset_ms}
"""
import json
import os
import re
import sys
import threading
from dataclasses import fields
from pathlib import Path
from typing import Any, Dict, Optional

from src.core.icon_mapper import clean_custom_emojis
from src.models.settings import (AUTO_MOOD, BG_EFFECTS, DEFAULT_MOOD_STYLES, FRAME_RATES, FULLSCREEN_BG, FULLSCREEN_LAYOUTS, SPLIT_BG, VARIETY, AppSettings, DisplayMode, DisplayStyle,
                                 POSITIONS, REDUCE_MOTION, SHUFFLE_MODES, SLAB_SHAPES)

RUNTIME_ONLY = {"start_with_windows", "mock_mode", "window_opacity"}
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def config_dir() -> Path:
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("APPDATA") or str(Path.home()))
    path = base / "Lyrify"
    path.mkdir(parents=True, exist_ok=True)
    return path


def settings_to_dict(s: AppSettings, include_runtime: bool = True) -> Dict[str, Any]:
    out = {}
    for f in fields(s):
        if not include_runtime and f.name in RUNTIME_ONLY:
            continue
        v = getattr(s, f.name)
        out[f.name] = v.value if hasattr(v, "value") else (list(v) if isinstance(v, list) else (dict(v) if isinstance(v, dict) else v))
    return out


def coerce(name: str, value: Any, current: Any) -> Any:
    """Validates one setting value; raises ValueError when it doesn't fit."""
    if name == "display_style":
        return value if isinstance(value, DisplayStyle) else DisplayStyle[str(value).upper()]
    if name == "display_mode":
        return value if isinstance(value, DisplayMode) else DisplayMode[str(value).upper()]
    if name == "position" and value not in POSITIONS:
        raise ValueError(name)
    if name == "slab_shape" and value not in SLAB_SHAPES:
        raise ValueError(name)
    if name == "shuffle" and value not in SHUFFLE_MODES:
        raise ValueError(name)
    if name == "reduce_motion" and value not in REDUCE_MOTION:
        raise ValueError(name)
    if name == "auto_mood" and value not in AUTO_MOOD:
        raise ValueError(name)
    if name == "fullscreen_bg" and value not in FULLSCREEN_BG:
        raise ValueError(name)
    if name == "variety" and value not in VARIETY:
        raise ValueError(name)
    if name == "frame_rate" and value not in FRAME_RATES:
        raise ValueError(name)
    if name == "fullscreen_layout" and value not in FULLSCREEN_LAYOUTS:
        raise ValueError(name)
    if name == "bg_effect" and value not in BG_EFFECTS:
        raise ValueError(name)
    if name == "split_bg" and value not in SPLIT_BG:
        raise ValueError(name)
    if name == "emoji_custom":
        return clean_custom_emojis(value)
    if name == "mood_styles":
        # {mood: style or [styles]} -> {mood: [styles]}; an empty pool falls back to the default one
        if not isinstance(value, dict):
            raise ValueError(name)
        out = {k: list(v) for k, v in DEFAULT_MOOD_STYLES.items()}
        for mood, styles in value.items():
            if mood not in DEFAULT_MOOD_STYLES:
                continue
            items = styles if isinstance(styles, (list, tuple)) else [styles]
            pool = []
            for st in items:
                sid = DisplayStyle[str(st).upper()].value
                if sid not in pool:
                    pool.append(sid)
            out[mood] = pool or list(DEFAULT_MOOD_STYLES[mood])
        return out
    if name.endswith("_color"):
        if not isinstance(value, str) or not HEX.match(value):
            raise ValueError(name)
        return value.lower()
    if name == "shuffle_pool":
        pool = [DisplayStyle[str(v).upper()].value for v in value]
        if not pool:
            raise ValueError(name)
        return pool
    if name == "style_scales":
        if not isinstance(value, dict):
            raise ValueError(name)
        out = {}
        for k, v in value.items():
            try:
                sid = DisplayStyle[str(k).upper()].value
                out[sid] = round(max(0.4, min(1.8, float(v))), 2)
            except (KeyError, TypeError, ValueError):
                continue
        return out
    if isinstance(current, bool):
        return bool(value)
    if isinstance(current, int):
        v = int(value)
        limits = {"monitor": (-1, 16), "max_width_pct": (30, 95), "hide_when_paused_s": (0, 3600),
                  "timing_offset_ms": (-5000, 5000),
                  # remembered window rectangles (DIPs): a sane floor/ceiling, but the
                  # screen decides the real maximum when the window is placed
                  "mini_w": (260, 4000), "mini_h": (120, 4000),
                  "mini_x": (-20000, 20000), "mini_y": (-20000, 20000),
                  "float_w": (360, 4000), "float_h": (260, 4000),
                  "float_x": (-20000, 20000), "float_y": (-20000, 20000),
                  "widget_w": (220, 4000), "widget_h": (90, 4000),
                  "widget_x": (-20000, 20000), "widget_y": (-20000, 20000)}
        lo, hi = limits.get(name, (-10**6, 10**6))
        return max(lo, min(hi, v))
    if isinstance(current, float):
        v = float(value)
        limits = {"custom_x": (0.0, 1.0), "custom_y": (0.0, 1.0), "font_scale": (0.4, 1.8),
                  "wall_dim": (0.0, 0.8), "motion": (0.3, 1.5), "beat_strength": (0.0, 1.5),
                  "album_blur": (0.0, 80.0), "widget_opacity": (0.2, 1.0), "widget_backdrop": (0.0, 0.85)}
        lo, hi = limits.get(name, (-1e9, 1e9))
        return max(lo, min(hi, v))
    if isinstance(current, str):
        return str(value)[:200]
    return value


class ConfigStore:
    def __init__(self, directory: Optional[Path] = None):
        self.dir = Path(directory) if directory else config_dir()
        self.dir.mkdir(parents=True, exist_ok=True)
        self.settings_path = self.dir / "settings.json"
        self.offsets_path = self.dir / "song_offsets.json"
        self.moods_path = self.dir / "song_moods.json"
        self.themes_path = self.dir / "artist_themes.json"
        self._lock = threading.Lock()
        self._timer: Optional[threading.Timer] = None
        self.song_offsets: Dict[str, int] = self._read(self.offsets_path, {})
        self.song_moods: Dict[str, str] = self._read(self.moods_path, {})
        self.artist_themes: Dict[str, str] = self._read(self.themes_path, {})
        self.custom_themes_path = self.dir / "custom_themes.json"
        self.custom_themes: Dict[str, dict] = self._load_custom_themes()

    @staticmethod
    def _read(path: Path, default):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default

    def _write(self, path: Path, data) -> None:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, path)   # atomic: a crash mid-write never leaves a broken file

    def load(self, base: Optional[AppSettings] = None) -> AppSettings:
        s = base or AppSettings()
        saved = self._read(self.settings_path, {})
        if not saved and sys.platform == "darwin":
            # first run on a Mac: the floating HUD is the least surprising place to
            # start, and Segoe UI isn't installed here
            s.display_mode = DisplayMode.DESKTOP_OVERLAY
            s.font_family = "SF Pro Display"
        for f in fields(s):
            if f.name in RUNTIME_ONLY or f.name not in saved:
                continue
            try:
                setattr(s, f.name, coerce(f.name, saved[f.name], getattr(s, f.name)))
            except Exception:
                pass   # an unknown or broken value keeps the default
        if saved and int(saved.get("settings_version", 1) or 1) < 2:
            # v1 saved "never hide when paused" as the default; the default is now 10 s
            if not saved.get("hide_when_paused_s"):
                s.hide_when_paused_s = AppSettings().hide_when_paused_s
            s.settings_version = 2
        if saved and int(saved.get("settings_version", 1) or 1) < 3:
            # v2 and earlier shipped Spotify's own green (#1DB954) as the default highlight. Lyrify works with
            # every music app, so the default is now neutral; a colour someone picked themselves is kept.
            if str(saved.get("highlight_color", "")).strip().lower() == "#1db954":
                s.highlight_color = AppSettings().highlight_color
            s.settings_version = 3
        if saved and int(saved.get("settings_version", 1) or 1) < 4:
            s.settings_version = 4
        if saved and int(saved.get("settings_version", 1) or 1) < 5:
            s.settings_version = 5
        return s

    def save(self, s: AppSettings) -> bool:
        """Writes settings; on failure (disk full, folder locked...) logs once and keeps running."""
        try:
            with self._lock:
                self._write(self.settings_path, settings_to_dict(s, include_runtime=False))
            self.save_failed = False
            return True
        except OSError as e:
            if not getattr(self, "save_failed", False):
                import logging
                logging.getLogger("Lyrify").error("Couldn't save settings (%s); they'll apply until you quit", e)
            self.save_failed = True
            return False

    def save_soon(self, s: AppSettings, delay: float = 0.6) -> None:
        """Debounced save, so dragging a slider doesn't hammer the disk."""
        with self._lock:
            if self._timer:
                self._timer.cancel()
            self._timer = threading.Timer(delay, self.save, args=(s,))
            self._timer.daemon = True
            self._timer.start()

    # ---- per-song timing ----
    @staticmethod
    def song_key(title: str, artist: str) -> str:
        return f"{artist} - {title}".strip().lower()

    def get_song_offset(self, title: str, artist: str) -> int:
        return int(self.song_offsets.get(self.song_key(title, artist), 0))

    def get_song_mood(self, title: str, artist: str) -> str:
        return self.song_moods.get(self.song_key(title, artist), "")

    def set_song_mood(self, title: str, artist: str, mood: str) -> str:
        key = self.song_key(title, artist)
        if mood:
            self.song_moods[key] = mood
        else:
            self.song_moods.pop(key, None)
        with self._lock:
            self._write(self.moods_path, self.song_moods)
        return mood

    # ---- per-artist look picked by hand ("none" = plain look, absent = automatic) ----
    @staticmethod
    def artist_key(artist: str) -> str:
        from src.core.artist_theme import primary_artist
        return primary_artist(artist)

    def get_artist_theme(self, artist: str) -> str:
        return self.artist_themes.get(self.artist_key(artist), "")

    def set_artist_theme(self, artist: str, style: str) -> str:
        key = self.artist_key(artist)
        if not key:
            return ""
        if style:
            self.artist_themes[key] = style
        else:
            self.artist_themes.pop(key, None)
        with self._lock:
            self._write(self.themes_path, self.artist_themes)
        return style

    # ---- themes made in Settings ----
    def _load_custom_themes(self) -> Dict[str, dict]:
        from src.core.artist_theme import CUSTOM_PREFIX, clean_custom_theme
        saved = self._read(self.custom_themes_path, {})
        themes = {}
        for style, data in (saved.items() if isinstance(saved, dict) else []):
            try:
                theme = clean_custom_theme(data)
            except ValueError:
                continue
            if style.startswith(CUSTOM_PREFIX):
                themes[style] = dict(theme, style=style)
        return themes

    def save_custom_theme(self, theme: dict) -> None:
        with self._lock:
            self.custom_themes[theme["style"]] = theme
            self._write(self.custom_themes_path, self.custom_themes)

    def delete_custom_theme(self, style: str) -> None:
        """Removes the theme; artists that used it go back to automatic."""
        with self._lock:
            if self.custom_themes.pop(style, None) is None:
                return
            self._write(self.custom_themes_path, self.custom_themes)
            for key in [k for k, v in self.artist_themes.items() if v == style]:
                del self.artist_themes[key]
            self._write(self.themes_path, self.artist_themes)

    def set_song_offset(self, title: str, artist: str, ms: int) -> int:
        ms = max(-5000, min(5000, int(ms)))
        key = self.song_key(title, artist)
        if ms == 0:
            self.song_offsets.pop(key, None)
        else:
            self.song_offsets[key] = ms
        with self._lock:
            self._write(self.offsets_path, self.song_offsets)
        return ms
