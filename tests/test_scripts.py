"""Non-English lyrics: beat counting, CJK chunking, parser integration, title matching."""
import pytest

from src.core.interpolator import SyllableInterpolator
from src.core.parser import LRCParser
from src.core.scripts import estimate_beats, is_rtl_text, split_line_words
from src.lyrics.service import LyricsService


# ---------- beat counting ----------

@pytest.mark.parametrize("word,beats", [
    ("canción", 2),        # accents no longer erase the vowel
    ("corazón", 3),
    ("niño", 2),
    ("María", 3),          # stressed í next to a vowel is its own syllable
    ("país", 2),
    ("hello", 2),
    ("life", 1),           # English silent e still handled
    ("—", 1),
])
def test_latin_beats(word, beats):
    assert estimate_beats(word) == beats


def test_accents_do_not_change_plain_counts():
    assert estimate_beats("cancion") == estimate_beats("canción")


@pytest.mark.parametrize("word,beats", [
    ("서울", 2),            # one beat per Hangul block
    ("사랑해요", 4),
    ("ありがとう", 5),      # one per kana
    ("きゃく", 2),          # small ゃ merges into き
    ("がっこう", 4),        # っ takes a beat
    ("コーヒー", 4),        # the long-vowel mark takes a beat
    ("愛", 1),              # Chinese character: one beat
    ("我爱你", 3),
])
def test_east_asian_beats(word, beats):
    assert estimate_beats(word) == beats


def test_kanji_in_japanese_count_double():
    assert estimate_beats("愛して") == 2 + 1 + 1


@pytest.mark.parametrize("word,beats", [
    ("कमल", 2),             # final schwa dropped
    ("दिल", 1),
    ("मोहब्बत", 3),
    ("प्यार", 1),
])
def test_devanagari_beats(word, beats):
    assert estimate_beats(word) == beats


def test_arabic_script_is_not_a_single_syllable():
    assert estimate_beats("محبت") >= 2
    assert estimate_beats("زندگی") > estimate_beats("ہم")
    assert estimate_beats("ہم") >= 1


def test_cyrillic_counts_vowels():
    assert estimate_beats("любовь") == 2


def test_empty_and_symbol_words_take_one_beat():
    assert estimate_beats("") == 1
    assert estimate_beats("♪") == 1


# ---------- splitting ----------

def test_space_separated_text_splits_on_spaces_as_before():
    assert split_line_words("hold the night") == ["hold", "the", "night"]
    assert split_line_words("사랑해 너를") == ["사랑해", "너를"]
    assert split_line_words("محبت کی بات") == ["محبت", "کی", "بات"]


@pytest.mark.parametrize("text", [
    "君がいない夜は",
    "愛してるって言えなくて、",
    "夢をみていたいんだ",
    "きゃりーぱみゅぱみゅ",
    "我爱你中国",
    "今天的月亮很圆",
    "「愛してる」と言った",
    "Baby 君が好き",
])
def test_cjk_chunking_is_lossless_and_never_empty(text):
    chunks = split_line_words(text)
    assert "".join(chunks) == text.replace(" ", "")
    assert all(chunks)


@pytest.mark.parametrize("text", ["君がいない夜は", "夢をみていたいんだ", "我爱你中国", "今天的月亮很圆"])
def test_cjk_line_becomes_several_words(text):
    assert len(split_line_words(text)) >= 2


def test_japanese_chunks_are_short():
    for text in ("夢をみていたいんだ", "ありがとうございます", "きゃりーぱみゅぱみゅ"):
        for chunk in split_line_words(text):
            assert estimate_beats(chunk) <= 7


def test_japanese_chunks_never_start_with_small_kana_or_long_mark():
    for chunk in split_line_words("きゃりーぱみゅぱみゅ") + split_line_words("コーヒーをのんでいる"):
        assert chunk[0] not in "ゃゅょぁぃぅぇぉっーャュョ"


def test_closing_punctuation_stays_with_the_previous_chunk():
    chunks = split_line_words("愛してる。")
    assert chunks[-1].endswith("。")
    assert not any(c == "。" for c in chunks)


def test_chinese_chunks_are_mostly_pairs():
    assert split_line_words("我爱你中国") == ["我爱", "你中国"]


# ---------- direction ----------

def test_rtl_detection():
    assert is_rtl_text("محبت کی بات")
    assert is_rtl_text("123 محبت")           # digits are ignored, first letter decides
    assert is_rtl_text("שלום")
    assert not is_rtl_text("hello")
    assert not is_rtl_text("사랑해")
    assert not is_rtl_text("")


# ---------- interpolator / parser ----------

def test_korean_words_are_timed_by_syllable_blocks():
    words = SyllableInterpolator().interpolate(["사랑해요", "너"], 0.0, 4.0)
    assert words[0].duration > words[1].duration * 2


def test_word_times_are_ordered_and_inside_the_line():
    lrc = "[00:10.00]君がいない夜は\n[00:15.00]愛してるって言えなくて\n[00:20.00]end\n"
    doc = LRCParser().parse(lrc)
    for line in doc.lines[:2]:
        assert len(line.words) >= 2
        starts = [w.start_time for w in line.words]
        assert starts == sorted(starts)
        assert line.words[0].start_time == pytest.approx(line.start_time, abs=0.01)
        assert all(w.end_time <= line.end_time + 1e-6 for w in line.words)


def test_unsynced_cjk_text_is_split_into_words():
    doc = LRCParser().parse("君がいない夜は\n我爱你中国\n")
    assert all(len(line.words) >= 2 for line in doc.lines)


def test_spanish_line_keeps_accents_in_word_text():
    doc = LRCParser().parse("[00:05.00]mi canción de amor\n[00:09.00]fin\n")
    assert [w.text for w in doc.lines[0].words] == ["mi", "canción", "de", "amor"]


def test_enhanced_word_tags_are_untouched_for_cjk():
    doc = LRCParser().parse("[00:05.00]<00:05.00> 君が <00:06.00> いない\n[00:09.00]fin\n")
    assert [w.text for w in doc.lines[0].words] == ["君が", "いない"]


# ---------- title / artist matching ----------

def test_normalize_key_keeps_devanagari_vowel_signs_and_virama(tmp_path):
    svc = LyricsService(cache_dir=tmp_path)
    key = svc._normalize_key("प्यार हुआ", "अरिजीत सिंह")
    assert "प्यार" in key and "हुआ" in key and "अरिजीत" in key


def test_simple_keeps_marks_and_ignores_punctuation():
    assert LyricsService._simple("प्यार, हुआ!") == "प्यार हुआ"
    assert LyricsService._simple("Café — Live") == "café live"


def test_decomposed_and_composed_titles_match(tmp_path):
    svc = LyricsService(cache_dir=tmp_path)
    assert svc._normalize_key("Canción", "A") == svc._normalize_key("Canción", "A")


def test_urdu_line_stays_rtl_and_splits_on_spaces():
    from src.core.scripts import is_rtl_text, split_line_words
    line = "محبت کی بات سنو"
    assert is_rtl_text(line)
    words = split_line_words(line)
    assert words == ["محبت", "کی", "بات", "سنو"]
    doc = LRCParser().parse("[00:02.00]محبت کی بات سنو\n[00:06.00]end\n")
    assert [w.text for w in doc.lines[0].words] == words
    starts = [w.start_time for w in doc.lines[0].words]
    assert starts == sorted(starts)


def test_japanese_word_times_follow_chunk_order():
    doc = LRCParser().parse("[00:01.00]夢をみていたいんだ\n[00:05.00]end\n")
    texts = [w.text for w in doc.lines[0].words]
    assert "".join(texts).replace(" ", "") == "夢をみていたいんだ"
    assert len(texts) >= 2
    for a, b in zip(doc.lines[0].words, doc.lines[0].words[1:]):
        assert a.start_time < b.start_time