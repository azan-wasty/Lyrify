"""Parser for standard LRC, Enhanced Syllable LRC, and plain lyrics."""
import re
from typing import List, Optional
from src.models.lyrics import LyricLine, LyricWord, LyricsDocument
from src.core.interpolator import SyllableInterpolator
from src.core.scripts import split_line_words


class LRCParser:
    """Parses LRC format strings into structured LyricsDocuments with word-level timestamps."""

    LINE_TAG_REGEX = re.compile(r"^\[(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?\](.*)$")
    # `[00:12.00][01:05.50] text`: one line repeated at several times (choruses)
    EXTRA_TAG_REGEX = re.compile(r"^\[(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?\]")
    WORD_TAG_REGEX = re.compile(r"<(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?>\s*([^<]*)")
    META_TAG_REGEX = re.compile(r"^\[([a-z]{2,8}):([^\]]*)\]\s*$", re.IGNORECASE)

    def __init__(self, interpolator: Optional[SyllableInterpolator] = None):
        self.interpolator = interpolator or SyllableInterpolator()

    @staticmethod
    def _parse_timestamp(min_s: str, sec_s: str, frac_s: Optional[str]) -> float:
        """Converts mm:ss.xx to float seconds."""
        minutes = int(min_s)
        seconds = int(sec_s)
        fraction = 0.0
        if frac_s:
            # 2 digits = hundredths (.42 -> 0.42), 3 digits = thousandths (.420 -> 0.42)
            fraction = int(frac_s) / (10 ** len(frac_s))
        return (minutes * 60) + seconds + fraction

    def _fill_missing_line_times(self, entries: list) -> None:
        """Place untimed lines between the surrounding timestamped ones."""
        n = len(entries)
        known = [i for i, e in enumerate(entries) if e["start_time"] is not None]
        if not known:
            return
        first = known[0]
        if first:
            t1 = float(entries[first]["start_time"])
            step = min(3.0, t1 / (first + 1)) if t1 > 0 else 2.4
            t = max(0.0, t1 - step * first)
            for i in range(first):
                entries[i]["start_time"] = t
                t += step
        for a, b in zip(known, known[1:]):
            gap = b - a
            if gap <= 1:
                continue
            t0, t1 = float(entries[a]["start_time"]), float(entries[b]["start_time"])
            for k, i in enumerate(range(a + 1, b), start=1):
                entries[i]["start_time"] = t0 + (t1 - t0) * k / gap
        t = float(entries[known[-1]]["start_time"])
        for i in range(known[-1] + 1, n):
            t += 2.8
            entries[i]["start_time"] = t

    def _estimate_plain_line_times(self, entries: list) -> None:
        """Give unsynced text a walking timeline so highlight can follow playback from 0:00."""
        t = 0.4
        for entry in entries:
            words = split_line_words(entry["text"])
            beats = sum(self.interpolator.estimate_syllables(w) for w in words) or 2
            span = min(6.5, max(1.5, beats * 0.38 + 0.25 * max(0, len(words) - 1)))
            entry["start_time"] = t
            t += span + 0.3

    def _split_stamps(self, raw_line: str):
        """`[00:12.00][01:05.50] text` -> ([12.0, 65.5], "text"); ([], line) when untimed."""
        stamps, rest = [], raw_line
        while True:
            m = self.EXTRA_TAG_REGEX.match(rest)
            if not m:
                break
            stamps.append(self._parse_timestamp(m.group(1), m.group(2), m.group(3)))
            rest = rest[m.end():]
        return stamps, rest.strip()

    def _read_offset(self, raw_lrc: str) -> float:
        """The `[offset:+500]` header, in seconds. Positive means the lyrics should show earlier."""
        m = re.search(r"^\s*\[offset:\s*([+-]?\d+)\s*\]", raw_lrc, re.IGNORECASE | re.MULTILINE)
        if not m:
            return 0.0
        return max(-30.0, min(30.0, int(m.group(1)) / 1000.0))

    def _enhanced_words(self, content: str, start_sec: float, offset: float = 0.0):
        """Word tags -> [(start, text, explicit_end_or_None)], or None when the line has none."""
        matches = list(self.WORD_TAG_REGEX.finditer(content))
        if not matches:
            return None
        words = []
        prefix = content[:matches[0].start()].strip()
        if prefix:
            words.append([start_sec, prefix, None])
        for wm in matches:
            t = max(0.0, self._parse_timestamp(wm.group(1), wm.group(2), wm.group(3)) - offset)
            text = wm.group(4).strip()
            if not text:
                # a bare `<mm:ss>` after a word marks where that word stops
                if words and words[-1][2] is None and t > words[-1][0]:
                    words[-1][2] = t
                continue
            words.append([t, text, None])
        return [tuple(w) for w in words] or None

    def parse(self, raw_lrc: str, title: str = "", artist: str = "") -> LyricsDocument:
        """Parses LRC string into a LyricsDocument with word timestamps."""
        lines_raw = raw_lrc.strip().splitlines()
        parsed_entries = []
        is_synced = False
        has_word_sync = False
        meta_title = title
        meta_artist = artist
        offset = self._read_offset(raw_lrc)

        for raw_line in lines_raw:
            raw_line = raw_line.strip()
            if not raw_line:
                continue

            # Header tags ([ti:], [ar:], [offset:], and any other [xx:...] credit line)
            meta_match = self.META_TAG_REGEX.match(raw_line)
            if meta_match:
                tag, val = meta_match.group(1).lower(), meta_match.group(2).strip()
                if tag == "ti" and not meta_title:
                    meta_title = val
                elif tag == "ar" and not meta_artist:
                    meta_artist = val
                continue

            stamps, content = self._split_stamps(raw_line)
            if not stamps:
                # Non-timestamped line (unsynced plain text)
                parsed_entries.append({"start_time": None, "text": raw_line, "enhanced_words": None})
                continue

            is_synced = True
            if not content:
                continue                      # empty placeholder sync line
            first_stamp = max(0.0, stamps[0] - offset)
            enhanced = self._enhanced_words(content, first_stamp, offset)
            if enhanced:
                has_word_sync = True
            for stamp in stamps:
                start_sec = max(0.0, stamp - offset)
                if enhanced:
                    # a repeated line reuses the first stamp's word tags, moved to its own time
                    shift = start_sec - first_stamp
                    words = [(t + shift, w, (e + shift) if e is not None else None) for t, w, e in enhanced]
                    parsed_entries.append({"start_time": start_sec, "text": " ".join(w[1] for w in words),
                                           "enhanced_words": words})
                else:
                    parsed_entries.append({"start_time": start_sec, "text": content, "enhanced_words": None})

        # Fully timestamped files can be sorted; mixed files keep source order
        # and get the gaps filled. Plain text gets a syllable-based estimate so
        # playback from 0:00 can still walk the words.
        if parsed_entries:
            if is_synced and all(e["start_time"] is not None for e in parsed_entries):
                parsed_entries.sort(key=lambda x: x["start_time"])
            elif is_synced:
                self._fill_missing_line_times(parsed_entries)
            else:
                self._estimate_plain_line_times(parsed_entries)
                is_synced = True

        # Assemble LyricLine objects with end times and interpolated words
        lines: List[LyricLine] = []
        num_entries = len(parsed_entries)

        # Learn the singer's pace from line-synced lines so estimated words keep up
        pace_samples = []
        for i, entry in enumerate(parsed_entries):
            if entry["start_time"] is None or entry["enhanced_words"]:
                continue
            if i + 1 < num_entries and parsed_entries[i + 1]["start_time"] is not None:
                pace_samples.append((split_line_words(entry["text"]), entry["start_time"], parsed_entries[i + 1]["start_time"]))
        pace = self.interpolator.estimate_pace(pace_samples)

        for i, entry in enumerate(parsed_entries):
            line_start = entry["start_time"]
            line_text = entry["text"]
            enhanced_words = entry["enhanced_words"]

            if line_start is None:
                line_start = 0.0

            # Determine line end time
            if i + 1 < num_entries and parsed_entries[i + 1]["start_time"] is not None:
                next_start = parsed_entries[i + 1]["start_time"]
                # Cap line duration at 8 seconds to prevent lingering during long instrumental breaks
                line_end = min(next_start, line_start + 7.5)
            else:
                line_end = line_start + 4.5

            if enhanced_words:
                # Build words from enhanced word tags; a bare end tag beats guessing from the next word
                words = []
                for w_idx, (w_start, w_text, w_explicit_end) in enumerate(enhanced_words):
                    if w_explicit_end is not None:
                        w_end = w_explicit_end
                    elif w_idx + 1 < len(enhanced_words):
                        w_end = enhanced_words[w_idx + 1][0]
                    else:
                        w_end = line_end
                    if w_idx + 1 < len(enhanced_words):
                        w_end = min(w_end, max(enhanced_words[w_idx + 1][0], w_start + 0.1))
                    words.append(LyricWord(
                        text=w_text,
                        start_time=round(w_start, 3),
                        end_time=round(max(w_start + 0.1, w_end), 3)
                    ))
            else:
                # Interpolate word timings for standard LRC
                raw_words = split_line_words(line_text)
                words = self.interpolator.interpolate(raw_words, line_start, line_end, pace=pace)

            lines.append(LyricLine(
                text=line_text,
                start_time=round(line_start, 3),
                end_time=round(line_end, 3),
                words=words
            ))

        return LyricsDocument(
            track_title=meta_title or title,
            artist=meta_artist or artist,
            lines=lines,
            is_synced=is_synced,
            has_word_sync=has_word_sync
        )