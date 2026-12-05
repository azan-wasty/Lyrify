"""macOS media provider: reads Spotify and Apple Music through AppleScript.

macOS has no public equivalent of Windows' GSMTC, so Lyrify asks each player
directly. One `osascript` call per probe returns the active player's metadata;
the position is extrapolated between probes so the lyrics stay smooth, and the
probe itself is rate-limited because starting a helper process is not free.

The first probe makes macOS ask "Lyrify wants to control Spotify" (or Music).
Nothing is read from disk and nothing leaves the machine.
"""
import asyncio
import base64
import io
import logging
import os
import subprocess
import tempfile
import threading
import time
import urllib.request
from dataclasses import replace
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from src.media.base import BaseMediaProvider
from src.models.track import PlaybackStatus, TrackInfo

log = logging.getLogger("Lyrify")

SEP = "\x1f"              # ASCII unit separator: safe inside song titles
PROBE_INTERVAL = 0.4      # seconds between probes; positions extrapolate in between
FIRST_PROBE_TIMEOUT = 20  # the Automation permission dialog blocks until the user answers
PROBE_TIMEOUT = 2.0


def _run_osascript(script: str, timeout: float = PROBE_TIMEOUT) -> Tuple[bool, str]:
    """Runs a script; (ok, stdout). A missing player or denied permission is (False, "")."""
    try:
        res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=timeout)
        return res.returncode == 0, (res.stdout or "").strip()
    except subprocess.TimeoutExpired:
        return False, ""
    except Exception:
        return False, ""


def _player_block(app: str) -> str:
    """AppleScript for one player, appending to `out` only while it's still empty."""
    duration = "((duration of t) / 1000.0)" if app == "Spotify" else "(duration of t)"
    artwork = "set artUrl to (artwork url of t)" if app == "Spotify" else 'set artUrl to ""'
    return f'''
if out is "" and application "{app}" is running then
    tell application "{app}"
        try
            set st to (player state as string)
            if st is "playing" or st is "paused" then
                set t to current track
                set artUrl to ""
                try
                    {artwork}
                end try
                set out to "{app}" & us & st & us & (name of t) & us & (artist of t) & us & (album of t) & us & {duration} & us & (player position) & us & artUrl
            end if
        end try
    end tell
end if
'''


def probe_script(order: List[str]) -> str:
    """One script that asks the players in `order` and returns the first one playing."""
    return ('set us to (ASCII character 31)\nset out to ""\n'
            + "".join(_player_block(app) for app in order)
            + '\nreturn out\n')


def parse_probe(raw: str) -> Optional[Dict[str, object]]:
    """Splits the probe's output into a plain dict (None when nothing is playing)."""
    if not raw:
        return None
    parts = raw.split(SEP)
    if len(parts) < 7:
        return None
    app, state, title, artist, album, duration, position = parts[:7]
    art_url = parts[7] if len(parts) > 7 else ""
    title = title.strip()
    if not title:
        return None
    try:
        duration_s = float(duration.replace(",", "."))
    except ValueError:
        duration_s = 0.0
    try:
        position_s = float(position.replace(",", "."))
    except ValueError:
        position_s = 0.0
    return {
        "app": app.strip(),
        "status": PlaybackStatus.PLAYING if state.strip().lower() == "playing" else PlaybackStatus.PAUSED,
        "title": title,
        "artist": artist.strip() or "Unknown Artist",
        "album": album.strip(),
        "duration": max(0.0, duration_s),
        "position": max(0.0, position_s),
        "art_url": art_url.strip(),
    }


def _encode_cover(raw: bytes, max_size: int = 640) -> str:
    """Base64 JPEG, small enough to hand to the page on every snapshot."""
    try:
        from PIL import Image
        with Image.open(io.BytesIO(raw)) as img:
            img = img.convert("RGB")
            img.thumbnail((max_size, max_size))
            out = io.BytesIO()
            img.save(out, format="JPEG", quality=85)
        raw = out.getvalue()
    except Exception:
        pass                    # keep the original bytes if Pillow can't re-encode it
    return base64.b64encode(raw).decode("ascii")


class MacOSMediaProvider(BaseMediaProvider):
    """Tracks playback from Spotify and Apple Music on macOS."""

    preferred_player: str = "auto"
    ignore_browsers: bool = False      # no browser capture on macOS; kept for the shared interface

    def __init__(self):
        self.allow_remote_artwork = True
        self._on_track_change: Optional[Callable[[TrackInfo], None]] = None
        self._lock = threading.Lock()
        self._last: Optional[TrackInfo] = None       # as reported by the last probe
        self._reported_at = 0.0
        self._probed_at = 0.0
        self._active_app = ""
        self._first_probe = True
        self._warned = False
        self._art: Dict[str, str] = {}
        self._art_pending: set = set()
        self._art_path = Path(tempfile.gettempdir()) / f"lyrify-music-art-{os.getpid()}.jpg"

    def set_on_track_change(self, callback: Callable[[TrackInfo], None]) -> None:
        self._on_track_change = callback

    # ------------------------------------------------------------------ players
    def _order(self) -> List[str]:
        """Spotify first, unless Settings says otherwise."""
        apps = ["Spotify", "Music"]
        pref = (self.preferred_player or "auto").strip().lower()
        if pref not in ("", "auto"):
            for i, app in enumerate(apps):
                if pref == app.lower() or pref in app.lower() or app.lower() in pref:
                    return [app] + [a for a in apps if a != app]
        return apps

    async def list_players(self) -> list:
        script = ('set out to ""\n'
                  'if application "Spotify" is running then set out to out & "Spotify" & linefeed\n'
                  'if application "Music" is running then set out to out & "Music" & linefeed\n'
                  'return out\n')
        ok, out = await asyncio.to_thread(_run_osascript, script)
        return [line.strip() for line in out.splitlines() if line.strip()] if ok else []

    async def control(self, command: str) -> bool:
        as_cmd = {"play_pause": "playpause", "next": "next track", "previous": "previous track"}.get(command)
        if not as_cmd:
            return False
        app = self._active_app
        if not app:
            players = await self.list_players()
            app = players[0] if players else ""
        if not app:
            return False
        ok, _ = await asyncio.to_thread(_run_osascript, f'tell application "{app}" to {as_cmd}')
        return ok

    async def seek(self, position_sec: float) -> bool:
        """Jump to a point in the song (Spotify and Music both accept player position)."""
        app = self._active_app
        if not app:
            players = await self.list_players()
            app = players[0] if players else ""
        if not app:
            return False
        try:
            pos = max(0.0, float(position_sec))
        except (TypeError, ValueError):
            return False
        ok, _ = await asyncio.to_thread(
            _run_osascript, f'tell application "{app}" to set player position to {pos:.3f}')
        if ok:
            self._reported_at = time.monotonic()
            with self._lock:
                if self._last is not None:
                    self._last = replace(self._last, position=pos)
        return ok

    # ------------------------------------------------------------------ polling
    async def get_current_track(self) -> Optional[TrackInfo]:
        now = time.monotonic()
        if self._last is None or now - self._probed_at >= PROBE_INTERVAL:
            timeout = FIRST_PROBE_TIMEOUT if self._first_probe else PROBE_TIMEOUT
            ok, raw = await asyncio.to_thread(_run_osascript, probe_script(self._order()), timeout)
            self._first_probe = False
            self._probed_at = time.monotonic()
            if ok:
                self._apply(raw)
            elif not self._warned:
                self._warned = True
                log.info("Spotify/Music didn't answer AppleScript; check Automation permissions "
                         "in System Settings › Privacy & Security")

        track = self._last
        if track is None:
            return None
        position = track.position
        if track.status == PlaybackStatus.PLAYING:
            position += time.monotonic() - self._reported_at
        if track.duration > 0:
            position = min(position, track.duration)
        with self._lock:
            art = self._art.get(track.track_id, "")
        return replace(track, position=round(max(0.0, position), 3), thumbnail_base64=art)

    def _apply(self, raw: str) -> None:
        info = parse_probe(raw)
        if info is None:
            self._last = None
            self._active_app = ""
            return
        track = TrackInfo(
            title=info["title"], artist=info["artist"], album=info["album"],
            duration=info["duration"], position=info["position"],
            status=info["status"], app_name=info["app"],
        )
        previous = self._last
        self._last = track
        self._reported_at = time.monotonic()
        self._active_app = track.app_name
        if previous is None or previous.track_id != track.track_id or previous.app_name != track.app_name:
            self._fetch_art_async(track, str(info["art_url"]))
            if self._on_track_change:
                try:
                    self._on_track_change(track)
                except Exception:
                    log.exception("Track-change callback failed")

    # ------------------------------------------------------------------ artwork
    def _fetch_art_async(self, track: TrackInfo, art_url: str) -> None:
        if track.app_name == "Spotify" and not getattr(self, "allow_remote_artwork", True):
            return
        with self._lock:
            if track.track_id in self._art or track.track_id in self._art_pending:
                return
            self._art_pending.add(track.track_id)
        threading.Thread(target=self._load_art, args=(track.track_id, track.app_name, art_url),
                         daemon=True, name="artwork").start()

    def _load_art(self, track_id: str, app: str, art_url: str) -> None:
        data = ""
        try:
            if app == "Spotify" and art_url and self.allow_remote_artwork:
                data = self._download(art_url)
            elif app == "Music":
                data = self._music_art()
        except Exception:
            log.debug("Artwork fetch failed", exc_info=True)
        with self._lock:
            self._art[track_id] = data
            self._art_pending.discard(track_id)
            while len(self._art) > 20:            # only recent covers are worth keeping
                self._art.pop(next(iter(self._art)))

    @staticmethod
    def _download(url: str) -> str:
        req = urllib.request.Request(url, headers={"User-Agent": "Lyrify"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            return _encode_cover(resp.read())

    def _music_art(self) -> str:
        """Music exposes cover art as data, so write it to a temp file and read it back."""
        path = self._art_path.as_posix()
        script = f'''
if application "Music" is not running then return ""
tell application "Music"
    try
        if (count of artworks of current track) is 0 then return ""
        set d to (raw data of artwork 1 of current track)
    on error
        return ""
    end try
end tell
set f to open for access (POSIX file "{path}") with write permission
set eof f to 0
write d to f
close access f
return "{path}"
'''
        ok, out = _run_osascript(script, timeout=10.0)
        if not ok or not out or not os.path.exists(out):
            return ""
        try:
            with open(out, "rb") as fp:
                return _encode_cover(fp.read())
        finally:
            try:
                os.unlink(out)
            except OSError:
                pass
