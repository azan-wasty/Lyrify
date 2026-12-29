"""Turn tap-to-sync results into word-timed (enhanced) LRC, export files, or publish to LRCLIB.

The sync window sends every line with its words. Words the user tapped carry
`tapped: true` and an exact `start_time`; untapped words keep the estimate they
already had. We clean the result up (taps must move forward in time) and write
standard enhanced LRC, so the normal parser and cache handle it from then on.
"""
import hashlib
import json
import re
import urllib.error
import urllib.request
from typing import Dict, List, Optional

from src.version import APP_VERSION

LRCLIB_CHALLENGE_URL = "https://lrclib.net/api/request-challenge"
LRCLIB_PUBLISH_URL = "https://lrclib.net/api/publish"
PUBLISH_USER_AGENT = f"Lyrify/{APP_VERSION} (https://github.com/azan-wasty/Lyrify)"


def _ts(t: float) -> str:
    t = max(0.0, t)
    m, s = divmod(t, 60)
    return f"{int(m):02d}:{s:05.2f}"


def build_enhanced_lrc(lines: List[Dict]) -> str:
    out = []
    last = 0.0
    for line in lines:
        words = [w for w in line.get("words", []) if str(w.get("text", "")).strip()]
        if not words:
            continue
        times = []
        for w in words:
            t = float(w.get("start_time", 0.0))
            # keep strictly increasing; a late/duplicate tap can't jump backwards
            t = max(t, last + 0.02) if times or out else max(t, 0.0)
            times.append(t)
            last = t
        line_start = min(float(line.get("start_time", times[0])), times[0])
        parts = [f"[{_ts(line_start)}]"]
        parts += [f"<{_ts(t)}> {str(w['text']).strip()}" for w, t in zip(words, times)]
        out.append(" ".join(parts))
    return "\n".join(out) + "\n"


def build_lrc_with_headers(
    lines: List[Dict],
    title: str = "",
    artist: str = "",
    album: str = "",
    duration: float = 0.0,
) -> str:
    """Build portable enhanced LRC with standard metadata headers."""
    headers = []
    if title:
        headers.append(f"[ti:{title.strip()}]")
    if artist:
        headers.append(f"[ar:{artist.strip()}]")
    if album:
        headers.append(f"[al:{album.strip()}]")
    if duration and duration > 0:
        m, s = divmod(int(round(duration)), 60)
        headers.append(f"[length:{m:02d}:{s:02d}]")
    headers.append("[by:Lyrify]")
    body = build_enhanced_lrc(lines)
    return ("\n".join(headers) + "\n\n" + body) if headers else body


def build_plain_lyrics(lines: List[Dict]) -> str:
    """Extract plain text lines from tap-sync line dicts."""
    out = []
    for line in lines:
        text = str(line.get("text", "")).strip()
        if not text:
            words = [str(w.get("text", "")).strip() for w in line.get("words", [])]
            text = " ".join(w for w in words if w)
        if text:
            out.append(text)
    return "\n".join(out)


def sanitize_lrc_filename(artist: str, title: str) -> str:
    """Return a filesystem-safe '<artist> - <title>.lrc' filename."""
    raw = f"{artist.strip()} - {title.strip()}" if artist.strip() else (title.strip() or "lyrics")
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", raw).strip(" .")
    return (safe[:120] or "lyrics") + ".lrc"


def tapped_count(lines: List[Dict]) -> int:
    return sum(1 for line in lines for w in line.get("words", []) if w.get("tapped"))


def solve_lrclib_challenge(prefix: str, target_hex: str, max_iterations: int = 50_000_000) -> Optional[str]:
    """Solve LRCLIB's SHA-256 proof-of-work challenge, returning the nonce string or None."""
    target = bytes.fromhex(target_hex)
    prefix_bytes = prefix.encode("utf-8")
    for nonce in range(max_iterations):
        digest = hashlib.sha256(prefix_bytes + str(nonce).encode("ascii")).digest()
        if digest < target:
            return str(nonce)
    return None


def publish_to_lrclib(
    title: str,
    artist: str,
    album: str,
    duration: float,
    plain_lyrics: str,
    synced_lyrics: str,
    timeout: float = 10.0,
) -> Dict:
    """Submit user-tapped lyrics to LRCLIB using its challenge/publish API (opt-in only)."""
    if not title or not artist:
        return {"ok": False, "error": "Missing track title or artist."}
    if not synced_lyrics.strip():
        return {"ok": False, "error": "No synchronized lyrics to publish."}
    if duration <= 0:
        return {"ok": False, "error": "Track duration is required by LRCLIB."}

    try:
        req = urllib.request.Request(
            LRCLIB_CHALLENGE_URL,
            data=b"",
            method="POST",
            headers={"User-Agent": PUBLISH_USER_AGENT},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            challenge = json.loads(resp.read().decode("utf-8"))
        prefix = str(challenge.get("prefix") or "")
        target = str(challenge.get("target") or "")
        if not prefix or not target:
            return {"ok": False, "error": "Invalid challenge from LRCLIB."}

        nonce = solve_lrclib_challenge(prefix, target)
        if nonce is None:
            return {"ok": False, "error": "Could not complete LRCLIB verification challenge."}

        payload = json.dumps({
            "trackName": title,
            "artistName": artist,
            "albumName": album or title,
            "duration": int(round(duration)),
            "plainLyrics": plain_lyrics or "",
            "syncedLyrics": synced_lyrics,
        }).encode("utf-8")

        pub_req = urllib.request.Request(
            LRCLIB_PUBLISH_URL,
            data=payload,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "User-Agent": PUBLISH_USER_AGENT,
                "X-Publish-Token": f"{prefix}:{nonce}",
            },
        )
        with urllib.request.urlopen(pub_req, timeout=timeout) as resp:
            status = getattr(resp, "status", 201)
            if 200 <= status < 300:
                return {"ok": True, "status": status}
            return {"ok": False, "error": f"LRCLIB returned HTTP {status}."}
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", errors="ignore").strip()[:200]
        except Exception:
            detail = ""
        return {"ok": False, "error": f"LRCLIB HTTP {exc.code}" + (f": {detail}" if detail else "")}
    except Exception as exc:
        return {"ok": False, "error": str(exc) or exc.__class__.__name__}

