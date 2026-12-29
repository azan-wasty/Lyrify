"""Tests for local romanization and optional cached translation."""
import json
from src.core.bridge import UIBridge
from src.core.romanize import TranslationService, detect_script, needs_romanization, romanize_line
from src.models.lyrics import LyricLine, LyricWord, LyricsDocument
from src.models.settings import AppSettings
from src.models.theme import PaletteTheme
from src.models.track import PlaybackStatus, TrackInfo


def test_detect_script_covers_target_languages():
    assert detect_script("사랑해") == "ko"
    assert detect_script("こんにちは") == "ja"
    assert detect_script("नमस्ते दुनिया") == "hi"
    assert detect_script("دل کی بات ہے") == "ur"
    assert detect_script("Привет мир") == "ru"
    assert detect_script("Hello world") == "latin"
    assert detect_script("") == ""


def test_romanize_korean_japanese_hindi_urdu_and_latin():
    assert romanize_line("Hello world") == ""
    assert not needs_romanization("Hello world")

    ko = romanize_line("사랑해")
    assert ko == "saranghae"

    ja = romanize_line("こんにちは")
    assert "konnichiha" == ja
    assert romanize_line("キャット") == "kyatto"

    hi = romanize_line("नमस्ते")
    assert "nam" in hi and "te" in hi

    ur = romanize_line("دل")
    assert ur == "dl" or "d" in ur and "l" in ur
    assert needs_romanization("دل کی بات")

    ru = romanize_line("Привет")
    assert ru == "Privet"


def test_bridge_attaches_romanization_and_translation_when_enabled():
    b = UIBridge()
    track = TrackInfo(title="S", artist="A", status=PlaybackStatus.PLAYING, duration=120, position=1)
    line = LyricLine(text="사랑해", start_time=0.0, end_time=3.0, words=[LyricWord("사랑해", 0.0, 3.0)])
    doc = LyricsDocument(track_title="S", artist="A", lines=[line], is_synced=True)

    b.update_snapshot(track, doc, PaletteTheme.default_theme(), AppSettings(show_romanization=False))
    assert b.get_state()["lyrics"]["lines"][0]["romanized"] == ""

    s = AppSettings(show_romanization=True, show_translation=True)
    b.set_translations({"사랑해": "I love you"}, s)
    b.refresh_sublines(s)
    out = b.get_state()["lyrics"]["lines"][0]
    assert out["romanized"] == "saranghae"
    assert out["translation"] == "I love you"


def test_translation_service_uses_disk_cache(tmp_path, monkeypatch):
    svc = TranslationService(cache_dir=tmp_path)
    calls = []

    def fake_translate(text, src, tgt):
        calls.append((text, src, tgt))
        return "I love you"

    monkeypatch.setattr(svc, "_translate_one", fake_translate)
    first = svc.translate_lines("Song", "Artist", ["사랑해", "Hello"], target_lang="en")
    assert first == {"사랑해": "I love you"}
    assert len(calls) == 1  # Latin line skipped

    second = svc.translate_lines("Song", "Artist", ["사랑해"], target_lang="en")
    assert second == {"사랑해": "I love you"}
    assert len(calls) == 1  # served from disk cache
