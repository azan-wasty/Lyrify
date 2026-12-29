"""Dependency-free romanization and optional cached translation for non-Latin lyrics.

Reuses character-script helpers from src.core.scripts so Urdu, Hindi, Korean,
Japanese, and Cyrillic lyrics can show a readable Latin-script line underneath.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional

from src.core.scripts import (
    is_arabic_script,
    is_cyrillic,
    is_devanagari,
    is_han,
    is_hangul,
    is_hiragana,
    is_kana,
    is_katakana,
    is_latin,
)

log = logging.getLogger("Lyrify")

# ---- Script detection ----------------------------------------------------------------

_URDU_HINT_CHARS = set("پچٹڈڑژگںےہھۂۃ")


def detect_script(text: str) -> str:
    """Return dominant script code: 'ko', 'ja', 'zh', 'hi', 'ur', 'ar', 'ru', 'latin', or ''."""
    if not text:
        return ""
    counts = {"ko": 0, "kana": 0, "han": 0, "hi": 0, "ar": 0, "ru": 0, "latin": 0}
    has_urdu = False
    for ch in text:
        if is_hangul(ch):
            counts["ko"] += 1
        elif is_kana(ch):
            counts["kana"] += 1
        elif is_han(ch):
            counts["han"] += 1
        elif is_devanagari(ch):
            counts["hi"] += 1
        elif is_arabic_script(ch):
            counts["ar"] += 1
            if ch in _URDU_HINT_CHARS:
                has_urdu = True
        elif is_cyrillic(ch):
            counts["ru"] += 1
        elif is_latin(ch):
            counts["latin"] += 1
    if counts["ko"] > 0 and counts["ko"] >= counts["latin"]:
        return "ko"
    if counts["kana"] > 0:
        return "ja"
    if counts["hi"] > 0:
        return "hi"
    if counts["ar"] > 0:
        return "ur" if has_urdu else "ar"
    if counts["ru"] > 0:
        return "ru"
    if counts["han"] > 0:
        return "zh"
    if counts["latin"] > 0:
        return "latin"
    return ""


def needs_romanization(text: str) -> bool:
    """True when `text` contains non-Latin script characters supported by romanize_line."""
    if not text:
        return False
    return any(
        is_hangul(ch) or is_kana(ch) or is_devanagari(ch) or is_arabic_script(ch) or is_cyrillic(ch)
        for ch in text
    )


# ---- Korean (Revised Romanization) ---------------------------------------------------

_KO_LEAD = (
    "g", "kk", "n", "d", "tt", "r", "m", "b", "pp",
    "s", "ss", "", "j", "jj", "ch", "k", "t", "p", "h",
)
_KO_VOWEL = (
    "a", "ae", "ya", "yae", "eo", "e", "yeo", "ye", "o", "wa", "wae",
    "oe", "yo", "u", "wo", "we", "wi", "yu", "eu", "ui", "i",
)
_KO_TAIL = (
    "", "k", "k", "k", "n", "n", "n", "t", "l", "k", "m", "p", "l", "l",
    "p", "l", "m", "p", "p", "t", "t", "ng", "t", "t", "k", "t", "p", "t",
)


def _romanize_hangul_char(ch: str) -> str:
    cp = ord(ch)
    if 0xAC00 <= cp <= 0xD7A3:
        s_idx = cp - 0xAC00
        lead = s_idx // 588
        vowel = (s_idx % 588) // 28
        tail = s_idx % 28
        return _KO_LEAD[lead] + _KO_VOWEL[vowel] + _KO_TAIL[tail]
    return ch


# ---- Japanese Kana (Hepburn) ---------------------------------------------------------

_KANA_DIGRAPHS = {
    "きゃ": "kya", "きゅ": "kyu", "きょ": "kyo",
    "しゃ": "sha", "しゅ": "shu", "しょ": "sho",
    "ちゃ": "cha", "ちゅ": "chu", "ちょ": "cho",
    "にゃ": "nya", "にゅ": "nyu", "にょ": "nyo",
    "ひゃ": "hya", "ひゅ": "hyu", "ひょ": "hyo",
    "みゃ": "mya", "みゅ": "myu", "みょ": "myo",
    "りゃ": "rya", "りゅ": "ryu", "りょ": "ryo",
    "ぎゃ": "gya", "ぎゅ": "gyu", "ぎょ": "gyo",
    "じゃ": "ja",  "じゅ": "ju",  "じょ": "jo",
    "びゃ": "bya", "びゅ": "byu", "びょ": "byo",
    "ぴゃ": "pya", "ぴゅ": "pyu", "ぴょ": "pyo",
    "ふぁ": "fa",  "ふぃ": "fi",  "ふぇ": "fe",  "ふぉ": "fo",
}

_KANA_BASE = {
    "あ": "a", "い": "i", "う": "u", "え": "e", "お": "o",
    "か": "ka", "き": "ki", "く": "ku", "け": "ke", "こ": "ko",
    "さ": "sa", "し": "shi", "す": "su", "せ": "se", "そ": "so",
    "た": "ta", "ち": "chi", "つ": "tsu", "て": "te", "と": "to",
    "な": "na", "に": "ni", "ぬ": "nu", "ね": "ne", "の": "no",
    "は": "ha", "ひ": "hi", "ふ": "fu", "へ": "he", "ほ": "ho",
    "ま": "ma", "み": "mi", "む": "mu", "め": "me", "も": "mo",
    "や": "ya", "ゆ": "yu", "よ": "yo",
    "ら": "ra", "り": "ri", "る": "ru", "れ": "re", "ろ": "ro",
    "わ": "wa", "ゐ": "wi", "ゑ": "we", "を": "o", "ん": "n",
    "が": "ga", "ぎ": "gi", "ぐ": "gu", "げ": "ge", "ご": "go",
    "ざ": "za", "じ": "ji", "ず": "zu", "ぜ": "ze", "ぞ": "zo",
    "だ": "da", "ぢ": "ji", "づ": "zu", "で": "de", "ど": "do",
    "ば": "ba", "び": "bi", "ぶ": "bu", "べ": "be", "ぼ": "bo",
    "ぱ": "pa", "ぴ": "pi", "ぷ": "pu", "ぺ": "pe", "ぽ": "po",
    "ぁ": "a", "ぃ": "i", "ぅ": "u", "ぇ": "e", "ぉ": "o",
    "ゃ": "ya", "ゅ": "yu", "ょ": "yo", "ゎ": "wa",
}


def _to_hiragana(ch: str) -> str:
    cp = ord(ch)
    if 0x30A1 <= cp <= 0x30F6:
        return chr(cp - 0x60)
    return ch


def _romanize_kana_run(text: str) -> str:
    hira = "".join(_to_hiragana(c) for c in text)
    out: List[str] = []
    i = 0
    geminate = False
    n = len(hira)
    while i < n:
        ch = hira[i]
        if ch == "っ":
            geminate = True
            i += 1
            continue
        if ch == "ー":
            if out and out[-1] and out[-1][-1] in "aeiou":
                out.append(out[-1][-1])
            i += 1
            continue
        pair = hira[i:i + 2]
        if pair in _KANA_DIGRAPHS:
            syl = _KANA_DIGRAPHS[pair]
            i += 2
        elif ch in _KANA_BASE:
            syl = _KANA_BASE[ch]
            i += 1
        else:
            out.append(ch)
            geminate = False
            i += 1
            continue
        if geminate and syl and syl[0].isalpha():
            syl = ("t" if syl.startswith("ch") else syl[0]) + syl
            geminate = False
        out.append(syl)
    return "".join(out)


# ---- Hindi / Devanagari --------------------------------------------------------------

_DEVA_VOWELS = {
    "अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo",
    "ऋ": "ri", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au", "ऑ": "o", "ऍ": "e",
}
_DEVA_MATRAS = {
    "ा": "aa", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo",
    "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au", "ॉ": "o", "ॅ": "e",
}
_DEVA_CONS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "ng",
    "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "ny",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "ळ": "l", "व": "v",
    "श": "sh", "ष": "sh", "स": "s", "ह": "h",
    "क़": "q", "ख़": "kh", "ग़": "gh", "ज़": "z", "ड़": "r", "ढ़": "rh", "फ़": "f",
}
_DEVA_NUKTA_MAP = {
    "क": "q", "ख": "kh", "ग": "gh", "ज": "z", "ड": "r", "ढ": "rh", "फ": "f",
}
_DEVA_VIRAMA = "्"
_DEVA_NUKTA = "़"


def _romanize_devanagari_word(word: str) -> str:
    chars = list(word)
    out: List[str] = []
    i = 0
    n = len(chars)
    while i < n:
        ch = chars[i]
        if ch in _DEVA_VOWELS:
            out.append(_DEVA_VOWELS[ch])
            i += 1
        elif ch in _DEVA_CONS:
            base = _DEVA_CONS[ch]
            i += 1
            if i < n and chars[i] == _DEVA_NUKTA:
                base = _DEVA_NUKTA_MAP.get(ch, base)
                i += 1
            if i < n and chars[i] == _DEVA_VIRAMA:
                out.append(base)
                i += 1
            elif i < n and chars[i] in _DEVA_MATRAS:
                out.append(base + _DEVA_MATRAS[chars[i]])
                i += 1
            else:
                # Hindi schwa deletion at word end when word has more than one syllable
                is_word_end = i == n or not is_devanagari(chars[i])
                if is_word_end and out:
                    out.append(base)
                else:
                    out.append(base + "a")
        elif ch in ("ं", "ँ"):
            out.append("n")
            i += 1
        elif ch == "ः":
            out.append("h")
            i += 1
        elif ch in ("।", "॥"):
            out.append(".")
            i += 1
        elif ch in _DEVA_MATRAS:
            out.append(_DEVA_MATRAS[ch])
            i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


# ---- Urdu / Arabic script ------------------------------------------------------------

_ARABIC_MAP = {
    "ا": "a", "آ": "aa", "أ": "a", "إ": "i", "ؤ": "o", "ئ": "y", "ء": "'",
    "ب": "b", "پ": "p", "ت": "t", "ٹ": "t", "ث": "s",
    "ج": "j", "چ": "ch", "ح": "h", "خ": "kh",
    "د": "d", "ڈ": "d", "ذ": "z",
    "ر": "r", "ڑ": "r", "ز": "z", "ژ": "zh",
    "س": "s", "ش": "sh", "ص": "s", "ض": "z",
    "ط": "t", "ظ": "z", "ع": "a", "غ": "gh",
    "ف": "f", "ق": "q", "ک": "k", "ك": "k", "گ": "g",
    "ل": "l", "م": "m", "ن": "n", "ں": "n",
    "و": "o", "ہ": "h", "ھ": "h", "ه": "h", "ۂ": "h", "ۃ": "t", "ة": "a",
    "ی": "i", "ي": "i", "ے": "e", "ى": "a",
    "َ": "a", "ِ": "i", "ُ": "u", "ً": "an", "ٍ": "in", "ٌ": "un", "ْ": "",
    "،": ",", "۔": ".", "؟": "?", "؛": ";",
}


def _romanize_arabic_word(word: str) -> str:
    out: List[str] = []
    n = len(word)
    for i, ch in enumerate(word):
        if ch == "\u0651":  # shadda: double previous letter
            if out and out[-1]:
                out.append(out[-1][-1])
            continue
        if ch == "ا" and 0 < i < n:
            out.append("a")
            continue
        if ch == "و" and i == 0:
            out.append("w")
            continue
        if ch == "ی" and i == 0:
            out.append("y")
            continue
        out.append(_ARABIC_MAP.get(ch, ch))
    return "".join(out)


# ---- Cyrillic ------------------------------------------------------------------------

_CYR_MAP = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    "і": "i", "ї": "yi", "є": "ye", "ґ": "g",
}


def _romanize_cyrillic_char(ch: str) -> str:
    low = ch.lower()
    mapped = _CYR_MAP.get(low)
    if mapped is None:
        return ch
    return mapped.capitalize() if ch.isupper() and mapped else mapped


# ---- Public romanizer ----------------------------------------------------------------

def romanize_line(text: str) -> str:
    """Return a readable Latin-script romanization of `text`, or '' if already Latin."""
    if not text or not needs_romanization(text):
        return ""
    nfc = unicodedata.normalize("NFC", text)
    out: List[str] = []
    i = 0
    n = len(nfc)
    while i < n:
        ch = nfc[i]
        if is_hangul(ch):
            out.append(_romanize_hangul_char(ch))
            i += 1
        elif is_kana(ch):
            j = i + 1
            while j < n and (is_kana(nfc[j]) or nfc[j] == "ー"):
                j += 1
            out.append(_romanize_kana_run(nfc[i:j]))
            i = j
        elif is_devanagari(ch):
            j = i + 1
            while j < n and is_devanagari(nfc[j]):
                j += 1
            out.append(_romanize_devanagari_word(nfc[i:j]))
            i = j
        elif is_arabic_script(ch):
            j = i + 1
            while j < n and is_arabic_script(nfc[j]):
                j += 1
            out.append(_romanize_arabic_word(nfc[i:j]))
            i = j
        elif is_cyrillic(ch):
            out.append(_romanize_cyrillic_char(ch))
            i += 1
        else:
            out.append(ch)
            i += 1
    result = re.sub(r"\s+", " ", "".join(out)).strip()
    return result if result and result != nfc.strip() else ""


# ---- Optional online translation (cached locally, never blocks playback) -------------

class TranslationService:
    """Translates lyric lines via MyMemory when the user opts in to translation."""

    MYMEMORY_URL = "https://api.mymemory.translated.net/get"

    def __init__(self, cache_dir: Optional[Path] = None):
        if cache_dir:
            self.cache_dir = Path(cache_dir)
        else:
            self.cache_dir = Path.home() / ".Lyrify" / "translations_cache"
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            import tempfile
            self.cache_dir = Path(tempfile.gettempdir()) / "Lyrify" / "translations_cache"
            self.cache_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _cache_key(title: str, artist: str, target_lang: str) -> str:
        raw = f"{artist.strip().lower()} - {title.strip().lower()}::{target_lang.strip().lower()}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]

    def _cache_path(self, title: str, artist: str, target_lang: str) -> Path:
        return self.cache_dir / f"{self._cache_key(title, artist, target_lang)}.json"

    def get_cached(self, title: str, artist: str, target_lang: str = "en") -> Dict[str, str]:
        path = self._cache_path(title, artist, target_lang)
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _translate_one(self, text: str, source_lang: str, target_lang: str) -> str:
        langpair = f"{source_lang or 'autodetect'}|{target_lang}"
        params = urllib.parse.urlencode({"q": text[:450], "langpair": langpair})
        url = f"{self.MYMEMORY_URL}?{params}"
        req = urllib.request.Request(url, headers={"User-Agent": "Lyrify (desktop lyrics)"})
        with urllib.request.urlopen(req, timeout=4.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        translated = str((data.get("responseData") or {}).get("translatedText") or "").strip()
        if not translated or translated.lower() == text.strip().lower():
            return ""
        return translated

    def translate_lines(
        self,
        title: str,
        artist: str,
        lines: List[str],
        target_lang: str = "en",
        max_lines: int = 80,
    ) -> Dict[str, str]:
        """Return {original_line: translated_line}, using disk cache whenever available."""
        cached = self.get_cached(title, artist, target_lang)
        needed: List[str] = []
        seen = set()
        for line in lines:
            clean = (line or "").strip()
            if not clean or clean in seen or clean in cached:
                continue
            if detect_script(clean) in ("", "latin"):
                continue
            seen.add(clean)
            needed.append(clean)
            if len(needed) >= max_lines:
                break

        if not needed:
            return cached

        result = dict(cached)
        src_lang = detect_script(" ".join(needed[:5]))
        if src_lang in ("", "latin"):
            src_lang = "autodetect"

        updated = False
        for line in needed:
            try:
                tr = self._translate_one(line, src_lang, target_lang)
                if tr:
                    result[line] = tr
                    updated = True
            except Exception:
                log.debug("Translation request failed for line", exc_info=True)
                break  # stop hammering if offline or rate-limited

        if updated:
            try:
                self._cache_path(title, artist, target_lang).write_text(
                    json.dumps(result, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            except Exception:
                pass
        return result
