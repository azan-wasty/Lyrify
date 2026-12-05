"""Themes made in Settings, and per-artist rules set by name."""
import pytest

from src.core.app import AppCoordinator
from src.core.config import ConfigStore
from src.models.settings import AppSettings
from src.models.track import PlaybackStatus, TrackInfo


def _coordinator(tmp_path, artist="Kendrick Lamar"):
    c = AppCoordinator(settings=AppSettings(artist_themes=True), config=ConfigStore(tmp_path))
    c.current_track = TrackInfo(title="Song", artist=artist, status=PlaybackStatus.PLAYING,
                                duration=200, position=1)
    c._apply_artist_theme(c.current_track)
    return c


def _theme(**kw):
    return {"label": "Night", "hl": "#112233", "lyric": "#abcdef", "mood": "SOFT", **kw}


def test_custom_theme_applies_updates_and_survives_a_restart(tmp_path):
    c = _coordinator(tmp_path)
    style = c.save_custom_theme(_theme())["saved_theme"]
    c.set_artist_rule("Kendrick Lamar", style)
    assert c.runtime["artist_style"] == style
    assert c.runtime["artist_lyric"] == "#abcdef" and c.runtime["mood"] == "SOFT"
    c.save_custom_theme(_theme(style=style, hl="#445566", mood=""))
    assert c.runtime["artist_hl"] == "#445566"
    assert c.runtime["mood_source"] != "artist"
    again = _coordinator(tmp_path)
    assert again.runtime["artist_style"] == style


def test_deleting_a_theme_returns_its_artists_to_automatic(tmp_path):
    c = _coordinator(tmp_path)
    style = c.save_custom_theme(_theme())["saved_theme"]
    c.set_artist_theme(style)
    meta = c.delete_custom_theme(style)["meta"]
    assert meta["custom_themes"] == [] and meta["artist_rules"] == []
    assert c.runtime["artist_style"] == "kendrick"


def test_rule_turns_off_an_artist_who_is_not_playing(tmp_path):
    c = _coordinator(tmp_path, artist="Someone Else")
    meta = c.set_artist_rule("Kendrick Lamar", "none")["meta"]
    assert meta["artist_rules"] == [{"artist": "kendrick lamar", "style": "none"}]
    c.current_track.artist = "Kendrick Lamar feat. SZA"
    c._apply_artist_theme(c.current_track)
    assert c.runtime["artist_style"] == ""


@pytest.mark.parametrize("bad", [_theme(label="  "), _theme(hl="red"), _theme(style="custom-gone"), None])
def test_bad_themes_are_rejected(tmp_path, bad):
    with pytest.raises(ValueError):
        _coordinator(tmp_path).save_custom_theme(bad)


def test_blank_artist_is_rejected_and_bridge_reports_it(tmp_path):
    c = _coordinator(tmp_path)
    assert "error" in c.bridge.set_artist_rule("  ", "none")
    assert "error" in c.bridge.save_custom_theme(_theme(label=""))


def test_broken_saved_theme_is_skipped(tmp_path):
    (tmp_path / "custom_themes.json").write_text('{"custom-a": 3, "custom-b": {"label": "Ok", "hl": "#000000"}}')
    assert list(ConfigStore(tmp_path).custom_themes) == ["custom-b"]
