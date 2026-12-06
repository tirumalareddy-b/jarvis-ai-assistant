"""Spoken/typed commands that change JARVIS's own voice: language, male/female, speed, pitch."""
import re

from config import settings
from services import voice_prefs as vp


def reply_language_note() -> str:
    """Standing instruction for the AI brain, added to its system prompt on every message, so it
    knows which language the user chose and keeps to it until the user asks for another one."""
    from services import translate_service
    p = vp.get()
    if p.language == "english":
        return ""
    name = vp.LANGUAGES[p.language]["name"]
    if translate_service.available():
        # the answer is written in English and then translated automatically
        return (f" LANGUAGE RULE: the user chose to talk in {name} and wants you to keep doing so until they "
                f"ask for another language. Your English answers are translated into {name} automatically, "
                "so write short, plain, natural English sentences that translate well. Never mention this "
                "rule, translation, or which language you are using unless the user asks.")
    return (f" LANGUAGE RULE: the user chose to talk in {name} and wants you to keep doing so until they ask "
            f"for another language. Always answer in {name}, written in its own native script, in short, simple "
            "sentences, because your answers are read aloud. Keep code, file names and app names exactly as "
            "they are. Never mention this rule unless the user asks.")


def _voices_text() -> str:
    p = vp.get()
    lines = [f"Language: {vp.LANGUAGES[p.language]['name']} | speed {p.rate:+d}% | pitch {p.pitch:+d}Hz",
             f"Voices for {vp.LANGUAGES[p.language]['name']} (say 'use voice 2' or 'male voice'):"]
    current = p.voice_for()
    for i, (name, gender) in enumerate(p.voice_list(), 1):
        lines.append(f"  {i}. {name.split('-', 2)[2].replace('Neural', '')} ({gender})"
                     + ("  <- now" if name == current else ""))
    lines.append("Languages: " + ", ".join(v["name"] for v in vp.LANGUAGES.values()))
    lines.append("Say 'speak telugu', 'speak english', 'my mother tongue is telugu', "
                 "'speak slower', 'voice pitch higher'.")
    return "\n".join(lines)


def _set_language(key: str) -> str:
    p = vp.get()
    p.language = key
    vp.save()
    return vp.LANGUAGES[key]["sample"]


_VERBS = {"speak", "talk", "reply", "answer", "respond", "converse", "chat", "switch", "change", "use", "set"}
_LEAD = re.compile(r"^(?:(?:i\s+want\s+you\s+to|can\s+you|could\s+you|would\s+you|will\s+you|you\s+(?:should|can|must)|"
                   r"please|ok(?:ay)?|now|for\s+now|just|so|and|then|hey|jarvis|from\s+now(?:\s+on)?)\b[,\s]*)+")
# a complaint, a question or a negation is never a request to switch language
_NOT_A_REQUEST = re.compile(r"\b(?:not|never|no|didn'?t|did\s+not|don'?t|do\s+not|dont|didnt|isn'?t|wasn'?t|won'?t|can'?t|"
                            r"cannot|why|what|how|who|when|where|which|said|told|asked)\b|\?")
_NOT_A_LANGUAGE_REQUEST = re.compile(r"\b(?:about|regarding|open|search|play|translate|write|explain|mean|means|"
                                     r"movie|movies|song|songs|video|videos|news|say)\b")


def _language_request(low: str) -> str | None:
    """Understands 'speak telugu', 'speak me in teluge', 'ok for now talk in only telugu',
    'reply in hindi', 'change language to tamil', 'telugu voice'.
    NOT 'say i love you in telugu' (a translation) and NOT 'i didnt say speak in english' (a complaint)."""
    low = re.split(r"\b(?:until|untill|untl|till|unless)\b", low)[0].strip(" ,")   # '... until i say english'
    if _NOT_A_LANGUAGE_REQUEST.search(low) or _NOT_A_REQUEST.search(low) or len(low.split()) > 10:
        return None
    words = re.findall(r"[a-z]+", low)
    if re.match(r"^\w+\s+(?:voice|language)$", low):
        return vp.language_key(words[0])
    body = _LEAD.sub("", low).strip()
    first = re.match(r"[a-z]+", body)
    if not first or first.group(0) not in _VERBS:
        return None                                  # the sentence must START with the action
    body_words = re.findall(r"[a-z]+", body)
    for i, w in enumerate(body_words):
        if w in ("in", "into", "only", "to", "language", "speak", "talk") and i + 1 < len(body_words):
            key = vp.language_key(body_words[i + 1]) or (
                vp.language_key(body_words[i + 2])
                if body_words[i + 1] in ("only", "the") and i + 2 < len(body_words) else None)
            if key:
                return key
    if len(body_words) == 2:                         # 'speak telugu'
        return vp.language_key(body_words[1])
    return None


def _clamp(n: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, n))


def handle(text: str) -> str | None:
    """Return a reply if `text` is a voice command, else None."""
    low = re.sub(r"^(?:hey\s+)?(?:jarvis[\s,]+)?(?:please\s+)?", "", text.strip().lower().strip(" .!?"))
    p = vp.get()

    if re.match(r"^(?:list\s+|show\s+)?(?:my\s+)?(?:voices?|voice\s+(?:list|options|settings)|languages)$", low):
        return _voices_text()
    if low in ("test voice", "test your voice", "say something", "how do you sound", "voice test"):
        return vp.LANGUAGES[p.language]["sample"]

    m = re.match(r"^(?:my\s+)?mother\s*tongue\s+(?:is\s+|to\s+)?(\w+)$", low) or \
        re.match(r"^(?:set|save|remember)\s+(?:my\s+)?mother\s*tongue\s+(?:as\s+|to\s+|is\s+)?(\w+)$", low)
    if m:
        key = vp.language_key(m.group(1))
        if not key:
            return f"I do not have a voice for '{m.group(1)}'. Say 'languages' to see the list."
        p.mother_tongue = key
        vp.save()
        return f"Saved. Say 'speak in my mother tongue' and I will talk in {vp.LANGUAGES[key]['name']}."

    if re.match(r"^(?:speak|talk|reply|answer|respond)\s+(?:to\s+me\s+)?(?:in\s+)?my\s+(?:mother\s*tongue|language)$",
                low):
        if not p.mother_tongue:
            return "Tell me your mother tongue first, e.g. 'my mother tongue is telugu'."
        return _set_language(p.mother_tongue)

    key = _language_request(low)
    if key:
        return _set_language(key)

    if re.match(r"^(?:use\s+|switch\s+to\s+|change\s+to\s+|set\s+)?(?:the\s+)?(male|female)\s+voice$", low) or \
            re.match(r"^(?:change|switch|set)\s+(?:the\s+)?voice\s+to\s+(male|female)$", low) or \
            re.match(r"^(?:speak|talk)\s+(?:like\s+a\s+)?(male|female|man|woman|boy|girl)$", low):
        word = re.search(r"(male|female|man|woman|boy|girl)", low).group(1)
        gender = "male" if word in ("male", "man", "boy") else "female"
        for name, g in p.voice_list():
            if g == gender:
                p.voices[p.language] = name
                vp.save()
                return vp.LANGUAGES[p.language]["sample"]
        return f"There is no {gender} voice for {vp.LANGUAGES[p.language]['name']}."

    if low in ("change voice", "next voice", "another voice", "switch voice", "change the voice"):
        names = [n for n, _ in p.voice_list()]
        p.voices[p.language] = names[(names.index(p.voice_for()) + 1) % len(names)]
        vp.save()
        return vp.LANGUAGES[p.language]["sample"]

    m = re.match(r"^(?:use\s+|select\s+|set\s+)?voice\s+(?:number\s+)?(\d+)$", low)
    if m:
        names = [n for n, _ in p.voice_list()]
        n = int(m.group(1))
        if not 1 <= n <= len(names):
            return f"Choose a voice from 1 to {len(names)}. Say 'voices' to see them."
        p.voices[p.language] = names[n - 1]
        vp.save()
        return vp.LANGUAGES[p.language]["sample"]

    m = re.match(r"^(?:speak|talk)\s+(faster|slower|quicker)$|^(?:speed|voice\s+speed)\s+(up|down)$", low)
    if m:
        faster = (m.group(1) or m.group(2)) in ("faster", "quicker", "up")
        p.rate = _clamp(p.rate + (10 if faster else -10), -50, 50)
        vp.save()
        return f"Speed is now {p.rate:+d} percent." if p.language == "english" else vp.LANGUAGES[p.language]["sample"]
    m = re.match(r"^(?:voice\s+)?pitch\s+(higher|lower|up|down)$", low) or \
        re.match(r"^(?:make\s+)?(?:your\s+)?voice\s+(higher|lower|deeper)$", low)
    if m:
        up = m.group(1) in ("higher", "up")
        p.pitch = _clamp(p.pitch + (5 if up else -5), -30, 30)
        vp.save()
        return f"Pitch is now {p.pitch:+d} hertz." if p.language == "english" else vp.LANGUAGES[p.language]["sample"]
    # ----- microphone sensitivity (noisy room / quiet voice) -----
    m = re.match(r"^(?:make\s+)?(?:the\s+|your\s+)?(?:mic(?:rophone)?)\s+(more|less)\s+sensitive$|"
                 r"^mic(?:rophone)?\s+sensitivity\s+(up|down|high|low|normal|[0-9.]+)$", low)
    if m:
        current = p.mic_sensitivity if p.mic_sensitivity is not None else settings.MIC_SENSITIVITY
        word = m.group(1) or m.group(2)
        if word in ("more", "up", "high"):
            value = current * 1.4 if word != "high" else 1.6
        elif word in ("less", "down", "low"):
            value = current / 1.4 if word != "low" else 0.6
        elif word == "normal":
            value = 1.0
        else:
            value = float(word)
        p.mic_sensitivity = round(max(0.5, min(2.0, value)), 2)
        vp.save()
        return f"Microphone sensitivity is now {p.mic_sensitivity:.2f} (0.5 needs loud speech, 2.0 hears whispers and noise)."
    # ----- voice engine: ElevenLabs (main) or Microsoft (fallback), switchable without a restart -----
    from services import elevenlabs_service as el
    if re.match(r"^(?:use|switch\s+to|change\s+to|enable)\s+(?:the\s+)?(?:eleven\s*labs|janaki)(?:\s+voice)?$", low):
        p.engine = "elevenlabs"
        vp.save()
        if el.any_configured():
            return "ElevenLabs voice selected."
        return ("ElevenLabs voice selected, but it is not set up yet: add ELEVENLABS_API_KEY and "
                "ELEVENLABS_VOICE_ID to .env and restart JARVIS. Until then I use the Microsoft voice.")
    if re.match(r"^(?:use|switch\s+to|change\s+to)\s+(?:the\s+)?(?:microsoft|edge|backup|free)(?:\s+voice)?$", low):
        p.engine = "edge"
        vp.save()
        return "Microsoft voice selected."
    if re.match(r"^(?:use|switch\s+to)\s+(?:the\s+)?(?:auto|automatic)(?:\s+voice)?(?:\s+engine)?$", low):
        p.engine = "auto"
        vp.save()
        return "Automatic: ElevenLabs when it is set up, otherwise the Microsoft voice."
    m = re.match(r"^(?:make\s+)?(?:your\s+|the\s+)?voice\s+(more|less)\s+(expressive|emotional)$|"
                 r"^(?:be\s+)?(more|less)\s+(expressive|emotional)$", low)
    if m:
        more = (m.group(1) or m.group(3)) == "more"
        base = p.el_style if p.el_style is not None else settings.ELEVENLABS_STYLE
        p.el_style = round(_clamp(base + (0.15 if more else -0.15), 0.0, 1.0), 2)
        vp.save()
        return f"Expressiveness is now {p.el_style:.2f} (ElevenLabs voice)."
    m = re.match(r"^(?:make\s+)?(?:your\s+|the\s+)?voice\s+(more|less)\s+(stable|steady|consistent)$|"
                 r"^(?:be\s+)?(more|less)\s+(stable|steady|consistent)$", low)
    if m:
        more = (m.group(1) or m.group(3)) == "more"
        base = p.el_stability if p.el_stability is not None else settings.ELEVENLABS_STABILITY
        p.el_stability = round(_clamp(base + (0.15 if more else -0.15), 0.0, 1.0), 2)
        vp.save()
        return f"Stability is now {p.el_stability:.2f} (ElevenLabs voice)."
    if low in ("check voice engine", "voice engine", "voice status", "which voice engine", "voice engine status",
               "is elevenlabs set up", "elevenlabs status"):
        return el.status_text(p)
    if low in ("test elevenlabs", "check elevenlabs", "check elevenlabs connection", "test elevenlabs connection",
               "is elevenlabs working"):
        ok, message = el.check(p.language)
        return ("OK: " if ok else "PROBLEM: ") + message
    if low in ("clear voice cache", "delete voice cache"):
        return f"Deleted {el.clear_cache()} cached voice phrases."
    if low in ("reset voice", "default voice", "normal voice"):
        p.rate = p.pitch = 0
        p.voices.clear()
        p.language = "english"
        vp.save()
        return "Voice reset to the default English voice."
    return None
