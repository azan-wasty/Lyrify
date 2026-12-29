import os
import shutil
from src.lyrics.service import LyricsService
from src.lyrics.tapsync import build_enhanced_lrc, tapped_count

CACHE = "tests/test_cache_tap"

LINES = [
    {"text": "Lanterns drift across the bay", "start_time": 1.0, "words": [
        {"text": "Lanterns", "start_time": 1.05, "tapped": True},
        {"text": "drift", "start_time": 1.62, "tapped": True},
        {"text": "across", "start_time": 1.60, "tapped": True},   # late/duplicate tap
        {"text": "the", "start_time": 2.40},
        {"text": "bay", "start_time": 2.70},
    ]},
    {"text": "Every window holds a light", "start_time": 4.0, "words": [
        {"text": "Every", "start_time": 4.1}, {"text": "window", "start_time": 4.5},
        {"text": "holds", "start_time": 5.0}, {"text": "a", "start_time": 5.3}, {"text": "light", "start_time": 5.5},
    ]},
]


def test_build_enhanced_lrc_keeps_words_in_order():
    lrc = build_enhanced_lrc(LINES)
    first = lrc.splitlines()[0]
    assert first.startswith("[00:01.00] <00:01.05> Lanterns <00:01.62> drift")
    # the out-of-order tap is nudged forward instead of going backwards
    assert "<00:01.64> across" in first
    assert tapped_count(LINES) == 3


def test_tapped_timing_saved_and_preferred():
    shutil.rmtree(CACHE, ignore_errors=True)
    try:
        svc = LyricsService(cache_dir=CACHE)
        doc = svc.save_tapped_lrc("Unlisted Song", "Nobody In Particular", build_enhanced_lrc(LINES))
        assert doc.source == "Tapped" and doc.has_word_sync
        assert abs(doc.lines[0].words[1].start_time - 1.62) < 0.01
        again = svc.get_cached_lyrics("Unlisted Song", "Nobody In Particular")
        assert again.source == "Tapped"
        svc.delete_tapped("Unlisted Song", "Nobody In Particular")
        assert svc.get_cached_tapped("Unlisted Song", "Nobody In Particular") is None
    finally:
        shutil.rmtree(CACHE, ignore_errors=True)


def test_lrc_export_headers_and_filename(tmp_path):
    from src.core.app import AppCoordinator
    from src.lyrics.tapsync import build_lrc_with_headers, build_plain_lyrics, sanitize_lrc_filename
    from src.models.settings import AppSettings
    from src.models.track import TrackInfo

    text = build_lrc_with_headers(LINES, title="Harbor", artist="Low Harbor", album="Lights", duration=185.0)
    assert "[ti:Harbor]" in text
    assert "[ar:Low Harbor]" in text
    assert "[al:Lights]" in text
    assert "[length:03:05]" in text
    assert "[by:Lyrify]" in text
    assert "<00:01.05> Lanterns" in text
    assert build_plain_lyrics(LINES) == "Lanterns drift across the bay\nEvery window holds a light"
    assert sanitize_lrc_filename("Artist/Name", 'Song: "1"?') == "Artist_Name - Song_ _1__.lrc"

    c = AppCoordinator(settings=AppSettings(mock_mode=True))
    c.current_track = TrackInfo(title="Harbor", artist="Low Harbor", album="Lights", duration=185.0)
    dest = tmp_path / "out.lrc"
    res = c.export_tapped_lrc(LINES, dest_path=str(dest))
    assert res["ok"] is True and dest.exists()
    assert "[ti:Harbor]" in dest.read_text(encoding="utf-8")


def test_lrclib_publish_challenge_and_opt_in(monkeypatch):
    import io, json, urllib.request
    from src.lyrics.tapsync import publish_to_lrclib, solve_lrclib_challenge

    # Easy target guaranteed to solve quickly
    nonce = solve_lrclib_challenge("testprefix", "ff" * 32, max_iterations=10)
    assert nonce == "0"

    seen = []

    class Resp(io.BytesIO):
        status = 201
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake_urlopen(req, timeout=10):
        seen.append((req.full_url, req.get_header("X-publish-token"), req.data))
        if "request-challenge" in req.full_url:
            return Resp(json.dumps({"prefix": "abc", "target": "ff" * 32}).encode())
        return Resp(b"{}")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    res = publish_to_lrclib(
        title="Harbor",
        artist="Low Harbor",
        album="Lights",
        duration=185.0,
        plain_lyrics="Lanterns drift",
        synced_lyrics="[00:01.00] Lanterns drift",
    )
    assert res["ok"] is True
    assert len(seen) == 2
    assert seen[1][1] == "abc:0"
    payload = json.loads(seen[1][2].decode("utf-8"))
    assert payload["trackName"] == "Harbor" and payload["duration"] == 185
