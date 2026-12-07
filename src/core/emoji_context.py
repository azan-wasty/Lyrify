"""Decides what a lyric word means from the words around it, so its emoji fits.

Everything here is local rules: no network, no model, same lyrics -> same emojis.
For an ambiguous word the rules are tried in this order:
  1. phrases around the word ("die for you", "dying laughing")
  2. cue words in the same line (worth 2) and the lines next to it (worth 1)
  3. the word's default, which may be "no emoji"
In a phrase pattern "_" stands for the word being decided.
"""
import re
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple


class Sense(NamedTuple):
    phrases: Tuple[Tuple[str, Optional[str]], ...] = ()
    cues: Tuple[Tuple[str, str], ...] = ()      # (emoji, space separated cue words)
    default: Optional[str] = None


_YOU = r"(?:you|ya|u|her|him)"

_BABY = Sense(
    phrases=(
        (r"\bhush(?: now)?(?: my)?(?: little)? _\b", "👶"),
        (r"\b(?:a|the|our|newborn|unborn) _\b(?! (?:i|you)\b)", "👶"),
        (r"\b(?:having|expecting|rock|rocking) (?:a |my |the |our )?_\b", "👶"),
        (r"\b_ (?:boy|girl) (?:was born|is born)\b", "👶"),
    ),
    cues=(("👶", "born birth cradle crib lullaby diaper bottle pregnant womb newborn infant nursery mama daddy"),
          ("💔", "goodbye leave leaving left gone cry crying tears over sorry hurt"),
          ("🥰", "love loving kiss touch heart mine want need hold tonight body honey darling sweet")),
    default="🥰",
)

_DEATH = Sense(
    phrases=(
        (r"\b_ (?:of )?(?:laughing|laughter)\b|\blaughing (?:myself )?to _\b", "😂"),
        (r"\b_ (?:tired|asleep)\b", "😴"),
        (r"\b_ of (?:the )?night\b", "🌑"),
        (r"\b(?:phone|battery|line)(?:'s| is| went)? _\b", "🪫"),
        (r"\b_ (?:wrong|right|serious|set|ass|center|centre|end)\b", None),
        (rf"\b_ (?:for|without) {_YOU}\b", "❤️‍🔥"),
        (rf"\b(?:love|loved|loving|want|need) {_YOU} (?:un)?(?:til|till|to) (?:the day (?:i|we) )?_\b", "❤️‍🔥"),
        (r"\b(?:til|till|until) (?:i|we) _\b|\b(?:til|till|until) _\b|\bdo us part\b", "♾️"),
        (r"\b_ to (?:see|know|hold|kiss|touch|meet|be)\b", "🥺"),
        (r"\b(?:never|forever) _\b", "♾️"),
        (r"\b_ (?:inside|alone)\b|\b(?:inside|feel|feels|felt) (?:so )?_\b", "🥀"),
    ),
    cues=(("💀", "grave bury buried coffin skull bones murder gun bullet shot blood knife corpse killer reaper"),
          ("🕊️", "heaven angel rest peace miss remember memory gone pray soul funeral goodbye mourn mama"),
          ("🥀", "love heart cry tears alone lonely pain broken without")),
    default="🥀",
)

_KILL = Sense(
    phrases=(
        (r"\b_ (?:it|the game|the beat|the show)\b", "🔥"),
        (r"\b_ me\b(?=.*\b(?:smile|eyes|look|kiss)\b)", "😍"),
        (rf"\b_ for (?:{_YOU}|my love)\b", "❤️‍🔥"),
        (rf"\b_ {_YOU}\b(?=.*\b(?:smile|eyes|look|kiss|love)\b)", "😍"),
        (r"\b_ (?:the )?(?:lights|time|engine|mood|vibe)\b", None),
    ),
    cues=(("🗡️", "gun knife blood murder blade bullet shoot enemy enemies war dead grave"),
          ("💔", "me heart softly love tears pain goodbye")),
)

SENSES: Dict[str, Sense] = {}


def _register(words: str, sense: Sense) -> None:
    for word in words.split():
        SENSES[word] = sense


_register("baby babies", _BABY)
_register("babe", Sense(cues=_BABY.cues[1:], default="🥰"))
_register("die dies died dying death dead", _DEATH)
_register("kill kills killed killing", _KILL)
_register("girl girls", Sense(cues=(("👧", "little born daughter school child childhood mama daddy"),)))
_register("boy boys", Sense(cues=(("👦", "little born son school child childhood mama daddy"),)))
_register("fire", Sense(
    phrases=((r"\b(?:open|opened|opening|hold your|cease) _\b", "💥"),),
    cues=(("❤️‍🔥", "love heart kiss desire body touch baby"),),
    default="🔥"))
_register("heart", Sense(
    phrases=((r"\b(?:break|breaks|breaking|broke|broken) (?:my |your |her |his |a |the )?_\b|\b_ (?:is |was )?(?:broke|broken|breaks)\b", "💔"),
             (r"\b(?:by|know by) _\b", "🧠")),
    cues=(("💓", "beat beating beats racing pound pounding"), ("💔", "goodbye hurt tears cry apart pieces")),
    default="❤️"))
_register("break breaks breaking", Sense(
    phrases=((r"\b_ (?:of )?(?:day|dawn)\b", "🌅"),
             (r"\b_ (?:my |your |her |his |a |the )?(?:heart|hearts)\b", None),
             (r"\b_ (?:down|apart)\b", "😞"),
             (r"\b_ (?:free|out|loose)\b", "🕊️")),
    cues=(("💔", "heart love goodbye tears"), ("🔨", "glass window wall door chain chains bones"))))
_register("broke", Sense(
    phrases=((r"\b_ (?:down|apart)\b", "😞"),
             (r"\b_ (?:my |your |her |his |a |the )?(?:heart|hearts)\b", None)),
    cues=(("💔", "heart love goodbye tears left"), ("💸", "money cash rent bills pay poor bank dollar"),
          ("🔨", "glass window wall door chain bones"))))
_register("broken", Sense(cues=(("🔨", "glass window wall door chain bones"),), default="💔"))
_register("miss missing", Sense(
    phrases=((rf"\b_ (?:{_YOU}|me|us|those|the way|your|my)\b|\b(?:i|you) (?:will |still |really )?_\b", "🥺"),),
    cues=(("🥺", "love goodbye gone alone night remember"),)))
_register("fall falls falling fell", Sense(
    phrases=((rf"\b_ (?:in love|for {_YOU})\b", "💘"), (r"\b_ (?:asleep)\b", "😴"),
             (r"\b_ (?:apart|to pieces)\b", "💔")),
    cues=(("🍂", "leaves autumn september october november"), ("🌧️", "rain tears sky"), ("❄️", "snow winter"))))
_register("hot", Sense(
    cues=(("🌡️", "summer sun weather desert heat sweat"), ("☕", "coffee tea")),
    default="🥵"))
_register("cold", Sense(
    cues=(("❄️", "snow winter ice wind december weather outside freezing rain night"),
          ("🧊", "heart shoulder you eyes love words stare"))))
_register("star stars", Sense(
    cues=(("🌟", "rock super famous fame hollywood shine movie pop"),), default="⭐"))
_register("lie lies lying", Sense(
    phrases=((r"\b_ (?:down|awake|here|beside|next to|with me|in (?:my|the|your) (?:bed|arms))\b", "🛌"),),
    default="🤥"))
_register("ring rings ringing", Sense(
    cues=(("📞", "phone call calling hello line"), ("🔔", "bell bells church ears alarm"),
          ("💍", "finger marry wedding diamond wife forever"))))
_register("light lights", Sense(
    phrases=((r"\b_ (?:as|like) a\b", "🪶"),), cues=(("🚦", "red green traffic"),), default="💡"))
_register("high", Sense(
    cues=(("😵‍💫", "smoke weed drugs pill rolling faded stoned blunt"), ("🕊️", "fly flying sky clouds soar"))))
_register("sweet", Sense(cues=(("🍯", "sugar candy honey taste cake"),)))
_register("honey", Sense(cues=(("🍯", "bee bees tea sugar taste drip"),), default="🥰"))
_register("shot shots", Sense(
    phrases=((r"\b(?:one|a|my|your|another) _ (?:at|to)\b", "🎯"),),
    cues=(("🥃", "drink bar tequila vodka pour club glass bartender"),
          ("💥", "gun bullet blood dead trigger"))))
_register("second seconds", Sense(
    phrases=((r"\b(?:a|one|for|every|few|ten) _\b(?! (?:chance|time|thought|best))", "⏱️"),)))

# words that are in the dictionary but are usually just grammar in a lyric
FILLER = frozenset("say says said saying tell telling told talk talking make something nothing everything "
                   "why true need needed want wanted see look name play second".split())

# a negated action or feeling ("don't cry", "never dance") shouldn't be illustrated
NEGATABLE = frozenset("cry crying cried tears smile smiling laugh dance dancing love loved loving kiss run running "
                      "sleep sleeping fight sing singing drink smoke break kill lie fly happy sad alone".split())
NEGATIONS = frozenset("not never no don't dont can't cant cannot won't wont ain't aint isn't isnt didn't didnt "
                      "wouldn't wouldnt".split())
_BETWEEN = frozenset("ever even gonna wanna more a the be you".split())


def is_negated(tokens: Sequence[str], index: int) -> bool:
    j = index - 1
    if j >= 0 and tokens[j] in _BETWEEN:
        j -= 1
    return j >= 0 and tokens[j] in NEGATIONS


def resolve(tokens: Sequence[str], index: int, nearby: Sequence[str] = ()) -> Optional[str]:
    """The emoji for the ambiguous word at tokens[index]; `nearby` is the words of the neighbouring lines."""
    word = tokens[index]
    sense = SENSES[word]
    line = " ".join("_" if i == index else t for i, t in enumerate(tokens))
    for pattern, emoji in sense.phrases:
        if re.search(pattern, line):
            return emoji
    own = {t for i, t in enumerate(tokens) if i != index}
    around = set(nearby)
    best, best_score = sense.default, 0
    for emoji, cue_words in sense.cues:
        cues = set(cue_words.split())
        score = 2 * len(cues & own) + len(cues & around)
        if score > best_score:
            best, best_score = emoji, score
    return best
