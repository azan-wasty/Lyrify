"""Application settings and display configuration."""
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List


class DisplayStyle(Enum):
    SHIP = "SHIP"                     # 3D tilted drifting perspective wall
    FISHEYE = "FISHEYE"               # Convex optical lens barrel distortion
    FISHEYE_VISUAL = "FISHEYE_VISUAL" # Fisheye lens + contextual emojis/icons
    VISUAL = "VISUAL"                 # Fluid typography + contextual emojis/icons
    POP = "POP"                       # One big word at a time, springing in
    STAMP = "STAMP"                   # Sung word slams down; earlier words stay scattered
    LINE = "LINE"                     # Whole line; highlight wipes across each word
    ORBIT = "ORBIT"                   # Line rides a 3D carousel, sung word at the front
    INKBLOT = "INKBLOT"               # Old word melts into the new one like ink
    SQUEEZE = "SQUEEZE"               # New word squeezes the old one flat
    REMOLD = "REMOLD"                 # Old word's letters rearrange into the new word
    CONSTELLATION = "CONSTELLATION"   # Words become stars joined by lines; the map pans to the sung star
    BRANCHES = "BRANCHES"             # Words grow upward like a branching plant
    WEB = "WEB"                       # Mind-map: sung word in the middle, earlier words orbit on rings
    CODE = "CODE"                     # The line types itself out like code in an editor
    CODE_VISUAL = "CODE_VISUAL"       # Code, with each word's icon as a comment
    MESSAGES = "MESSAGES"             # Text-message bubbles: lines arrive like a live chat thread
    SCROLL = "SCROLL"                 # Apple Music style: multi-line vertical scroll with depth blur
    NOTES = "NOTES"                   # Notes app / typewriter diary page with warm highlighter sweep
    EDITORIAL = "EDITORIAL"           # Swiss magazine poster: bold sans + italic serif contrast
    BASE = "BASE"                     # Plain lyrics: the whole line, the sung word lit. No effects or filters


class DisplayMode(Enum):
    DESKTOP_WALLPAPER = "DESKTOP_WALLPAPER"   # Lyrics live on the desktop, behind the icons
    FULLSCREEN_AMBIENT = "FULLSCREEN_AMBIENT" # Fullscreen ambient lock-screen / screensaver
    DESKTOP_OVERLAY = "DESKTOP_OVERLAY"       # Transparent floating desktop HUD
    MINIPLAYER = "MINIPLAYER"                 # Small always-on-top player: cover, controls, seek bar, current line
    DESKTOP_WIDGET = "DESKTOP_WIDGET"         # Transparent, movable, resizable animated-lyrics widget that floats above every window
    NONE = "NONE"                             # Everything off except the always-on desktop music icon


POSITIONS = ["center", "top", "bottom", "top-left", "top-right", "bottom-left", "bottom-right", "custom"]
SLAB_SHAPES = ["sharp", "pill", "none"]
SHUFFLE_MODES = ["off", "song", "line"]
REDUCE_MOTION = ["system", "on", "off"]
AUTO_MOOD = ["off", "beats", "full"]
FULLSCREEN_BG = ["black", "wallpaper", "album"]
# each mood has a pool of styles that suit it; with Variety on, every song picks one
DEFAULT_MOOD_STYLES = {
    "NEON": ["SQUEEZE", "POP", "STAMP", "INKBLOT", "CODE_VISUAL", "MESSAGES"],
    "BRIGHT": ["POP", "LINE", "VISUAL", "ORBIT", "WEB", "SCROLL", "MESSAGES"],
    "HEAVY": ["STAMP", "SQUEEZE", "SHIP", "CODE", "EDITORIAL"],
    "SMOOTH": ["REMOLD", "ORBIT", "LINE", "FISHEYE", "WEB", "BRANCHES", "SCROLL", "NOTES", "MESSAGES"],
    "SOFT": ["FISHEYE", "LINE", "REMOLD", "SHIP", "CONSTELLATION", "BRANCHES", "SCROLL", "NOTES", "EDITORIAL"],
}
VARIETY = ["off", "subtle", "lively"]
FRAME_RATES = ["battery", "balanced", "smooth"]
FULLSCREEN_LAYOUTS = ["lyrics", "player", "art", "miniplayer", "split"]
BG_EFFECTS = ["none", "drift", "fluid", "aurora", "pulse", "prism", "vinyl", "ripple", "ember"]     # how the album-art background moves
SPLIT_BG = ["follow", "album"]                                  # split view: the usual background, or the blurred cover


@dataclass
class AppSettings:
    # what and where
    display_style: DisplayStyle = DisplayStyle.LINE
    display_mode: DisplayMode = DisplayMode.FULLSCREEN_AMBIENT
    monitor: int = 0                   # index into the monitor list (0 = primary, -1 = all displays)
    position: str = "center"           # one of POSITIONS
    custom_x: float = 0.5              # 0..1 across the screen, for position == "custom"
    custom_y: float = 0.5
    font_scale: float = 1.0            # overall word size
    style_scales: Dict[str, float] = field(default_factory=dict)  # per-style size multiplier (0.4..1.8)
    max_width_pct: int = 78            # widest a word may get, % of screen width
    always_on_top: bool = False
    miniplayer_overlay: bool = False   # float the miniplayer above every other mode (and other apps)

    # remembered window geometry (DIPs, top-left origin; -1 = let Lyrify place it)
    mini_x: int = -1
    mini_y: int = -1
    mini_w: int = 440
    mini_h: int = 176
    float_x: int = -1
    float_y: int = -1
    float_w: int = 1000
    float_h: int = 520
    widget_x: int = -1
    widget_y: int = -1
    widget_w: int = 720
    widget_h: int = 220
    icon_x: int = -1
    icon_y: int = -1

    # look
    auto_theme: bool = False           # colours from the album art ("Auto Sync")
    artist_themes: bool = True         # known artists get their own colours, font and effects
    lyric_color: str = "#ffffff"
    highlight_color: str = "#A78BFA"      # a neutral violet: no music service owns it
    secondary_color: str = "#737373"
    font_family: str = "Segoe UI Variable Display"
    uppercase: bool = False
    slab_shape: str = "sharp"          # one of SLAB_SHAPES
    wall_dim: float = 0.35             # how much the wallpaper dims while words show (0..0.8)
    wall_blur: bool = False
    album_background: bool = True      # use blurred album art behind the words
    album_blur: float = 18.0           # how blurred that album art is, in px (0 = sharp)
    fullscreen_bg: str = "album"       # fullscreen + screensaver background: black, wallpaper, album
    fullscreen_layout: str = "lyrics"  # lyrics, player (now-playing card), art (cover fills the screen)
    hd_artwork: bool = True            # look up a sharp cover for the fullscreen views (iTunes search)
    bg_effect: str = "none"            # one of BG_EFFECTS: drift, fluid, aurora, pulse (animates the album background)
    split_bg: str = "follow"           # split view background: follow the fullscreen background, or always the blurred cover
    interlude_view: bool = True        # during instrumental breaks show the cover with a music-reactive icon
    interlude_always_on: bool = True   # keep the instrumental icon + controls always visible as a frameless corner icon
    icon_scale: float = 1.0            # 0.6..1.8 size of the always-on desktop music icon

    # lyrics widget (the transparent, always-on-top mode)
    widget_opacity: float = 1.0        # 0.2..1: fades the whole widget
    widget_backdrop: float = 0.0       # 0 = fully see-through .. 0.85 = a dark glass panel behind the words
    widget_locked: bool = False        # lock position and size (no accidental drags)
    widget_show_info: bool = True      # small "title - artist" line under the lyrics

    # emojis next to lyric words
    emojis_enabled: bool = True
    emoji_custom: Dict[str, str] = field(default_factory=dict)   # your own word -> emoji ("" = never)

    # style-specific options
    base_next_line: bool = True        # show a dim next line under Base lyrics to read ahead
    code_show_comments: bool = True    # show "// emoji" comments in Code style (merged Code Visual toggle)

    # romanization and translation line (for non-Latin scripts)
    show_romanization: bool = False
    show_translation: bool = False
    translation_lang: str = "en"

    # motion
    shuffle: str = "off"               # one of SHUFFLE_MODES
    shuffle_pool: List[str] = field(default_factory=lambda: [s.value for s in DisplayStyle])
    motion: float = 1.0                # 0.3 (calm) .. 1.5 (lively)
    reduce_motion: str = "system"      # follow Windows, or force on/off
    battery_saver: bool = True         # drop the heavy effects on battery
    frame_rate: str = "balanced"       # battery (30 fps), balanced (60), smooth (the screen's rate)

    # mood (tempo / energy / genre)
    auto_mood: str = "full"            # off, beats (on-beat effects only), full (also style + look)
    beat_strength: float = 1.0         # 0..1.5
    mood_styles: dict = field(default_factory=lambda: {k: list(v) for k, v in DEFAULT_MOOD_STYLES.items()})
    variety: str = "subtle"            # off, subtle, lively: per-song randomness so a session doesn't repeat itself

    # behaviour
    keep_awake: bool = True
    hide_on_fullscreen: bool = True    # step aside for games / fullscreen video
    hide_when_paused_s: int = 10       # fade the lyrics out this long after pausing (0 = never)
    hotkeys_enabled: bool = True
    timing_offset_ms: int = 0          # global; per-song offsets are stored separately
    preferred_player: str = "auto"     # "auto" or part of an app id, e.g. "Spotify"
    ignore_browsers: bool = False
    check_updates: bool = True         # on by default: one quiet GitHub check a day, nothing personal sent
    update_repo: str = "azan-wasty/Lyrify"   # GitHub repo whose releases are checked
    last_update_check: float = 0.0     # when we last looked (daily at most)
    welcomed: bool = False             # first-run welcome shown
    telemetry_enabled: bool = True     # anonymous unique-install & version count
    telemetry_notice_version: int = 0  # bumped once the user sees the usage-count notice
    install_id: str = ""               # random local UUID4; never tied to hardware or identity
    last_telemetry_ping: float = 0.0   # unix timestamp of the last daily ping
    last_telemetry_version: str = ""   # last version that recorded an install event
    settings_version: int = 5          # bumped when a default changes for existing installs

    # runtime only (not saved)
    start_with_windows: bool = False
    mock_mode: bool = False            # Demo / test track player
    window_opacity: float = 0.95