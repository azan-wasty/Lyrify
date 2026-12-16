"""
Artist-specific visual themes for Lyrify.

Theme *definitions* live in `_ARTIST_THEMES`. Matching (normalisation, collab
splitting, token/phrase/exact rules, optional album eras) lives in the helpers
below. Do not go back to substring `key in artist` — short aliases like "ye"
and "cas" false-positive too easily.

Each theme dict:
  style   – CSS hook on <body data-artist="...">
  label   – badge text
  hl      – highlight colour (hex)
  mood    – 'NEON'|'HEAVY'|'SMOOTH'|'BRIGHT'|'SOFT'
  slab    – 'sharp'|'pill'|'none'
  font    – Windows-safe family
  weight  – 700|800|900
  tilt    – degrees
  upper   – force uppercase
  keys    – phrases / tokens matched against the primary artist
  exact   – whole primary-artist aliases (optional)
  eras    – [(album needles, overlay dict), ...] (optional)
"""

from __future__ import annotations
import unicodedata
import re

# feat / ft / x / & — never split on comma (Tyler, the Creator).
_FEAT_SPLIT = re.compile(
    r"\s+(?:feat\.?|ft\.?|featuring|with|vs\.?)\s+|\s+&\s+|\s+x\s+|\s+/\s+",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# Theme registry
# ---------------------------------------------------------------------------
# Research notes:
#   Arctic Monkeys – gritty indie/rock, monochrome, angular type; B&W jitter.
#   The Neighbourhood – deep blacks, blood reds ("I Love You.").
#   Frank Ocean – Blonde / channel ORANGE sunset pastels.
#   Billie Eilish – electric green, stepped glitch.
#   Tyler, the Creator – Golf Wang yellow→pink bounce.
#   Kendrick Lamar – DAMN. red slam.
#   Lana Del Rey – dusty rose / gold, slow wipe.
#   The Weeknd – scarlet glow on black.
#   Radiohead – ice blue, no slab, beat-reactive glow.
#   Tame Impala – drifting cyan-violet-pink slab.
#   Daft Punk – blue/gold strobe.
#   Harry Styles – Fine Line pastel rainbow.
#   Taylor Swift – Folklore lavender default; Midnights / Reputation eras.
#   Post Malone – worn gold.
#   SZA – terracotta soul.
#   Bad Bunny – magenta→violet bounce.
#   Mitski – muted coral, one raw jolt.
#   Travis Scott – Utopia chrome / cactus, smoke rise (not Weeknd red).
#   Joji – bruised pink dissolve (not Frank sunset).
#   Cigarettes After Sex – nude, Georgia, no glow, letter-spacing breath.
#   Deftones – White Pony blown-out white bloom (not Radiohead ice).
#   Ye – Yeezus redacted underline + dropout; Donda era goes bone-white.
#   Lorde – Melodrama magenta hard-cut; Solar Power olive.
#   Gorillaz – orange/cyan print misregister.
#   A$AP Rocky – fashion chrome flash (not Bad Bunny neon).
#   Rosalía – Motomami red snap + gold tick.
#   The 1975 – neon rectangle + Consolas.
#   Chase Atlantic – wet black, hot pink / ice cyan slick (not Weeknd glow, not CAS still).
#   Olivia Rodrigo – sour purple diary scribble (not Taylor lavender, not Lorde cut).
#   Sabrina Carpenter – champagne + cherry, horizontal skip (Tyler owns rotate).
#   Chappell Roan – Midwest orange glitter on hot pink (not Bad Bunny magenta).
#   The Strokes – oxblood, condensed, still (Arctic Monkeys owns jitter).
#   Phoebe Bridgers – cemetery mint, strike that lifts (not Mitski jolt).
#   Laufey – jazz cream/green fade-up (CAS owns Georgia).
#   Mac DeMarco – washed teal VHS lag (Tame owns flowing gradient).
#   Childish Gambino – red grid + cursor (Kendrick owns slam; 1975 owns Consolas outline).
#   Playboi Carti – rage stretch scaleX (Travis owns haze).
#   Linkin Park – stencil spray, warning yellow (Deftones owns white bloom).
#   System of a Down – woodblock scaleY crush (Kendrick owns slam).
#   Pink Floyd – prism edge only (Harry owns full rainbow).
#   David Bowie – orange/cyan lightning split.
#   Michael Jackson – beat sequin gold (Post Malone owns worn gold grind).
#   Atif Aslam – film amber opacity-hold (CAS owns letter-spacing).
#   Talha Anjum – Karachi acid green, not Kendrick red.
#   Hasan Raheem – mint lo-fi, faster than Joji dissolve.
#   Ali Sethi – indigo cream, still.
#   Abdul Hannan – dusk violet, tiny drift.
#   Bayaan – rust paper grain.
#   Nusrat – deep green gold qawwali fade.
#   Arijit Singh – silver-blue veil (not Atif amber).
#   A.R. Rahman – saffron→peacock static.
#   Shreya Ghoshal – pearl pill.
#   Diljit Dosanjh – marigold beat pulse (Rosalía owns rotate-snap).
#   Ado – vocal red, vertical clip (Lorde owns horizontal cut).
#   YOASOBI – storybook blue/pink split letters.
#   Kenshi Yonezu – flat lemon (Tyler yellow is pink-mix).
#   Eve – outline-only white.
#   Fujii Kaze – washi + vermilion stamp.
#   BABYMETAL – fox red double-hit (Kendrick owns single slam).
#   Shakira – sun gold sway.
#   Rauw Alejandro – lime on navy (Bad Bunny is magenta).
#   Peso Pluma – western tan, still, tight tracking.
#   Stromae – yellow/black graphic blocks (Daft is blue/gold).
#   Indila – teal gold, no Georgia.
#   Pomme – apple red on cream, small and soft.
#   GIMS – cool diamond sparkle (MJ owns warm gold sequin).
# ---------------------------------------------------------------------------

_ARTIST_THEMES: list[dict] = [
    {
        "keys": ["arctic monkeys"],
        "style": "arctic-monkeys",
        "label": "Arctic Monkeys",
        "hl": "#e8e8e8",
        "mood": "HEAVY",
        "slab": "sharp",
        "weight": 900,
        "tilt": -1.2,
        "upper": True,
        "font": "Impact",
    },
    {
        "keys": ["the neighbourhood", "the neighborhood", "nbhd"],
        "style": "nbhd",
        "label": "The Neighbourhood",
        "hl": "#cc1a1a",
        "mood": "SMOOTH",
        "slab": "sharp",
        "weight": 800,
        "tilt": 0.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["frank ocean"],
        "style": "frank-ocean",
        "label": "Frank Ocean",
        "hl": "#f5a97f",
        "mood": "SOFT",
        "slab": "pill",
        "weight": 700,
        "tilt": 0.5,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["billie eilish"],
        "style": "billie-eilish",
        "label": "Billie Eilish",
        "hl": "#00e54f",
        "mood": "NEON",
        "slab": "pill",
        "weight": 800,
        "tilt": -0.8,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["tyler the creator", "golf wang"],
        "style": "tyler",
        "label": "Tyler, the Creator",
        "hl": "#f9c03a",
        "mood": "BRIGHT",
        "slab": "pill",
        "weight": 800,
        "tilt": 2.5,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["kendrick lamar", "kendrick"],
        "style": "kendrick",
        "label": "Kendrick Lamar",
        "hl": "#d4292a",
        "mood": "HEAVY",
        "slab": "sharp",
        "weight": 900,
        "tilt": 0.0,
        "upper": True,
        "font": "Bahnschrift",
    },
    {
        "keys": ["lana del rey"],
        "style": "lana",
        "label": "Lana Del Rey",
        "hl": "#d4a0a0",
        "mood": "SOFT",
        "slab": "pill",
        "weight": 700,
        "tilt": 1.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["the weeknd", "weeknd"],
        "style": "weeknd",
        "label": "The Weeknd",
        "hl": "#cc0000",
        "mood": "NEON",
        "slab": "sharp",
        "weight": 900,
        "tilt": -0.5,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["radiohead", "thom yorke"],
        "style": "radiohead",
        "label": "Radiohead",
        "hl": "#aacfe8",
        "mood": "SMOOTH",
        "slab": "none",
        "weight": 700,
        "tilt": 0.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["tame impala"],
        "style": "tame-impala",
        "label": "Tame Impala",
        "hl": "#7b5cf5",
        "mood": "BRIGHT",
        "slab": "pill",
        "weight": 800,
        "tilt": 1.5,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["daft punk"],
        "style": "daft-punk",
        "label": "Daft Punk",
        "hl": "#2bd4ff",
        "mood": "NEON",
        "slab": "sharp",
        "weight": 900,
        "tilt": 0.0,
        "upper": True,
        "font": "Bahnschrift",
    },
    {
        "keys": ["harry styles"],
        "style": "harry",
        "label": "Harry Styles",
        "hl": "#f97cba",
        "mood": "BRIGHT",
        "slab": "pill",
        "weight": 700,
        "tilt": 1.8,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["taylor swift"],
        "style": "taylor",
        "label": "Taylor Swift",
        "hl": "#b48acd",
        "mood": "SOFT",
        "slab": "pill",
        "weight": 700,
        "tilt": 0.5,
        "upper": False,
        "font": "Segoe UI Variable Display",
        "eras": [
            (["reputation"], {"hl": "#e8e8e8", "mood": "HEAVY", "slab": "sharp", "upper": True, "weight": 900}),
            (["midnights"], {"hl": "#7aa0c8", "mood": "SMOOTH", "weight": 700}),
        ],
    },
    {
        "keys": ["post malone", "posty"],
        "style": "post-malone",
        "label": "Post Malone",
        "hl": "#c9a648",
        "mood": "HEAVY",
        "slab": "sharp",
        "weight": 900,
        "tilt": -1.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["sza"],
        "style": "sza",
        "label": "SZA",
        "hl": "#c47c5f",
        "mood": "SMOOTH",
        "slab": "pill",
        "weight": 700,
        "tilt": 0.8,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["bad bunny", "benito"],
        "style": "bad-bunny",
        "label": "Bad Bunny",
        "hl": "#ff3dff",
        "mood": "NEON",
        "slab": "pill",
        "weight": 800,
        "tilt": -1.5,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["mitski"],
        "style": "mitski",
        "label": "Mitski",
        "hl": "#e8705a",
        "mood": "BRIGHT",
        "slab": "sharp",
        "weight": 800,
        "tilt": 0.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    # ---- Priority 1 ----
    {
        "keys": ["travis scott", "cactus jack"],
        "style": "travis",
        "label": "Travis Scott",
        "hl": "#c8d0d4",
        "mood": "HEAVY",
        "slab": "sharp",
        "weight": 800,
        "tilt": 1.5,
        "upper": False,
        "font": "Bahnschrift",
    },
    {
        "keys": ["joji"],
        "exact": ["george miller"],
        "style": "joji",
        "label": "Joji",
        "hl": "#e8a8b8",
        "mood": "SOFT",
        "slab": "pill",
        "weight": 700,
        "tilt": 0.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["cigarettes after sex"],
        "exact": ["cas"],
        "style": "cas",
        "label": "Cigarettes After Sex",
        "hl": "#c4a99a",
        "mood": "SMOOTH",
        "slab": "none",
        "weight": 700,
        "tilt": 0.0,
        "upper": False,
        "font": "Georgia",
    },
    {
        "keys": ["deftones"],
        "style": "deftones",
        "label": "Deftones",
        "hl": "#f4f1ea",
        "mood": "HEAVY",
        "slab": "sharp",
        "weight": 800,
        "tilt": -0.4,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["kanye west", "kanye", "yeezy"],
        "exact": ["ye"],
        "style": "ye",
        "label": "Ye",
        "hl": "#c41e3a",
        "mood": "HEAVY",
        "slab": "none",
        "weight": 900,
        "tilt": 0.0,
        "upper": True,
        "font": "Impact",
        "eras": [
            (["donda"], {"hl": "#f4f0e8", "mood": "HEAVY"}),
        ],
    },
    {
        "keys": ["lorde"],
        "style": "lorde",
        "label": "Lorde",
        "hl": "#e11d74",
        "mood": "BRIGHT",
        "slab": "sharp",
        "weight": 800,
        "tilt": 0.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
        "eras": [
            (["solar power"], {"hl": "#8a9a4a", "mood": "SOFT", "slab": "pill"}),
        ],
    },
    {
        "keys": ["gorillaz"],
        "style": "gorillaz",
        "label": "Gorillaz",
        "hl": "#ff5a1f",
        "mood": "BRIGHT",
        "slab": "sharp",
        "weight": 800,
        "tilt": 2.0,
        "upper": False,
        "font": "Bahnschrift",
    },
    {
        "keys": ["asap rocky"],
        "style": "asap",
        "label": "A$AP Rocky",
        "hl": "#e8e4dc",
        "mood": "NEON",
        "slab": "pill",
        "weight": 900,
        "tilt": 0.0,
        "upper": True,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["rosalia"],
        "style": "rosalia",
        "label": "Rosalía",
        "hl": "#ff2a2a",
        "mood": "NEON",
        "slab": "sharp",
        "weight": 800,
        "tilt": -2.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["the 1975"],
        "exact": ["1975"],
        "style": "the-1975",
        "label": "The 1975",
        "hl": "#ff2a2a",
        "mood": "BRIGHT",
        "slab": "sharp",
        "weight": 700,
        "tilt": 0.0,
        "upper": True,
        "font": "Consolas",
    },
    {
        "keys": ["chase atlantic"],
        "style": "chase-atlantic",
        "label": "Chase Atlantic",
        "hl": "#ff4ea8",
        "mood": "NEON",
        "slab": "sharp",
        "weight": 800,
        "tilt": 0.8,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    # ---- Priority 2 ----
    {
        "keys": ["olivia rodrigo"],
        "style": "olivia",
        "label": "Olivia Rodrigo",
        "hl": "#7a3dff",
        "mood": "BRIGHT",
        "slab": "none",
        "weight": 800,
        "tilt": 3.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["sabrina carpenter"],
        "style": "sabrina",
        "label": "Sabrina Carpenter",
        "hl": "#e11d48",
        "mood": "BRIGHT",
        "slab": "pill",
        "weight": 700,
        "tilt": 0.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["chappell roan"],
        "style": "chappell",
        "label": "Chappell Roan",
        "hl": "#ff4fa3",
        "mood": "NEON",
        "slab": "pill",
        "weight": 800,
        "tilt": -1.2,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["the strokes"],
        "exact": ["strokes"],
        "style": "strokes",
        "label": "The Strokes",
        "hl": "#c9b59a",
        "mood": "SMOOTH",
        "slab": "sharp",
        "weight": 700,
        "tilt": 0.0,
        "upper": False,
        "font": "Bahnschrift",
    },
    {
        "keys": ["phoebe bridgers"],
        "style": "phoebe",
        "label": "Phoebe Bridgers",
        "hl": "#9bb8a8",
        "mood": "SOFT",
        "slab": "none",
        "weight": 700,
        "tilt": 0.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["laufey"],
        "style": "laufey",
        "label": "Laufey",
        "hl": "#c9b896",
        "mood": "SMOOTH",
        "slab": "pill",
        "weight": 700,
        "tilt": 0.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["mac demarco"],
        "style": "mac-demarco",
        "label": "Mac DeMarco",
        "hl": "#6aa89a",
        "mood": "SMOOTH",
        "slab": "none",
        "weight": 700,
        "tilt": 1.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["childish gambino"],
        "exact": ["donald glover"],
        "style": "gambino",
        "label": "Childish Gambino",
        "hl": "#e02020",
        "mood": "NEON",
        "slab": "sharp",
        "weight": 700,
        "tilt": 0.0,
        "upper": False,
        "font": "Consolas",
    },
    {
        "keys": ["playboi carti"],
        "exact": ["carti"],
        "style": "carti",
        "label": "Playboi Carti",
        "hl": "#ff1a1a",
        "mood": "HEAVY",
        "slab": "sharp",
        "weight": 900,
        "tilt": 0.0,
        "upper": True,
        "font": "Impact",
    },
    {
        "keys": ["linkin park"],
        "style": "linkin-park",
        "label": "Linkin Park",
        "hl": "#d4c01e",
        "mood": "HEAVY",
        "slab": "sharp",
        "weight": 800,
        "tilt": -0.6,
        "upper": True,
        "font": "Bahnschrift",
    },
    {
        "keys": ["system of a down"],
        "exact": ["soad"],
        "style": "soad",
        "label": "System of a Down",
        "hl": "#c41e1e",
        "mood": "HEAVY",
        "slab": "sharp",
        "weight": 900,
        "tilt": 0.0,
        "upper": True,
        "font": "Impact",
    },
    {
        "keys": ["pink floyd"],
        "style": "pink-floyd",
        "label": "Pink Floyd",
        "hl": "#d8d0e8",
        "mood": "SMOOTH",
        "slab": "sharp",
        "weight": 700,
        "tilt": 0.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["david bowie"],
        "exact": ["bowie"],
        "style": "bowie",
        "label": "David Bowie",
        "hl": "#f07a28",
        "mood": "BRIGHT",
        "slab": "sharp",
        "weight": 800,
        "tilt": -3.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["michael jackson"],
        "style": "mj",
        "label": "Michael Jackson",
        "hl": "#e8c547",
        "mood": "BRIGHT",
        "slab": "pill",
        "weight": 800,
        "tilt": 0.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    # ---- Priority 3 ----
    {
        "keys": ["atif aslam"],
        "style": "atif",
        "label": "Atif Aslam",
        "hl": "#e8b86d",
        "mood": "SOFT",
        "slab": "pill",
        "weight": 700,
        "tilt": 0.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["talha anjum", "young stunners"],
        "style": "talha",
        "label": "Talha Anjum",
        "hl": "#b8ff3d",
        "mood": "HEAVY",
        "slab": "sharp",
        "weight": 800,
        "tilt": -0.8,
        "upper": False,
        "font": "Bahnschrift",
    },
    {
        "keys": ["hasan raheem"],
        "style": "hasan-raheem",
        "label": "Hasan Raheem",
        "hl": "#7dcaa5",
        "mood": "SMOOTH",
        "slab": "pill",
        "weight": 700,
        "tilt": 0.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["ali sethi"],
        "style": "ali-sethi",
        "label": "Ali Sethi",
        "hl": "#c8c0a8",
        "mood": "SOFT",
        "slab": "none",
        "weight": 700,
        "tilt": 0.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["abdul hannan"],
        "style": "abdul-hannan",
        "label": "Abdul Hannan",
        "hl": "#a898c8",
        "mood": "SOFT",
        "slab": "pill",
        "weight": 700,
        "tilt": 0.4,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["bayaan"],
        "style": "bayaan",
        "label": "Bayaan",
        "hl": "#b5523a",
        "mood": "HEAVY",
        "slab": "sharp",
        "weight": 800,
        "tilt": 0.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["nusrat fateh ali khan"],
        "exact": ["nusrat", "nfak"],
        "style": "nusrat",
        "label": "Nusrat Fateh Ali Khan",
        "hl": "#d4b45a",
        "mood": "SMOOTH",
        "slab": "none",
        "weight": 700,
        "tilt": 0.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["arijit singh"],
        "style": "arijit",
        "label": "Arijit Singh",
        "hl": "#9bb4c8",
        "mood": "SOFT",
        "slab": "pill",
        "weight": 700,
        "tilt": 0.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["a r rahman", "ar rahman"],
        "style": "rahman",
        "label": "A.R. Rahman",
        "hl": "#e8a03c",
        "mood": "BRIGHT",
        "slab": "sharp",
        "weight": 700,
        "tilt": 0.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["shreya ghoshal"],
        "style": "shreya",
        "label": "Shreya Ghoshal",
        "hl": "#f2ece4",
        "mood": "SOFT",
        "slab": "pill",
        "weight": 700,
        "tilt": 0.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["diljit dosanjh"],
        "style": "diljit",
        "label": "Diljit Dosanjh",
        "hl": "#f5c518",
        "mood": "BRIGHT",
        "slab": "sharp",
        "weight": 800,
        "tilt": 0.0,
        "upper": False,
        "font": "Bahnschrift",
    },
    {
        "keys": ["ado"],
        "style": "ado",
        "label": "Ado",
        "hl": "#ff2d4a",
        "mood": "NEON",
        "slab": "sharp",
        "weight": 800,
        "tilt": 0.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["yoasobi"],
        "style": "yoasobi",
        "label": "YOASOBI",
        "hl": "#5b8def",
        "mood": "BRIGHT",
        "slab": "pill",
        "weight": 800,
        "tilt": 0.0,
        "upper": True,
        "font": "Bahnschrift",
    },
    {
        "keys": ["kenshi yonezu", "yonezu"],
        "style": "yonezu",
        "label": "Kenshi Yonezu",
        "hl": "#f5e36b",
        "mood": "BRIGHT",
        "slab": "sharp",
        "weight": 800,
        "tilt": 0.0,
        "upper": False,
        "font": "Bahnschrift",
    },
    {
        "exact": ["eve"],
        "style": "eve",
        "label": "Eve",
        "hl": "#f4f4f4",
        "mood": "SMOOTH",
        "slab": "none",
        "weight": 700,
        "tilt": 0.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["fujii kaze"],
        "style": "fujii-kaze",
        "label": "Fujii Kaze",
        "hl": "#c45c3a",
        "mood": "SMOOTH",
        "slab": "sharp",
        "weight": 700,
        "tilt": 0.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["babymetal"],
        "style": "babymetal",
        "label": "BABYMETAL",
        "hl": "#c41e1e",
        "mood": "HEAVY",
        "slab": "sharp",
        "weight": 900,
        "tilt": 0.0,
        "upper": True,
        "font": "Impact",
    },
    {
        "keys": ["shakira"],
        "style": "shakira",
        "label": "Shakira",
        "hl": "#f0b429",
        "mood": "BRIGHT",
        "slab": "pill",
        "weight": 800,
        "tilt": 1.2,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["rauw alejandro"],
        "style": "rauw",
        "label": "Rauw Alejandro",
        "hl": "#b8ff3d",
        "mood": "NEON",
        "slab": "pill",
        "weight": 800,
        "tilt": -1.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["peso pluma"],
        "style": "peso-pluma",
        "label": "Peso Pluma",
        "hl": "#c4a06a",
        "mood": "SMOOTH",
        "slab": "sharp",
        "weight": 800,
        "tilt": 0.0,
        "upper": True,
        "font": "Bahnschrift",
    },
    {
        "keys": ["stromae"],
        "style": "stromae",
        "label": "Stromae",
        "hl": "#f5d000",
        "mood": "NEON",
        "slab": "sharp",
        "weight": 900,
        "tilt": 0.0,
        "upper": True,
        "font": "Bahnschrift",
    },
    {
        "keys": ["indila"],
        "style": "indila",
        "label": "Indila",
        "hl": "#3aa8b8",
        "mood": "SOFT",
        "slab": "pill",
        "weight": 700,
        "tilt": 0.6,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["pomme"],
        "style": "pomme",
        "label": "Pomme",
        "hl": "#d64545",
        "mood": "SOFT",
        "slab": "pill",
        "weight": 700,
        "tilt": 0.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["gims", "maitre gims"],
        "style": "gims",
        "label": "GIMS",
        "hl": "#d8f0ff",
        "mood": "NEON",
        "slab": "pill",
        "weight": 800,
        "tilt": 0.0,
        "upper": True,
        "font": "Segoe UI Variable Display",
    },
    # ---- New themes & TV Girl pitch-reactive theme ----
    {
        "keys": ["tv girl"],
        "style": "tv-girl",
        "label": "TV Girl",
        "hl": "#ff3d9a",
        "mood": "SMOOTH",
        "slab": "sharp",
        "weight": 800,
        "tilt": -1.0,
        "upper": False,
        "font": "Bahnschrift",
        "pitch": True,
    },
    {
        "keys": ["charli xcx"],
        "style": "charli",
        "label": "Charli xcx",
        "hl": "#8ace00",
        "mood": "NEON",
        "slab": "sharp",
        "weight": 700,
        "tilt": 0.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["nirvana"],
        "style": "nirvana",
        "label": "Nirvana",
        "hl": "#f5d000",
        "mood": "HEAVY",
        "slab": "sharp",
        "weight": 900,
        "tilt": -0.5,
        "upper": True,
        "font": "Georgia",
    },
    {
        "keys": ["d4vd"],
        "style": "d4vd",
        "label": "d4vd",
        "hl": "#c81d25",
        "mood": "SOFT",
        "slab": "none",
        "weight": 700,
        "tilt": 0.0,
        "upper": False,
        "font": "Georgia",
    },
    {
        "keys": ["mgmt"],
        "style": "mgmt",
        "label": "MGMT",
        "hl": "#38f2ff",
        "mood": "BRIGHT",
        "slab": "pill",
        "weight": 800,
        "tilt": 1.2,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["the smiths"],
        "exact": ["smiths"],
        "style": "smiths",
        "label": "The Smiths",
        "hl": "#8fb89e",
        "mood": "SMOOTH",
        "slab": "none",
        "weight": 700,
        "tilt": 0.0,
        "upper": False,
        "font": "Georgia",
    },
    {
        "keys": ["clairo"],
        "style": "clairo",
        "label": "Clairo",
        "hl": "#f4d6a0",
        "mood": "SOFT",
        "slab": "pill",
        "weight": 700,
        "tilt": 0.5,
        "upper": False,
        "font": "Georgia",
    },
    {
        "keys": ["beabadoobee"],
        "style": "beabadoobee",
        "label": "beabadoobee",
        "hl": "#ff88a8",
        "mood": "BRIGHT",
        "slab": "pill",
        "weight": 800,
        "tilt": -1.8,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["glass animals"],
        "style": "glass-animals",
        "label": "Glass Animals",
        "hl": "#ff38b8",
        "mood": "NEON",
        "slab": "sharp",
        "weight": 800,
        "tilt": 1.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["newjeans", "njz"],
        "style": "newjeans",
        "label": "NewJeans",
        "hl": "#7ec8ff",
        "mood": "BRIGHT",
        "slab": "pill",
        "weight": 800,
        "tilt": -1.0,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
    {
        "keys": ["fred again"],
        "style": "fred-again",
        "label": "Fred again..",
        "hl": "#4de8ff",
        "mood": "NEON",
        "slab": "sharp",
        "weight": 700,
        "tilt": 0.0,
        "upper": False,
        "font": "Consolas",
    },
    {
        "keys": ["mf doom", "madvillain", "viktor vaughn"],
        "style": "mf-doom",
        "label": "MF DOOM",
        "hl": "#46a85c",
        "mood": "HEAVY",
        "slab": "sharp",
        "weight": 900,
        "tilt": 0.0,
        "upper": True,
        "font": "Impact",
    },
    {
        "keys": ["paramore"],
        "style": "paramore",
        "label": "Paramore",
        "hl": "#ff6a1a",
        "mood": "HEAVY",
        "slab": "sharp",
        "weight": 900,
        "tilt": -1.6,
        "upper": True,
        "font": "Bahnschrift",
    },
    {
        "keys": ["21 savage"],
        "style": "21-savage",
        "label": "21 Savage",
        "hl": "#d91e2a",
        "mood": "HEAVY",
        "slab": "sharp",
        "weight": 900,
        "tilt": 0.0,
        "upper": True,
        "font": "Impact",
    },
    {
        "keys": ["hozier"],
        "style": "hozier",
        "label": "Hozier",
        "hl": "#c8a96e",
        "mood": "SOFT",
        "slab": "none",
        "weight": 700,
        "tilt": 0.0,
        "upper": False,
        "font": "Georgia",
    },
    {
        "keys": ["karan aujla"],
        "style": "karan-aujla",
        "label": "Karan Aujla",
        "hl": "#e6b84c",
        "mood": "NEON",
        "slab": "sharp",
        "weight": 900,
        "tilt": -0.8,
        "upper": True,
        "font": "Bahnschrift",
    },
    {
        "keys": ["ap dhillon"],
        "style": "ap-dhillon",
        "label": "AP Dhillon",
        "hl": "#ff3366",
        "mood": "NEON",
        "slab": "sharp",
        "weight": 800,
        "tilt": -1.0,
        "upper": False,
        "font": "Bahnschrift",
    },
    {
        "keys": ["steve lacy"],
        "style": "steve-lacy",
        "label": "Steve Lacy",
        "hl": "#ff5b3b",
        "mood": "SMOOTH",
        "slab": "pill",
        "weight": 800,
        "tilt": 1.2,
        "upper": False,
        "font": "Segoe UI Variable Display",
    },
]


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------

def _normalise(text: str) -> str:
    """Lowercase, strip accents, turn $ into s, drop punctuation to spaces."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.lower().replace("$", "s")
    text = re.sub(r"[^\w\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def primary_artist(artist: str) -> str:
    """First credited name: 'Travis Scott feat. Kendrick' → 'travis scott'."""
    norm = _normalise(artist)
    if not norm:
        return ""
    return _FEAT_SPLIT.split(norm, maxsplit=1)[0].strip()


def _tokens(norm: str) -> list[str]:
    return norm.split() if norm else []


def _phrase_in_tokens(phrase: str, tokens: list[str]) -> bool:
    parts = _tokens(_normalise(phrase))
    if not parts:
        return False
    n, m = len(tokens), len(parts)
    if m > n:
        return False
    if m == 1:
        return parts[0] in tokens
    for i in range(n - m + 1):
        if tokens[i:i + m] == parts:
            return True
    return False


def _matches(theme: dict, primary: str) -> bool:
    tokens = _tokens(primary)
    if not tokens:
        return False
    if primary in {_normalise(x) for x in theme.get("exact") or []}:
        return True
    return any(_phrase_in_tokens(k, tokens) for k in theme.get("keys") or [])


def _apply_era(theme: dict, album: str) -> dict:
    album_n = _normalise(album)
    if not album_n:
        return theme
    for needles, overlay in theme.get("eras") or []:
        if any(_normalise(n) and _normalise(n) in album_n for n in needles):
            merged = dict(theme)
            merged.update(overlay)
            return merged
    return theme


def get_artist_theme(artist: str, album: str = "") -> dict | None:
    """Return the theme dict for *artist* (and optional *album* era), or None."""
    primary = primary_artist(artist)
    for theme in _ARTIST_THEMES:
        if _matches(theme, primary):
            return _apply_era(theme, album)
    return None


def theme_by_style(style: str, album: str = "") -> dict | None:
    """The theme with this style id (what a manual pick stores), era applied for *album*."""
    for theme in _ARTIST_THEMES:
        if theme.get("style") == style:
            return _apply_era(theme, album)
    return None


def theme_options() -> list[dict]:
    """Every theme as {id, label, hl}, sorted by name, for the manual picker."""
    return sorted(({"id": t["style"], "label": t["label"], "hl": t["hl"]} for t in _ARTIST_THEMES),
                  key=lambda t: t["label"].lower())


def suggest_themes(mood: str, exclude: str = "", limit: int = 5) -> list[dict]:
    """Themes whose mood matches *mood*: starting points for an artist that has none of its own."""
    mood = (mood or "").upper()
    if not mood:
        return []
    picks = [t for t in _ARTIST_THEMES if t.get("mood") == mood and t["style"] != exclude]
    step = max(1, len(picks) // limit)          # spread across the list, not just its first entries
    return [{"id": t["style"], "label": t["label"], "hl": t["hl"]} for t in picks[::step][:limit]]


CUSTOM_PREFIX = "custom-"
_HEX = re.compile(r"#[0-9a-fA-F]{6}")
_MOODS = ("NEON", "HEAVY", "SMOOTH", "BRIGHT", "SOFT")


def clean_custom_theme(data: dict, fonts: list[str] | None = None) -> dict:
    """Validate a theme made in Settings and return it in registry shape.

    Empty font / slab / lyric / mood mean "keep whatever you normally use".
    Raises ValueError when there is no name or highlight colour.
    """
    if not isinstance(data, dict):
        raise ValueError("theme")
    label = " ".join(str(data.get("label") or "").split())[:40]
    if not label:
        raise ValueError("Give the theme a name")
    hl = str(data.get("hl") or "")
    if not _HEX.fullmatch(hl):
        raise ValueError("Pick a highlight colour")
    lyric = str(data.get("lyric") or "")
    font = str(data.get("font") or "")
    slab = str(data.get("slab") or "")
    mood = str(data.get("mood") or "").upper()
    try:
        weight = int(data.get("weight", 800))
        tilt = float(data.get("tilt", 0.0))
    except (TypeError, ValueError, OverflowError):
        raise ValueError("theme")
    return {
        "style": str(data.get("style") or ""),
        "label": label,
        "hl": hl.lower(),
        "lyric": lyric.lower() if _HEX.fullmatch(lyric) else "",
        "font": font if fonts is None or font in fonts else "",
        "slab": slab if slab in ("sharp", "pill", "none") else "",
        "weight": weight if weight in (700, 800, 900) else 800,
        "tilt": max(-4.0, min(4.0, tilt)) if tilt == tilt else 0.0,
        "upper": data.get("upper") is True,
        "mood": mood if mood in _MOODS else "",
    }


def theme_to_runtime(theme: dict) -> dict:
    """Convert a theme dict to the runtime keys the bridge / UI understand."""
    return {
        "artist_style": theme.get("style", ""),
        "artist_label": theme.get("label", ""),
        "artist_hl": theme.get("hl", ""),
        "artist_mood": theme.get("mood", ""),
        "artist_slab": theme.get("slab", ""),
        "artist_weight": theme.get("weight", 800),
        "artist_tilt": theme.get("tilt", 0.0),
        "artist_upper": theme.get("upper", False),
        "artist_font": theme.get("font", ""),
        "artist_lyric": theme.get("lyric", ""),
        "artist_pitch": bool(theme.get("pitch", False)),
    }


EMPTY_RUNTIME = {
    "artist_style": "",
    "artist_label": "",
    "artist_hl": "",
    "artist_mood": "",
    "artist_slab": "",
    "artist_weight": 800,
    "artist_tilt": 0.0,
    "artist_upper": False,
    "artist_font": "",
    "artist_lyric": "",
    "artist_pitch": False,
}


def list_themes() -> list[dict]:
    """Compact cards for onboarding / settings previews."""
    return [
        {"style": t["style"], "label": t["label"], "hl": t["hl"], "mood": t.get("mood", "")}
        for t in _ARTIST_THEMES
    ]
