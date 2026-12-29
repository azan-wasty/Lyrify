"""Lyrics service for fetching, caching, and enriching synchronized lyrics."""
import json
import logging
import os
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from src.core.icon_mapper import LyricIconMapper
from src.core.parser import LRCParser
from src.lyrics.builtin_lyrics import BUILTIN_LYRICS
from src.models.lyrics import LyricLine, LyricWord, LyricsDocument
from src.version import APP_VERSION

try:
    import syncedlyrics
    HAS_SYNCEDLYRICS = True
except ImportError:
    HAS_SYNCEDLYRICS = False


@dataclass(frozen=True)
class FetchFlags:
    """Per-fetch outcome flags returned alongside lyrics so concurrent fetches never interfere."""
    offline: bool = False
    partial: bool = False
    instrumental: bool = False


class LyricsService:
    """Manages fetching, disk caching, parsing, and icon-enrichment of lyrics."""

    LRCLIB_GET_URL = "https://lrclib.net/api/get"
    LRCLIB_SEARCH_URL = "https://lrclib.net/api/search"
    NOT_FOUND_DAYS = 3
    USER_AGENT = f"Lyrify/{APP_VERSION} (lyrics display for Windows)"

    def __init__(
        self,
        cache_dir: Optional[str] = None,
        parser: Optional[LRCParser] = None,
        icon_mapper: Optional[LyricIconMapper] = None,
        online_lookup_enabled: bool = True,
    ):
        self.online_lookup_enabled = online_lookup_enabled
        if cache_dir:
            self.cache_dir = Path(cache_dir)
        else:
            self.cache_dir = Path.home() / ".Lyrify" / "lyrics_cache"
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        except OSError:                 # home folder not writable: cache in the temp folder instead
            import tempfile
            self.cache_dir = Path(tempfile.gettempdir()) / "Lyrify" / "lyrics_cache"
            self.cache_dir.mkdir(parents=True, exist_ok=True)

        self.parser = parser or LRCParser()
        self.icon_mapper = icon_mapper or LyricIconMapper()
        self._providers = None                # syncedlyrics sources, built on first use
        self._mem: OrderedDict[str, LyricsDocument] = OrderedDict()

    _FEAT_SPLIT = re.compile(
        r"\s+(?:feat\.?|ft\.?|featuring|with|vs\.?)\s+|\s+&\s+|\s+x\s+|\s+/\s+",
        re.IGNORECASE,
    )

    @staticmethod
    def _is_word_char(c: str) -> bool:
        # Combining marks count: Devanagari vowel signs and the virama, Arabic diacritics and
        # accents are "marks", not letters, and dropping them would shred Hindi/Urdu titles.
        return c.isalnum() or unicodedata.category(c).startswith("M")

    # ---- version tags: which *recording* is this? ----
    # "(Remastered 2011)" or "- Radio Edit" don't change the words or timing, so they're dropped.
    # "(Sped Up)", "- Remix", "(Live)" are a different recording: they must never borrow the
    # original's lyrics or cache entry, so they're kept as a tag that has to match.
    _BRACKETS = re.compile(r"[\(\[]([^\)\]]*)[\)\]]")
    _DASH = re.compile(r"\s[-\u2013\u2014]\s")
    _IGNORED_PHRASES = re.compile(
        r"original (?:version|mix|release)|(?:single|album|radio|clean|explicit|mono|stereo) (?:version|edit)"
        r"|radio edit|re ?master(?:ed)?|official (?:music |lyric |audio |hd )?(?:video|audio|visuali[sz]er)"
        r"|lyric video|music video|lyrics?|visuali[sz]er|audio|video|explicit|deluxe(?: edition)?"
        r"|bonus track|\b(?:19|20)\d{2}\b|\bhd\b|\bhq\b|\bmono\b|\bstereo\b"
    )
    _VERSION_WORDS = {
        "remix": "remix", "remixed": "remix", "rmx": "remix", "mix": "remix", "rework": "remix",
        "reworked": "remix", "bootleg": "remix", "flip": "remix", "vip": "vip", "edit": "edit",
        "sped": "sped", "speed": "sped", "spedup": "sped", "slowed": "slowed", "reverb": "reverb",
        "nightcore": "nightcore", "acoustic": "acoustic", "unplugged": "acoustic", "stripped": "acoustic",
        "live": "live", "instrumental": "instrumental", "karaoke": "karaoke", "demo": "demo",
        "cover": "cover", "extended": "extended", "piano": "piano", "orchestral": "orchestral",
        "acapella": "acapella", "cappella": "acapella", "rerecorded": "rerecorded", "remake": "rerecorded",
        "reimagined": "reimagined", "session": "session", "8d": "8d",
    }

    def _classify_segment(self, seg: str):
        """('ignore' | 'version' | 'neutral', tags) for one bracketed or dash-separated title part."""
        s = self._simple(seg)
        if not s or re.match(r"(?:feat|ft|featuring|with|prod|from)\b", s):
            return "ignore", set()
        rest = self._IGNORED_PHRASES.sub(" ", s).split()
        tags = {self._VERSION_WORDS[t] for t in rest if t in self._VERSION_WORDS}
        if tags:
            return "version", tags
        if "version" in rest:                  # "Taylor's Version", "Deluxe Version"...
            return "version", {"ver:" + s}
        return ("neutral", set()) if rest else ("ignore", set())

    def _parse_title(self, title: str):
        """(clean_title, version_tag). The tag is "" for the normal studio recording."""
        title = title or ""
        tags = set()
        for seg in self._BRACKETS.findall(title):
            tags |= self._classify_segment(seg)[1]
        parts = self._DASH.split(self._BRACKETS.sub(" ", title))
        clean = parts[0]
        for seg in parts[1:]:
            kind, t = self._classify_segment(seg)
            if kind == "version":
                tags |= t
            elif kind == "neutral":            # e.g. "Alone - Pt. II": part of the real title
                clean += " - " + seg
        clean = " ".join(clean.split()) or title.strip()
        return clean, "+".join(sorted(tags))

    def _normalize_key(self, title: str, artist: str) -> str:
        clean_title, tag = self._parse_title(title)
        clean = unicodedata.normalize("NFC", f"{artist} - {clean_title}").lower()
        key = "".join(c for c in clean if self._is_word_char(c) or c.isspace()).strip()
        return f"{key} ~{tag}" if tag else key     # a remix gets its own cache entry

    def _get_cache_path(self, norm_key: str) -> Path:
        safe_filename = "".join(c if self._is_word_char(c) or c in "-_" else "_" for c in norm_key)[:120]
        return self.cache_dir / f"{safe_filename}.json"

    # ---- online sources ----
    @staticmethod
    def _simple(text: str) -> str:
        text = unicodedata.normalize("NFC", text or "").lower()
        return " ".join("".join(c if LyricsService._is_word_char(c) else " " for c in text).split())

    def _primary_artist(self, artist: str) -> str:
        simple = self._simple(artist)
        if not simple:
            return ""
        return self._FEAT_SPLIT.split(simple, maxsplit=1)[0].strip()

    @staticmethod
    def _title_relation(want: str, got: str) -> str:
        """"same", "close" (one title is the other plus a few words) or "different"."""
        if want == got:
            return "same"
        w, g = want.split(), got.split()
        short, long_ = (w, g) if len(w) <= len(g) else (g, w)
        if short and long_[:len(short)] == short and len(long_) - len(short) <= 3:
            return "close"          # "Love" vs "Love Story": could be another song, so duration must agree
        if short and all(t in long_ for t in short) and len(long_) - len(short) <= 1:
            return "close"
        return "different"

    def _is_match(self, r: dict, title: str, artist: str, duration: float,
                  allow_instrumental: bool = False) -> bool:
        """True when a search result is plausibly this song (not just the first hit)."""
        if r.get("instrumental") and not allow_instrumental:
            return False
        want_clean, want_tag = self._parse_title(title)
        got_clean, got_tag = self._parse_title(r.get("trackName") or "")
        if want_tag != got_tag:                 # remix vs original, live vs studio...: other lyrics/timing
            return False
        want_t, got_t = self._simple(want_clean), self._simple(got_clean)
        if not want_t or not got_t:
            return False
        relation = self._title_relation(want_t, got_t)
        if relation == "different":
            return False
        want_a = self._primary_artist(artist)
        got_a = self._simple(r.get("artistName"))
        if not want_a or not got_a or (want_a not in got_a and got_a not in want_a):
            return False
        r_dur = float(r.get("duration") or 0)
        if duration <= 0 or r_dur <= 0:
            return relation == "same"      # nothing to check a loose title against
        return abs(r_dur - duration) <= (6.0 if relation == "same" and not want_tag else 3.0)

    @staticmethod
    def fits_duration(raw_lrc: str, duration: float) -> bool:
        """False when synced lyrics run far past the song: a different (longer) track's lyrics.

        Only judged for tracks of a known length; a short LRC (cut-off lyrics) is fine.
        """
        if duration <= 0 or not raw_lrc:
            return True
        last = 0.0
        for m in re.finditer(r"\[(\d{1,3}):(\d{2})(?:[.:]\d{1,3})?\]", raw_lrc):
            last = max(last, int(m.group(1)) * 60 + int(m.group(2)))
        return last <= duration + 20.0

    def _fetch_lrclib(self, title: str, artist: str, duration: float = 0.0):
        """LRCLIB exact lookup, then a checked search. Returns (synced, plain, reached, instrumental)."""
        if not self.online_lookup_enabled:
            return None, None, False, False
        base, tag = self._parse_title(title)
        params = {"track_name": base, "artist_name": artist}
        if duration > 0:
            params["duration"] = str(int(duration))
        plain, reached, instrumental = None, False, False

        try:
            data = self._http_json(f"{self.LRCLIB_GET_URL}?{urllib.parse.urlencode(params)}", timeout=4)
            reached = True
            if self._parse_title(data.get("trackName") or base)[1] != tag:
                raise urllib.error.HTTPError(self.LRCLIB_GET_URL, 404, "other version", {}, None)
            if data.get("instrumental") and not data.get("syncedLyrics"):
                return None, None, True, True             # LRCLIB knows this track has no words
            if data.get("syncedLyrics") and self.fits_duration(data["syncedLyrics"], duration):
                return data["syncedLyrics"], None, True, False
            plain = data.get("plainLyrics") or None
        except urllib.error.HTTPError:
            reached = True           # the server answered (e.g. 404 = not in its database)
        except Exception:
            pass                     # no connection, DNS failure, timeout...

        try:
            words = f"{base} {tag.replace('+', ' ').replace('ver:', '')} {artist}"
            q = urllib.parse.quote(" ".join(words.split()))
            results = self._http_json(f"{self.LRCLIB_SEARCH_URL}?q={q}", timeout=4)
            reached = True
            matches = [r for r in results if isinstance(r, dict) and self._is_match(r, title, artist, duration)] \
                if isinstance(results, list) else []
            # closest length first, and prefer versions with word timing
            matches.sort(key=lambda r: (abs(float(r.get("duration") or 0) - duration) if duration > 0 else 0,
                                        0 if re.search(r"<\d+:\d+", r.get("syncedLyrics") or "") else 1))
            for r in matches:
                if r.get("syncedLyrics") and self.fits_duration(r["syncedLyrics"], duration):
                    return r["syncedLyrics"], None, True, False
            plain = plain or next((r["plainLyrics"] for r in matches if r.get("plainLyrics")), None)
            # no words anywhere, but this very song is listed as instrumental
            if not matches and not plain and isinstance(results, list) and any(
                    isinstance(r, dict) and r.get("instrumental") and not r.get("syncedLyrics")
                    and self._is_match(r, title, artist, duration, allow_instrumental=True) for r in results):
                instrumental = True
        except urllib.error.HTTPError:
            reached = True
        except Exception:
            pass
        return None, plain, reached, instrumental

    def _other_providers(self) -> list:
        """(name, provider) pairs from syncedlyrics, best word timing first; built once."""
        if not HAS_SYNCEDLYRICS:
            return []
        if self._providers is None:
            from syncedlyrics.providers import Genius, Megalobiz, Musixmatch, NetEase
            made = []
            for name, factory in (("Musixmatch", lambda: Musixmatch(enhanced=True)), ("NetEase", NetEase),
                                  ("Megalobiz", Megalobiz), ("Genius", Genius)):
                try:
                    made.append((name, factory()))
                except Exception:
                    logging.getLogger("Lyrify").warning("Lyrics source %s unavailable", name)
            self._providers = made
        return self._providers

    def _fetch_online(self, title: str, artist: str, duration: float = 0.0):
        """Tries every source until one has synced lyrics; plain text only if none do.

        Returns (raw_lrc, source, FetchFlags). Flags report offline (no source reached),
        partial (some failed, so "not found" isn't remembered), and instrumental.
        """
        if not self.online_lookup_enabled:
            return None, "", FetchFlags()
        clean_title, tag = self._parse_title(title)
        plain = None
        unreachable = 0

        synced, lr_plain, reached, instrumental = self._fetch_lrclib(title, artist, duration)
        if instrumental:
            return None, "", FetchFlags(instrumental=True)
        if synced:
            return synced, "LRCLIB", FetchFlags()
        if lr_plain:
            plain = (lr_plain, "LRCLIB")
        if not reached:
            unreachable += 1

        # The other sources return one unlabelled result for a text search, so for a remix / sped-up /
        # live track they would hand back the original's lyrics. Only LRCLIB (which has the track
        # name and length to check) is trusted for those; the user can still import or pick lyrics.
        providers = [] if tag else self._other_providers()
        term = f"{clean_title} {artist}".strip()
        for name, provider in providers:
            try:
                lrc = provider.get_lrc(term)
            except Exception:
                unreachable += 1
                continue
            text = (lrc.synced or lrc.unsynced or "") if lrc else ""
            if re.search(r"纯音乐[，,]\s*请欣赏|純音樂[，,]\s*請欣賞|此歌曲为没有填词的纯音乐", text):
                return None, "", FetchFlags(instrumental=True)    # a "pure music, enjoy" placeholder, not lyrics
            if lrc and lrc.synced and self.fits_duration(lrc.synced, duration):
                return lrc.synced, name, FetchFlags()
            if lrc and lrc.unsynced and not plain:
                plain = (lrc.unsynced, name)

        if plain:
            return plain[0], plain[1], FetchFlags()
        offline = unreachable == 1 + len(providers)
        partial = unreachable > 0
        return None, "", FetchFlags(offline=offline, partial=partial)

    def create_empty_or_placeholder_doc(self, title: str, artist: str, source: str = "None") -> LyricsDocument:
        """Returns a stylish placeholder when no synchronized lyrics are found."""
        placeholder_line = LyricLine(
            text="No lyrics found for this track",
            start_time=0.0,
            end_time=999.0,
            words=[LyricWord(text="No", start_time=0.0, end_time=999.0),
                   LyricWord(text="lyrics", start_time=0.0, end_time=999.0, icon="🎵"),
                   LyricWord(text="found", start_time=0.0, end_time=999.0)]
        )
        return LyricsDocument(
            track_title=title,
            artist=artist,
            lines=[placeholder_line],
            is_synced=False,
            has_word_sync=False,
            source=source
        )

    def _remember(self, key: str, doc: LyricsDocument) -> LyricsDocument:
        self._mem[key] = doc
        self._mem.move_to_end(key)
        while len(self._mem) > 32:
            self._mem.popitem(last=False)
        return doc

    def _forget(self, title: str, artist: str) -> None:
        self._mem.pop(self._normalize_key(title, artist), None)

    def get_cached_lyrics(self, title: str, artist: str) -> Optional[LyricsDocument]:
        """Fast synchronous check for built-in or cached lyrics without network I/O."""
        norm_key = self._normalize_key(title, artist)
        hit = self._mem.get(norm_key)
        if hit is not None:
            self._mem.move_to_end(norm_key)
            return hit

        # 0. Your own tap-synced timing always wins
        tapped = self.get_cached_tapped(title, artist)
        if tapped:
            return tapped

        # 1. Built-in instant matches (exact key only, plain recordings only — never a remix of a demo song)
        if not self._parse_title(title)[1]:
            raw_lrc = BUILTIN_LYRICS.get(norm_key)
            if raw_lrc:
                doc = self.parser.parse(raw_lrc, title=title, artist=artist)
                return self._remember(norm_key, self.icon_mapper.enrich_document(doc))

        # 2. Local Disk Cache
        cache_path = self._get_cache_path(norm_key)
        if cache_path.exists():
            try:
                with open(cache_path, "r", encoding="utf-8") as f:
                    cached_data = json.load(f)
                raw_lrc = cached_data.get("raw_lrc")
                if raw_lrc:
                    doc = self.parser.parse(raw_lrc, title=title, artist=artist)
                    if cached_data.get("source"):
                        doc.source = cached_data["source"]
                    return self._remember(norm_key, self.icon_mapper.enrich_document(doc))
            except Exception:
                # a damaged cache file (half-written, edited by hand...): drop it and fetch again
                logging.getLogger("Lyrify").warning("Ignoring damaged lyrics cache file %s", cache_path.name)
                try:
                    cache_path.unlink()
                except OSError:
                    pass
        return None

    def _tapped_path(self, title: str, artist: str) -> Path:
        return self._get_cache_path(self._normalize_key(title, artist)).with_suffix(".tapped.json")

    def get_cached_tapped(self, title: str, artist: str) -> Optional[LyricsDocument]:
        path = self._tapped_path(title, artist)
        if not path.exists():
            return None
        try:
            raw_lrc = json.loads(path.read_text(encoding="utf-8")).get("raw_lrc")
        except Exception:
            return None
        if not raw_lrc:
            return None
        doc = self.parser.parse(raw_lrc, title=title, artist=artist)
        doc.source = "Tapped"
        return self._remember(self._normalize_key(title, artist), self.icon_mapper.enrich_document(doc))

    def save_tapped_lrc(self, title: str, artist: str, raw_lrc: str) -> LyricsDocument:
        """Stores word timings you tapped; kept separate so a re-fetch never overwrites them."""
        path = self._tapped_path(title, artist)
        path.write_text(json.dumps({"title": title, "artist": artist, "raw_lrc": raw_lrc}, indent=2), encoding="utf-8")
        self._forget(title, artist)
        return self.get_cached_tapped(title, artist)

    def delete_tapped(self, title: str, artist: str) -> None:
        path = self._tapped_path(title, artist)
        if path.exists():
            path.unlink()

    # ---- fixing wrong lyrics ----
    def _http_json(self, url: str, timeout: float = 6):
        req = urllib.request.Request(url, headers={"User-Agent": self.USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def search_alternatives(self, title: str, artist: str, query: str = "") -> list:
        """Other lyric versions on LRCLIB for this song (or a custom search)."""
        if not self.online_lookup_enabled:
            return []
        clean_title, tag = self._parse_title(title)
        q = query.strip() or f"{clean_title} {tag.replace('+', ' ').replace('ver:', '')} {artist}".strip()
        q = " ".join(q.split())
        try:
            results = self._http_json(f"{self.LRCLIB_SEARCH_URL}?q={urllib.parse.quote(q)}")
        except Exception:
            return []
        out = []
        for r in results[:25] if isinstance(results, list) else []:
            synced = r.get("syncedLyrics") or ""
            out.append({
                "id": r.get("id"),
                "title": r.get("trackName") or "",
                "artist": r.get("artistName") or "",
                "album": r.get("albumName") or "",
                "duration": r.get("duration") or 0,
                "timing": "words" if re.search(r"<\d+:\d+", synced) else ("lines" if synced else "none"),
                "instrumental": bool(r.get("instrumental")),
            })
        return out

    def _store_override(self, title: str, artist: str, raw_lrc: str, source: str) -> LyricsDocument:
        """Replaces the cached lyrics for this song; old taps no longer match the words, so they go."""
        cache_path = self._get_cache_path(self._normalize_key(title, artist))
        cache_path.write_text(json.dumps({"title": title, "artist": artist, "raw_lrc": raw_lrc, "source": source},
                                         indent=2), encoding="utf-8")
        self.delete_tapped(title, artist)
        self._forget(title, artist)
        doc = self.parser.parse(raw_lrc, title=title, artist=artist)
        doc.source = source
        return self.icon_mapper.enrich_document(doc)

    def use_alternative(self, title: str, artist: str, lrclib_id: int) -> Optional[LyricsDocument]:
        if not self.online_lookup_enabled:
            return None
        try:
            data = self._http_json(f"https://lrclib.net/api/get/{int(lrclib_id)}")
        except Exception:
            return None
        raw = data.get("syncedLyrics") or data.get("plainLyrics")
        return self._store_override(title, artist, raw, "LRCLIB") if raw else None

    def import_lyrics(self, title: str, artist: str, text: str) -> Optional[LyricsDocument]:
        """Your own .lrc file or pasted lyrics (plain text can then be tap-synced)."""
        text = (text or "").strip()
        if not text:
            return None
        return self._store_override(title, artist, text[:200_000], "Imported")

    def get_lyrics(self, title: str, artist: str, duration: float = 0.0) -> LyricsDocument:
        """Main entry point: checks builtin, checks cache, fetches network, parses, and enriches."""
        cached = self.get_cached_lyrics(title, artist)
        if cached:
            return cached

        if not self.online_lookup_enabled:
            return self.create_empty_or_placeholder_doc(title, artist, "Online lookups disabled")

        norm_key = self._normalize_key(title, artist)
        cache_path = self._get_cache_path(norm_key)
        none_path = cache_path.with_suffix(".none.json")

        # recently looked up and nothing exists: don't ask again on every play
        if none_path.exists() and time.time() - none_path.stat().st_mtime < self.NOT_FOUND_DAYS * 86400:
            try:
                instrumental = bool(json.loads(none_path.read_text(encoding="utf-8")).get("instrumental"))
            except Exception:
                instrumental = False
            return self.create_empty_or_placeholder_doc(title, artist, "Instrumental" if instrumental else "None")

        # 3. Online fetch, across every source
        raw_lrc, source, flags = self._fetch_online(title, artist, duration)
        if raw_lrc:
            try:
                with open(cache_path, "w", encoding="utf-8") as f:
                    json.dump({"title": title, "artist": artist, "raw_lrc": raw_lrc, "source": source}, f, indent=2)
            except Exception:
                pass

            try:
                doc = self.parser.parse(raw_lrc, title=title, artist=artist)
                doc.source = source
                return self._remember(norm_key, self.icon_mapper.enrich_document(doc))
            except Exception:
                logging.getLogger("Lyrify").exception("Couldn't read the lyrics found for %s", title)
                try:
                    cache_path.unlink()
                except OSError:
                    pass
                return self.create_empty_or_placeholder_doc(title, artist)

        # 3b. The track has no words at all: remember that, and say so instead of "not found"
        if flags.instrumental:
            try:
                none_path.write_text(json.dumps({"title": title, "artist": artist, "instrumental": True}),
                                     encoding="utf-8")
            except Exception:
                pass
            return self.create_empty_or_placeholder_doc(title, artist, "Instrumental")

        # 4. Offline: say so (the app retries later); nothing is remembered
        if flags.offline:
            doc = self.create_empty_or_placeholder_doc(title, artist)
            doc.source = "Offline"
            return doc

        # 5. Not found anywhere we could reach: remember that for a few days.
        #    If a source was down, don't remember, so the next play asks again.
        if not flags.partial:
            try:
                none_path.write_text(json.dumps({"title": title, "artist": artist}), encoding="utf-8")
            except Exception:
                pass
        return self.create_empty_or_placeholder_doc(title, artist)

    def prune_cache(self, max_files: int = 4000) -> int:
        """Keeps the cache from growing forever; your taps and imported lyrics are never removed."""
        files = [f for f in self.cache_dir.glob("*.json") if not f.name.endswith(".tapped.json")]
        if len(files) <= max_files:
            return 0
        files.sort(key=lambda f: f.stat().st_mtime)
        removed = 0
        for f in files[: len(files) - max_files]:
            try:
                if not f.name.endswith(".none.json") and \
                        json.loads(f.read_text(encoding="utf-8")).get("source") == "Imported":
                    continue
                f.unlink()
                removed += 1
            except Exception:
                pass
        return removed