"""Position and duration handling for players that rarely refresh their timeline.

Browsers (YouTube Music in Chrome / Edge) tell Windows the position once, when a song starts
or is seeked, and then stay quiet. Spotify refreshes every few seconds. The provider has to
keep the clock running itself for the quiet players.
"""
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from src.media import gsmtc_provider as gsmtc
from src.models.track import PlaybackStatus


class _Clock:
    def __init__(self):
        self.t = 1_700_000_000.0

    def time(self):
        return self.t


class _FakeDatetime:
    clock = None

    @classmethod
    def now(cls, tz=None):
        return datetime.fromtimestamp(cls.clock.t, tz)


class _Status:
    PLAYING, PAUSED = "PLAYING", "PAUSED"


class _Session:
    source_app_user_model_id = "chrome.exe"

    def __init__(self, clock, title="Song", artist="Artist"):
        self.clock = clock
        self.props = SimpleNamespace(title=title, artist=artist, album_title="", thumbnail=None)
        self.status = _Status.PLAYING
        self.timeline = SimpleNamespace(position=timedelta(0), end_time=timedelta(0), last_updated_time=None)
        self.accepts_seek = True
        self.seeked = None

    def report(self, position, duration):
        """What the player tells Windows (and when)."""
        self.timeline = SimpleNamespace(
            position=timedelta(seconds=position), end_time=timedelta(seconds=duration),
            last_updated_time=datetime.fromtimestamp(self.clock.t, timezone.utc))

    async def try_get_media_properties_async(self):
        return self.props

    def get_playback_info(self):
        return SimpleNamespace(playback_status=self.status)

    def get_timeline_properties(self):
        return self.timeline

    async def try_change_playback_position_async(self, position):
        self.seeked = position / 10_000_000   # Windows takes 100 ns ticks
        return self.accepts_seek


class _Manager:
    def __init__(self, session):
        self.session = session

    def get_sessions(self):
        return SimpleNamespace(size=1, get_at=lambda i: self.session)

    def get_current_session(self):
        return self.session


def _provider(monkeypatch, clock, session):
    _FakeDatetime.clock = clock
    monkeypatch.setattr(gsmtc, "HAS_WINSDK", True)
    monkeypatch.setattr(gsmtc, "GSMTCStatus", _Status, raising=False)
    monkeypatch.setattr(gsmtc, "time", clock)
    monkeypatch.setattr(gsmtc, "datetime", _FakeDatetime)
    p = gsmtc.GSMTCMediaProvider()
    p._manager = _Manager(session)
    p._last_update_time = clock.time()
    return p


def _play(provider, clock, seconds, step=0.25):
    """Poll like the app does (every 0.25 s) and return [(real elapsed, reported position)]."""
    out = []
    loop = asyncio.new_event_loop()
    try:
        end = clock.t + seconds
        start = clock.t
        while clock.t < end:
            track = loop.run_until_complete(provider.get_current_track())
            out.append((clock.t - start, track))
            clock.t += step
    finally:
        loop.close()
    return out


def test_quiet_browser_player_keeps_counting_past_a_minute(monkeypatch):
    clock = _Clock()
    s = _Session(clock)
    s.report(position=5.0, duration=210.0)           # reported once, never refreshed
    p = _provider(monkeypatch, clock, s)
    run = _play(p, clock, 150)

    positions = [t.position for _, t in run]
    # still tracking real time two minutes in (started at 5 s)
    elapsed, last = run[-1]
    assert abs(last.position - (5.0 + elapsed)) < 1.0
    # and never jumping backwards by more than a hair
    assert all(b >= a - 0.5 for a, b in zip(positions, positions[1:]))


def test_player_without_timeline_runs_on_its_own_clock(monkeypatch):
    clock = _Clock()
    s = _Session(clock)                               # never reports a timeline: pos 0, duration 0
    p = _provider(monkeypatch, clock, s)
    run = _play(p, clock, 40)
    elapsed, last = run[-1]
    assert last.duration == 0
    assert abs(last.position - elapsed) < 1.5         # not stuck at 0


def test_spotify_style_player_still_correct(monkeypatch):
    clock = _Clock()
    s = _Session(clock)
    p = _provider(monkeypatch, clock, s)
    loop = asyncio.new_event_loop()
    s.report(position=30.0, duration=200.0)
    elapsed_total = 0.0
    for i in range(80):                               # 20 s, refreshed every 4 s like Spotify
        if i % 16 == 0:
            s.report(position=30.0 + elapsed_total, duration=200.0)
        track = loop.run_until_complete(p.get_current_track())
        clock.t += 0.25
        elapsed_total += 0.25
    loop.close()
    assert abs(track.position - (30.0 + elapsed_total - 0.25)) < 1.0


def test_paused_player_holds_its_position(monkeypatch):
    clock = _Clock()
    s = _Session(clock)
    s.report(position=60.0, duration=200.0)
    p = _provider(monkeypatch, clock, s)
    _play(p, clock, 5)
    s.status = _Status.PAUSED
    s.report(position=65.0, duration=200.0)
    run = _play(p, clock, 20)
    assert all(abs(t.position - 65.0) < 0.5 for _, t in run[4:])
    assert run[-1][1].status == PlaybackStatus.PAUSED


def test_duration_arriving_late_is_picked_up(monkeypatch):
    """Browsers often publish the title before the timeline, so duration starts at 0."""
    clock = _Clock()
    s = _Session(clock)
    p = _provider(monkeypatch, clock, s)
    first = _play(p, clock, 1)[0][1]
    assert first.duration == 0
    s.report(position=1.0, duration=187.0)
    later = _play(p, clock, 1)[-1][1]
    assert later.duration == 187.0


def test_seek_jumps_and_ignores_a_report_from_before_the_jump(monkeypatch):
    """Clicking the now-bar must move the lyrics, not snap back on the next poll."""
    clock = _Clock()
    s = _Session(clock)
    s.report(position=10.0, duration=200.0)
    p = _provider(monkeypatch, clock, s)
    _play(p, clock, 2)                                    # settles around 12 s
    loop = asyncio.new_event_loop()
    try:
        assert loop.run_until_complete(p.seek(120.0)) is True
        assert s.seeked == 120.0
        # the player had a report in flight describing the old position
        s.report(position=12.5, duration=200.0)
        track = loop.run_until_complete(p.get_current_track())
        assert abs(track.position - 120.0) < 1.0
        # then it agrees with the seek and we follow it again
        s.report(position=121.0, duration=200.0)
        track = loop.run_until_complete(p.get_current_track())
        assert abs(track.position - 121.0) < 1.0
    finally:
        loop.close()


def test_seek_returns_false_when_the_player_refuses(monkeypatch):
    clock = _Clock()
    s = _Session(clock)
    s.accepts_seek = False
    s.report(position=10.0, duration=200.0)
    p = _provider(monkeypatch, clock, s)
    _play(p, clock, 1)
    loop = asyncio.new_event_loop()
    try:
        assert loop.run_until_complete(p.seek(120.0)) is False
        track = loop.run_until_complete(p.get_current_track())
        assert track.position < 20.0                    # still the real position
    finally:
        loop.close()