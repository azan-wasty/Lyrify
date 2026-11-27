"""Tests for artist-specific lyric themes."""
from src.core.artist_theme import EMPTY_RUNTIME, get_artist_theme, theme_to_runtime


def test_arctic_monkeys_theme():
    theme = get_artist_theme("Arctic Monkeys")
    assert theme is not None
    assert theme["style"] == "arctic-monkeys"
    assert theme["upper"] is True
    rt = theme_to_runtime(theme)
    assert rt["artist_style"] == "arctic-monkeys"
    assert rt["artist_hl"] == "#e8e8e8"


def test_nbhd_aliases():
    for name in ("The Neighbourhood", "The Neighborhood", "NBHD", "the neighbourhood feat. someone"):
        theme = get_artist_theme(name)
        assert theme is not None, f"Expected match for {name}"
        assert theme["style"] == "nbhd"
        assert theme["hl"] == "#cc1a1a"


def test_famous_artists_present():
    for artist in ("Frank Ocean", "Billie Eilish", "The Weeknd", "Tame Impala", "Daft Punk", "Kendrick Lamar", "Radiohead", "Taylor Swift"):
        assert get_artist_theme(artist) is not None


def test_unknown_artist_returns_none():
    assert get_artist_theme("Completely Unknown Indie Band 12345") is None
    assert EMPTY_RUNTIME["artist_style"] == ""


# --- how the coordinator applies a theme -------------------------------------------------

def _coordinator(artist_themes=True):
    from src.core.app import AppCoordinator
    from src.models.settings import AppSettings
    return AppCoordinator(settings=AppSettings(mock_mode=True, artist_themes=artist_themes))


def _track(artist):
    from src.models.track import PlaybackStatus, TrackInfo
    return TrackInfo(title="Song", artist=artist, status=PlaybackStatus.PLAYING, duration=200, position=1)


def test_artist_theme_and_mood_are_applied_to_the_runtime_state():
    c = _coordinator()
    c._start_mood(_track("Arctic Monkeys"))
    assert c.runtime["artist_style"] == "arctic-monkeys"
    assert c.runtime["artist_hl"] == "#e8e8e8"
    assert c.runtime["mood"] == "HEAVY" and c.runtime["mood_source"] == "artist"


def test_artist_mood_is_not_replaced_by_the_automatic_guess():
    import time
    c = _coordinator()
    c._start_mood(_track("The Weeknd"))
    c.current_track = _track("The Weeknd")
    c._mood_started = time.time() - 60          # long past the point where auto-mood would settle
    c._mood_tick(c.current_track)
    assert c.runtime["mood"] == "NEON" and c.runtime["mood_source"] == "artist"


def test_your_own_song_mood_beats_the_artists():
    c = _coordinator()
    c._apply_artist_theme(_track("Arctic Monkeys"), override="SOFT")
    assert c.runtime["artist_style"] == "arctic-monkeys"     # the look still applies
    assert c.runtime["mood_source"] != "artist"              # but the mood isn't the artist's


def test_artist_themes_can_be_switched_off():
    c = _coordinator(artist_themes=False)
    c._start_mood(_track("Arctic Monkeys"))
    assert c.runtime["artist_style"] == ""
    assert c.runtime["mood_source"] != "artist"


def test_switching_artist_themes_off_mid_song_clears_look_and_mood():
    c = _coordinator()
    t = _track("Frank Ocean")
    c._start_mood(t)
    assert c.runtime["artist_style"] == "frank-ocean" and c.runtime["mood"] == "SOFT"
    c.settings.artist_themes = False
    c._apply_artist_theme(t)
    assert c.runtime["artist_style"] == "" and c.runtime["mood"] == "" and c.runtime["mood_source"] == ""


def test_every_theme_has_css_effects():
    """Each artist's data-artist hook must have rules in style.css, or the theme is only a colour."""
    import pathlib
    from src.core.artist_theme import _ARTIST_THEMES
    css = (pathlib.Path(__file__).parent.parent / "src" / "ui" / "style.css").read_text(encoding="utf8")
    missing = [t["style"] for _keys, t in _ARTIST_THEMES if f'body[data-artist="{t["style"]}"]' not in css]
    assert not missing, f"no CSS for: {missing}"


def test_beat_variable_is_consumed_by_the_stylesheet():
    """app.js publishes --beat on every beat; without a rule reading it, beats are invisible."""
    import pathlib
    css = (pathlib.Path(__file__).parent.parent / "src" / "ui" / "style.css").read_text(encoding="utf8")
    assert "var(--beat" in css and "body.drop" in css