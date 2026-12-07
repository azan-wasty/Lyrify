import pytest

from src.core.bridge import UIBridge
from src.core.config import ConfigStore, coerce
from src.core.icon_mapper import LyricIconMapper, clean_custom_emojis
from src.core.parser import LRCParser
from src.models.settings import AppSettings


def doc_of(*lines):
    return LRCParser().parse("\n".join(f"[00:{i + 1:02d}.00] {t}" for i, t in enumerate(lines)))


def icon_for(word, *lines, line=0, custom=None):
    doc = doc_of(*lines)
    icons = LyricIconMapper().annotate(doc, custom)[line]
    return next(icon for w, icon in zip(doc.lines[line].words, icons) if w.text.lower().strip(",.!?'") == word)


@pytest.mark.parametrize("word,text,expected", [
    ("baby", "Oh baby I love the way you kiss", "🥰"),
    ("baby", "Rock the baby in the cradle", "👶"),
    ("baby", "We're having a baby", "👶"),
    ("baby", "Baby don't leave, don't say goodbye", "💔"),
    ("baby", "Hush little baby don't you cry", "👶"),
    ("killing", "You're killing me with that smile", "😍"),
    ("die", "I would die for you", "❤️‍🔥"),
    ("dying", "I'm dying to see you", "🥺"),
    ("dyin", "I'm dyin' laughing", "😂"),
    ("death", "Death came with a gun and a grave", "💀"),
    ("death", "Since your death I pray you rest in heaven", "🕊️"),
    ("dead", "In the dead of night", "🌑"),
    ("killing", "Yeah we're killing it tonight", "🔥"),
    ("heart", "You broke my heart", "💔"),
    ("falling", "I'm falling for you", "💘"),
    ("lie", "Come lie down with me", "🛌"),
    ("lie", "That was a lie", "🤥"),
    ("ring", "I hear the phone ring", "📞"),
])
def test_meaning_follows_the_line(word, text, expected):
    assert icon_for(word.rstrip("'"), text) == expected


def test_neighbouring_lines_give_context():
    assert icon_for("death", "The gun, the blood", "and then death", line=1) == "💀"


def test_negated_and_filler_words_stay_plain():
    assert icon_for("cry", "Don't cry") is None
    assert icon_for("something", "Say something") is None
    assert icon_for("girl", "Girl you know it") is None


def test_at_most_three_automatic_emojis_and_no_repeats():
    icons = LyricIconMapper().annotate(doc_of("fire rain moon sun stars", "love love love"))
    assert sum(map(bool, icons[0])) == 3
    assert sum(map(bool, icons[1])) == 1


def test_user_words_win_and_empty_hides():
    custom = {"baby": "🐣", "fire": "", "azan": "🕌"}
    assert icon_for("baby", "Rock the baby in the cradle", custom=custom) == "🐣"
    assert icon_for("fire", "Fire!", custom=custom) is None
    assert icon_for("azan", "Azan, don't stop", custom=custom) == "🕌"


def test_custom_list_is_cleaned():
    assert clean_custom_emojis({" Love! ": " 🌹 ", "two words": "x", "": "y", "ok": 5}) == {"love": "🌹"}
    with pytest.raises(ValueError):
        coerce("emoji_custom", ["nope"], {})


def test_settings_survive_a_restart(tmp_path):
    store = ConfigStore(tmp_path)
    store.save(AppSettings(emojis_enabled=False, emoji_custom={"love": "🌹"}))
    loaded = ConfigStore(tmp_path).load()
    assert loaded.emojis_enabled is False and loaded.emoji_custom == {"love": "🌹"}


def test_app_sends_emojis_to_the_page_and_applies_changes_live():
    import asyncio
    from src.core.app import AppCoordinator

    app = AppCoordinator(settings=AppSettings(mock_mode=True))
    asyncio.run(app.tick_media_update())

    def icons():
        return [w["icon"] for line in app.bridge.get_state()["lyrics"]["lines"] for w in line["words"]]

    assert any(icons())
    version, position = app.bridge.get_state()["version"], app.bridge._current_position
    app.set_setting("emojis_enabled", False)
    assert not any(icons())
    assert app.bridge.get_state()["version"] > version
    assert app.bridge._current_position == position

    word = app.current_doc.lines[0].words[0].text
    app.set_setting("emojis_enabled", True)
    app.set_setting("emoji_custom", {word: "🧪"})
    assert "🧪" in icons()
