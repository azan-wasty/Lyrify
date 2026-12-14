"""Windows Global System Media Transport Controls (GSMTC) provider."""
import asyncio
import base64
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional
from src.media.base import BaseMediaProvider
from src.models.track import PlaybackStatus, TrackInfo

try:
    from winrt.windows.media.control import (
        GlobalSystemMediaTransportControlsSessionManager as SessionManager,
        GlobalSystemMediaTransportControlsSessionPlaybackStatus as GSMTCStatus,
    )
    from winrt.windows.storage.streams import DataReader
    HAS_WINSDK = True
except ImportError:
    try:
        from winsdk.windows.media.control import (
            GlobalSystemMediaTransportControlsSessionManager as SessionManager,
            GlobalSystemMediaTransportControlsSessionPlaybackStatus as GSMTCStatus,
        )
        from winsdk.windows.storage.streams import DataReader
        HAS_WINSDK = True
    except ImportError:
        HAS_WINSDK = False

log = logging.getLogger(__name__)


class GSMTCMediaProvider(BaseMediaProvider):
    """Tracks media playback from Spotify, Apple Music, and Windows media apps."""

    def __init__(self):
        self._manager = None
        self._last_track_id = ""
        self._last_position = 0.0
        self._last_update_time = time.time()
        self._last_status = PlaybackStatus.STOPPED
        self._cached_thumbnail_b64 = ""
        self._last_raw = None            # the last timeline report we saw, to tell new reports from repeats
        self._seek = None                # (position we jumped from, where to, when) until the player agrees
        self._thumb_tries = 0
        self._thumb_retry_at = 0.0
        self._on_track_change: Optional[Callable[[TrackInfo], None]] = None

    BROWSERS = ("chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "arc")
    MAX_REPORT_AGE = 6 * 3600     # how old a player's position report may be and still be advanced

    # set by the coordinator from settings
    preferred_player: str = "auto"
    ignore_browsers: bool = False

    @classmethod
    def is_browser(cls, app_id: str) -> bool:
        a = (app_id or "").lower()
        return any(b in a for b in cls.BROWSERS)

    def _sessions(self, manager) -> list:
        try:
            sessions = manager.get_sessions()
            return [sessions.get_at(i) for i in range(sessions.size)] if sessions else []
        except Exception:
            return []

    def _pick_session(self, manager):
        """The session to follow: your chosen app if it is open, else Windows' current one."""
        sessions = self._sessions(manager)
        pref = (self.preferred_player or "auto").lower()
        if pref != "auto":
            for sess in sessions:
                if pref in (sess.source_app_user_model_id or "").lower():
                    return sess
        current = manager.get_current_session()
        candidates = ([current] if current else []) + [x for x in sessions if x is not current]
        for sess in candidates:
            if self.ignore_browsers and self.is_browser(sess.source_app_user_model_id):
                continue
            return sess
        return None

    async def control(self, command: str) -> bool:
        """Play/pause, next or previous on the app we're following (through Windows' media controls)."""
        session = getattr(self, "_session", None)
        if not session:
            return False
        calls = {"play_pause": session.try_toggle_play_pause_async,
                 "next": session.try_skip_next_async,
                 "previous": session.try_skip_previous_async}
        fn = calls.get(command)
        if not fn:
            return False
        try:
            return bool(await asyncio.wait_for(fn(), timeout=2.0))
        except Exception:
            return False

    async def seek(self, position_sec: float) -> bool:
        """Jump to a point in the song through Windows' media controls.

        Not every player implements this (Spotify and most browsers do); when the session
        refuses, the UI keeps following the player instead of pretending it moved.
        """
        session = getattr(self, "_session", None)
        if not session:
            return False
        try:
            pos = max(0.0, float(position_sec))
        except (TypeError, ValueError):
            return False
        # Windows wants the position as a count of 100 ns ticks (an Int64), not a timedelta:
        # handing it a timedelta raises, and the jump silently never happens.
        ticks = int(round(pos * 10_000_000))
        try:
            ok = bool(await asyncio.wait_for(
                session.try_change_playback_position_async(ticks), timeout=2.0))
        except Exception as e:
            log.warning("Seek to %.1fs failed: %s: %s", pos, e.__class__.__name__, e)
            return False
        if not ok:
            log.info("The player refused to seek to %.1fs", pos)
            return False
        now = time.time()
        played = now - self._last_update_time if self._last_status == PlaybackStatus.PLAYING else 0.0
        from_pos = self._last_position + played
        self._seek = (from_pos, pos, now)
        # Move our own clock at once, so the next poll already reports the new position.
        self._last_position = pos
        self._last_update_time = now
        self._last_raw = None
        return True

    async def list_players(self) -> list:
        """App ids that currently have a media session (for the settings window)."""
        manager = await self._ensure_manager()
        if not manager:
            return []
        seen = []
        for sess in self._sessions(manager):
            app = sess.source_app_user_model_id or ""
            if app and app not in seen:
                seen.append(app)
        return seen

    def set_on_track_change(self, callback: Callable[[TrackInfo], None]) -> None:
        self._on_track_change = callback

    async def _ensure_manager(self):
        if not HAS_WINSDK:
            return None
        if self._manager is None:
            try:
                self._manager = await asyncio.wait_for(SessionManager.request_async(), timeout=2.0)
            except Exception:
                self._manager = None
        return self._manager

    async def _read_thumbnail_base64(self, thumbnail_ref) -> str:
        """Reads stream from thumbnail reference and returns base64 data URI."""
        if not thumbnail_ref:
            return ""
        try:
            stream = await asyncio.wait_for(thumbnail_ref.open_read_async(), timeout=1.5)
            size = stream.size
            if size == 0 or size > 5_000_000:
                return ""
            reader = DataReader(stream.get_input_stream_at(0))
            await asyncio.wait_for(reader.load_async(size), timeout=1.5)
            buffer = bytearray(size)
            reader.read_bytes(buffer)
            from src.lyrics.artwork import clean_thumbnail_bytes
            cleaned = clean_thumbnail_bytes(bytes(buffer))
            b64_str = base64.b64encode(cleaned).decode("ascii")
            return f"data:image/jpeg;base64,{b64_str}"
        except Exception:
            return ""

    async def get_current_track(self) -> Optional[TrackInfo]:
        if not HAS_WINSDK:
            return None

        manager = await self._ensure_manager()
        if not manager:
            return None

        try:
            session = self._pick_session(manager)
            self._session = session

            if not session:
                self._last_status = PlaybackStatus.STOPPED
                return None

            # Get media metadata
            props = await asyncio.wait_for(session.try_get_media_properties_async(), timeout=1.5)
            if not props or not props.title:
                return None

            title = props.title.strip()
            artist = props.artist.strip() if props.artist else "Unknown Artist"
            album = props.album_title.strip() if props.album_title else ""
            app_id = session.source_app_user_model_id or "Media Player"

            # Parse playback state
            playback_info = session.get_playback_info()
            if playback_info:
                gsm_status = playback_info.playback_status
                if gsm_status == GSMTCStatus.PLAYING:
                    status = PlaybackStatus.PLAYING
                elif gsm_status == GSMTCStatus.PAUSED:
                    status = PlaybackStatus.PAUSED
                else:
                    status = PlaybackStatus.STOPPED
            else:
                status = PlaybackStatus.STOPPED

            # Timeline properties
            timeline = session.get_timeline_properties()
            reported_pos = 0.0
            duration = 0.0
            stamp = None
            if timeline:
                if timeline.position:
                    reported_pos = timeline.position.total_seconds()
                if timeline.end_time:
                    duration = timeline.end_time.total_seconds()
                try:
                    stamp = timeline.last_updated_time
                except Exception:
                    stamp = None

            # Is there a usable timeline at all? Some players (and browsers before a song has
            # loaded) report nothing: position 0, length 0. Then we keep our own clock.
            has_timeline = duration > 0 or reported_pos > 0
            # Players only *tell* Windows the position now and then (Spotify every few seconds,
            # browsers such as YouTube Music only when a song starts or is seeked). A repeat of
            # the same report carries no new information about where the song is.
            raw_report = (round(reported_pos, 3), round(duration, 3), str(stamp))
            fresh_report = raw_report != self._last_raw
            self._last_raw = raw_report

            # Windows stamps each report, so advance it by how old it is.
            if status == PlaybackStatus.PLAYING and has_timeline and stamp is not None:
                try:
                    if stamp.tzinfo is None:
                        stamp = stamp.replace(tzinfo=timezone.utc)
                    age = (datetime.now(timezone.utc) - stamp).total_seconds()
                    if age >= 0:
                        reported_pos += min(age, self.MAX_REPORT_AGE)
                except Exception:
                    pass
            if duration > 0:
                reported_pos = min(reported_pos, duration)

            now = time.time()
            track_id = f"{artist} - {title}"

            # A seek we asked for is pending until the player's own report agrees with it.
            # Reports that were already in flight when we jumped still describe the old spot.
            if self._seek is not None:
                from_pos, target, asked_at = self._seek
                if abs(reported_pos - target) <= 1.5:
                    self._seek = None
                elif now - asked_at > 3.0:
                    self._seek = None                      # never moved: follow the player again
                    if has_timeline:
                        self._last_position = reported_pos
                        self._last_update_time = now

            # Check if track changed
            if track_id != self._last_track_id:
                self._last_track_id = track_id
                self._last_position = reported_pos
                self._last_update_time = now
                self._last_status = status
                self._seek = None
                # Fetch new thumbnail (browsers often publish the art a moment after the title)
                self._cached_thumbnail_b64 = await self._read_thumbnail_base64(props.thumbnail)
                self._thumb_tries = 1
                self._thumb_retry_at = now + 2.5

                track = TrackInfo(
                    title=title,
                    artist=artist,
                    album=album,
                    duration=duration,
                    position=reported_pos,
                    status=status,
                    app_name=app_id,
                    thumbnail_base64=self._cached_thumbnail_b64
                )
                if self._on_track_change:
                    self._on_track_change(track)
                return track

            # Re-anchor only on a *new* report that disagrees with our clock (seek, buffering).
            # A repeated, stale report must never drag the position back.
            predicted = self._last_position + (now - self._last_update_time if self._last_status == PlaybackStatus.PLAYING else 0)
            stale_after_seek = (
                self._seek is not None and abs(reported_pos - self._seek[0]) < 2.5
            )
            if fresh_report and has_timeline and not stale_after_seek:
                if abs(reported_pos - predicted) > 0.35 or status != self._last_status:
                    self._last_position = reported_pos
                    self._last_update_time = now
                    self._last_status = status
            elif status != self._last_status:
                self._last_position = predicted        # nothing new reported: carry on from our own clock
                self._last_update_time = now
                self._last_status = status

            # The cover may arrive after the title: keep trying for a few seconds
            if (not self._cached_thumbnail_b64 and props.thumbnail
                    and self._thumb_tries < 8 and now >= self._thumb_retry_at):
                self._thumb_tries += 1
                self._thumb_retry_at = now + 2.5
                self._cached_thumbnail_b64 = await self._read_thumbnail_base64(props.thumbnail)

            # Extrapolate smooth position if playing
            if status == PlaybackStatus.PLAYING:
                extrapolated = self._last_position + (now - self._last_update_time)
                if duration > 0:
                    extrapolated = min(extrapolated, duration)
            else:
                extrapolated = self._last_position

            return TrackInfo(
                title=title,
                artist=artist,
                album=album,
                duration=duration,
                position=round(extrapolated, 3),
                status=status,
                app_name=app_id,
                thumbnail_base64=self._cached_thumbnail_b64
            )
        except Exception:
            # Reset manager on COM / RPC disconnection so next poll reconnects cleanly
            self._manager = None
            return None