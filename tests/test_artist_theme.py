"""Tests for artist-specific lyric themes."""
from src.core.artist_theme import (
    EMPTY_RUNTIME,
    get_artist_theme,
    primary_artist,
    theme_to_runtime,
)


def test_arctic_monkeys_theme():
    theme = get_artist_theme("Arctic Monkeys")
    assert theme is not None
    assert theme["style"] == "arctic-monkeys"
    assert theme["upper"] is True
    rt = theme_to_runtime(theme)
    assert rt["artist_style"] == "arctic-monkeys"
    assert rt["artist_hl"] == "#e8e8e8"
    assert rt["artist_label"] == "Arctic Monkeys"


def test_nbhd_aliases():
    for name in ("The Neighbourhood", "The Neighborhood", "NBHD", "the neighbourhood feat. someone"):
        theme = get_artist_theme(name)
        assert theme is not None, f"Expected match for {name}"
        assert theme["style"] == "nbhd"
        assert theme["hl"] == "#cc1a1a"


def test_tyler_comma_in_the_name():
    assert get_artist_theme("Tyler, the Creator")["style"] == "tyler"
    assert get_artist_theme("Golf Wang")["style"] == "tyler"


def test_famous_artists_present():
    for artist in (
        "Frank Ocean", "Billie Eilish", "The Weeknd", "Tame Impala", "Daft Punk",
        "Kendrick Lamar", "Radiohead", "Taylor Swift", "Travis Scott", "Joji",
        "Cigarettes After Sex", "Deftones", "Kanye West", "Ye", "Lorde",
        "Gorillaz", "A$AP Rocky", "ASAP Rocky", "Rosalía", "Rosalia", "The 1975",
        "Chase Atlantic", "Olivia Rodrigo", "Sabrina Carpenter", "Chappell Roan",
        "The Strokes", "Phoebe Bridgers", "Laufey", "Mac DeMarco", "Childish Gambino",
        "Donald Glover", "Playboi Carti", "Linkin Park", "System of a Down", "SOAD",
        "Pink Floyd", "David Bowie", "Bowie", "Michael Jackson",
        "Atif Aslam", "Talha Anjum", "Young Stunners", "Hasan Raheem", "Ali Sethi",
        "Abdul Hannan", "Bayaan", "Nusrat Fateh Ali Khan", "NFAK", "Nusrat",
        "Arijit Singh", "A.R. Rahman", "AR Rahman", "Shreya Ghoshal", "Diljit Dosanjh",
        "Ado", "YOASOBI", "Kenshi Yonezu", "Eve", "Fujii Kaze", "BABYMETAL",
        "Shakira", "Rauw Alejandro", "Peso Pluma", "Stromae", "Indila", "Pomme",
        "GIMS", "Maître GIMS",
        "TV Girl", "Charli xcx", "Nirvana", "d4vd", "MGMT", "The Smiths", "Smiths",
        "Clairo", "beabadoobee", "Glass Animals", "NewJeans", "NJZ", "Fred again..",
        "MF DOOM", "Madvillain", "Paramore", "21 Savage", "Hozier", "Karan Aujla",
        "AP Dhillon", "Steve Lacy",
    ):
        assert get_artist_theme(artist) is not None, artist


def test_tv_girl_theme_enables_pitch_mode_and_css():
    import pathlib
    theme = get_artist_theme("TV Girl")
    assert theme is not None and theme["style"] == "tv-girl"
    rt = theme_to_runtime(theme)
    assert rt["artist_pitch"] is True
    assert EMPTY_RUNTIME["artist_pitch"] is False
    css = (pathlib.Path(__file__).parent.parent / "src" / "ui" / "style.css").read_text(encoding="utf8")
    assert 'body[data-artist="tv-girl"]' in css
    assert "--tv-color" in css and "--pitch" in css


def test_new_artist_themes_avoid_false_positives():
    for non_match in ("Charlie Puth", "Savage Garden", "Smithson", "Freddie Mercury", "21 Pilots", "TV On The Radio"):
        assert get_artist_theme(non_match) is None, non_match


def test_unknown_artist_returns_none():
    assert get_artist_theme("Completely Unknown Indie Band 12345") is None
    assert EMPTY_RUNTIME["artist_style"] == ""


def test_primary_artist_splits_features_not_commas():
    assert primary_artist("Travis Scott feat. Kendrick Lamar") == "travis scott"
    assert primary_artist("Tyler, the Creator") == "tyler the creator"
    assert primary_artist("A$AP Rocky") == "asap rocky"


def test_featured_artist_does_not_steal_the_theme():
    assert get_artist_theme("Drake feat. Travis Scott") is None
    assert get_artist_theme("Travis Scott feat. Drake")["style"] == "travis"


def test_no_false_positive_short_aliases():
    assert get_artist_theme("Westside Gunn") is None
    assert get_artist_theme("Kanye")["style"] == "ye"
    assert get_artist_theme("Ye")["style"] == "ye"
    assert get_artist_theme("Kayne Tribute Band") is None
    assert get_artist_theme("Casablanca") is None
    assert get_artist_theme("CAS")["style"] == "cas"
    assert get_artist_theme("ASAP Ferg") is None
    assert get_artist_theme("Travis") is None
    assert get_artist_theme("Rocky") is None
    assert get_artist_theme("1975 Orchestra Tribute") is None
    assert get_artist_theme("The 1975")["style"] == "the-1975"
    assert get_artist_theme("1975")["style"] == "the-1975"
    assert get_artist_theme("George Harrison") is None
    assert get_artist_theme("sza")["style"] == "sza"
    assert get_artist_theme("iszak") is None
    assert get_artist_theme("Chase") is None
    assert get_artist_theme("Atlantic") is None
    assert get_artist_theme("Chase Atlantic")["style"] == "chase-atlantic"
    assert get_artist_theme("Olivia") is None
    assert get_artist_theme("Sabrina") is None
    assert get_artist_theme("Mac") is None
    assert get_artist_theme("Park") is None
    assert get_artist_theme("Michael") is None
    assert get_artist_theme("Jackson 5") is None
    assert get_artist_theme("Floyd") is None
    assert get_artist_theme("Carti")["style"] == "carti"
    assert get_artist_theme("Play Carti Tribute") is None
    assert get_artist_theme("SOAD")["style"] == "soad"
    assert get_artist_theme("soaked") is None
    assert get_artist_theme("Ali") is None
    assert get_artist_theme("Atif") is None
    assert get_artist_theme("YS") is None
    assert get_artist_theme("tornado") is None
    assert get_artist_theme("Ado")["style"] == "ado"
    assert get_artist_theme("Steve") is None
    assert get_artist_theme("Eve")["style"] == "eve"
    assert get_artist_theme("Rahman") is None
    assert get_artist_theme("A.R. Rahman")["style"] == "rahman"


def test_album_eras():
    assert get_artist_theme("Taylor Swift")["hl"] == "#b48acd"
    assert get_artist_theme("Taylor Swift", "Midnights")["hl"] == "#7aa0c8"
    assert get_artist_theme("Taylor Swift", "reputation")["upper"] is True
    assert get_artist_theme("Ye", "DONDA")["hl"] == "#f4f0e8"
    assert get_artist_theme("Kanye West", "Yeezus")["hl"] == "#c41e3a"
    assert get_artist_theme("Lorde", "Solar Power")["hl"] == "#8a9a4a"
    assert get_artist_theme("Lorde", "Melodrama")["hl"] == "#e11d74"


# --- how the coordinator applies a theme -------------------------------------------------

def _coordinator(artist_themes=True):
    from src.core.app import AppCoordinator
    from src.models.settings import AppSettings
    return AppCoordinator(settings=AppSettings(mock_mode=True, artist_themes=artist_themes))


def _track(artist, album=""):
    from src.models.track import PlaybackStatus, TrackInfo
    return TrackInfo(title="Song", artist=artist, album=album, status=PlaybackStatus.PLAYING, duration=200, position=1)


def test_artist_theme_and_mood_are_applied_to_the_runtime_state():
    c = _coordinator()
    c._start_mood(_track("Arctic Monkeys"))
    assert c.runtime["artist_style"] == "arctic-monkeys"
    assert c.runtime["artist_hl"] == "#e8e8e8"
    assert c.runtime["artist_label"] == "Arctic Monkeys"
    assert c.runtime["mood"] == "HEAVY" and c.runtime["mood_source"] == "artist"


def test_album_era_reaches_runtime():
    c = _coordinator()
    c._apply_artist_theme(_track("Taylor Swift", "Midnights"))
    assert c.runtime["artist_style"] == "taylor"
    assert c.runtime["artist_hl"] == "#7aa0c8"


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
    missing = [t["style"] for t in _ARTIST_THEMES if f'body[data-artist="{t["style"]}"]' not in css]
    assert not missing, f"no CSS for: {missing}"


def test_priority_one_motions_are_distinct():
    import pathlib
    css = (pathlib.Path(__file__).parent.parent / "src" / "ui" / "style.css").read_text(encoding="utf8")
    for name in ("art-haze", "art-dissolve", "art-breathe", "art-bloom", "art-dropout",
                 "art-cut", "art-offset", "art-flash", "art-snap", "art-outline", "art-slick"):
        assert name in css, name


def test_priority_three_motions_are_distinct():
    import pathlib
    css = (pathlib.Path(__file__).parent.parent / "src" / "ui" / "style.css").read_text(encoding="utf8")
    for name in ("art-hold", "art-acid", "art-lofi", "art-dusk", "art-grain", "art-qawwali",
                 "art-veil", "art-vclip", "art-stamp", "art-double", "art-sway", "art-block"):
        assert name in css, name
    assert 'body[data-artist="ali-sethi"]' in css
    assert 'body[data-artist="rahman"]' in css
    assert 'body[data-artist="eve"]' in css
    assert 'body[data-artist="peso-pluma"]' in css
    assert "var(--beat, 0) * .08" in css
    assert "var(--beat, 0) * .4em) #fff" in css or "var(--beat, 0) * .4em)" in css


def test_priority_two_motions_are_distinct():
    import pathlib
    css = (pathlib.Path(__file__).parent.parent / "src" / "ui" / "style.css").read_text(encoding="utf8")
    for name in ("art-scribble", "art-skip", "art-glitter", "art-lift", "art-rise",
                 "art-vhs", "art-blink", "art-stretch", "art-spray", "art-crush"):
        assert name in css, name
    assert "letter-spacing: -.07em" in css
    assert "0 3px 0 0 #e23d3d" in css
    assert "linear-gradient(125deg, #f07a28" in css
    assert 'body[data-artist="mj"]' in css and "var(--beat" in css


def test_list_themes_covers_every_registered_look():
    from src.core.artist_theme import _ARTIST_THEMES, list_themes
    cards = list_themes()
    assert len(cards) == len(_ARTIST_THEMES)
    assert {c["style"] for c in cards} == {t["style"] for t in _ARTIST_THEMES}
    assert all(c["label"] and c["hl"].startswith("#") for c in cards)


def test_beat_variable_is_consumed_by_the_stylesheet():
    """app.js publishes --beat on every beat; without a rule reading it, beats are invisible."""
    import pathlib
    css = (pathlib.Path(__file__).parent.parent / "src" / "ui" / "style.css").read_text(encoding="utf8")
    assert "var(--beat" in css and "body.drop" in css
