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
