"""Understands browser requests and keeps the PARTS separate: the application (Chrome), the website
(YouTube), the search words (mrbeast) and the Chrome profile (my college profile).

'Open YouTube in my college profile' is NOT an app called 'YouTube in college'. It is
site=youtube, profile=college. The profile text is matched later by the existing profile finder
(typos, college/personal, ambiguity questions), so nothing about profile matching changes.
"""
import difflib
import re
from dataclasses import dataclass, field

from config import settings
from core.utterance import clean_utterance
from tools.browser_tools import SEARCH_URLS, SITES

EMAIL = r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+"
_CATEGORY = r"personal|college|university|school|work|office|study"
_VERB = r"(?:open|launch|start|run|go\s+to|goto|visit|show|bring\s+up|take\s+me\s+to|switch\s+to|use)"

_IN_PROFILE = re.compile(
    rf"\b(?:in|on|with|using|under|from|via|inside)\s+(?:my\s+|the\s+|your\s+)?(?P<p>{EMAIL}|[\w.\- ]+?)\s+"
    r"(?:chrome\s+)?(?:profile|account)\b", re.I)
_PROFILE_TAIL = re.compile(
    rf"\b(?:chrome\s+)?profile\s+(?:of\s+|for\s+|named\s+|called\s+|number\s+)?(?P<p>{EMAIL}|[\w.\-]+(?:\s+[\w.\-]+){{0,2}})$", re.I)
_CATEGORY_CHROME = re.compile(
    rf"\b(?:in|on|with|using)\s+(?:my\s+|the\s+)?(?P<p>{_CATEGORY})\s+(?:chrome|browser|mail|gmail|one)\b", re.I)
_CHROME_CATEGORY = re.compile(
    rf"\b(?:google\s+)?chrome\s+(?:in\s+|with\s+|for\s+)?(?:my\s+|the\s+)?(?P<p>{_CATEGORY})(?:\s+(?:one|account))?$", re.I)
_CATEGORY_END = re.compile(
    rf"\b(?:in|on|with|using)\s+(?:my\s+|the\s+)?(?P<p>{_CATEGORY})(?:\s+(?:one|account))?$", re.I)
_PROFILE_NOUN = re.compile(
    r"^(?:my\s+|the\s+)?(?P<p>[\w.\-]+(?:\s+[\w.\-]+){0,3})\s+(?:chrome\s+)?(?:profile|account)$", re.I)
_APP = re.compile(r"^(?:the\s+)?(?:google\s+)?chrome(?:\s+browser)?$|^(?:the\s+)?(?:web\s+)?browser$", re.I)
_SEARCH = re.compile(
    r"^(?:search|find|look\s+up|google)(?:\s+for)?\s+(?P<q>.+?)(?:\s+(?:on|in|at)\s+(?P<s>[\w. ]+))?$", re.I)
_PROFILE_NOISE = {"chrome", "browser", "google", "my", "the", "your", "web"}


@dataclass
class BrowserIntent:
    app: str = ""            # "chrome" when the browser itself was named
    site: str = ""           # site name or address: "youtube", "github.com"
    profile: str = ""        # what the user said about the profile: "college", "abdul personal"
    query: str = ""          # search words
    unknown: list[str] = field(default_factory=list)     # parts that are neither app, site nor profile

    @property
    def question(self) -> str:
        if self.unknown:
            return (f"I don't know a website called '{self.unknown[0]}'. "
                    "Tell me its address, or say 'search for it'.")
        return ""


def resolve_site(part: str) -> str | None:
    """'youtube' / 'you tube website' / 'github.com' / 'youtupe' -> the name or address to open."""
    word = re.sub(r"\b(?:the|website|site|page|web|app|please)\b", " ", part.lower())
    word = re.sub(r"\s+", " ", word).strip()
    if not word:
        return None
    if word in SITES or word in SEARCH_URLS:
        return word
    if word.replace(" ", "") in SITES or word.replace(" ", "") in SEARCH_URLS:
        return word.replace(" ", "")
    if re.match(r"^[\w\-]+(?:\.[\w\-]+)+(?:/\S*)?$", word):
        return word
    close = difflib.get_close_matches(word, list(SITES) + list(SEARCH_URLS), n=1, cutoff=0.8)
    return close[0] if close else None


def _clean_profile(raw: str) -> str:
    # 'chrome in my personal' (a greedy capture) -> 'personal'
    pieces = re.split(r"\b(?:in|on|with|using|and|then|to)\b", raw, flags=re.I)
    words = [w for w in pieces[-1].split() if w.lower() not in _PROFILE_NOISE]
    return " ".join(words).strip(" ,.")


def split_profile(body: str) -> tuple[str, str]:
    """Take the profile phrase out of a sentence. Returns (profile text, the rest of the sentence)."""
    for pattern in (_IN_PROFILE, _CATEGORY_CHROME, _PROFILE_TAIL, _CHROME_CATEGORY, _CATEGORY_END, _PROFILE_NOUN):
        m = pattern.search(body)
        if m:
            profile = _clean_profile(m.group("p"))
            if profile:
                return profile, (body[:m.start()] + " " + body[m.end():]).strip(" ,")
    return "", body


def parse_browser_request(text: str) -> BrowserIntent | None:
    """None when this is not a browser request (then other rules look at it)."""
    t = clean_utterance(text)
    lead = re.match(rf"^in\s+(?:my\s+)?(?P<p>.+?)\s+(?:chrome\s+)?(?:profile|account)[,\s]+"
                    rf"(?:and\s+|then\s+)?(?P<rest>{_VERB}\s+.+)$", t, re.I)
    if lead:                                            # "in my college profile open youtube"
        t = f"{lead.group('rest')} in {lead.group('p')} profile"
    m = re.match(rf"^{_VERB}\s+(?:up\s+)?(?P<body>.+)$", t, re.I)
    if not m:
        return None
    profile, rest = split_profile(m.group("body"))
    intent = BrowserIntent(profile=profile)
    for part in re.split(r"\s*(?:,|\band\b|\bthen\b)\s*", rest):
        part = re.sub(rf"^(?:{_VERB}\s+)+(?:up\s+)?(?:the\s+)?", "", part.strip(), flags=re.I).strip()
        if not part:
            continue
        if _APP.match(part):
            intent.app = "chrome"
            continue
        search = _SEARCH.match(part)
        if search:
            intent.query = search.group("q").strip()
            site = resolve_site(search.group("s") or "")
            if site:
                intent.site = intent.site or site
            continue
        site = resolve_site(part)
        if site:
            intent.site = intent.site or site
        else:
            intent.unknown.append(part)
    if intent.unknown and not (intent.profile or intent.app):
        return None                       # 'open notepad and calculator' is for the application rules
    if not (intent.profile or intent.app):
        return None                       # 'open youtube' alone keeps its own simple rule
    return intent


def intent_steps(intent: BrowserIntent) -> list[dict] | None:
    """Tool steps for a browser intent. Profile, site and search words stay separate arguments."""
    def step(tool, **args):
        return {"tool": tool, "args": {k: v for k, v in args.items() if v}}

    if intent.unknown:
        return None
    if intent.query and intent.site in SEARCH_URLS:
        return [step("search_site", site=intent.site, query=intent.query, profile=intent.profile)]
    if intent.query and not intent.site:                     # "open chrome and search for python"
        if intent.profile or settings.CHROME_ACCOUNT:
            from urllib.parse import quote_plus
            return [step("open_in_chrome_profile", profile=intent.profile,
                         url="https://www.google.com/search?q=" + quote_plus(intent.query))]
        return [step("search_web", query=intent.query)]
    if intent.profile:
        return [step("open_in_chrome_profile", profile=intent.profile, url=intent.site)]
    if intent.app and intent.site:
        if settings.CHROME_ACCOUNT:
            return [step("open_in_chrome_profile", profile="", url=intent.site)]
        return [step("open_website", url=intent.site)]
    if intent.app:
        return [step("open_app", name="Chrome")]
    return None
