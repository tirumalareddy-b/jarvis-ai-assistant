"""Cleans what the user said before JARVIS decides what it means: wake words, filler phrases,
repeated wake words, spelling variants of site names. Used by every router, typed or spoken."""
import re

WAKE_NAMES = ("jarvis", "jarvice", "jarves", "jarvus", "jarviss", "jervis", "jarvish", "garvis")
_WAKE = "|".join(WAKE_NAMES)
_LEAD_WAKE = re.compile(rf"^(?:(?:hey|hi|hello|ok|okay|yo|dear)\s+)?(?:{_WAKE})\b[\s,.:;!\-]*", re.I)
_TRAIL_WAKE = re.compile(rf"[\s,.:;!\-]+(?:{_WAKE})$", re.I)
def _filler(extra: str) -> re.Pattern:
    return re.compile(
        r"^(?:(?:please|kindly|can\s+you|could\s+you|would\s+you|will\s+you|may\s+you|i\s+want\s+you\s+to|"
        r"i\s+need\s+you\s+to|i(?:'d|\s+would)\s+like\s+you\s+to|i\s+want\s+to|i\s+wanna|just|now|so|well|okay|ok|"
        r"um+|uh+|hmm+|er+|then|and\s+then" + extra + r")\b[\s,.:;!\-]*)+", re.I)


_LEAD_FILLER = _filler("|actually")
_LEAD_FILLER_KEEP = _filler("")        # when looking for "actually, ..." the marker must survive
_TRAIL_FILLER = re.compile(r"[\s,.:;!\-]+(?:please|thanks|thank\s+you|for\s+me|right\s+now|now)$", re.I)
_SPELLINGS = ((re.compile(r"\byou\s+tube\b|\bu\s+tube\b|\byoutub\b|\byoutupe\b|\byou-tube\b", re.I), "youtube"),
              (re.compile(r"\bg\s+mail\b", re.I), "gmail"),
              (re.compile(r"\bwhats\s+app\b", re.I), "whatsapp"),
              (re.compile(r"\bcrome\b|\bchorme\b|\bchrom\b|\bcrhome\b", re.I), "chrome"),
              (re.compile(r"\bspotifi\b|\bspotifay\b", re.I), "spotify"))
_CORRECTION = re.compile(
    r"^(?:(?:actually|no|nope|nah|sorry|wait|hold\s+on|oops|i\s+meant|i\s+mean|instead|not\s+that|rather|"
    r"correction|change\s+that\s+to|make\s+that|scratch\s+that|never\s*mind)\b[\s,.:;!\-]*)+", re.I)


def clean_utterance(text: str, keep_markers: bool = False) -> str:
    """'Hey Jarvis, jarvis, please open you tube.' -> 'open youtube'. Keeps the user's own casing."""
    t = re.sub(r"\s+", " ", text.replace("\u2019", "'").strip()).strip(" .!?,;:")
    for _ in range(6):                                   # wake words may be repeated or mixed with fillers
        before = t
        t = _LEAD_WAKE.sub("", t).strip()
        t = (_LEAD_FILLER_KEEP if keep_markers else _LEAD_FILLER).sub("", t).strip()
        if t == before:
            break
    for _ in range(4):
        before = t
        t = _TRAIL_FILLER.sub("", _TRAIL_WAKE.sub("", t)).strip(" .!?,;:")
        if t == before:
            break
    for pattern, replacement in _SPELLINGS:
        t = pattern.sub(replacement, t)
    return t


def strip_correction(text: str) -> tuple[bool, str]:
    """'Actually, use my college profile' -> (True, 'use my college profile')."""
    t = clean_utterance(text, keep_markers=True)
    m = _CORRECTION.match(t)
    if not m:
        return False, t
    return True, t[m.end():].strip(" .!?,;:")
