"""Translate JARVIS's English answers into the chosen language (free Google Translate web service
through the `deep-translator` package; needs internet). A 3B local model writes poor Telugu,
so JARVIS answers in English and this turns the answer into natural Telugu/Hindi/etc."""
import json
import re
import time
import urllib.request

from core.logger import get_logger

log = get_logger("jarvis.translate")


class TranslateError(Exception):
    """Translation not possible (library missing, offline...). Callers keep the English text."""


_PROTECTED = re.compile(r"(```.*?```|https?://\S+|`[^`]+`)", re.S)
_TAG = re.compile(r"^(\[(?:OK|X)\]\s*\w+:\s*)(.*)$")
_cache: dict[tuple[str, str], str] = {}


FALLBACKS_ENABLED = True          # tests switch this off so they never touch the network


def available() -> bool:
    """Translation is possible: the Microsoft Edge service needs no library, Google needs deep-translator."""
    if FALLBACKS_ENABLED:
        return True
    try:
        import deep_translator  # noqa: F401
        return True
    except ImportError:
        return False


_FENCE = re.compile(r"(```.*?```)", re.S)


def _split(text: str) -> list[tuple[bool, str]]:
    """[(needs_translation, piece)] - code blocks, links and `inline code` stay untouched."""
    parts: list[tuple[bool, str]] = []
    for block in _FENCE.split(text):                       # fenced code first, it spans many lines
        if not block:
            continue
        if _FENCE.fullmatch(block):
            parts.append((False, block))
            continue
        for line_no, line in enumerate(block.split("\n")):
            prefix = ""
            m = _TAG.match(line)
            if m:
                prefix, line = m.group(1), m.group(2)
            if line_no:
                parts.append((False, "\n"))
            if prefix:
                parts.append((False, prefix))
            for piece in _PROTECTED.split(line):
                if piece:
                    protected = bool(_PROTECTED.fullmatch(piece))
                    parts.append((not protected and any(c.isalpha() for c in piece), piece))
    return parts


def _backend(target: str):
    try:
        from deep_translator import GoogleTranslator
    except ImportError as exc:
        raise TranslateError("Translation needs the 'deep-translator' library. Run: "
                             "pip install -r requirements.txt") from exc
    return GoogleTranslator(source="auto", target=target)


_INDIAN = {"te", "hi", "ta", "kn", "ml", "mr", "bn", "gu", "ur"}
_MYMEMORY = {"en": "en-GB", "es": "es-ES", "fr": "fr-FR", "de": "de-DE", "ja": "ja-JP", "ar": "ar-SA"}
_cooldown: dict[str, float] = {}          # provider -> time before which it is skipped
_edge_token = {"value": "", "until": 0.0}


def _google(text: str, target: str) -> str:
    return _backend(target).translate(text)


def _mymemory(text: str, target: str) -> str:
    if len(text) > 450:
        raise ValueError("too long for MyMemory")
    from deep_translator import MyMemoryTranslator
    code = f"{target}-IN" if target in _INDIAN else _MYMEMORY.get(target, target)
    return MyMemoryTranslator(source="en-GB" if target != "en" else "auto", target=code).translate(text)


def _edge(text: str, target: str) -> str:
    """Microsoft Edge's free translator (the same family as the neural voices). No library needed."""
    if time.monotonic() > _edge_token["until"]:
        req = urllib.request.Request("https://edge.microsoft.com/translate/auth",
                                     headers={"User-Agent": "Mozilla/5.0 JARVIS"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            _edge_token["value"] = resp.read().decode("utf-8").strip()
        _edge_token["until"] = time.monotonic() + 480
    url = ("https://api-edge.cognitive.microsofttranslator.com/translate"
           f"?to={target}&api-version=3.0&includeSentenceLength=true")
    req = urllib.request.Request(
        url, data=json.dumps([{"Text": text}]).encode("utf-8"),
        headers={"Authorization": "Bearer " + _edge_token["value"], "Content-Type": "application/json",
                 "User-Agent": "Mozilla/5.0 JARVIS"})
    with urllib.request.urlopen(req, timeout=8) as resp:
        return json.loads(resp.read().decode("utf-8"))[0]["translations"][0]["text"]


def _providers() -> list[tuple[str, object]]:
    if not FALLBACKS_ENABLED:
        return [("google", _google)]
    return [("edge", _edge), ("google", _google), ("mymemory", _mymemory)]


def _translate_piece(text: str, target: str) -> str:
    """Try each free service in turn; one that is rate-limited or offline is skipped for a while."""
    last = "no translator available"
    for name, fn in _providers():
        if _cooldown.get(name, 0) > time.monotonic():
            continue
        try:
            out = fn(text, target)
            if out and out.strip():
                return out
            last = f"{name} gave an empty answer"
        except Exception as exc:
            kind = exc.__class__.__name__
            limited = "TooManyRequests" in kind or "429" in str(exc)
            _cooldown[name] = time.monotonic() + (120 if limited else 15)
            log.warning("Translator %s failed (%s): %s", name, kind, exc)
            last = kind
    raise TranslateError(f"Could not translate right now ({last}). Is the internet on?")


def translate(text: str, target: str) -> str:
    """English (or anything) -> `target` language code such as 'te' or 'hi'."""
    if not text.strip():
        return text
    parts = _split(text)
    todo = [p for need, p in parts if need]
    if not todo:
        return text
    done: dict[str, str] = {}
    for piece in dict.fromkeys(todo):                      # each distinct piece once
        key = (target, piece)
        if key not in _cache:
            lead = piece[:len(piece) - len(piece.lstrip())]
            trail = piece[len(piece.rstrip()):]
            _cache[key] = lead + (_translate_piece(piece.strip(), target) or piece.strip()) + trail
            if len(_cache) > 500:
                _cache.pop(next(iter(_cache)))
        done[piece] = _cache[key]
    return "".join(done[p] if need else p for need, p in parts)


# ---------------------------------------------------------------------------
# Typing Telugu (or Hindi...) with English letters, e.g. "nenu ninnu premistunnanu".
# A small local model cannot read that, so it is first turned into native script with Google's
# free Input Tools service and then translated to English. Needs internet.
# ---------------------------------------------------------------------------
_ENGLISH_WORDS = frozenset("""a an the is are am was were be been to of in on at for with and or but not no yes i you he
she it we they my your me him her us them this that these those what why how who whom when where which can could do does
did will would shall should may might must please hello hi hey hii thanks thank ok okay sorry bye good morning night
evening afternoon love like want need help tell show give make open close play stop pause search find send write read
speak talk say explain mean means meaning about from by as if so then than there here now today tomorrow also just very
more some any all one two three jarvis boss video music song voice language english telugu hindi tamil""".split())


def looks_romanized(text: str) -> bool:
    """Latin letters only, at least two words, and not one common English word among them."""
    words = text.lower().split()
    letters = [c for c in text if c.isalpha()]
    if len(words) < 2 or not letters or any(ord(c) > 127 for c in letters):
        return False
    cleaned = [w.strip(".,!?;:'\"()") for w in words]
    return not any(w in _ENGLISH_WORDS for w in cleaned)


def _http_get_json(url: str):
    import json
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 JARVIS"})
    with urllib.request.urlopen(req, timeout=8) as resp:
        return json.loads(resp.read().decode("utf-8"))


def transliterate(text: str, code: str, fetch=None) -> str:
    """'nenu ninnu premistunnanu' -> 'నేను నిన్ను ప్రేమిస్తున్నాను' (code is 'te', 'hi', 'ta'...)."""
    from urllib.parse import quote
    url = (f"https://inputtools.google.com/request?text={quote(text)}&itc={code}-t-i0-und"
           "&num=1&cp=0&cs=1&ie=utf-8&oe=utf-8&app=jarvis")
    try:
        data = (fetch or _http_get_json)(url)
        if data[0] != "SUCCESS":
            raise ValueError(f"service said {data[0]}")
        native = data[1][0][1][0]
    except Exception as exc:
        log.warning("Transliteration failed: %s", exc)
        raise TranslateError("I could not read that. Is the internet on?") from exc
    return native


def romanized_to_english(text: str, code: str, fetch=None) -> str:
    """Understand Telugu/Hindi typed in English letters by returning its English meaning."""
    return translate(transliterate(text, code, fetch), "en")
