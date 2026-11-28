"""Parser edge cases and lyric-match checks."""
from src.core.parser import LRCParser
from src.lyrics.service import LyricsService


def test_repeated_line_stamps_make_one_line_per_time():
    doc = LRCParser().parse("[00:10.00][00:30.00]Hold on tight\n[00:20.00]Middle line")
    assert [round(l.start_time) for l in doc.lines] == [10, 20, 30]
    assert [l.text for l in doc.lines] == ["Hold on tight", "Middle line", "Hold on tight"]


def test_offset_header_shifts_every_line_and_word():
    doc = LRCParser().parse("[offset:500]\n[00:10.00]Plain line\n[00:20.00]<00:20.00>Word <00:20.50>tags")
    assert doc.lines[0].start_time == 9.5
    assert doc.lines[1].words[0].start_time == 19.5
    assert doc.lines[1].words[1].start_time == 20.0


def test_credit_headers_are_not_shown_as_lyrics():
    doc = LRCParser().parse("[re:LRC Maker]\n[ve:1.0]\n[00:01.00]Real line")
    assert [l.text for l in doc.lines] == ["Real line"]


def test_bare_end_tag_ends_the_last_word():
    doc = LRCParser().parse("[00:10.00]<00:10.00>Short <00:10.40>word<00:11.00>\n[00:20.00]<00:20.00>next")
    last = doc.lines[0].words[-1]
    assert (last.start_time, last.end_time) == (10.4, 11.0)


def test_repeated_enhanced_line_moves_its_words():
    doc = LRCParser().parse("[00:10.00][00:50.00]<00:10.00>Oh <00:10.50>oh")
    again = doc.lines[1]
    assert again.start_time == 50.0 and again.words[1].start_time == 50.5


def _hit(name="Love Story", artist="Someone", dur=235):
    return {"trackName": name, "artistName": artist, "duration": dur}


def test_loose_title_needs_a_matching_length(tmp_path):
    svc = LyricsService(cache_dir=str(tmp_path))
    assert svc._is_match(_hit("Love Story"), "Love Story", "Someone", 235)
    assert svc._is_match(_hit("Love Story"), "Love", "Someone", 234)          # same length: fine
    assert not svc._is_match(_hit("Love Story", dur=300), "Love", "Someone", 180)
    assert not svc._is_match(_hit("Love Story"), "Love", "Someone", 0)        # nothing to check against


def test_lyrics_that_run_past_the_song_are_rejected():
    long_lrc = "[00:10.00]a\n[05:30.00]b"
    assert not LyricsService.fits_duration(long_lrc, 200)
    assert LyricsService.fits_duration(long_lrc, 340)
    assert LyricsService.fits_duration(long_lrc, 0)                            # unknown length: trust it
    assert LyricsService.fits_duration("[00:10.00]short", 200)


def test_instrumental_track_is_reported_and_remembered(tmp_path, monkeypatch):
    svc = LyricsService(cache_dir=str(tmp_path))
    calls = []

    def fake_json(url, timeout=6):
        calls.append(url)
        return {"instrumental": True, "syncedLyrics": None, "plainLyrics": None}

    monkeypatch.setattr(svc, "_http_json", fake_json)
    doc = svc.get_lyrics("Wordless Piece", "Some Composer", 180)
    assert doc.source == "Instrumental"
    n = len(calls)
    assert svc.get_lyrics("Wordless Piece", "Some Composer", 180).source == "Instrumental"
    assert len(calls) == n                       # second play never asks again
