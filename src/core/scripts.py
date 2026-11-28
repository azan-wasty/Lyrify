"""Script detection, beat counting and line splitting for non-English lyrics.

Everything here is dependency-free and deliberately approximate: it only has to be
good enough to place word highlights sensibly when a lyric file has line-level
timing and no word timing.
"""
import math
import re
import unicodedata
from typing import List

# ---- character classes ---------------------------------------------------------------

_HANGUL = ((0xAC00, 0xD7A3), (0x1100, 0x11FF), (0x3130, 0x318F), (0xA960, 0xA97F), (0xD7B0, 0xD7FF))
_HIRAGANA = ((0x3041, 0x309F),)
_KATAKANA = ((0x30A0, 0x30FF), (0x31F0, 0x31FF), (0xFF66, 0xFF9F))
_HAN = ((0x4E00, 0x9FFF), (0x3400, 0x4DBF), (0x20000, 0x2A6DF), (0xF900, 0xFAFF), (0x3005, 0x3007))
_ARABIC = ((0x0600, 0x06FF), (0x0750, 0x077F), (0x08A0, 0x08FF), (0xFB50, 0xFDFF), (0xFE70, 0xFEFF))
_HEBREW = ((0x0590, 0x05FF), (0xFB1D, 0xFB4F))
_SYRIAC_THAANA = ((0x0700, 0x074F), (0x0780, 0x07BF))
_DEVANAGARI = ((0x0900, 0x097F), (0xA8E0, 0xA8FF))
_CYRILLIC = ((0x0400, 0x052F),)
_LATIN = ((0x0041, 0x024F), (0x1E00, 0x1EFF))


def _in(ch: str, ranges) -> bool:
    cp = ord(ch)
    return any(lo <= cp <= hi for lo, hi in ranges)


def is_hangul(ch: str) -> bool:
    return _in(ch, _HANGUL)


def is_hiragana(ch: str) -> bool:
    return _in(ch, _HIRAGANA)


def is_katakana(ch: str) -> bool:
    return _in(ch, _KATAKANA)


def is_kana(ch: str) -> bool:
    return is_hiragana(ch) or is_katakana(ch)


def is_han(ch: str) -> bool:
    return _in(ch, _HAN)


def is_arabic_script(ch: str) -> bool:
    return _in(ch, _ARABIC)


def is_devanagari(ch: str) -> bool:
    return _in(ch, _DEVANAGARI)


def is_cyrillic(ch: str) -> bool:
    return _in(ch, _CYRILLIC)


def is_latin(ch: str) -> bool:
    return ch.isalpha() and _in(ch, _LATIN)


def is_rtl_char(ch: str) -> bool:
    return _in(ch, _ARABIC) or _in(ch, _HEBREW) or _in(ch, _SYRIAC_THAANA)


def is_cjk_char(ch: str) -> bool:
    return is_han(ch) or is_kana(ch)


def is_rtl_text(text: str) -> bool:
    """True when the first letter of `text` belongs to a right-to-left script."""
    for ch in text:
        if is_rtl_char(ch) and ch.isalpha():
            return True
        if ch.isalpha():
            return False
    return False


def has_cjk(text: str) -> bool:
    return any(is_cjk_char(c) for c in text)


# ---- beats (syllables / morae) --------------------------------------------------------

_LATIN_FOLD = str.maketrans({
    "ø": "o", "æ": "ae", "œ": "oe", "ß": "ss", "ł": "l", "đ": "d", "ð": "d", "þ": "th",
})
_VOWEL_RUN = re.compile(r"[aeiouy]+")
# Spanish / Portuguese / Italian: a stressed í or ú next to another vowel is its own
# syllable ("María", "país"), so the vowel run has to be split there.
_HIATUS = re.compile(r"[aeiouáéóàèòâêô][íú]|[íú][aeiouáéóàèòâêô]")

_SMALL_KANA = set("ゃゅょぁぃぅぇぉゎャュョァィゥェォヮ")      # merge into the kana before them
_NO_BREAK_BEFORE = _SMALL_KANA | set("っッー")              # never start a chunk with these


def _latin_beats(word: str) -> int:
    lowered = unicodedata.normalize("NFD", word.lower())
    accented = any(unicodedata.combining(c) for c in lowered)
    hiatus = len(_HIATUS.findall(unicodedata.normalize("NFC", word.lower())))
    folded = "".join(c for c in lowered if not unicodedata.combining(c)).translate(_LATIN_FOLD)
    clean = re.sub(r"[^a-z]", "", folded)
    if not clean:
        return 0
    count = len(_VOWEL_RUN.findall(clean)) + hiatus
    # English silent final 'e' ("life", "time"). A word carrying accents is almost never
    # English, and in Romance languages that final 'e' is sung ("noche"), so leave it.
    if not accented and clean.endswith("e") and not clean.endswith("le") and len(clean) > 2 and count > 1:
        count -= 1
    return max(1, count)


def _kana_beats(ch: str) -> int:
    return 0 if ch in _SMALL_KANA else 1      # incl. ん, っ and the long-vowel mark ー


def _is_deva_consonant(cp: int) -> bool:
    return 0x0915 <= cp <= 0x0939 or 0x0958 <= cp <= 0x095F


def _devanagari_beats(word: str) -> int:
    """Independent vowels plus consonants that aren't killed by a virama, minus the final schwa."""
    virama, nukta = "्", "़"
    count = 0
    bare_end = False
    chars = list(word)
    for i, c in enumerate(chars):
        cp = ord(c)
        if 0x0904 <= cp <= 0x0914 or cp in (0x0960, 0x0961):      # independent vowel
            count += 1
            bare_end = False
        elif _is_deva_consonant(cp):
            j = i + 1
            while j < len(chars) and chars[j] == nukta:
                j += 1
            nxt = chars[j] if j < len(chars) else ""
            if nxt == virama:
                continue                                           # conjunct: no vowel sung here
            count += 1
            bare_end = nxt == "" or not (0x093E <= ord(nxt) <= 0x094C or nxt in "ँंः")
    if bare_end and count > 1:
        count -= 1                                                 # schwa deletion: कमल is 2 beats
    return max(1, count)


def _arabic_beats(letters: int) -> int:
    """Short vowels are normally unwritten, so estimate from the number of letters."""
    return max(1, round(letters * 0.55))


_CYRILLIC_VOWELS = set("аеёиоуыэюяіїєѣ")


def estimate_beats(word: str) -> int:
    """How many sung beats (syllables, or morae for kana) a word takes. Always >= 1."""
    if not word:
        return 1
    nfc = unicodedata.normalize("NFC", word)
    # Han is one syllable per character in Chinese but about two morae in Japanese;
    # a kana in the same chunk is what tells us it is Japanese.
    han_weight = 2 if any(is_kana(c) for c in nfc) else 1

    total = 0
    run: List[str] = []
    run_kind = ""

    def flush() -> None:
        nonlocal total, run_kind
        if run:
            text = "".join(run)
            if run_kind == "latin":
                total += _latin_beats(text)
            elif run_kind == "arabic":
                total += _arabic_beats(sum(1 for c in run if unicodedata.category(c).startswith("L")))
            elif run_kind == "deva":
                total += _devanagari_beats(text)
            elif run_kind == "cyr":
                total += max(1, sum(1 for c in text.lower() if c in _CYRILLIC_VOWELS))
            else:                                   # Greek, Hebrew, Thai, ...: roughly one beat per two letters
                total += max(1, round(sum(1 for c in run if c.isalpha()) * 0.5))
        run.clear()
        run_kind = ""

    for ch in nfc:
        if is_hangul(ch):
            flush(); total += 1
        elif is_kana(ch):
            flush(); total += _kana_beats(ch)
        elif is_han(ch):
            flush(); total += han_weight
        else:
            if is_arabic_script(ch):
                kind = "arabic"
            elif is_devanagari(ch):
                kind = "deva"
            elif is_cyrillic(ch):
                kind = "cyr"
            elif is_latin(ch) or (unicodedata.combining(ch) and run_kind == "latin"):
                kind = "latin"
            elif ch.isalpha():
                kind = "other"
            else:
                flush()
                continue
            if kind != run_kind:
                flush()
                run_kind = kind
            run.append(ch)
    flush()
    return max(1, total)


# ---- line splitting -------------------------------------------------------------------

_CLOSING_PUNCT = set("、。，．！？；：…」』）】〕〉》”’,.!?;:)]}")
_OPENING_PUNCT = set("「『（【〔〈《“‘([{")
_JA_CHUNK_BEATS = 5          # about one short phrase
_ZH_CHUNK_CHARS = 2          # most Chinese words are two characters


def _split_weighted(text: str, weights: List[int], cap: int) -> List[str]:
    """Cut `text` into evenly weighted pieces of roughly `cap` or less, never before a small kana."""
    total = sum(weights)
    if total <= cap:
        return [text]
    pieces = math.ceil(total / cap)
    target = total / pieces
    out, start, acc, made = [], 0, 0.0, 1
    for i, w in enumerate(weights):
        acc += w
        last = i == len(text) - 1
        if not last and made < pieces and acc >= target * made - 1e-9 and text[i + 1] not in _NO_BREAK_BEFORE:
            out.append(text[start:i + 1])
            start = i + 1
            made += 1
    out.append(text[start:])
    return [p for p in out if p]


def _chunk_chinese(run: str) -> List[str]:
    if len(run) <= 3:
        return [run]
    cut = len(run) - 3 if len(run) % 2 else len(run)
    pieces = [run[k:k + _ZH_CHUNK_CHARS] for k in range(0, cut, _ZH_CHUNK_CHARS)]
    if len(run) % 2:
        pieces.append(run[cut:])
    return pieces


def _chunk_cjk_token(token: str) -> List[str]:
    """Split one space-free Japanese or Chinese token into short, singable chunks."""
    runs: List[List[str]] = []                          # [class, text]
    for ch in token:
        if ch == "ー" and runs and runs[-1][0] in ("hira", "kata"):
            runs[-1][1] += ch                           # the long-vowel mark follows either script
            continue
        if is_han(ch):
            cls = "han"
        elif is_hiragana(ch):
            cls = "hira"
        elif is_katakana(ch):
            cls = "kata"
        elif ch in _OPENING_PUNCT:
            cls = "open"
        elif ch in _CLOSING_PUNCT:
            cls = "close"
        else:
            cls = "other"
        if cls not in ("open", "close") and runs and runs[-1][0] == cls:
            runs[-1][1] += ch
        else:
            runs.append([cls, ch])

    japanese = any(c in ("hira", "kata") for c, _ in runs)

    def ja_weights(text: str) -> List[int]:
        return [2 if is_han(c) else _kana_beats(c) for c in text]

    chunks: List[str] = []
    pending_open = ""
    i = 0
    while i < len(runs):
        cls, text = runs[i]
        i += 1
        if cls == "open":
            pending_open += text
            continue
        if cls == "close":
            if chunks:
                chunks[-1] += text
            else:
                pending_open += text
            continue
        if japanese:
            if cls == "han" and i < len(runs) and runs[i][0] == "hira":
                text += runs[i][1]                      # kanji stem + okurigana (食べる, 愛して)
                i += 1
            pieces = _split_weighted(text, ja_weights(text), _JA_CHUNK_BEATS)
        elif cls == "han":
            pieces = _chunk_chinese(text)
        else:
            pieces = [text]
        if pending_open:
            pieces[0] = pending_open + pieces[0]
            pending_open = ""
        chunks.extend(pieces)
    if pending_open:
        if chunks:
            chunks[-1] += pending_open
        else:
            chunks.append(pending_open)
    return [c for c in chunks if c]


def split_line_words(text: str) -> List[str]:
    """Split a lyric line into display words.

    Space-separated scripts split on whitespace as before. Japanese and Chinese have no
    spaces, so a token containing them is cut into short chunks; otherwise the whole line
    would be one "word" and the highlight could not move through it.
    """
    out: List[str] = []
    for token in text.split():
        if has_cjk(token) and len(token) > 2:
            out.extend(_chunk_cjk_token(token))
        else:
            out.append(token)
    return out