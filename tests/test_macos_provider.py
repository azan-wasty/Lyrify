"""macOS media provider: AppleScript parsing, player order, position extrapolation.

Nothing here calls osascript: `_run_osascript` is replaced, so these run on any OS.
"""
import asyncio
import base64
import io

import pytest

from src.media import macos_provider as mp
from src.models.track import PlaybackStatus, TrackInfo

SEP = mp.SEP


def probe(app="Spotify", state="playing", title="Neon Tide", artist="Low Harbor", album="Night Shift",
          duration="215.5", position="12.25", art=""):
    return SEP.join([app, state, title, artist, album, duration, position, art])


# ---------------------------------------------------------------- parse_probe
def test_parse_probe_reads_every_field():
    info = mp.parse_probe(probe(art="https://example.test/cover.jpg"))
    assert info == {
        "app": "Spotify", "status": PlaybackStatus.PLAYING, "title": "Neon Tide", "artist": "Low Harbor",
        "album": "Night Shift", "duration": 215.5, "position": 12.25, "art_url": "https://example.test/cover.jpg",
    }


def test_parse_probe_paused_and_missing_art():
    raw = SEP.join(["Music", "paused", "Slow Burn", "Dune Club", "", "180", "3"])   # no art field at all
    info = mp.parse_probe(raw)
    assert info["status"] == PlaybackStatus.PAUSED
    assert info["art_url"] == ""
    assert info["album"] == ""


@pytest.mark.parametrize("raw", ["", "Spotify" + SEP + "playing", probe(title="   ")])
def test_parse_probe_nothing_playing(raw):
    assert mp.parse_probe(raw) is None


def test_parse_probe_accepts_comma_decimals_and_bad_numbers():
    # AppleScript prints "215,5" on some locales
    info = mp.parse_probe(probe(duration="215,5", position="1,5"))
    assert info["duration"] == 215.5 and info["position"] == 1.5
    info = mp.parse_probe(probe(duration="missing value", position="oops"))
    assert info["duration"] == 0.0 and info["position"] == 0.0


def test_parse_probe_blank_artist_gets_placeholder():
    assert mp.parse_probe(probe(artist=""))["artist"] == "Unknown Artist"


def test_parse_probe_title_may_contain_punctuation():
    # the separator is ASCII 31, so commas, pipes and quotes in titles are safe
    info = mp.parse_probe(probe(title='Hello, "World" | Part 2'))
    assert info["title"] == 'Hello, "World" | Part 2'


def test_spotify_artwork_fetch_respects_online_lookup_preference(monkeypatch):
    provider = mp.MacOSMediaProvider()
    provider.allow_remote_artwork = False
    monkeypatch.setattr(provider, "_load_art", lambda *args: pytest.fail("remote artwork fetch was started"))

    provider._fetch_art_async(TrackInfo("Title", "Artist", app_name="Spotify"), "https://example.test/cover.jpg")
    assert not provider._art_pending


# ---------------------------------------------------------------- scripts / order
def test_probe_script_asks_players_in_order():
    script = mp.probe_script(["Music", "Spotify"])
    assert script.index('application "Music"') < script.index('application "Spotify"')
    assert "ASCII character 31" in script
    assert script.rstrip().endswith("return out")


def test_spotify_duration_is_converted_from_milliseconds():
    assert "/ 1000.0" in mp._player_block("Spotify")
    assert "/ 1000.0" not in mp._player_block("Music")


@pytest.mark.parametrize("pref,expected", [
    ("auto", ["Spotify", "Music"]), ("", ["Spotify", "Music"]), ("Spotify", ["Spotify", "Music"]),
    ("music", ["Music", "Spotify"]), ("Apple Music", ["Music", "Spotify"]), ("chrome", ["Spotify", "Music"]),
])
def test_player_preference_order(pref, expected):
    p = mp.MacOSMediaProvider()
    p.preferred_player = pref
    assert p._order() == expected


# ---------------------------------------------------------------- polling
class FakeOsascript:
    def __init__(self, *outputs):
        self.outputs = list(outputs)
        self.calls = []

    def __call__(self, script, timeout=mp.PROBE_TIMEOUT):
        self.calls.append((script, timeout))
        out = self.outputs.pop(0) if len(self.outputs) > 1 else self.outputs[0]
        return (out is not None), (out or "")


def make_provider(monkeypatch, *outputs):
    fake = FakeOsascript(*outputs)
    monkeypatch.setattr(mp, "_run_osascript", fake)
    p = mp.MacOSMediaProvider()
    return p, fake


def test_get_current_track_reports_the_playing_song(monkeypatch):
    p, _ = make_provider(monkeypatch, probe())
    track = asyncio.run(p.get_current_track())
    assert (track.title, track.artist, track.app_name) == ("Neon Tide", "Low Harbor", "Spotify")
    assert track.status == PlaybackStatus.PLAYING
    assert track.duration == 215.5


def test_nothing_playing_returns_none(monkeypatch):
    p, _ = make_provider(monkeypatch, "")
    assert asyncio.run(p.get_current_track()) is None


def test_position_moves_between_probes_only_while_playing(monkeypatch):
    clock = {"t": 1000.0}
    monkeypatch.setattr(mp.time, "monotonic", lambda: clock["t"])
    p, fake = make_provider(monkeypatch, probe(position="10"))
    first = asyncio.run(p.get_current_track())
    clock["t"] += 0.2                    # inside PROBE_INTERVAL: no new osascript run
    second = asyncio.run(p.get_current_track())
    assert len(fake.calls) == 1
    assert first.position == 10.0 and second.position == pytest.approx(10.2, abs=1e-3)

    p2, _ = make_provider(monkeypatch, probe(state="paused", position="10"))
    asyncio.run(p2.get_current_track())
    clock["t"] += 0.2
    assert asyncio.run(p2.get_current_track()).position == 10.0


def test_position_never_passes_the_end_of_the_song(monkeypatch):
    clock = {"t": 50.0}
    monkeypatch.setattr(mp.time, "monotonic", lambda: clock["t"])
    p, _ = make_provider(monkeypatch, probe(duration="100", position="99.9"))
    asyncio.run(p.get_current_track())
    clock["t"] += 0.3
    assert asyncio.run(p.get_current_track()).position == 100.0


def test_track_change_callback_fires_once_per_song(monkeypatch):
    clock = {"t": 0.0}
    monkeypatch.setattr(mp.time, "monotonic", lambda: clock["t"])
    p, _ = make_provider(monkeypatch, probe(title="A"), probe(title="A", position="1"), probe(title="B"))
    seen = []
    p.set_on_track_change(lambda t: seen.append(t.title))
    for _ in range(3):
        asyncio.run(p.get_current_track())
        clock["t"] += 1.0                # past PROBE_INTERVAL so the next call probes again
    assert seen == ["A", "B"]


def test_first_probe_waits_for_the_permission_dialog(monkeypatch):
    p, fake = make_provider(monkeypatch, probe())
    asyncio.run(p.get_current_track())
    assert fake.calls[0][1] == mp.FIRST_PROBE_TIMEOUT
    p._probed_at = 0.0
    asyncio.run(p.get_current_track())
    assert fake.calls[1][1] == mp.PROBE_TIMEOUT


def test_denied_permission_is_survivable(monkeypatch):
    p, _ = make_provider(monkeypatch, None)          # osascript failed: (False, "")
    assert asyncio.run(p.get_current_track()) is None
    assert p._warned is True


# ---------------------------------------------------------------- controls
@pytest.mark.parametrize("command,verb", [("play_pause", "playpause"), ("next", "next track"),
                                          ("previous", "previous track")])
def test_controls_talk_to_the_active_player(monkeypatch, command, verb):
    p, fake = make_provider(monkeypatch, probe(app="Music"))
    asyncio.run(p.get_current_track())
    assert asyncio.run(p.control(command)) is True
    assert fake.calls[-1][0] == f'tell application "Music" to {verb}'


def test_unknown_control_is_rejected(monkeypatch):
    p, fake = make_provider(monkeypatch, "")
    assert asyncio.run(p.control("shuffle")) is False
    assert fake.calls == []


# ---------------------------------------------------------------- artwork
def test_encode_cover_shrinks_to_a_jpeg():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (1600, 1600), (30, 200, 90)).save(buf, format="PNG")
    out = base64.b64decode(mp._encode_cover(buf.getvalue(), max_size=320))
    with Image.open(io.BytesIO(out)) as img:
        assert img.format == "JPEG" and max(img.size) <= 320


def test_encode_cover_keeps_bytes_it_cannot_decode():
    assert base64.b64decode(mp._encode_cover(b"not an image")) == b"not an image"
