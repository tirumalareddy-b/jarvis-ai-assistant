"""Words the speech recogniser should expect: your Chrome profile names, installed app names, site names.

Whisper guesses far better when it is told that 'Jayadeep' and 'Spotify' are likely words, so
"open youtube in jayadeep college profile" stops turning into nonsense. Built from real data on your PC
(Chrome's profile list, the Start menu); nothing is invented, and if a source is unavailable it is skipped.
"""
import re
import sys
import time

from config import settings
from core.logger import get_logger

log = get_logger("jarvis.vocabulary")
_BASE = ["Jarvis", "open", "Chrome", "YouTube", "Gmail", "Spotify", "profile", "college", "personal", "search",
         "WhatsApp", "VS Code", "GitHub", "Telugu"]
_cache: dict = {"at": 0.0, "words": []}
_TTL = 600.0


def _profile_words() -> list[str]:
    from tools import browser_tools
    words: list[str] = []
    for info in browser_tools.chrome_profiles().values():
        for field in (info.get("google_name", ""), info.get("name", "")):
            if field and "." not in field:                    # skip 'scds.saiuniversity.edu.in'
                words.append(field)
    return words


def _app_words() -> list[str]:
    from tools import application_tools
    return [a.name for a in application_tools.installed_apps()][:60]


def vocabulary(refresh: bool = False) -> list[str]:
    """Distinct words/names, most useful first. Cached for ten minutes."""
    if not refresh and _cache["words"] and time.monotonic() - _cache["at"] < _TTL:
        return _cache["words"]
    words = list(_BASE)
    if sys.platform == "win32":
        for source in (_profile_words, _app_words):
            try:
                words += source()
            except Exception as exc:                          # a missing Chrome or Start menu is fine
                log.info("Vocabulary source %s unavailable: %s", getattr(source, "__name__", "?"), exc)
    seen, unique = set(), []
    for w in words:
        key = re.sub(r"\s+", " ", w).strip()
        if key and key.lower() not in seen:
            seen.add(key.lower())
            unique.append(key)
    _cache.update(at=time.monotonic(), words=unique)
    return unique


def speech_hint(max_chars: int = 480) -> str:
    """The text given to Whisper as 'words you may hear' (it accepts roughly 220 tokens)."""
    if not settings.VOICE_VOCABULARY:
        return "Jarvis, open Chrome, search YouTube."
    hint = ""
    for w in vocabulary():
        if len(hint) + len(w) + 2 > max_chars:
            break
        hint += w + ", "
    return hint.rstrip(", ") + "."
