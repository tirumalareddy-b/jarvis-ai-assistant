"""Instant, reliable routing for common commands, with no AI model needed.

Plain patterns (open X, volume up, send mail to Y saying Z...) are turned into tool steps
directly, so they work even on a small model and answer immediately. Anything this file does
not recognise returns None and goes to the AI planner instead.
Every step is still validated and every risky one still asks for permission.
"""
import difflib
import re

from config import settings
from core.browser_intent import intent_steps, parse_browser_request
from core.utterance import clean_utterance
from tools.browser_tools import SEARCH_URLS, SITES

EMAIL = r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+"
FOLDERS = ("downloads", "documents", "desktop", "pictures", "workspace")
COMPLEX_WORDS = re.compile(r"\b(summari[sz]e|save|write|then|compare|explain)\b", re.I)
NOT_AN_APP = ("search", "play", "send", "type", "write", "go ", "find", "create", "make", "show",
              "tell", "read", "check", "me ", "a ")


def _clean(text: str) -> str:
    """Wake words, repeated wake words and filler phrases are removed before the meaning is decided."""
    return clean_utterance(text)


def _step(tool: str, **args) -> dict:
    return {"tool": tool, "args": args}


# ------------------------------------------------------------------ email
def _mail(t: str, low: str):
    m = re.match(r"^(?:(?:send|write|compose|draft)\s+)?(?:an?\s+)?(?:mail|email|e-mail)\s+(?:to\s+)?(.+)$",
                 t, re.I)
    if not m:
        return None
    rest = m.group(1).strip()
    draft_only = bool(re.match(r"^(?:compose|draft)\b", t, re.I))
    em = re.match(rf"^({EMAIL})\s*(.*)$", rest)
    if em:
        to, tail = em.group(1), em.group(2)
    else:
        parts = re.split(r"\s*(?:,|:)?\s*\b(?:and\s+say|and\s+tell(?:\s+(?:him|her|them))?|saying|says|say|"
                         r"with\s+(?:the\s+)?message|message|that)\b\s*:?\s*", rest, maxsplit=1, flags=re.I)
        to, tail = parts[0].strip(), (parts[1] if len(parts) > 1 else "")
    tail = re.sub(r"^(?:\s*(?:,|:)?\s*\b(?:and|saying|says|say|that|message|"
                  r"with\s+(?:the\s+)?message)\b)+\s*:?\s*", "", tail, flags=re.I).strip()
    if not to:
        return None
    if not tail:
        return [_step("compose_email", to=to)]
    body = tail[0].upper() + tail[1:]
    if draft_only:
        return [_step("compose_email", to=to, body=body)]
    return [_step("send_email", to=to, body=body)]


# ------------------------------------------------------------------ mail from a Chrome profile
def _clean_recipient(to: str) -> str:
    """'my personal mail 2605659@gmail.com' -> the address; 'personal thirumala profile' stays."""
    found = re.search(EMAIL, to)
    if found:
        return found.group(0)
    to = re.sub(r"^(?:to\s+)?(?:my\s+)?(?:own\s+)?(?:(?:mail|email|gmail)(?:\s+id)?\s+)?", "", to.strip(), flags=re.I)
    return to.strip(" ,.")


def _mail_from_profile(t: str, low: str):
    said = r"(?:saying|say|says|message|msg|that|with\s+(?:the\s+)?message)"
    m = re.match(rf"^(?:open\s+(?:gmail|mail)\s+)?(?:from|using|in|with)\s+(?:my\s+)?(?P<p>.+?)\s+(?:profile|account)"
                 rf"[,\s]+(?:and\s+)?(?:send|write|compose|draft)\s+(?:an?\s+)?(?:(?:mail|email|e-mail)\s+)?(?:to\s+)?"
                 rf"(?P<to>.+?)\s+{said}\s*:?\s*(?P<b>.+)$", t, re.I)
    if not m:
        m = re.match(rf"^(?:send|write|compose|draft)\s+(?:an?\s+)?(?:(?:mail|email|e-mail)\s+)?(?P<b>.+?)\s+"
                     rf"(?:from|using)\s+(?:my\s+)?(?P<p>.+?)\s+(?:profile|account)\s+to\s+(?P<to>.+)$", t, re.I)
    if not m:
        return None
    to = _clean_recipient(m.group("to"))
    body = m.group("b").strip()
    if not to or not body:
        return None
    return [_step("compose_email", to=to, body=body[0].upper() + body[1:], profile=_profile_name(m.group("p")))]


# ------------------------------------------------------------------ chrome profiles
def _profile_phrase(t: str, low: str):
    """'azeez profile of scds' / 'no, scds profile of azeez' / 'i said abdul college profile'."""
    m = re.match(r"^(?:no[,\s]+)?(?:i\s+(?:said|meant)\s+)?(?:(?:open|launch|start|switch\s+to|go\s+to|use)\s+)?"
                 r"(?:the\s+|my\s+)?(?P<p>[\w@.\- ]+?)\s+(?:chrome\s+)?(?:profile|account)"
                 r"(?:\s+(?:of|from|for|in)\s+(?P<q>[\w@.\- ]+))?$", t, re.I)
    if not m or re.search(r"\b(?:and|then|send|mail|email|search|chrome|with)\b", t, re.I):
        return None
    name = _profile_name(m.group("p"))
    if m.group("q"):
        name = f"{_profile_name(m.group('q'))} {name}".strip()
    return [_step("open_in_chrome_profile", profile=name)] if name else None


def _profile_bare(t: str, low: str):
    """'abdul college' / 'azeez personal' on its own is a profile request."""
    m = re.match(r"^(?P<n>[a-z]{3,})\s+(?:college|university|school|personal|gmail)(?:\s+(?:chrome\s+)?profile)?$", low)
    if not m or m.group("n") in ("my", "the", "our", "your", "this", "that", "good", "best", "which", "what", "any", "open", "launch", "start", "send", "close", "run", "search", "play", "show", "use", "set"):
        return None
    return [_step("open_in_chrome_profile", profile=_profile_name(t))]


def _profile(t: str, low: str):
    m = re.match(r"^(?:open|launch|start)\s+(?:my\s+)?(?P<p>.+?)\s+(?:chrome\s+)?profile"
                 r"(?:\s+(?:and\s+)?(?:open|with|go\s+to)\s+(?P<u>.+?))?(?:\s+in\s+a?\s*new\s+tab)?$", t, re.I)
    if not m:
        m = re.match(rf"^in\s+(?:my\s+)?(?P<p>[\w ]+?)\s+(?:profile|account|mail|gmail|email),?\s+"
                     r"(?:open|go\s+to|launch)\s+(?P<u>.+?)(?:\s+in\s+a?\s*new\s+tab)?$", t, re.I)
    if not m:
        m = re.match(rf"^(?:in|on|using|with)\s+(?:my\s+)?(?:[\w ]+?\s)?(?P<p>{EMAIL})"
                     r"(?:\s+(?:account|profile|mail))?,?\s+(?:open|go\s+to|launch)\s+"
                     r"(?P<u>.+?)(?:\s+in\s+a?\s*new\s+tab)?$", t, re.I)
    if not m:
        return None
    name = re.sub(r"^(?:google\s+)?chrome\s*(?:and|with|in|using|&|,)?\s*(?:open\s+)?(?:my\s+)?", "",
                  m.group("p").strip(), flags=re.I).strip()
    if not name:
        return None
    args = {"profile": name}
    if m.groupdict().get("u"):
        args["url"] = m.group("u").strip()
    return [_step("open_in_chrome_profile", **args)]


# ------------------------------------------------------------------ open / close
def _open(t: str, low: str):
    m = re.match(r"^(?:open|launch|start|run)\s+(?:up\s+)?(?:the\s+)?(.+)$", t, re.I)
    if not m:
        return None
    parts = [p.strip() for p in re.split(r"\s*(?:,|&|\band\b|\bthen\b)\s*", m.group(1)) if p.strip()]
    if not parts or len(parts) > 5:
        return None
    steps = []
    for part in parts:
        pl = part.lower()
        if pl.startswith(NOT_AN_APP) or re.search(r"\s(?:in|on|with)\s", pl):
            return None
        folder = re.match(rf"^(?:my\s+)?({'|'.join(FOLDERS)})(?:\s+folder)?$", pl)
        if folder:
            steps.append(_step("open_folder", path=folder.group(1)))
        elif pl in SITES or re.match(r"^[\w\-]+(?:\.[\w\-]+)+(?:/\S*)?$", pl):
            steps.append(_step("open_website", url=part))
        else:
            steps.append(_step("open_app", name=part))
    return steps


def _close(t: str, low: str):
    m = re.match(r"^(?:close|quit|kill)\s+(?:the\s+)?(.+?)(?:\s+app(?:lication)?)?$", t, re.I)
    if not m or low in ("close", "quit"):
        return None
    return [_step("close_app", name=m.group(1).strip())]



# ------------------------------------------------------------------ search inside a site
def _site_name(raw: str) -> str | None:
    """'youtupe' -> 'youtube'. Returns None when no searchable site is close enough."""
    word = re.sub(r"^(?:the\s+)?", "", raw.strip().lower())
    word = re.sub(r"\.(?:com|in|org)$", "", word)
    if word in SEARCH_URLS:
        return word
    if word.replace(" ", "") in SEARCH_URLS:                    # "you tube"
        return word.replace(" ", "")
    close = difflib.get_close_matches(word, list(SEARCH_URLS), n=1, cutoff=0.75)
    return close[0] if close else None


def _profile_name(raw: str) -> str:
    name = re.sub(r"\b(?:my|the|chrome|google)\b", " ", raw, flags=re.I)
    name = re.sub(r"\b(?:profile|account)\b", " ", name, flags=re.I)
    return re.sub(r"\s+", " ", name).strip()


def _site_search(t: str, low: str):
    """open youtube and search mrbeast / open <profile> and open youtube and search mrbeast /
    search mrbeast in that (the open tab) / search mrbeast on youtube."""
    verb = r"(?:search|find|look\s+up)(?:\s+for)?"
    # 1. profile + site + search
    m = re.match(rf"^(?:open|launch|start)\s+(?:my\s+)?(?P<p>.+?)(?:\s+(?:chrome\s+)?profile)?\s+"
                 rf"(?:and|then)\s+(?:open|go\s+to)\s+(?P<s>[\w. ]+?)\s+(?:and|then)\s+{verb}\s+(?P<q>.+)$",
                 t, re.I)
    profile = ""
    if m and _site_name(m.group("s")):
        profile = _profile_name(m.group("p"))
    else:
        # 2. site + search (optionally "in my X profile")
        m = re.match(rf"^(?:open|go\s+to)\s+(?P<s>[\w. ]+?)\s+(?:and|then)\s+{verb}\s+(?P<q>.+?)"
                     rf"(?:\s+(?:in|on|using)\s+(?:my\s+)?(?P<p>.+?)\s+(?:profile|account))?$", t, re.I)
        if m and _site_name(m.group("s")):
            profile = _profile_name(m.groupdict().get("p") or "")
        else:
            m = None
    if m:
        if profile.lower() in ("chrome", "browser"):
            profile = ""
        args = {"site": _site_name(m.group("s")), "query": m.group("q").strip()}
        if profile:
            args["profile"] = profile
        return [_step("search_site", **args)]
    # 3. search X on/in <site> [in my P profile]  /  search <site> for X
    m = re.match(rf"^{verb}\s+(?P<q>.+?)\s+(?:on|in|at)\s+(?P<s>[\w. ]+?)"
                 rf"(?:\s+(?:in|on|using)\s+(?:my\s+)?(?P<p>.+?)\s+(?:profile|account))?$", t, re.I)
    if m and _site_name(m.group("s")):
        args = {"site": _site_name(m.group("s")), "query": m.group("q").strip()}
        if m.group("p"):
            args["profile"] = _profile_name(m.group("p"))
        return [_step("search_site", **args)]
    # 3b. "munna bhai in youtube" (no verb at all, site must be spelled right)
    m = re.match(r"^(?P<q>.+?)\s+(?:in|on)\s+(?P<s>you\s?tube|google\s+maps|google|github|amazon|wikipedia|flipkart)$", t, re.I)
    if m and not re.match(r"^(?:open|go|launch|start|send|close|what|how|why|who)\b", m.group("q"), re.I):
        return [_step("search_site", site=_site_name(m.group("s")), query=m.group("q").strip())]
    # 4. search X in that / here / the open tab  -> whatever known site is open in Chrome
    m = re.match(rf"^{verb}\s+(?P<q>.+?)\s+(?:in|on)\s+(?:that|this|here|it|the\s+(?:open\s+|current\s+)?"
                 rf"(?:tab|page|site|window))$", t, re.I)
    if m:
        return [_step("search_site", site="current", query=m.group("q").strip())]
    return None

# ------------------------------------------------------------------ web
def _youtube(t: str, low: str):
    for pattern in (r"^search\s+(?:on\s+)?youtube\s+(?:for\s+)?(.+)$",
                    r"^search\s+(?:for\s+)?(.+?)\s+on\s+youtube$",
                    r"^youtube\s+(.+)$",
                    r"^play\s+(?:some\s+)?(.+?)(?:\s+on\s+youtube)?$"):
        m = re.match(pattern, t, re.I)
        if m:
            return [_step("search_site", site="youtube", query=m.group(1).strip())]
    return None


def _search(t: str, low: str):
    m = re.match(r"^(?:search|google|look\s+up)\s+(?:google\s+)?(?:for\s+)?(.+)$", t, re.I)
    if not m or COMPLEX_WORDS.search(low) or re.search(r"\b(?:email|mail)\b", low):
        return None
    return [_step("search_web", query=m.group(1).strip())]



# ------------------------------------------------------------------ pause / stop the playing video
_TYPOS = {"vedio": "video", "vidio": "video", "viedo": "video", "vdeo": "video", "videos": "video",
          "puse": "pause", "pouse": "pause", "paus": "pause", "pasue": "pause", "stope": "stop",
          "stp": "stop", "yt": "youtube", "utube": "youtube", "youtub": "youtube", "youtupe": "youtube",
          "resum": "resume", "paly": "play", "muet": "mute"}
_VIDEO_ACTIONS = {"pause": "pause", "stop": "stop", "resume": "play", "play": "play", "continue": "play",
                  "unpause": "play", "mute": "mute", "unmute": "mute", "next": "next", "skip": "next",
                  "previous": "previous"}
_VIDEO_NOUN = re.compile(r"\b(?:video|youtube|you\s+tube|reel)\b")


def _fix_typos(text: str) -> str:
    words = []
    for w in text.split():
        bare = w.strip(",.!?")
        fixed = _TYPOS.get(bare.lower())
        if fixed is None and len(bare) >= 4:
            close = difflib.get_close_matches(bare.lower(), ["pause", "resume", "unpause"], n=1, cutoff=0.8)
            fixed = close[0] if close else None
        words.append(fixed or w)
    return " ".join(words)


def _video(t: str, low: str):
    """'stop the youtube video that is playing now', 'no puse the vedio playing in my personal
    thirumala profile'. Fixes common typos first, then controls the YouTube tab."""
    fixed = re.sub(r"^(?:(?:no|ok|okay|now|and|hey|please)[,\s]+)+", "", _fix_typos(low)).strip()
    m = re.match(r"^(pause|stop|resume|play|continue|unpause|mute|unmute|next|skip|previous)\b\s*(.*)$", fixed)
    if not m or not m.group(2):
        return None
    action, rest = _VIDEO_ACTIONS[m.group(1)], m.group(2)
    profile = ""
    pm = re.search(r"\b(?:in|on|from|of)\s+(?:my\s+|the\s+)?(?P<p>.+?)(?:\s+(?:chrome\s+)?(?:profile|account))?$", rest)
    if pm:
        candidate = pm.group("p").strip()
        if candidate and candidate not in ("youtube", "you tube", "chrome", "it", "here", "that", "this"):
            profile = candidate
    if not profile and not _VIDEO_NOUN.search(rest):
        return None          # 'play despacito' is a search; 'stop the music' uses the media keys
    if not profile and not re.search(r"\b(?:youtube|you\s+tube|that\s+is\s+playing|playing|now)\b", rest):
        return None          # a plain 'pause the video' keeps using the instant media key
    args = {"action": action}
    if profile:
        args["profile"] = profile
    return [_step("control_video", **args)]

# ------------------------------------------------------------------ volume / media / brightness
def _volume(t: str, low: str):
    if re.match(r"^(?:un)?mute(?:\s+(?:the\s+)?(?:sound|volume|audio|pc|laptop))?$", low):
        return [_step("volume", action="mute")]
    if low in ("full volume", "max volume", "maximum volume"):
        return [_step("volume", action="set", amount=100)]
    m = re.match(r"^(?:set\s+)?(?:the\s+)?(?:volume|sound)\s*(?:to|at)?\s*(\d{1,3})\s*%?$", low)
    if m:
        return [_step("volume", action="set", amount=int(m.group(1)))]
    m = re.match(r"^(?:set\s+)?(?:the\s+)?(?:volume|sound)\s+(up|down)(?:\s+by\s+(\d{1,3}))?$", low)
    if m:
        return [_step("volume", action=m.group(1), **({"amount": int(m.group(2))} if m.group(2) else {}))]
    m = re.match(r"^(increase|raise|turn\s+up|lower|decrease|reduce|turn\s+down)\s+(?:the\s+)?"
                 r"(?:volume|sound)(?:\s+by\s+(\d{1,3}))?$", low)
    if m:
        action = "up" if m.group(1).split()[0] in ("increase", "raise", "turn") and "down" not in m.group(1) else "down"
        return [_step("volume", action=action, **({"amount": int(m.group(2))} if m.group(2) else {}))]
    return None


def _media(t: str, low: str):
    if re.match(r"^(?:pause|resume|continue|play)(?:\s+(?:the\s+)?(?:music|song|video|playback))?$", low) \
            and low != "play music":
        return [_step("media", action="play_pause")]
    if re.match(r"^(?:next|skip)(?:\s+(?:song|track|video))?$", low):
        return [_step("media", action="next")]
    if re.match(r"^(?:previous|last|go\s+back)(?:\s+(?:song|track|video))?$", low):
        return [_step("media", action="previous")]
    if low in ("stop music", "stop the music", "stop playing", "stop the song"):
        return [_step("media", action="stop")]
    return None


def _brightness(t: str, low: str):
    m = re.match(r"^(?:set\s+)?(?:the\s+)?(?:screen\s+)?brightness\s*(?:to|at)?\s*(\d{1,3})\s*%?$", low)
    if m:
        return [_step("brightness", action="set", amount=int(m.group(1)))]
    m = re.match(r"^(?:set\s+)?(?:the\s+)?(?:screen\s+)?brightness\s+(up|down)(?:\s+by\s+(\d{1,3}))?$", low)
    if m:
        return [_step("brightness", action=m.group(1), **({"amount": int(m.group(2))} if m.group(2) else {}))]
    m = re.match(r"^(increase|raise|lower|decrease|reduce)\s+(?:the\s+)?(?:screen\s+)?brightness"
                 r"(?:\s+by\s+(\d{1,3}))?$", low)
    if m:
        action = "up" if m.group(1) in ("increase", "raise") else "down"
        return [_step("brightness", action=action, **({"amount": int(m.group(2))} if m.group(2) else {}))]
    if low in ("max brightness", "full brightness", "maximum brightness"):
        return [_step("brightness", action="set", amount=100)]
    return None


# ------------------------------------------------------------------ power
def _delay_minutes(count: str | None, unit: str | None) -> int:
    if not count:
        return 0
    n = int(count)
    unit = (unit or "").lower()
    if unit.startswith("h"):
        return n * 60
    if unit.startswith("s"):
        return 0
    return n


def _power(t: str, low: str):
    if re.match(r"^cancel\s+(?:the\s+)?(?:shutdown|restart|reboot)$", low):
        return [_step("cancel_shutdown")]
    device = r"(?:\s+(?:my|the)\s+(?:pc|computer|laptop|system))?"
    delay = r"(?:\s+in\s+(\d+)\s*(second|sec|minute|min|hour|hr)s?)?"
    m = re.match(rf"^(?:shut\s*down|turn\s+off|power\s+off){device}{delay}$", low)
    if m:
        minutes = _delay_minutes(m.group(1), m.group(2))
        return [_step("shutdown_pc", **({"minutes": minutes} if minutes else {}))]
    m = re.match(rf"^(?:restart|reboot){device}{delay}$", low)
    if m:
        minutes = _delay_minutes(m.group(1), m.group(2))
        return [_step("restart_pc", **({"minutes": minutes} if minutes else {}))]
    if re.match(r"^(?:put\s+(?:the|my)\s+(?:pc|laptop|computer)\s+(?:to\s+)?sleep|sleep"
                r"(?:\s+(?:the|my)\s+(?:pc|laptop|computer))?|go\s+to\s+sleep)$", low):
        return [_step("sleep_pc")]
    if re.match(r"^lock(?:\s+(?:the|my))?(?:\s+(?:pc|computer|laptop|screen|system))?$", low):
        return [_step("lock_pc")]
    return None


# ------------------------------------------------------------------ one-liners
def _simple(t: str, low: str):
    table = (
        (r"^(?:what(?:'s|\s+is)\s+(?:the\s+)?(?:time|date|day)(?:\s+(?:now|today))?|time(?:\s+now)?|"
         r"current\s+time|today'?s\s+date|what\s+time\s+is\s+it)$", ("get_time", {})),
        (r"^(?:system\s+(?:stats|status|info)|battery(?:\s+(?:status|level|percentage))?|"
         r"how\s+much\s+battery(?:\s+(?:is\s+)?left)?|cpu(?:\s+usage)?|ram(?:\s+usage)?|"
         r"show\s+(?:my\s+)?system\s+stats)$", ("get_system_stats", {})),
        (r"^(?:take\s+(?:a\s+)?)?screenshot$", ("take_screenshot", {})),
        (r"^organi[sz]e\s+(?:my\s+)?downloads(?:\s+folder)?$", ("organize_downloads", {})),
        (r"^undo\s+(?:the\s+)?organi[sz]e(?:\s+downloads)?$", ("undo_organize", {})),
        (r"^(?:show\s+(?:the\s+)?desktop|minimi[sz]e\s+(?:all|everything))$", ("show_desktop", {})),
        (r"^(?:list|show)\s+(?:my\s+)?downloads(?:\s+folder)?$", ("list_folder", {"path": "downloads"})),
        (r"^(?:list|show)\s+(?:my\s+)?chrome\s+profiles$", ("list_chrome_profiles", {})),
        (r"^(?:list|show)\s+(?:my\s+)?(?:installed\s+)?apps$", ("list_apps", {})),
    )
    for pattern, (tool, args) in table:
        if re.match(pattern, low):
            return [_step(tool, **args)]
    m = re.match(r"^save\s+contact\s+(.+?)\s+(?:as|is)\s+(" + EMAIL + r")$", t, re.I)
    if m:
        return [_step("save_contact", name=m.group(1).strip(), email=m.group(2))]
    return None


def _browser(t: str, low: str):
    """'Open YouTube in my college profile' -> site=youtube, profile=college (never one mixed-up name)."""
    intent = parse_browser_request(t)
    return intent_steps(intent) if intent else None


RULES = (_browser, _video, _mail_from_profile, _mail, _site_search, _profile_phrase, _profile_bare, _profile, _media, _volume, _brightness, _power, _simple, _open, _close,
         _youtube, _search)


def quick_route(text: str):
    """Return a list of tool steps for a recognised command, or None to use the AI planner."""
    t = _clean(text)
    if not t:
        return None
    low = t.lower()
    for rule in RULES:
        steps = rule(t, low)
        if steps is not None:
            return steps
    return None


def default_subject() -> str:
    return f"Message from {settings.USER_NAME}"
