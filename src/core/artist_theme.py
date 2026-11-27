"""
Artist-specific visual themes for Lyrify.

Each entry maps normalised artist name fragments to a theme dict:
  style   – CSS class added to <body> (data-artist="...")
  hl      – highlight colour (hex)
  mood    – overrides auto-mood if present ('NEON'|'HEAVY'|'SMOOTH'|'BRIGHT'|'SOFT')
  slab    – slab shape ('sharp'|'pill'|'none')
  font    – preferred font family (must exist on Windows)
  weight  – font-weight override (700|800|900)
  tilt    – slab tilt override in degrees
  upper   – force uppercase (True/False)
"""

from __future__ import annotations
import unicodedata
import re

# ---------------------------------------------------------------------------
# Theme registry – add new artists here
# ---------------------------------------------------------------------------
# Research notes:
#   Arctic Monkeys – gritty indie/rock, monochrome palette, angular typography.
#     Alex Turner favours high-contrast B&W press shots; "505", "R U Mine?" visuals.
#   The Neighbourhood (NBHD) – deep blacks, blood reds, desaturated grayscale.
#     "I Love You." album: bleached whites + muted crimson.
#   Frank Ocean – dreamy pastel-gradient aesthetic (Blonde / channel ORANGE).
#     Soft lilacs, corals, warm sunsets.  Calm and introspective.
#   Billie Eilish – dark + electric green ("bad guy" era), later moodier navy+lilac.
#   Tyler, the Creator – vibrant Golf Wang palette; acid yellows, teals, pinks.
#   Kendrick Lamar – blood red + gold ("DAMN." / "GNX"); heavy feel.
#   Lana Del Rey – dusty rose, hazy gold, cinematic slow pace.
#   The Weeknd – deep crimson/scarlet on pure black; neon after-hours.
#   Radiohead – ice blue / grey, cold and minimal.
#   Tame Impala – psychedelic cyan-purple swirl; bright but blurry.
#   Daft Punk – electric blue/gold robot disco.
#   Harry Styles – warm rainbow; playful pastels (Fine Line era).
#   Taylor Swift – era-based, default to dreamy purple/lavender (Folklore era).
#   Post Malone – grunge gothic, gold/black.
#   SZA – warm earthy mauve, slow soul R&B.
#   Bad Bunny – vivid neon pink/purple, Caribbean energy.
#   Mitski – muted coral, raw indie-rock intensity.
# ---------------------------------------------------------------------------

_ARTIST_THEMES: list[tuple[list[str], dict]] = [
    # ---- Arctic Monkeys ----
    (["arctic monkeys"], {
        "style": "arctic-monkeys",
        "hl": "#e8e8e8",          # almost-white slab (gritty monochrome)
        "mood": "HEAVY",
        "slab": "sharp",
        "weight": 900,
        "tilt": -1.2,
        "upper": True,
        "font": "Impact",
    }),

    # ---- The Neighbourhood (NBHD) ----
    (["the neighbourhood", "the neighborhood", "nbhd"], {
        "style": "nbhd",
        "hl": "#cc1a1a",          # blood red on near-black
        "mood": "SMOOTH",
        "slab": "sharp",
        "weight": 800,
        "tilt": 0.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    }),

    # ---- Frank Ocean ----
    (["frank ocean"], {
        "style": "frank-ocean",
        "hl": "#f5a97f",          # warm coral (channel ORANGE/Blonde)
        "mood": "SOFT",
        "slab": "pill",
        "weight": 700,
        "tilt": 0.5,
        "upper": False,
        "font": "Segoe UI Variable Display",
    }),

    # ---- Billie Eilish ----
    (["billie eilish"], {
        "style": "billie-eilish",
        "hl": "#00e54f",          # electric green
        "mood": "NEON",
        "slab": "pill",
        "weight": 800,
        "tilt": -0.8,
        "upper": False,
        "font": "Segoe UI Variable Display",
    }),

    # ---- Tyler, the Creator ----
    (["tyler, the creator", "tyler the creator", "golf wang"], {
        "style": "tyler",
        "hl": "#f9c03a",          # Golf Wang acid yellow
        "mood": "BRIGHT",
        "slab": "pill",
        "weight": 800,
        "tilt": 2.5,
        "upper": False,
        "font": "Segoe UI Variable Display",
    }),

    # ---- Kendrick Lamar ----
    (["kendrick lamar", "kendrick"], {
        "style": "kendrick",
        "hl": "#d4292a",          # DAMN. red
        "mood": "HEAVY",
        "slab": "sharp",
        "weight": 900,
        "tilt": 0.0,
        "upper": True,
        "font": "Bahnschrift",
    }),

    # ---- Lana Del Rey ----
    (["lana del rey"], {
        "style": "lana",
        "hl": "#d4a0a0",          # dusty rose
        "mood": "SOFT",
        "slab": "pill",
        "weight": 700,
        "tilt": 1.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    }),

    # ---- The Weeknd ----
    (["the weeknd", "weeknd"], {
        "style": "weeknd",
        "hl": "#cc0000",          # deep scarlet
        "mood": "NEON",
        "slab": "sharp",
        "weight": 900,
        "tilt": -0.5,
        "upper": False,
        "font": "Segoe UI Variable Display",
    }),

    # ---- Radiohead ----
    (["radiohead", "thom yorke"], {
        "style": "radiohead",
        "hl": "#aacfe8",          # ice blue
        "mood": "SMOOTH",
        "slab": "none",
        "weight": 700,
        "tilt": 0.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    }),

    # ---- Tame Impala ----
    (["tame impala"], {
        "style": "tame-impala",
        "hl": "#7b5cf5",          # psychedelic violet
        "mood": "BRIGHT",
        "slab": "pill",
        "weight": 800,
        "tilt": 1.5,
        "upper": False,
        "font": "Segoe UI Variable Display",
    }),

    # ---- Daft Punk ----
    (["daft punk"], {
        "style": "daft-punk",
        "hl": "#2bd4ff",          # electric blue
        "mood": "NEON",
        "slab": "sharp",
        "weight": 900,
        "tilt": 0.0,
        "upper": True,
        "font": "Bahnschrift",
    }),

    # ---- Harry Styles ----
    (["harry styles"], {
        "style": "harry",
        "hl": "#f97cba",          # warm pink (Fine Line)
        "mood": "BRIGHT",
        "slab": "pill",
        "weight": 700,
        "tilt": 1.8,
        "upper": False,
        "font": "Segoe UI Variable Display",
    }),

    # ---- Taylor Swift ----
    (["taylor swift"], {
        "style": "taylor",
        "hl": "#b48acd",          # Folklore lavender
        "mood": "SOFT",
        "slab": "pill",
        "weight": 700,
        "tilt": 0.5,
        "upper": False,
        "font": "Segoe UI Variable Display",
    }),

    # ---- Post Malone ----
    (["post malone", "posty"], {
        "style": "post-malone",
        "hl": "#c9a648",          # gold
        "mood": "HEAVY",
        "slab": "sharp",
        "weight": 900,
        "tilt": -1.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    }),

    # ---- SZA ----
    (["sza"], {
        "style": "sza",
        "hl": "#c47c5f",          # earthy mauve-terracotta
        "mood": "SMOOTH",
        "slab": "pill",
        "weight": 700,
        "tilt": 0.8,
        "upper": False,
        "font": "Segoe UI Variable Display",
    }),

    # ---- Bad Bunny ----
    (["bad bunny", "benito"], {
        "style": "bad-bunny",
        "hl": "#ff3dff",          # neon magenta
        "mood": "NEON",
        "slab": "pill",
        "weight": 800,
        "tilt": -1.5,
        "upper": False,
        "font": "Segoe UI Variable Display",
    }),

    # ---- Mitski ----
    (["mitski"], {
        "style": "mitski",
        "hl": "#e8705a",          # muted coral-orange
        "mood": "BRIGHT",
        "slab": "sharp",
        "weight": 800,
        "tilt": 0.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    }),
]

# ---------------------------------------------------------------------------
# Lookup helpers
# ---------------------------------------------------------------------------

def _normalise(text: str) -> str:
    """Lowercase, strip accents, collapse whitespace."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", text.lower().strip())


def get_artist_theme(artist: str) -> dict | None:
    """Return the theme dict for *artist*, or None if no match."""
    norm = _normalise(artist)
    for keys, theme in _ARTIST_THEMES:
        if any(k in norm for k in keys):
            return theme
    return None


def theme_to_runtime(theme: dict) -> dict:
    """Convert a theme dict to the runtime keys the bridge / UI understand."""
    return {
        "artist_style": theme.get("style", ""),
        "artist_hl": theme.get("hl", ""),
        "artist_mood": theme.get("mood", ""),
        "artist_slab": theme.get("slab", ""),
        "artist_weight": theme.get("weight", 800),
        "artist_tilt": theme.get("tilt", 0.0),
        "artist_upper": theme.get("upper", False),
        "artist_font": theme.get("font", ""),
    }


EMPTY_RUNTIME = {
    "artist_style": "",
    "artist_hl": "",
    "artist_mood": "",
    "artist_slab": "",
    "artist_weight": 800,
    "artist_tilt": 0.0,
    "artist_upper": False,
    "artist_font": "",
}
