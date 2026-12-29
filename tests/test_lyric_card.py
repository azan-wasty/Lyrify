"""Tests for shareable lyric card PNG export."""
from PIL import Image

from src.core.app import AppCoordinator
from src.core.lyric_card import render_lyric_card, sanitize_card_filename
from src.models.lyrics import LyricLine, LyricWord, LyricsDocument
from src.models.settings import AppSettings, DisplayStyle
from src.models.track import PlaybackStatus, TrackInfo


def test_render_lyric_card_outputs_square_png(tmp_path):
    img = render_lyric_card(
        line_text="Every star is falling for you",
        title="Neon Tide",
        artist="Low Harbor",
        highlight_color="#ff2d6f",
        lyric_color="#ffffff",
        slab_shape="pill",
        style_label="Line",
        active_word_index=2,
        subline="subline preview",
    )
    assert isinstance(img, Image.Image)
    assert img.size == (1080, 1080)
    out = tmp_path / "card.png"
    img.save(str(out), format="PNG")
    assert out.exists() and out.stat().st_size > 1000


def test_coordinator_exports_lyric_card_in_active_style(tmp_path):
    c = AppCoordinator(settings=AppSettings(mock_mode=True, display_style=DisplayStyle.POP))
    c.current_track = TrackInfo(title="Neon Tide", artist="Low Harbor", status=PlaybackStatus.PLAYING, duration=120, position=2)
    c.current_doc = LyricsDocument(
        track_title="Neon Tide",
        artist="Low Harbor",
        lines=[LyricLine("Wait for the light", 0.0, 5.0, [LyricWord("Wait", 0.0, 1.0), LyricWord("for", 1.0, 2.0)])],
        is_synced=True,
    )
    dest = tmp_path / "neon.png"
    res = c.export_lyric_card(dest_path=str(dest))
    assert res["ok"] is True and dest.exists()
    assert sanitize_card_filename("Artist?", "Title*") == "Lyrify - Artist_ - Title_.png"
