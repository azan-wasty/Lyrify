"""Picking an artist's look by hand, and what happens for artists without one."""
import asyncio

import pytest

from src.core.app import AppCoordinator
from src.core.artist_theme import suggest_themes, theme_by_style, theme_options
from src.core.config import ConfigStore
from src.models.settings import AppSettings
from src.models.track import PlaybackStatus, TrackInfo


def _coordinator(tmp_path, artist="Nobody In The List", album=""):
    c = AppCoordinator(settings=AppSettings(artist_themes=True), config=ConfigStore(tmp_path))
    c.current_track = TrackInfo(title="Song", artist=artist, album=album, status=PlaybackStatus.PLAYING,
                                duration=200, position=1)
    return c


def test_every_option_resolves_and_is_sorted():
    opts = theme_options()
    assert len(opts) >= 40
    assert [o["label"].lower() for o in opts] == sorted(o["label"].lower() for o in opts)
    assert all(theme_by_style(o["id"]) for o in opts)


def test_suggestions_share_the_mood_and_skip_the_excluded_one():
    out = suggest_themes("HEAVY", exclude="kendrick", limit=4)
    assert 1 <= len(out) <= 4
    assert all(theme_by_style(o["id"])["mood"] == "HEAVY" for o in out)
    assert "kendrick" not in {o["id"] for o in out}
    assert suggest_themes("") == []


def test_unlisted_artist_has_no_look_until_you_pick_one(tmp_path):
    c = _coordinator(tmp_path)
    c._apply_artist_theme(c.current_track)
    assert c.runtime["artist_style"] == ""
    c.set_artist_theme("kendrick")
    assert c.runtime["artist_style"] == "kendrick"
    assert c.config.get_artist_theme("Nobody In The List") == "kendrick"
    c.set_artist_theme("")                                   # back to automatic
    assert c.runtime["artist_style"] == ""


def test_pick_survives_a_restart(tmp_path):
    c = _coordinator(tmp_path)
    c.set_artist_theme("lana")
    again = _coordinator(tmp_path)
    again._apply_artist_theme(again.current_track)
    assert again.runtime["artist_style"] == "lana"


def test_none_turns_a_listed_artists_look_off(tmp_path):
    c = _coordinator(tmp_path, artist="Kendrick Lamar")
    c._apply_artist_theme(c.current_track)
    assert c.runtime["artist_style"] == "kendrick"
    c.set_artist_theme("none")
    assert c.runtime["artist_style"] == ""


def test_pick_applies_even_with_automatic_themes_off(tmp_path):
    c = _coordinator(tmp_path)
    c.settings.artist_themes = False
    c.set_artist_theme("weeknd")
    assert c.runtime["artist_style"] == "weeknd"


def test_unknown_style_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        _coordinator(tmp_path).set_artist_theme("not-a-theme")


def test_settings_payload_offers_the_picker(tmp_path):
    c = _coordinator(tmp_path)
    c.runtime["mood"] = "SOFT"
    meta = c.settings_payload()["meta"]
    assert meta["artist_theme"] == "" and meta["artist_theme_auto"] == ""
    assert meta["artist_theme_suggestions"]
    c.set_artist_theme("lana")
    meta = c.settings_payload()["meta"]
    assert meta["artist_theme"] == "lana" and meta["artist_theme_suggestions"] == []
