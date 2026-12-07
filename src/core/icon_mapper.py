"""Puts emojis on lyric words.

Order of precedence for each word: the user's own word -> emoji list, then the
context rules in emoji_context (for words with more than one meaning), then the
plain dictionary below.
"""
import unicodedata
from typing import Dict, List, Optional
from src.core import emoji_context
from src.models.lyrics import LyricsDocument

MAX_PER_LINE = 3          # automatic emojis; the user's own are always shown
MAX_CUSTOM = 500
MAX_WORD_LEN = 40
MAX_EMOJI_LEN = 16


class LyricIconMapper:
    """Semantic icon mapper mapping over 800 common lyrical words to emojis and icons."""

    # Curated lyric dictionary (~800 common lyric words mapped to icons)
    WORD_MAP: Dict[str, str] = {
        # Love & Romance
        "love": "❤️", "loved": "❤️", "loves": "❤️", "loving": "❤️", "lover": "💘",
        "heart": "🫀", "hearts": "❤️", "heartbreak": "💔", "heartbroken": "💔",
        "kiss": "💋", "kisses": "💋", "kissing": "💋", "kissed": "💋",
        "hug": "🫂", "hugs": "🫂", "embrace": "🫂",
        "sweet": "🍯", "honey": "🍯", "darling": "🧸", "baby": "🥰", "babe": "🥰",
        "romance": "🌹", "romantic": "🌹", "crush": "💌", "passion": "🔥",
        "marry": "💍", "married": "💍", "wedding": "💒", "ring": "💍",

        # Sadness & Pain
        "cry": "😢", "crying": "😭", "cried": "😢", "cries": "😢",
        "tear": "💧", "tears": "💧", "teardrop": "💧", "weep": "😭",
        "sad": "😔", "sadness": "🥀", "sorrow": "🥀", "grief": "🥀",
        "pain": "🩹", "hurt": "💔", "hurts": "💔", "hurting": "💔",
        "ache": "💔", "bleed": "🩸", "bleeding": "🩸", "blood": "🩸",
        "break": "🔨", "broken": "💔", "broke": "💔",
        "alone": "👤", "lonely": "🥀", "loneliness": "🥀", "hollow": "🕳️",
        "empty": "🫙", "lost": "🧭", "miss": "💭", "missing": "💭",
        "goodbye": "👋", "bye": "👋", "farewell": "👋",

        # Joy, Energy & Dancing
        "happy": "😊", "happiness": "✨", "smile": "😊", "smiling": "😊", "smiled": "😊",
        "laugh": "😄", "laughing": "😄", "laughter": "😄",
        "joy": "🎉", "fun": "🎈", "party": "🪩", "celebrate": "🥂",
        "dance": "💃", "dancing": "🕺", "dancer": "💃", "dances": "💃", "groove": "🕺",
        "jump": "🦘", "jumping": "🦘", "bounce": "🏀",
        "wild": "🐆", "crazy": "🤪", "insane": "🌀", "psycho": "🔪",
        "free": "🕊️", "freedom": "🕊️", "fly": "🕊️", "flying": "🦅",
        "wing": "🪽", "wings": "🪽", "soar": "🦅", "high": "☁️",

        # Fire, Light & Elements
        "fire": "🔥", "flame": "🔥", "flames": "🔥", "burn": "🔥", "burning": "🔥", "burned": "🔥",
        "blaze": "🔥", "smoke": "💨", "ash": "🌫️", "ashes": "🌫️",
        "spark": "✨", "sparks": "✨", "firework": "🎆", "fireworks": "🎆",
        "light": "💡", "lights": "✨", "lighting": "⚡", "glow": "🌟", "glowing": "🌟",
        "shine": "✨", "shining": "✨", "bright": "🔆", "flash": "📸", "beam": "🔦",

        # Weather & Sky
        "rain": "🌧️", "raining": "🌧️", "raindrop": "💧", "raindrops": "💧",
        "storm": "⛈️", "stormy": "⛈️", "thunder": "🌩️", "lightning": "⚡",
        "cloud": "☁️", "clouds": "☁️", "cloudy": "⛅",
        "snow": "❄️", "snowing": "❄️", "ice": "🧊", "icy": "🧊", "freeze": "🥶", "freezing": "🥶",
        "winter": "❄️", "cold": "🥶", "chilly": "🧣",
        "sun": "☀️", "sunny": "☀️", "sunshine": "🌞", "sunlight": "☀️",
        "sunrise": "🌅", "sunset": "🌇", "daylight": "🌤️",
        "moon": "🌙", "moonlight": "🌕", "moonlit": "🌕",
        "star": "⭐", "stars": "✨", "starlight": "✨", "starry": "🌌",
        "sky": "🌌", "heaven": "☁️", "rainbow": "🌈", "wind": "🌬️", "breeze": "🍃",

        # Earth & Water
        "earth": "🌍", "world": "🌎", "planet": "🪐", "space": "🚀", "galaxy": "🌌", "universe": "🌌",
        "ocean": "🌊", "sea": "🌊", "wave": "🌊", "waves": "🌊",
        "river": "🏞️", "water": "💧", "lake": "🛶",
        "mountain": "🏔️", "mountains": "⛰️", "hill": "🌄",
        "flower": "🌸", "flowers": "💐", "rose": "🌹", "roses": "🌹",
        "tree": "🌳", "trees": "🌲", "forest": "🌲", "leaf": "🍃", "leaves": "🍂",
        "sand": "🏖️", "beach": "🏖️", "island": "🏝️",

        # Time & Night
        "night": "🌙", "tonight": "🌃", "midnight": "🕛", "dark": "🌑", "darkness": "🌑",
        "morning": "🌅", "day": "☀️", "today": "📅", "yesterday": "⏳", "tomorrow": "🔮",
        "time": "⏳", "clock": "⏰", "watch": "⌚", "hour": "⏳", "hours": "⏳",
        "minute": "⏱️", "seconds": "⏱️", "year": "📆", "years": "📆",
        "forever": "♾️", "never": "🚫", "always": "♾️",
        "dream": "💭", "dreams": "✨", "dreaming": "💭", "nightmare": "👹",
        "sleep": "💤", "sleeping": "😴", "awake": "👀", "wake": "⏰",

        # Body & Senses
        "eye": "👁️", "eyes": "👀", "see": "👁️", "look": "👀", "sight": "👓", "blind": "🦯",
        "hear": "👂", "listen": "🎧", "sound": "🔊", "voice": "🗣️",
        "whisper": "🤫", "scream": "😱", "shout": "📢", "call": "📞", "calling": "📱",
        "sing": "🎤", "singing": "🎶", "singer": "🎙️", "song": "🎵", "songs": "🎶",
        "music": "🎧", "beat": "🥁", "rhythm": "🎵", "guitar": "🎸", "piano": "🎹",
        "hand": "🖐️", "hands": "🤲", "hold": "🤝", "touch": "👉",
        "lips": "👄", "mouth": "👄", "face": "👤", "head": "🧠", "hair": "💇",
        "breath": "🫁", "breathe": "😮‍💨", "alive": "💓", "life": "🌱",
        "die": "🥀", "death": "🥀", "dead": "🥀", "grave": "🪦", "kill": "🗡️",

        # Travel & Motion
        "run": "🏃", "running": "🏃", "walk": "🚶", "walking": "🚶",
        "drive": "🚗", "driving": "🏎️", "car": "🚘", "ride": "🏍️", "riding": "🚴",
        "train": "🚆", "plane": "✈️", "flight": "🛫", "ship": "🚢", "boat": "⛵",
        "road": "🛣️", "street": "🚦", "highway": "🛣️", "city": "🏙️", "town": "🏘️",
        "home": "🏠", "house": "🏡", "room": "🚪", "door": "🚪", "window": "🪟", "bed": "🛏️",

        # Money, Power & Royalty
        "money": "💵", "cash": "💰", "dollar": "💵", "dollars": "💸", "rich": "💎",
        "gold": "🪙", "golden": "🏆", "silver": "🥈", "diamond": "💎", "diamonds": "💎",
        "crown": "👑", "king": "👑", "queen": "👸", "prince": "🤴", "princess": "👸",
        "win": "🏆", "winner": "🥇", "champion": "🏆", "throne": "🪑",
        "fight": "🥊", "battle": "⚔️", "war": "💣", "peace": "✌️", "gun": "🔫",

        # People & Characters
        "angel": "😇", "devil": "😈", "demon": "👿", "ghost": "👻", "monster": "👾",
        "hero": "🦸", "villain": "🦹", "friend": "🤝", "friends": "🫂",
        "girl": "👧", "boy": "👦", "woman": "👩", "man": "👨", "lady": "💃",
        "mother": "👩‍👧", "mama": "👩‍👧", "father": "👨‍👦", "dad": "👨‍👦",

        # Magic, Truth & Abstract
        "magic": "🪄", "magical": "✨", "miracle": "🌟", "spell": "🧙",
        "luck": "🍀", "lucky": "🤞", "destiny": "🔮", "fate": "🕸️",
        "truth": "🔍", "true": "✅", "lie": "🤥", "lies": "🎭", "secret": "🤫",
        "promise": "🤝", "question": "❓", "why": "❓", "answer": "💡",
        "key": "🔑", "lock": "🔒", "chain": "⛓️", "chains": "⛓️",
        "drink": "🍹", "wine": "🍷", "beer": "🍺", "champagne": "🍾", "coffee": "☕",
        "smoke": "🚬", "cigarette": "🚬", "cigarettes": "🚬", "pill": "💊", "poison": "🧪",

        # Showcase vocabulary & actions
        "tell": "💬", "telling": "💬", "talk": "💬", "talking": "💬", "speak": "🗣️", "speech": "🗣️",
        "say": "💬", "said": "💬", "saying": "💬", "told": "💬",
        "name": "✍️", "sign": "✍️", "signature": "✍️", "write": "✍️", "writing": "✍️", "written": "✍️",
        "need": "🤍", "needed": "🤍", "want": "🤲", "wanted": "🤲", "wish": "✨", "wishing": "✨",
        "wait": "⌛", "waiting": "⌛", "waited": "⌛", "moment": "⏳", "patience": "⏳",
        "number": "#️⃣", "count": "🔢", "phone": "📱", "dial": "📞",
        "ball": "🏀", "ballin": "🏀", "hoop": "🏀", "game": "🎮", "play": "▶️",
        "minute": "🕐", "minutes": "🕐", "second": "⏱️", "seconds": "⏱️", "hour": "⏳",
        "faithful": "💍", "faith": "🙏", "pray": "🙏", "praying": "🙏", "believer": "🙏",
        "swear": "🤞", "sworn": "🤞", "promise": "🤞", "honest": "✨",
        "something": "✨", "nothing": "⭕", "everything": "🌌",
        "cry": "😢", "crying": "😭", "cried": "😢", "make": "🛠️",
        "heart": "🫀", "soul": "✨", "mind": "🧠", "head": "🧠",
    }

    def normalize_word(self, word: str) -> str:
        """Strips surrounding punctuation and lowers case, in any script."""
        return normalize_word(word)

    def get_icon(self, word: str) -> Optional[str]:
        """The dictionary emoji for a word on its own (no context): direct match, plurals, stems."""
        norm = self.normalize_word(word)
        if not norm:
            return None
        
        # 1. Direct match
        if norm in self.WORD_MAP:
            return self.WORD_MAP[norm]
        
        # 2. Plural 's' or 'es'
        if norm.endswith("s") and norm[:-1] in self.WORD_MAP:
            return self.WORD_MAP[norm[:-1]]
        if norm.endswith("es") and norm[:-2] in self.WORD_MAP:
            return self.WORD_MAP[norm[:-2]]

        # 3. Gerund 'ing' (e.g. "dancing" -> "dance", "crying" -> "cry")
        if norm.endswith("ing"):
            stem = norm[:-3]
            if stem in self.WORD_MAP:
                return self.WORD_MAP[stem]
            if stem + "e" in self.WORD_MAP:
                return self.WORD_MAP[stem + "e"]

        # 4. Past tense 'ed' (e.g. "burned" -> "burn", "loved" -> "love")
        if norm.endswith("ed"):
            stem = norm[:-2]
            if stem in self.WORD_MAP:
                return self.WORD_MAP[stem]
            if norm[:-1] in self.WORD_MAP:
                return self.WORD_MAP[norm[:-1]]

        return None

    def annotate(self, doc: LyricsDocument, custom: Optional[Dict[str, str]] = None) -> List[List[Optional[str]]]:
        """One emoji (or None) per word, per line, chosen in context. Doesn't change `doc`.

        `custom` is the user's {word: emoji}; an empty emoji means "never put one on this word".
        """
        custom = custom or {}
        lines = [[_context_token(w.text) for w in line.words] for line in doc.lines]
        result = []
        for li, tokens in enumerate(lines):
            nearby = (lines[li - 1] if li else []) + (lines[li + 1] if li + 1 < len(lines) else [])
            icons: List[Optional[str]] = [None] * len(tokens)
            found = []                                   # (priority, position, emoji)
            used = set()
            for i, token in enumerate(tokens):
                own = custom.get(normalize_word(doc.lines[li].words[i].text))
                if own is None:
                    own = custom.get(token)
                if own is not None:
                    icons[i] = own or None
                    used.add(own)
                    continue
                if not token or (token in emoji_context.NEGATABLE and emoji_context.is_negated(tokens, i)):
                    continue
                if token in emoji_context.SENSES:
                    emoji, priority = emoji_context.resolve(tokens, i, nearby), 0
                elif token in emoji_context.FILLER:
                    continue
                else:
                    emoji, priority = self.get_icon(token), 1
                if emoji:
                    found.append((priority, i, emoji))
            room = MAX_PER_LINE - sum(1 for icon in icons if icon)
            for _, i, emoji in sorted(found):            # words read in context win the limited room
                if room <= 0:
                    break
                if emoji not in used:
                    icons[i] = emoji
                    used.add(emoji)
                    room -= 1
            result.append(icons)
        return result

    def enrich_document(self, doc: LyricsDocument) -> LyricsDocument:
        """Sets each LyricWord's icon using the automatic (context aware) choice."""
        for line, icons in zip(doc.lines, self.annotate(doc)):
            for word, icon in zip(line.words, icons):
                if icon:
                    word.icon = icon
        return doc


def normalize_word(word: str) -> str:
    text = unicodedata.normalize("NFC", str(word)).replace("\u2019", "'").lower()
    start, end = 0, len(text)
    while start < end and unicodedata.category(text[start])[0] in "PSZC":
        start += 1
    while end > start and unicodedata.category(text[end - 1])[0] in "PSZC":
        end -= 1
    return text[start:end]


def _context_token(word: str) -> str:
    """normalize_word, plus dropped g's: "dyin'" reads as "dying"."""
    token = normalize_word(word)
    raw = str(word).replace("\u2019", "'").lower().rstrip(" ,.!?;:\"")
    if token.endswith("in") and raw.endswith(token + "'"):
        token += "g"
    return token


def clean_custom_emojis(value) -> Dict[str, str]:
    """Validates the user's {word: emoji} list; entries that can't work are dropped."""
    if not isinstance(value, dict):
        raise ValueError("emoji_custom")
    out: Dict[str, str] = {}
    for word, emoji in value.items():
        key = normalize_word(word)
        if not key or len(key) > MAX_WORD_LEN or any(c.isspace() for c in key) or not isinstance(emoji, str):
            continue
        emoji = emoji.strip()
        if len(emoji) > MAX_EMOJI_LEN:
            continue
        out[key] = emoji
        if len(out) >= MAX_CUSTOM:
            break
    return out
