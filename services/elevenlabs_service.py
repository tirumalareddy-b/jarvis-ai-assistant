"""ElevenLabs text-to-speech (optional). Uses only the Python standard library.

Needs an ElevenLabs account (paid or free credits), an API key and a voice ID, both in .env.
Every failure is turned into a short, honest reason; the caller then falls back to Microsoft voices.
The API key is never logged, never put in an error message and never shown anywhere.
"""
import hashlib
import json
import shutil
import time
import urllib.error
import urllib.request
from pathlib import Path

from config import settings
from core.logger import get_logger, redact

log = get_logger("jarvis.elevenlabs")
_API = "https://api.elevenlabs.io/v1"
_urlopen = urllib.request.urlopen          # tests replace this, so no test ever calls the real service


class ElevenLabsError(Exception):
    """kind: config | auth | quota | voice | bad_request | rate | server | network | timeout | audio"""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(redact(message))
        self.kind = kind
        self.user_message = redact(message)

    @property
    def retryable(self) -> bool:
        return self.kind in ("rate", "server", "network", "timeout")

    @property
    def permanent(self) -> bool:
        """Retrying will not help until the user changes something (key, voice ID, plan)."""
        return self.kind in ("config", "auth", "quota", "voice", "bad_request")


# --------------------------------------------------------------------------- configuration
def voice_id_for(language: str) -> str:
    return settings.ELEVENLABS_VOICE_IDS.get(language, "") or settings.ELEVENLABS_VOICE_ID


def model_for(language: str) -> str:
    return settings.ELEVENLABS_MODELS.get(language) or "eleven_multilingual_v2"


def configured(language: str = "english") -> bool:
    return bool(settings.ELEVENLABS_API_KEY and voice_id_for(language))


def any_configured() -> bool:
    return bool(settings.ELEVENLABS_API_KEY and (settings.ELEVENLABS_VOICE_ID
                                                 or any(settings.ELEVENLABS_VOICE_IDS.values())))


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def voice_settings(model: str, prefs=None) -> dict:
    """Stability, similarity, style and speed. 'speak faster/slower' (prefs.rate) changes the speed;
    the Eleven v3 model only accepts stability 0 / 0.5 / 1 and has no speed control."""
    stability = settings.ELEVENLABS_STABILITY
    style = settings.ELEVENLABS_STYLE
    rate = 0
    if prefs is not None:
        stability = stability if prefs.el_stability is None else prefs.el_stability
        style = style if prefs.el_style is None else prefs.el_style
        rate = prefs.rate
    stability, style = _clamp(stability, 0.0, 1.0), _clamp(style, 0.0, 1.0)
    if model.startswith("eleven_v3"):
        return {"stability": min((0.0, 0.5, 1.0), key=lambda v: abs(v - stability))}
    return {"stability": round(stability, 2),
            "similarity_boost": round(_clamp(settings.ELEVENLABS_SIMILARITY, 0.0, 1.0), 2),
            "style": round(style, 2),
            "use_speaker_boost": settings.ELEVENLABS_SPEAKER_BOOST,
            "speed": round(_clamp(settings.ELEVENLABS_SPEED * (1 + rate / 100), 0.7, 1.2), 2)}


# --------------------------------------------------------------------------- audio cache
def cacheable(text: str) -> bool:
    """Only short, ordinary phrases are cached; anything that looks private is never stored."""
    lowered = text.lower()
    digits = sum(c.isdigit() for c in text)
    private = "@" in text or digits >= 6 or any(w in lowered for w in ("password", "otp", "token", "passcode"))
    return settings.ELEVENLABS_CACHE and len(text) <= 300 and not private


def _cache_file(text: str, voice: str, model: str, vs: dict) -> Path:
    blob = json.dumps([text, voice, model, vs, settings.ELEVENLABS_OUTPUT_FORMAT], sort_keys=True, ensure_ascii=False)
    return settings.TTS_CACHE_DIR / (hashlib.sha256(blob.encode("utf-8")).hexdigest()[:40] + ".mp3")


def _prune_cache() -> None:
    try:
        files = sorted(settings.TTS_CACHE_DIR.glob("*.mp3"), key=lambda f: f.stat().st_mtime)
        total = sum(f.stat().st_size for f in files)
        limit = settings.ELEVENLABS_CACHE_MB * 1024 * 1024
        while files and total > limit:
            oldest = files.pop(0)
            total -= oldest.stat().st_size
            oldest.unlink(missing_ok=True)
    except OSError as exc:
        log.warning("Could not tidy the voice cache: %s", exc)


def cache_stats() -> tuple[int, float]:
    try:
        files = list(settings.TTS_CACHE_DIR.glob("*.mp3"))
        return len(files), sum(f.stat().st_size for f in files) / 1024 / 1024
    except OSError:
        return 0, 0.0


def clear_cache() -> int:
    count = 0
    for f in settings.TTS_CACHE_DIR.glob("*.mp3"):
        f.unlink(missing_ok=True)
        count += 1
    return count


# --------------------------------------------------------------------------- HTTP
def _explain_http(code: int, body: bytes) -> ElevenLabsError:
    detail, status = "", ""
    try:
        data = json.loads(body.decode("utf-8", "replace"))
        d = data.get("detail", data)
        if isinstance(d, dict):
            status, detail = str(d.get("status", "")), str(d.get("message", ""))
        else:
            detail = str(d)
    except (ValueError, AttributeError):
        pass
    detail = redact(detail)[:140]
    if code == 401 and "quota" in status.lower():
        return ElevenLabsError("quota", "your ElevenLabs character quota is used up (check your plan on elevenlabs.io)")
    if code in (401, 403):
        return ElevenLabsError("auth", "ElevenLabs rejected the API key (check ELEVENLABS_API_KEY in .env"
                               + (f"; it said: {detail}" if detail else "") + ")")
    if code == 402:
        return ElevenLabsError("quota", "this voice needs a paid ElevenLabs plan or more credits")
    if code == 404:
        return ElevenLabsError("voice", "ElevenLabs does not know that voice ID (check ELEVENLABS_VOICE_ID in .env)")
    if code == 422:
        return ElevenLabsError("bad_request", "ElevenLabs refused the request settings" + (f" ({detail})" if detail else ""))
    if code == 400:
        return ElevenLabsError("bad_request", "ElevenLabs refused the request" + (f" ({detail})" if detail else ""))
    if code == 429:
        return ElevenLabsError("rate", "ElevenLabs is busy or rate-limiting (too many requests at once)")
    if code >= 500:
        return ElevenLabsError("server", f"the ElevenLabs service had a problem (HTTP {code})")
    return ElevenLabsError("bad_request", f"unexpected ElevenLabs answer (HTTP {code})")


def _request(method: str, url: str, body: dict | None, accept: str) -> bytes:
    headers = {"xi-api-key": settings.ELEVENLABS_API_KEY, "Accept": accept, "User-Agent": "JARVIS-desktop-assistant"}
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with _urlopen(req, timeout=settings.ELEVENLABS_TIMEOUT) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        raise _explain_http(exc.code, exc.read() if hasattr(exc, "read") else b"") from None
    except (TimeoutError, OSError) as exc:                    # URLError is an OSError too
        reason = getattr(exc, "reason", exc)
        if isinstance(exc, TimeoutError) or "timed out" in str(reason).lower():
            raise ElevenLabsError("timeout", "ElevenLabs took too long to answer") from None
        raise ElevenLabsError("network", "ElevenLabs could not be reached (is the internet on?)") from None


def _looks_like_mp3(data: bytes) -> bool:
    return len(data) > 800 and (data[:3] == b"ID3" or (data[0] == 0xFF and data[1] & 0xE0 == 0xE0))


def synthesize(text: str, language: str, path: str, prefs=None) -> str:
    """Write the spoken text to `path` as an mp3. Returns 'cache' or 'api'. Raises ElevenLabsError."""
    if not configured(language):
        raise ElevenLabsError("config", "ElevenLabs is not set up (add ELEVENLABS_API_KEY and ELEVENLABS_VOICE_ID to .env)")
    voice, model = voice_id_for(language), model_for(language)
    vs = voice_settings(model, prefs)
    cached = _cache_file(text, voice, model, vs) if cacheable(text) else None
    if cached is not None and cached.exists():
        shutil.copyfile(cached, path)
        cached.touch()
        return "cache"
    url = f"{_API}/text-to-speech/{voice}?output_format={settings.ELEVENLABS_OUTPUT_FORMAT}"
    body = {"text": text, "model_id": model, "voice_settings": vs}
    last: ElevenLabsError | None = None
    for attempt in range(2):                                   # one safe retry for temporary problems
        try:
            audio = _request("POST", url, body, "audio/mpeg")
            if not _looks_like_mp3(audio):
                raise ElevenLabsError("audio", "ElevenLabs answered with something that is not audio")
            break
        except ElevenLabsError as exc:
            last = exc
            if not exc.retryable or attempt == 1:
                log.warning("ElevenLabs failed (%s): %s", exc.kind, exc.user_message)
                raise
            time.sleep(0.4)
    else:                                                      # pragma: no cover
        raise last or ElevenLabsError("server", "unknown ElevenLabs problem")
    Path(path).write_bytes(audio)
    if cached is not None:
        try:
            settings.TTS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, cached)
            _prune_cache()
        except OSError as exc:
            log.warning("Could not cache the audio: %s", exc)
    return "api"


# --------------------------------------------------------------------------- checks for the user
def mask(value: str) -> str:
    return (value[:4] + "…") if value else "(none)"


def status_text(prefs=None) -> str:
    """What is configured, WITHOUT showing the key. Measured from the settings, no network."""
    lines = ["ElevenLabs: API key " + ("set (hidden)" if settings.ELEVENLABS_API_KEY else "MISSING - add ELEVENLABS_API_KEY to .env")]
    if settings.ELEVENLABS_VOICE_ID:
        lines.append(f"  default voice ID: {mask(settings.ELEVENLABS_VOICE_ID)}")
    for lang, vid in settings.ELEVENLABS_VOICE_IDS.items():
        if vid:
            lines.append(f"  {lang} voice ID: {mask(vid)}  model: {model_for(lang)}")
    if not any_configured():
        lines.append("  no voice ID yet: copy it from elevenlabs.io > Voices > your voice > ID, into ELEVENLABS_VOICE_ID")
    engine = getattr(prefs, "engine", "auto")
    lines.append(f"  engine choice: {engine} (auto = ElevenLabs when set up, otherwise Microsoft voices)")
    count, mb = cache_stats()
    lines.append(f"  audio cache: {count} phrases, {mb:.1f} MB (limit {settings.ELEVENLABS_CACHE_MB} MB)"
                 if settings.ELEVENLABS_CACHE else "  audio cache: off")
    return "\n".join(lines)


def check(language: str = "english") -> tuple[bool, str]:
    """A REAL call to ElevenLabs: does this key know this voice? (Uses no characters.)"""
    if not settings.ELEVENLABS_API_KEY:
        return False, "No API key: add ELEVENLABS_API_KEY to .env."
    voice = voice_id_for(language)
    if not voice:
        return False, f"No voice ID for {language}: add ELEVENLABS_VOICE_ID (or ELEVENLABS_VOICE_ID_{language.upper()}) to .env."
    try:
        info = json.loads(_request("GET", f"{_API}/voices/{voice}", None, "application/json").decode("utf-8"))
    except ElevenLabsError as exc:
        if exc.kind == "auth" and "permission" in exc.user_message.lower():
            return True, ("The key works for speaking but is not allowed to look voices up "
                          "(that is fine). Run: python voice_check.py elevenlabs to hear it.")
        return False, f"ElevenLabs problem: {exc.user_message}"
    except ValueError:
        return False, "ElevenLabs answered with something unreadable."
    return True, f"Connected. Voice found: '{info.get('name', 'unnamed')}' (model for {language}: {model_for(language)})."
