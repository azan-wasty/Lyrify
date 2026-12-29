import pytest
import os
import shutil
from src.lyrics.service import FetchFlags, LyricsService
from src.core.parser import LRCParser
from src.core.icon_mapper import LyricIconMapper

TEST_CACHE_DIR = "tests/test_cache"

@pytest.fixture(autouse=True)
def cleanup_cache():
    if os.path.exists(TEST_CACHE_DIR):
        shutil.rmtree(TEST_CACHE_DIR)
    yield
    if os.path.exists(TEST_CACHE_DIR):
        shutil.rmtree(TEST_CACHE_DIR)

def test_lyrics_service_mock_track():
    service = LyricsService(cache_dir=TEST_CACHE_DIR)
    doc = service.get_lyrics("Neon Tide", "Low Harbor")
    
    assert doc is not None
    assert doc.track_title == "Neon Tide"
    assert doc.is_synced is True
    assert len(doc.lines) > 0
    # Check that icons were enriched
    has_any_icon = any(w.icon is not None for line in doc.lines for w in line.words)
    assert has_any_icon is True

def test_lyrics_service_caching(monkeypatch):
    service = LyricsService(cache_dir=TEST_CACHE_DIR)
    calls = []

    def fake_fetch(title, artist, duration=0.0):
        calls.append(title)
        return "[00:01.00] <00:01.00> Lantern <00:01.60> in <00:01.90> the <00:02.20> rain", "LRCLIB", FetchFlags()

    monkeypatch.setattr(service, "_fetch_online", fake_fetch)

    # First fetch goes to the network (stubbed) and populates the cache
    doc1 = service.get_lyrics("Unlisted Song", "Nobody In Particular")
    assert doc1.is_synced is True
    assert len(os.listdir(TEST_CACHE_DIR)) > 0

    # Second fetch is served from the cache without another network call
    doc2 = service.get_lyrics("Unlisted Song", "Nobody In Particular")
    assert len(calls) == 1
    assert doc2.track_title == doc1.track_title
    assert len(doc2.lines) == len(doc1.lines)

def test_lyrics_service_fallback_document():
    service = LyricsService(cache_dir=TEST_CACHE_DIR)
    # Unknown track with network disabled/mocked
    doc = service.create_empty_or_placeholder_doc("Random Track 123", "Unknown Artist")
    assert doc.track_title == "Random Track 123"
    assert doc.is_synced is False
    assert len(doc.lines) == 1
    assert "No lyrics found" in doc.lines[0].text


def test_disabled_online_lookups_keep_local_data_and_block_network(tmp_path, monkeypatch):
    service = LyricsService(cache_dir=str(tmp_path), online_lookup_enabled=False)
    monkeypatch.setattr(service, "_fetch_online", lambda *args: pytest.fail("online lyric fetch was attempted"))

    unavailable = service.get_lyrics("Unlisted Song", "Nobody")
    assert unavailable.source == "Online lookups disabled"
    assert service.search_alternatives("Unlisted Song", "Nobody") == []
    assert service.use_alternative("Unlisted Song", "Nobody", 1) is None

    service._store_override("Unlisted Song", "Nobody", SYNCED, "Imported")
    cached = service.get_lyrics("Unlisted Song", "Nobody")
    assert cached.source == "Imported"


def test_offline_is_not_mistaken_for_not_found(monkeypatch):
    import urllib.error, urllib.request
    service = LyricsService(cache_dir=TEST_CACHE_DIR)

    def no_network(*a, **k):
        raise urllib.error.URLError("no route to host")
    monkeypatch.setattr(urllib.request, "urlopen", no_network)
    monkeypatch.setattr(service, "_other_providers", lambda: [("Down", _Down())])
    doc = service.get_lyrics("Unlisted Song", "Nobody In Particular")
    assert doc.source == "Offline"
    assert not any(f.endswith(".none.json") for f in os.listdir(TEST_CACHE_DIR))   # nothing remembered


def test_not_found_is_remembered(monkeypatch):
    import io, urllib.error, urllib.request
    service = LyricsService(cache_dir=TEST_CACHE_DIR)
    calls = []

    def not_found(req, *a, **k):
        calls.append(1)
        raise urllib.error.HTTPError(getattr(req, "full_url", ""), 404, "Not Found", {}, io.BytesIO(b""))
    monkeypatch.setattr(urllib.request, "urlopen", not_found)
    monkeypatch.setattr("src.lyrics.service.HAS_SYNCEDLYRICS", False)
    first = service.get_lyrics("Unlisted Song", "Nobody In Particular")
    assert first.source != "Offline"
    n = len(calls)
    service.get_lyrics("Unlisted Song", "Nobody In Particular")
    assert len(calls) == n                       # the second play didn't touch the network


def test_prune_keeps_taps(tmp_path):
    import json
    service = LyricsService(cache_dir=str(tmp_path))
    for i in range(12):
        (tmp_path / f"song{i}.json").write_text(json.dumps({"raw_lrc": "x"}))
    (tmp_path / "mine.tapped.json").write_text(json.dumps({"raw_lrc": "x"}))
    assert service.prune_cache(max_files=5) == 7
    assert (tmp_path / "mine.tapped.json").exists()


# ---- fallback sources (all faked: no network) ----
from syncedlyrics.utils import Lyrics

SYNCED = "[00:01.00] Lantern in the rain\n[00:03.00] Second line"
PLAIN = "Lantern in the rain\nSecond line"


class _Down:
    def get_lrc(self, term):
        raise ConnectionError("unreachable")


class _Has:
    def __init__(self, synced=None, plain=None):
        self.calls = 0
        self.lrc = Lyrics(synced=synced, unsynced=plain)

    def get_lrc(self, term):
        self.calls += 1
        return self.lrc


class _Empty:
    def get_lrc(self, term):
        return None


def _svc(tmp_path, monkeypatch, lrclib, providers):
    svc = LyricsService(cache_dir=str(tmp_path))
    if len(lrclib) == 3:
        lrclib = (*lrclib, False)
    monkeypatch.setattr(svc, "_fetch_lrclib", lambda *a, **k: lrclib)
    monkeypatch.setattr(svc, "_other_providers", lambda: providers)
    return svc


def test_lrclib_down_falls_back_to_other_sources(tmp_path, monkeypatch):
    svc = _svc(tmp_path, monkeypatch, (None, None, False), [("Down", _Down()), ("NetEase", _Has(synced=SYNCED))])
    doc = svc.get_lyrics("Unlisted Song", "Nobody")
    assert doc.source == "NetEase" and doc.is_synced
    assert svc.get_cached_lyrics("Unlisted Song", "Nobody").source == "NetEase"   # source kept in the cache


def test_plain_lyrics_keep_the_search_going_for_synced(tmp_path, monkeypatch):
    svc = _svc(tmp_path, monkeypatch, (None, PLAIN, True),
               [("Musixmatch", _Has(plain=PLAIN)), ("Megalobiz", _Has(synced=SYNCED))])
    doc = svc.get_lyrics("Unlisted Song", "Nobody")
    assert doc.source == "Megalobiz" and doc.is_synced


def test_plain_lyrics_used_when_no_source_has_timing(tmp_path, monkeypatch):
    svc = _svc(tmp_path, monkeypatch, (None, None, True), [("Musixmatch", _Empty()), ("Genius", _Has(plain=PLAIN))])
    doc = svc.get_lyrics("Unlisted Song", "Nobody")
    assert doc.source == "Genius"
    assert "Lantern" in doc.lines[0].text
    assert doc.lines[0].start_time < doc.lines[1].start_time


def test_lrclib_synced_stops_the_search(tmp_path, monkeypatch):
    other = _Has(synced=SYNCED)
    svc = _svc(tmp_path, monkeypatch, (SYNCED, None, True), [("NetEase", other)])
    assert svc.get_lyrics("Unlisted Song", "Nobody").source == "LRCLIB"
    assert other.calls == 0


def test_offline_only_when_every_source_is_unreachable(tmp_path, monkeypatch):
    svc = _svc(tmp_path, monkeypatch, (None, None, False), [("A", _Down()), ("B", _Down())])
    assert svc.get_lyrics("Unlisted Song", "Nobody").source == "Offline"

    svc = _svc(tmp_path, monkeypatch, (None, None, False), [("A", _Down()), ("B", _Empty())])
    doc = svc.get_lyrics("Unlisted Song", "Nobody")
    assert doc.source == "None"
    assert not any(f.name.endswith(".none.json") for f in tmp_path.iterdir())   # a source was down: ask again later


def test_not_found_everywhere_is_remembered(tmp_path, monkeypatch):
    svc = _svc(tmp_path, monkeypatch, (None, None, True), [("A", _Empty())])
    assert svc.get_lyrics("Unlisted Song", "Nobody").source == "None"
    assert any(f.name.endswith(".none.json") for f in tmp_path.iterdir())


def test_search_skips_results_for_other_songs(tmp_path, monkeypatch):
    import io, json as _json, urllib.error, urllib.request
    results = [
        {"trackName": "Rain", "artistName": "Someone Else", "duration": 200, "syncedLyrics": "[00:01.00] wrong artist"},
        {"trackName": "Lantern", "artistName": "Low Harbor", "duration": 400, "syncedLyrics": "[00:01.00] wrong length"},
        {"trackName": "Lantern (Remastered 2011)", "artistName": "Low Harbor feat. Guest", "duration": 201,
         "syncedLyrics": "[00:01.00] right one"},
    ]

    class Resp(io.BytesIO):
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake_urlopen(req, *a, **k):
        if "/api/get" in req.full_url:
            raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, io.BytesIO(b""))
        return Resp(_json.dumps(results).encode())

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    svc = LyricsService(cache_dir=str(tmp_path))
    synced, plain, reached, instrumental = svc._fetch_lrclib("Lantern", "Low Harbor", 200)
    assert synced == "[00:01.00] right one" and reached and not instrumental

    results[:] = results[:2]                                   # only wrong songs: use none of them
    assert svc._fetch_lrclib("Lantern", "Low Harbor", 200) == (None, None, True, False)


def test_match_does_not_split_commas_in_artist_names():
    svc = LyricsService(cache_dir=TEST_CACHE_DIR)
    hit = {"trackName": "See You Again", "artistName": "Tyler, the Creator", "duration": 180}
    assert svc._is_match(hit, "See You Again", "Tyler, the Creator", 180)
    assert not svc._is_match(hit, "See You Again", "The Creator Band", 180)


def test_match_uses_primary_artist_not_features():
    svc = LyricsService(cache_dir=TEST_CACHE_DIR)
    hit = {"trackName": "Goosebumps", "artistName": "Travis Scott", "duration": 244}
    assert svc._is_match(hit, "Goosebumps", "Travis Scott feat. Kendrick Lamar", 244)
    assert not svc._is_match(hit, "Goosebumps", "Kendrick Lamar", 244)


def test_memory_cache_skips_a_second_parse(tmp_path, monkeypatch):
    import json
    svc = LyricsService(cache_dir=str(tmp_path))
    path = svc._get_cache_path(svc._normalize_key("Unlisted Song", "Nobody In Particular"))
    path.write_text(json.dumps({"raw_lrc": "[00:01.00] Hello there\n[00:03.00] Next", "source": "LRCLIB"}),
                    encoding="utf-8")
    first = svc.get_cached_lyrics("Unlisted Song", "Nobody In Particular")
    parses = {"n": 0}
    orig = svc.parser.parse

    def counted(*a, **k):
        parses["n"] += 1
        return orig(*a, **k)

    monkeypatch.setattr(svc.parser, "parse", counted)
    second = svc.get_cached_lyrics("Unlisted Song", "Nobody In Particular")
    assert parses["n"] == 0
    assert second is first


# ---- remixes / alternate versions must not get the original's lyrics ----
def test_version_tag_parsing():
    svc = LyricsService(cache_dir=TEST_CACHE_DIR)
    assert svc._parse_title("Blinding Lights") == ("Blinding Lights", "")
    assert svc._parse_title("Song (Remastered 2011)") == ("Song", "")
    assert svc._parse_title("Song - Radio Edit") == ("Song", "")
    assert svc._parse_title("Song (feat. Live Nation)") == ("Song", "")
    assert svc._parse_title("Song - Sped Up") == ("Song", "sped")
    assert svc._parse_title("Song (Skrillex Remix)") == ("Song", "remix")
    assert svc._parse_title("Song [Slowed + Reverb]") == ("Song", "reverb+slowed")
    assert svc._parse_title("Song - Live at Wembley") == ("Song", "live")
    assert svc._parse_title("Alone - Pt. II") == ("Alone - Pt. II", "")
    assert svc._parse_title("Love Story (Taylor's Version)")[1].startswith("ver:")


def test_remix_has_its_own_cache_key():
    svc = LyricsService(cache_dir=TEST_CACHE_DIR)
    base = svc._normalize_key("Song", "Artist")
    assert svc._normalize_key("Song (Remastered)", "Artist") == base
    assert svc._normalize_key("Song - Sped Up", "Artist") != base
    assert svc._normalize_key("Song (Remix)", "Artist") != svc._normalize_key("Song (Sped Up)", "Artist")


def test_match_rejects_other_version_of_the_song():
    svc = LyricsService(cache_dir=TEST_CACHE_DIR)
    orig = {"trackName": "Song", "artistName": "Artist", "duration": 200}
    remix = {"trackName": "Song (Club Remix)", "artistName": "Artist", "duration": 245}
    assert not svc._is_match(orig, "Song - Remix", "Artist", 200)       # remix playing, original found
    assert not svc._is_match(orig, "Song (Sped Up)", "Artist", 200)
    assert not svc._is_match(remix, "Song", "Artist", 245)              # original playing, remix found
    assert svc._is_match(remix, "Song - Club Remix", "Artist", 244)     # same remix: fine
    assert svc._is_match(orig, "Song (Remastered 2011)", "Artist", 200)


def test_remix_never_falls_back_to_original_via_other_sources(tmp_path, monkeypatch):
    other = _Has(synced=SYNCED)
    svc = _svc(tmp_path, monkeypatch, (None, None, True), [("NetEase", other)])
    doc = svc.get_lyrics("Song - Sped Up", "Nobody")
    assert doc.source == "None" and other.calls == 0
    assert svc.get_lyrics("Song", "Nobody").source == "NetEase"          # the original still works


def test_builtin_lyrics_require_exact_key_match(tmp_path):
    svc = LyricsService(cache_dir=str(tmp_path))
    assert svc.get_cached_lyrics("A", "") is None
    assert svc.get_cached_lyrics("Neon", "Low Harbor") is None
    assert svc.get_cached_lyrics("Neon Tide", "Wrong Artist") is None
    exact = svc.get_cached_lyrics("Neon Tide", "Low Harbor")
    assert exact is not None and exact.track_title == "Neon Tide"


def test_concurrent_fetches_do_not_corrupt_flags(tmp_path, monkeypatch):
    import threading

    svc = LyricsService(cache_dir=str(tmp_path))
    assert not hasattr(svc, "last_fetch_instrumental")
    assert not hasattr(svc, "last_fetch_offline")
    assert not hasattr(svc, "last_fetch_partial")

    inst_started = threading.Event()
    real_done = threading.Event()

    def fake_lrclib(title, artist, duration=0.0):
        if title == "Ambient Piece":
            inst_started.set()
            real_done.wait(timeout=3)
            return None, None, True, True
        inst_started.wait(timeout=3)
        return None, None, True, False

    def fake_providers():
        return [("NetEase", _Has(synced=SYNCED))]

    monkeypatch.setattr(svc, "_fetch_lrclib", fake_lrclib)
    monkeypatch.setattr(svc, "_other_providers", fake_providers)

    results = {}

    def run_inst():
        results["inst"] = svc.get_lyrics("Ambient Piece", "Composer", 180)

    def run_real():
        inst_started.wait(timeout=3)
        results["real"] = svc.get_lyrics("Real Song", "Singer", 180)
        real_done.set()

    t1 = threading.Thread(target=run_inst)
    t2 = threading.Thread(target=run_real)
    t1.start()
    t2.start()
    t1.join(timeout=5)
    t2.join(timeout=5)

    assert results["inst"].source == "Instrumental"
    assert results["real"].source == "NetEase"
    assert results["real"].is_synced is True
