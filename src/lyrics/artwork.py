"""High-resolution album art for the fullscreen views.

Windows hands apps a small thumbnail of the cover (often 300 px), which looks
soft when it fills a screen, and macOS players hand us none at all through
AppleScript. Apple's public iTunes Search API (free, no key) returns the same
cover at up to 1200 px. Only the song title and artist are sent; results are
cached on disk so each song is looked up once.
"""
import base64
import io
import json
import logging
import re
import threading
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Dict, Optional

log = logging.getLogger("Lyrify")
SEARCH = "https://itunes.apple.com/search?term={q}&entity=song&limit=25"


def _norm(s: str) -> str:
    s = re.sub(r"[\(\[].*?[\)\]]", "", s or "").casefold()
    return re.sub(r"[\W_]+", " ", s).strip()      # keeps non-Latin letters (Urdu, Japanese, ...)


def _clean_artist(s: str) -> str:
    return re.sub(r"\s*-\s*topic$", "", s or "", flags=re.I)      # YouTube's "Artist - Topic"


def _primary(artist: str) -> str:
    return _norm(re.split(r",|&|;|\bfeat\b|\bft\b", artist, flags=re.I)[0])


def _search_deezer(title: str, artist: str) -> str:
    """Fallback cover lookup via Deezer's public search API (no key required)."""
    want_t, want_a = _norm(title), _primary(artist)
    if not (want_t and want_a):
        return ""
    q = urllib.parse.quote(f"{title} {_primary(artist)}")
    req = urllib.request.Request(
        f"https://api.deezer.com/search?q={q}&limit=10",
        headers={"User-Agent": "Lyrify/1.0"},
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        data = json.loads(resp.read().decode("utf-8")).get("data", [])
    for item in data:
        a = _norm((item.get("artist") or {}).get("name", ""))
        t = _norm(item.get("title", ""))
        if not (a and t):
            continue
        if (want_a in a or a in want_a) and (want_t in t or t in want_t):
            alb = item.get("album") or {}
            return alb.get("cover_xl") or alb.get("cover_big") or ""
    return ""


def clean_thumbnail_bytes(raw: bytes) -> bytes:
    """Crop uniform grey/letterbox borders (such as Windows Spotify GSMTC frames) from a thumbnail."""
    try:
        from PIL import Image, ImageChops
        img = Image.open(io.BytesIO(raw)).convert("RGB")
        w, h = img.size
        if w < 40 or h < 40:
            return raw
        bg = img.getpixel((0, 0))
        # Only trim when the corner looks like a neutral/grey/dark frame (low saturation)
        if max(bg) - min(bg) > 28:
            return raw
        diff = ImageChops.difference(img, Image.new("RGB", (w, h), bg)).convert("L")
        # Threshold out compression noise (<= 16)
        mask = diff.point(lambda p: 255 if p > 16 else 0)
        bbox = mask.getbbox()
        if not bbox:
            return raw
        x0, y0, x1, y1 = bbox
        cw, ch = x1 - x0, y1 - y0
        # Ensure we actually found a meaningful inner cover (at least 45% of original dimensions)
        if cw < w * 0.45 or ch < h * 0.45:
            return raw
        # If there was a border (at least 4% on any side), crop it and square-crop if needed
        if x0 > w * 0.04 or y0 > h * 0.04 or (w - x1) > w * 0.04 or (h - y1) > h * 0.04:
            cropped = img.crop((x0, y0, x1, y1))
            if cw != ch:
                side = min(cw, ch)
                left = (cw - side) // 2
                # Keep top-aligned square if taller (Spotify puts text bar at the bottom)
                top = 0 if ch > cw else (ch - side) // 2
                cropped = cropped.crop((left, top, left + side, top + side))
            out = io.BytesIO()
            cropped.save(out, format="JPEG", quality=92)
            return out.getvalue()
        return raw
    except Exception:
        return raw


class ArtworkFinder:
    def __init__(self, cache_path: Optional[Path] = None):
        self.cache_path = cache_path
        self.cache: Dict[str, str] = {}
        if cache_path and cache_path.exists():
            try:
                self.cache = json.loads(cache_path.read_text(encoding="utf-8"))
            except Exception:
                self.cache = {}
        self._lock = threading.Lock()

    def lookup(self, title: str, artist: str, album: str = "") -> str:
        """URL of a large cover, or "" if none was found (also cached, so we don't keep asking)."""
        artist = _clean_artist(artist)
        # "v2" so that misses cached by the older, stricter matching are looked up again
        key = f"v2:{_norm(artist)} - {_norm(title)} - {_norm(album)}"
        if key in self.cache:
            return self.cache[key]
        url = ""
        try:
            q = urllib.parse.quote(f"{title} {_primary(artist)}")
            req = urllib.request.Request(SEARCH.format(q=q), headers={"User-Agent": "Lyrify/1.0"})
            with urllib.request.urlopen(req, timeout=6) as resp:
                results = json.loads(resp.read().decode("utf-8")).get("results", [])
            want_t, want_a, want_al = _norm(title), _primary(artist), _norm(album)
            best = 0
            for r in results:
                a, t = _norm(r.get("artistName", "")), _norm(r.get("trackName", ""))
                small = r.get("artworkUrl100", "")
                if not (small and a and t and want_a and want_t):
                    continue
                if not ((want_a in a or a in want_a) and (want_t in t or t in want_t)):
                    continue
                # prefer the album being played, then the exact title (not a remix or live take)
                score = 1 + 4 * (bool(want_al) and _norm(r.get("collectionName", "")) == want_al) + 2 * (t == want_t)
                if score > best:
                    best = score
                    url = re.sub(r"/\d+x\d+bb\.", "/1200x1200bb.", small)
            if not url:
                try:
                    url = _search_deezer(title, artist)
                except Exception:
                    pass
        except Exception as e:
            log.info("Artwork lookup failed for %s: %s", title, e.__class__.__name__)
            return ""            # not cached: try again next time (e.g. we were offline)
        with self._lock:
            self.cache[key] = url
            if self.cache_path:
                try:
                    self.cache_path.write_text(json.dumps(self.cache, indent=1), encoding="utf-8")
                except Exception:
                    pass
        return url

    @staticmethod
    def fetch_base64(url: str, max_size: int = 640) -> str:
        """Downloads a cover and returns it as a small base64 JPEG (for the palette and album background)."""
        if not url:
            return ""
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Lyrify/1.0"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                raw = resp.read()
            try:
                from PIL import Image
                with Image.open(io.BytesIO(raw)) as img:
                    img = img.convert("RGB")
                    img.thumbnail((max_size, max_size))
                    out = io.BytesIO()
                    img.save(out, format="JPEG", quality=85)
                raw = out.getvalue()
            except Exception:
                pass            # keep the original bytes if Pillow can't re-encode it
            return base64.b64encode(raw).decode("ascii")
        except Exception as e:
            log.info("Cover download failed: %s", e.__class__.__name__)
            return ""
