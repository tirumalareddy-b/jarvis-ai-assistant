"""Voice settings that can be changed while JARVIS runs: language, voice, speed, pitch.

Saved in data/voice_prefs.json so they survive a restart. Voices are Microsoft Edge neural voices
(free, no API key) - the names below are the preferred ones; if Microsoft renames one, the speaker
automatically picks another voice of the same language and gender.
"""
import json
import re
import threading
from dataclasses import asdict, dataclass, field

from config import settings

# key -> display name, voices [(edge voice, gender)], what JARVIS says to test it
LANGUAGES: dict[str, dict] = {
    "english": {"name": "English", "voices": [
        ("en-US-JennyNeural", "female"), ("en-US-AriaNeural", "female"),
        ("en-IN-NeerjaNeural", "female"), ("en-GB-SoniaNeural", "female"),
        ("en-US-GuyNeural", "male"), ("en-IN-PrabhatNeural", "male")],
        "sample": "Hello, I am Jarvis. This is how I sound now."},
    "hindi": {"name": "Hindi", "voices": [("hi-IN-SwaraNeural", "female"), ("hi-IN-MadhurNeural", "male")],
              "sample": "नमस्ते, मैं जार्विस हूँ। आप मुझसे हिंदी में बात कर सकते हैं।"},
    "telugu": {"name": "Telugu", "voices": [("te-IN-ShrutiNeural", "female"), ("te-IN-MohanNeural", "male")],
               "sample": "నమస్కారం, నేను జార్విస్. మీరు నాతో తెలుగులో మాట్లాడవచ్చు."},
    "tamil": {"name": "Tamil", "voices": [("ta-IN-PallaviNeural", "female"), ("ta-IN-ValluvarNeural", "male")],
              "sample": "வணக்கம், நான் ஜார்விஸ். நீங்கள் என்னுடன் தமிழில் பேசலாம்."},
    "kannada": {"name": "Kannada", "voices": [("kn-IN-SapnaNeural", "female"), ("kn-IN-GaganNeural", "male")],
                "sample": "ನಮಸ್ಕಾರ, ನಾನು ಜಾರ್ವಿಸ್. ನೀವು ನನ್ನೊಂದಿಗೆ ಕನ್ನಡದಲ್ಲಿ ಮಾತನಾಡಬಹುದು."},
    "malayalam": {"name": "Malayalam", "voices": [("ml-IN-SobhanaNeural", "female"), ("ml-IN-MidhunNeural", "male")],
                  "sample": "നമസ്കാരം, ഞാൻ ജാർവിസ് ആണ്. നിങ്ങൾക്ക് എന്നോട് മലയാളത്തിൽ സംസാരിക്കാം."},
    "marathi": {"name": "Marathi", "voices": [("mr-IN-AarohiNeural", "female"), ("mr-IN-ManoharNeural", "male")],
                "sample": "नमस्कार, मी जार्विस आहे. तुम्ही माझ्याशी मराठीत बोलू शकता."},
    "bengali": {"name": "Bengali", "voices": [("bn-IN-TanishaaNeural", "female"), ("bn-IN-BashkarNeural", "male")],
                "sample": "নমস্কার, আমি জার্ভিস। আপনি আমার সঙ্গে বাংলায় কথা বলতে পারেন।"},
    "gujarati": {"name": "Gujarati", "voices": [("gu-IN-DhwaniNeural", "female"), ("gu-IN-NiranjanNeural", "male")],
                 "sample": "નમસ્તે, હું જાર્વિસ છું. તમે મારી સાથે ગુજરાતીમાં વાત કરી શકો છો."},
    "urdu": {"name": "Urdu", "voices": [("ur-IN-GulNeural", "female"), ("ur-IN-SalmanNeural", "male")],
             "sample": "السلام علیکم، میں جارویس ہوں۔ آپ مجھ سے اردو میں بات کر سکتے ہیں۔"},
    "spanish": {"name": "Spanish", "voices": [("es-ES-ElviraNeural", "female"), ("es-ES-AlvaroNeural", "male")],
                "sample": "Hola, soy Jarvis. Así es como hablo ahora."},
    "french": {"name": "French", "voices": [("fr-FR-DeniseNeural", "female"), ("fr-FR-HenriNeural", "male")],
               "sample": "Bonjour, je suis Jarvis. Voici ma voix."},
    "german": {"name": "German", "voices": [("de-DE-KatjaNeural", "female"), ("de-DE-ConradNeural", "male")],
               "sample": "Hallo, ich bin Jarvis. So klinge ich jetzt."},
    "japanese": {"name": "Japanese", "voices": [("ja-JP-NanamiNeural", "female"), ("ja-JP-KeitaNeural", "male")],
                 "sample": "こんにちは、ジャービスです。これが私の声です。"},
    "arabic": {"name": "Arabic", "voices": [("ar-SA-ZariyahNeural", "female"), ("ar-SA-HamedNeural", "male")],
               "sample": "مرحبا، أنا جارفيس. هذا هو صوتي الآن."},
}
ALIASES = {"hinglish": "hindi", "telegu": "telugu", "telagu": "telugu", "tamizh": "tamil",
           "kanada": "kannada", "malayali": "malayalam", "bangla": "bengali", "eng": "english"}


def language_code(language: str) -> str:
    """'telugu' -> 'te' (taken from its voice name te-IN-ShrutiNeural)."""
    return LANGUAGES[language]["voices"][0][0].split("-")[0]


def language_key(word: str) -> str | None:
    """Exact name, common spelling, or a close mis-hearing ('teluge', 'telagu', 'tamizh')."""
    import difflib
    w = word.strip().lower()
    w = ALIASES.get(w, w)
    if w in LANGUAGES:
        return w
    if len(w) >= 4:
        close = difflib.get_close_matches(w, list(LANGUAGES), n=1, cutoff=0.72)
        if close:
            return close[0]
    return None


@dataclass
class Prefs:
    language: str = "english"            # the language JARVIS replies and speaks in
    mother_tongue: str = ""              # remembered for "speak in my mother tongue"
    voices: dict = field(default_factory=dict)   # language -> chosen voice name
    rate: int = 0                        # speed, percent: -50 .. +50
    pitch: int = 0                       # pitch, Hz: -30 .. +30
    tip_shown: bool = False              # the "stays until you change it back" hint is said only once
    engine: str = "auto"                 # auto | elevenlabs | edge   (changed by voice command, no restart)
    el_stability: float | None = None    # ElevenLabs overrides; None = value from .env
    el_style: float | None = None
    mic_sensitivity: float | None = None  # None = JARVIS_MIC_SENSITIVITY from .env

    def voice_list(self, language: str | None = None) -> list[tuple[str, str]]:
        return LANGUAGES[language or self.language]["voices"]

    def voice_for(self, language: str | None = None) -> str:
        lang = language or self.language
        names = [v for v, _ in LANGUAGES[lang]["voices"]]
        chosen = self.voices.get(lang)
        return chosen if chosen in names else names[0]       # first voice of each list is female

    def gender_of(self, voice: str) -> str:
        for lang in LANGUAGES.values():
            for name, gender in lang["voices"]:
                if name == voice:
                    return gender
        return "female"


_lock = threading.Lock()
_prefs: Prefs | None = None
PATH = settings.DATA_DIR / "voice_prefs.json"


def get() -> Prefs:
    global _prefs
    with _lock:
        if _prefs is None:
            _prefs = Prefs()
            try:
                raw = json.loads(PATH.read_text(encoding="utf-8"))
                known = {k: v for k, v in raw.items() if k in Prefs.__dataclass_fields__}
                _prefs = Prefs(**known)
                if _prefs.language not in LANGUAGES:
                    _prefs.language = "english"
            except (OSError, ValueError, TypeError):
                pass
        return _prefs


def save() -> None:
    try:
        PATH.write_text(json.dumps(asdict(get()), ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def reset_for_tests(prefs: Prefs | None = None) -> None:
    global _prefs
    _prefs = prefs


def is_latin(text: str) -> bool:
    """True when most letters are Latin (English, Spanish, French...) and not Indic/Arabic/CJK."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return True
    latin = sum(1 for c in letters if ord(c) < 0x250)
    return latin / len(letters) >= 0.6


_SCRIPTS = (("telugu", 0x0C00, 0x0C7F), ("kannada", 0x0C80, 0x0CFF), ("tamil", 0x0B80, 0x0BFF),
            ("malayalam", 0x0D00, 0x0D7F), ("bengali", 0x0980, 0x09FF), ("gujarati", 0x0A80, 0x0AFF),
            ("hindi", 0x0900, 0x097F), ("urdu", 0x0600, 0x06FF), ("japanese", 0x3040, 0x30FF),
            ("japanese", 0x4E00, 0x9FFF))


def language_for_script(text: str) -> str | None:
    """Which language a piece of text is written in, judged by its script ('నేను' -> 'telugu')."""
    counts: dict[str, int] = {}
    for ch in text:
        code = ord(ch)
        for name, lo, hi in _SCRIPTS:
            if lo <= code <= hi:
                counts[name] = counts.get(name, 0) + 1
                break
    return max(counts, key=counts.get) if counts else None


# --------------------------------------------------------------------------- which voice speaks what
# Native names, shown on the voice-test buttons.
NATIVE_NAMES = {"english": "English", "hindi": "हिन्दी", "telugu": "తెలుగు", "tamil": "தமிழ்", "kannada": "ಕನ್ನಡ",
                "malayalam": "മലയാളം", "marathi": "मराठी", "bengali": "বাংলা", "gujarati": "ગુજરાતી",
                "urdu": "اردو", "spanish": "Español", "french": "Français", "german": "Deutsch",
                "japanese": "日本語", "arabic": "العربية"}


@dataclass(frozen=True)
class Segment:
    """One piece of text and the voice that must read it."""
    text: str
    language: str        # key of LANGUAGES, e.g. "telugu"
    voice: str           # Edge neural voice, e.g. "te-IN-ShrutiNeural"


_SENTENCE_END = re.compile(r"(?<=[.!?\u0964\u0965\u06d4\u3002])\s+")
_URDU_ONLY = set("\u0679\u0688\u0691\u06BA\u06D2\u06BE\u06AF\u0686\u067E\u0698\u06C1\u06D3")
# words that only one of these Latin-script languages uses (so English is not mistaken for them)
_LATIN_MARKERS = {
    "spanish": {"el", "los", "las", "una", "soy", "estoy", "hola", "gracias", "que", "por", "para", "con",
                "cómo", "está", "puedo", "ayudar", "estás", "bien", "usted"},
    "french": {"le", "les", "une", "je", "suis", "vous", "bonjour", "merci", "est", "pour", "avec", "comment",
               "puis", "aider", "très", "bien", "oui", "nous"},
    "german": {"der", "die", "das", "ich", "bin", "und", "nicht", "ist", "ein", "eine", "hallo", "danke", "wie",
               "kann", "helfen", "mit", "ja", "nein", "sie"},
}
_ACCENTS = {"spanish": set("áéíóúñ¿¡"), "french": set("àâçèéêëîïôùûœ"), "german": set("äöüß")}


_SCRIPT_FAMILIES = ({"hindi", "marathi"}, {"urdu", "arabic"})      # languages that share one script


def _script_language(text: str, prefs: "Prefs", hint: str | None = None) -> str | None:
    """The language a non-Latin piece of text is written in, judged ONLY by its letters.
    Devanagari is Hindi unless the user chose Marathi; Arabic script is Urdu or Arabic.
    A voice-test button passes `hint` (e.g. "marathi") to settle languages that share a script."""
    found = language_for_script(text)
    if hint and found and any(found in fam and hint in fam for fam in _SCRIPT_FAMILIES):
        return hint
    if found == "hindi" and prefs.language == "marathi":
        return "marathi"
    if found == "urdu":
        if prefs.language in ("urdu", "arabic"):
            return prefs.language
        return "urdu" if any(c in _URDU_ONLY for c in text) else "arabic"
    return found


def _latin_language(text: str, prefs: "Prefs", hint: str | None) -> str:
    """Latin letters are English, unless a voice test names a language, or the user chose Spanish /
    French / German and the sentence really contains words of that language."""
    if hint:
        return hint
    lang = prefs.language
    if lang in _LATIN_MARKERS:
        words = re.findall(r"[^\W\d_]+", text.lower())
        if any(c in _ACCENTS[lang] for c in text.lower()):
            return lang
        if words and sum(w in _LATIN_MARKERS[lang] for w in words) / len(words) >= 0.2:
            return lang
    return "english"


def _token_language(token: str, prefs: "Prefs", hint: str | None = None) -> str | None:
    """None = neutral (digits, punctuation). Any non-Latin letter makes the whole token that
    language, so 'YouTubeలో' (English word + Telugu ending) is Telugu, as a Telugu speaker writes it."""
    script = _script_language(token, prefs, hint)
    if script:
        return script
    return "latin" if any(c.isalpha() for c in token) else None


def _runs(sentence: str, prefs: "Prefs", hint: str | None = None) -> list[list]:
    """[[language, [tokens]]] in reading order, with short English words kept inside Telugu/Hindi/...
    sentences so a brand name such as 'Chrome' does not break the flow."""
    tokens = sentence.split()
    langs = [_token_language(t, prefs, hint) for t in tokens]
    last = None
    for i, lang in enumerate(langs):                      # digits/punctuation follow the word before
        if lang is None:
            langs[i] = last
        else:
            last = lang
    nxt = None
    for i in range(len(langs) - 1, -1, -1):               # ... or the word after, at the start
        if langs[i] is None:
            langs[i] = nxt
        else:
            nxt = langs[i]
    runs: list[list] = []
    for token, lang in zip(tokens, langs):
        lang = lang or "latin"
        if runs and runs[-1][0] == lang:
            runs[-1][1].append(token)
        else:
            runs.append([lang, [token]])
    # A sentence that is mostly Telugu/Hindi/... (two or more such words) keeps its short English words
    # (names like "Chrome") in the same voice. One lone Indic word inside an English sentence does NOT
    # drag the English words along: it gets its own voice.
    if sum(len(t) for lang, t in runs if lang != "latin") >= 2:
        for i, (lang, toks) in enumerate(runs):
            if lang == "latin" and len(toks) <= 2:
                for j in (i - 1, i + 1):
                    if 0 <= j < len(runs) and runs[j][0] != "latin":
                        runs[i][0] = runs[j][0]
                        break
    merged: list[list] = []
    for lang, toks in runs:
        if merged and merged[-1][0] == lang:
            merged[-1][1].extend(toks)
        else:
            merged.append([lang, list(toks)])
    return merged


def plan_segments(text: str, prefs: "Prefs | None" = None, language_hint: str | None = None,
                  max_chars: int = 220) -> list[Segment]:
    """Cut text into pieces and decide, from the LETTERS of each piece, which language reads it.
    The saved language never overrides what is actually written: Telugu letters always get a Telugu
    voice, Hindi letters a Hindi voice, and so on. Mixed sentences keep their word order."""
    prefs = prefs or get()
    pieces: list[tuple[str, str]] = []
    for sentence in _SENTENCE_END.split(text.strip()):
        if not sentence.strip():
            continue
        for lang, toks in _runs(sentence, prefs, language_hint):
            chunk = " ".join(toks)
            if lang == "latin":
                lang = _latin_language(chunk, prefs, language_hint)
            if lang not in LANGUAGES:
                lang = "english"
            if pieces and pieces[-1][0] == lang and len(pieces[-1][1]) + len(chunk) + 1 <= max_chars:
                pieces[-1] = (lang, pieces[-1][1] + " " + chunk)
            else:
                pieces.append((lang, chunk))
    return [Segment(chunk, lang, prefs.voice_for(lang)) for lang, chunk in pieces]
