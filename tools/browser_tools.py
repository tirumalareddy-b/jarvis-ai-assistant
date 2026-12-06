"""Open websites and run searches in the default browser (no API keys needed)."""
import difflib
import json
import os
import re
import subprocess
import webbrowser
from pathlib import Path
from urllib.parse import quote_plus, urlparse

from config import settings
from core.logger import get_logger
from tools.registry import Param, ToolError, is_windows, require_windows, tool

log = get_logger("jarvis.tools.browser")


SITES = {
    "gmail": "https://mail.google.com", "mail": "https://mail.google.com",
    "whatsapp": "https://web.whatsapp.com", "whatsapp web": "https://web.whatsapp.com",
    "youtube": "https://www.youtube.com", "google": "https://www.google.com",
    "github": "https://github.com", "drive": "https://drive.google.com",
    "google drive": "https://drive.google.com", "calendar": "https://calendar.google.com",
    "maps": "https://maps.google.com", "classroom": "https://classroom.google.com",
}


def normalize_url(raw: str) -> str:
    if raw.strip().lower().startswith(("mailto:", "tel:", "javascript:", "file:")):
        raise ToolError("That is not a website. To write an email say: send mail to <address> saying <text>.")
    if raw.strip().lower() in SITES:
        return SITES[raw.strip().lower()]
    url = raw.strip()
    if "://" not in url:
        url = "https://" + url
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ToolError("Only http and https websites can be opened.")
    host = parsed.netloc.lower()
    if not host or ("." not in host and not host.startswith("localhost")):
        raise ToolError(f"'{raw}' does not look like a website address.")
    return url


@tool("open_website", "Open a website in the default browser, e.g. github.com.",
      {"url": Param(str, True, "website address")})
def open_website(url: str) -> str:
    final = normalize_url(url)
    webbrowser.open(final)
    log.info("Opened website %s", final)
    return f"Opened {final}"


@tool("search_web", "Search Google for a topic in the default browser.",
      {"query": Param(str, True, "search text")})
def search_web(query: str) -> str:
    webbrowser.open("https://www.google.com/search?q=" + quote_plus(query))
    log.info("Google search: %s", query)
    return f"Searching Google for '{query}'."


@tool("search_youtube", "Search YouTube for videos or music in the default browser.",
      {"query": Param(str, True, "search text")})
def search_youtube(query: str) -> str:
    webbrowser.open("https://www.youtube.com/results?search_query=" + quote_plus(query))
    log.info("YouTube search: %s", query)
    return f"Searching YouTube for '{query}'."


SEARCH_URLS = {
    "youtube": "https://www.youtube.com/results?search_query={q}",
    "google": "https://www.google.com/search?q={q}",
    "github": "https://github.com/search?q={q}",
    "maps": "https://www.google.com/maps/search/{q}",
    "google maps": "https://www.google.com/maps/search/{q}",
    "drive": "https://drive.google.com/drive/search?q={q}",
    "google drive": "https://drive.google.com/drive/search?q={q}",
    "gmail": "https://mail.google.com/mail/u/0/#search/{q}",
    "mail": "https://mail.google.com/mail/u/0/#search/{q}",
    "amazon": "https://www.amazon.in/s?k={q}",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search={q}",
    "spotify": "https://open.spotify.com/search/{q}",
    "flipkart": "https://www.flipkart.com/search?q={q}",
}
TAB_TITLES = {"youtube": "youtube", "google": "google", "github": "github", "maps": "google maps",
              "google maps": "google maps", "gmail": "gmail", "mail": "gmail", "drive": "google drive",
              "google drive": "google drive", "amazon": "amazon", "wikipedia": "wikipedia",
              "spotify": "spotify", "flipkart": "flipkart"}


def search_url(site: str, query: str) -> str:
    template = SEARCH_URLS.get(site.strip().lower())
    if template is None:
        raise ToolError(f"I do not know how to search on '{site}'. Try: {', '.join(sorted(SEARCH_URLS))}.")
    return template.format(q=quote_plus(query.strip()))


def _chrome_windows() -> list[tuple[int, str]]:
    """(window handle, title) of every visible Chrome window. Windows only."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    found: list[tuple[int, str]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _lparam):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                title = buf.value
                if title.endswith("Chrome") or " - Google Chrome" in title:
                    found.append((hwnd, title))
        return True

    user32.EnumWindows(visit, 0)
    return found


def pick_chrome_window(windows: list[tuple[int, str]], site: str, profile_hint: str = "") -> int | None:
    """Choose the Chrome window whose ACTIVE tab is this site (and, if known, this profile)."""
    needle = TAB_TITLES.get(site.strip().lower(), site.strip().lower())
    hint = profile_hint.strip().lower()
    matches = [(h, t) for h, t in windows if needle and needle in t.lower()]
    if hint:
        narrowed = [(h, t) for h, t in matches if hint in t.lower()]
        if narrowed:
            matches = narrowed
        elif matches and any(" - google chrome - " in t.lower() for _, t in matches):
            return None        # titles carry profile names and none is the requested profile
    return matches[0][0] if matches else None


def _focus_window(hwnd: int) -> None:
    """Bring a window to the front (restore it first if minimised). Windows only."""
    import ctypes
    import time
    user32 = ctypes.windll.user32
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)                  # SW_RESTORE
    user32.keybd_event(0x12, 0, 0, 0)               # a tap of Alt lets us take the foreground
    user32.SetForegroundWindow(hwnd)
    user32.keybd_event(0x12, 0, 2, 0)
    time.sleep(0.35)


def _make_sender():
    """Return send(vk, scan, flags) that injects one keyboard event with SendInput."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class INPUT(ctypes.Structure):
        class _U(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT)]
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    def send(vk=0, scan=0, flags=0):
        user32.SendInput(1, ctypes.byref(INPUT(1, INPUT._U(ki=KEYBDINPUT(vk, scan, flags, 0, 0)))),
                         ctypes.sizeof(INPUT))
    return send


def _type_into_address_bar(hwnd: int, url: str) -> None:
    """Focus the window, press Ctrl+L, type the address and press Enter (Windows SendInput)."""
    import time
    _focus_window(hwnd)
    send = _make_sender()
    send(0x11); send(0x4C); send(0x4C, flags=2); send(0x11, flags=2)     # Ctrl+L
    time.sleep(0.15)
    for ch in url:                                                       # unicode-safe typing
        code = ord(ch)
        if code > 0xFFFF:                                                # surrogate pair
            code -= 0x10000
            units = [0xD800 + (code >> 10), 0xDC00 + (code & 0x3FF)]
        else:
            units = [code]
        for u in units:
            send(0, u, 0x0004); send(0, u, 0x0004 | 0x0002)
    time.sleep(0.1)
    send(0x0D); send(0x0D, flags=2)                                      # Enter


# YouTube keyboard shortcuts: (shift held?, virtual-key code)
YOUTUBE_KEYS = {"pause": (False, 0x4B), "play": (False, 0x4B), "mute": (False, 0x4D),
                "next": (True, 0x4E), "previous": (True, 0x50)}


def _press_in_window(hwnd: int, shift: bool, vk: int) -> None:
    import time
    _focus_window(hwnd)
    send = _make_sender()
    time.sleep(0.1)
    if shift:
        send(0x10)
    send(vk); send(vk, flags=2)
    if shift:
        send(0x10, flags=2)


def reuse_open_tab(site: str, url: str, profile_hint: str = "") -> bool:
    """If Chrome already shows this site in its active tab, search there. True when done."""
    if not is_windows():
        return False
    try:
        hwnd = pick_chrome_window(_chrome_windows(), site, profile_hint)
        if hwnd is None:
            return False
        _type_into_address_bar(hwnd, url)
        return True
    except Exception as exc:                          # never break the search, just open a new tab
        log.warning("Could not reuse the open tab: %s", exc)
        return False


def chrome_user_data_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "User Data"


def chrome_profiles(user_data_dir: Path | None = None) -> dict[str, dict]:
    """Read every Chrome profile: folder -> {email, name, google_name}."""
    state_file = (user_data_dir or chrome_user_data_dir()) / "Local State"
    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
        cache = state["profile"]["info_cache"]
    except (OSError, KeyError, json.JSONDecodeError):
        raise ToolError("I could not read your Chrome profiles. Is Chrome installed?") from None
    return {
        folder: {
            "email": info.get("user_name", ""),
            "name": info.get("name", ""),
            "google_name": info.get("gaia_name", ""),
        }
        for folder, info in cache.items()
    }


def _label(folder: str, info: dict) -> str:
    parts = [info["name"] or folder]
    if info["google_name"] and info["google_name"] != info["name"]:
        parts.insert(0, info["google_name"])
    if info["email"]:
        parts.append(info["email"])
    return " - ".join(parts)


def _words(text: str) -> list[str]:
    return [w for w in re.split(r"[^a-z0-9]+", text.lower()) if len(w) >= 2]


def _profile_score(q: str, folder: str, info: dict) -> float:
    """How well does the spoken/typed text match this profile? 1.0 = exact, 0 = no match."""
    fields = [f for f in (folder.lower(), info["email"].lower(), info["name"].lower(),
                          info["google_name"].lower()) if f]
    if q in fields:
        return 1.0
    q_words = _words(q)
    best = 0.0
    for field in fields:
        words = _words(field)
        if q in words:
            best = max(best, 0.95)
        elif len(q) >= 3 and any(w.startswith(q) for w in words):
            best = max(best, 0.88)
        elif len(q) >= 3 and q in field:
            best = max(best, 0.8)
        if len(q_words) > 1:                                  # several words: each must match one
            per_word = []
            for x in q_words:
                top = 0.0
                for w in words:
                    ratio = difflib.SequenceMatcher(None, x, w).ratio()
                    if w == x or (len(x) >= 3 and w.startswith(x)):
                        top = max(top, 1.0)
                    elif ratio >= 0.75:
                        top = max(top, ratio)
                per_word.append(top)
            if all(per_word):
                best = max(best, 0.92 * sum(per_word) / len(per_word))
        for candidate in [field, *words]:                    # forgives small mis-hearings
            ratio = difflib.SequenceMatcher(None, q, candidate).ratio()
            if ratio >= 0.75:
                best = max(best, ratio * 0.9)
    return best


PUBLIC_MAIL = ("gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com",
               "yahoo.com", "yahoo.in", "icloud.com", "proton.me", "protonmail.com")
COLLEGE_WORDS = {"college", "university", "school", "campus", "institute", "study", "academic",
                 "class", "classroom", "work", "office", "official", "institution", "edu"}
PERSONAL_WORDS = {"personal", "private", "home", "own", "main", "gmail"}
FILLER_WORDS = {"profile", "account", "chrome", "google", "my", "the", "of", "from", "in", "on", "mail", "email"}
DOMAIN_NOISE = {"edu", "com", "org", "net", "gov", "ac", "co", "in", "www"}


def _is_institution(info: dict) -> bool:
    """A college/work account = a Google Workspace address (not gmail/outlook/yahoo...)."""
    domain = info["email"].lower().rpartition("@")[2]
    return bool(domain) and domain not in PUBLIC_MAIL


def _domain_words(profiles: dict[str, dict]) -> set[str]:
    """Words from college e-mail domains: scds.saiuniversity.edu.in -> {scds, saiuniversity}."""
    words: set[str] = set()
    for info in profiles.values():
        if _is_institution(info):
            for part in re.split(r"[^a-z0-9]+", info["email"].lower().rpartition("@")[2]):
                if len(part) >= 3 and part not in DOMAIN_NOISE:
                    words.add(part)
    return words


def split_category(query: str, domain_words: set[str] = frozenset()) -> tuple[str, str, str]:
    """'abdul college' -> ('abdul', 'college', 'college'); 'azeez scds' -> ('azeez', 'college', 'scds').
    Returns (name words, kind, the word that decided the kind)."""
    kind, said, kept = "", "", []
    for w in re.split(r"\s+", query.strip().lower()):
        if w in COLLEGE_WORDS or w in domain_words:
            kind, said = kind or "college", said or w
        elif w in PERSONAL_WORDS:
            kind, said = kind or "personal", said or w
        else:
            kept.append(w)
    return " ".join(kept), kind, said


def _plain(text: str) -> str:
    """Lower-case and drop filler words such as 'profile'/'account'."""
    return " ".join(w for w in re.split(r"\s+", text.strip().lower()) if w and w not in ("profile", "account"))


def _owner_profile(pool: dict[str, dict]) -> str | None:
    """With no name said ('my college profile'), the user means their own account: the one whose email is
    JARVIS_CHROME_ACCOUNT, or whose name matches USER_NAME. Returns a folder only if exactly one fits."""
    account = settings.CHROME_ACCOUNT.strip().lower()
    mine = [f for f, i in pool.items() if account and i["email"].lower() == account]
    if len(mine) == 1:
        return mine[0]
    user = settings.USER_NAME.strip().lower()
    if user and user != "boss":
        named = [f for f, i in pool.items() if _profile_score(_plain(user), f, i) >= 0.8]
        if len(named) == 1:
            return named[0]
    return None


class AmbiguousProfile(ToolError):
    """More than one profile fits. `options` lists the folders so JARVIS can ask and understand the answer."""

    def __init__(self, message: str, options: list[str]) -> None:
        super().__init__(message)
        self.options = options


_ORDINALS = {"first": 0, "1st": 0, "one": 0, "1": 0, "second": 1, "2nd": 1, "two": 1, "2": 1,
             "third": 2, "3rd": 2, "three": 2, "3": 2, "last": -1}


def pick_among(options: list[str], answer: str, user_data_dir: Path | None = None) -> str | None:
    """Which of the offered profiles did the user mean? 'the second one', 'college', 'abdul azeez shaik'.
    Returns the folder, or None if the answer does not clearly choose one (then JARVIS asks again)."""
    everything = chrome_profiles(user_data_dir)
    pool = {f: everything[f] for f in options if f in everything}
    if not pool:
        return None
    words = [w for w in re.findall(r"[a-z0-9]+", answer.lower()) if w not in ("the", "one", "profile", "account", "please", "use", "open", "my", "that", "this")
             or w in _ORDINALS and w != "one"]
    ordinal = next((w for w in re.findall(r"[a-z0-9]+", answer.lower()) if w in _ORDINALS and w != "one"), "")
    if ordinal and len(words) <= 2:
        names = list(pool)
        index = _ORDINALS[ordinal]
        return names[index] if -len(names) <= index < len(names) else None
    q = _plain(" ".join(words))
    name_part, kind, _bonus = split_category(q, _domain_words(everything))
    if kind:
        narrowed = {f: i for f, i in pool.items() if _is_institution(i) == (kind == "college")}
        if narrowed:
            pool, q = narrowed, name_part
    if not q:
        return next(iter(pool)) if len(pool) == 1 else None
    scored = sorted(((_profile_score(q, f, i), f) for f, i in pool.items()), reverse=True)
    if scored[0][0] < 0.7 or (len(scored) > 1 and scored[1][0] >= scored[0][0] - 0.03):
        return None
    return scored[0][1]


def find_chrome_profile(query: str, user_data_dir: Path | None = None) -> str:
    """Match by folder, email, profile name or Google name. Partial words and typos are fine.

    college / university / work / the college's domain name (e.g. 'scds') pick the institution
    account; personal / home / gmail pick the gmail-style one. So 'abdul college', 'azeez scds'
    and 'abdul personal' are three different, unambiguous requests."""
    everything = chrome_profiles(user_data_dir)
    for folder in everything:                        # "Profile 2" / "Default" typed exactly
        if query.strip().lower() == folder.lower():
            return folder
    q = _plain(query)
    if not q:
        raise ToolError("Which Chrome profile? Say its name or email.")
    available = "; ".join(_label(f, i) for f, i in everything.items())
    profiles, bonus_word = everything, ""

    def exact(text: str) -> bool:
        return any(text in (f.lower(), _plain(i["email"]), _plain(i["name"]), _plain(i["google_name"]))
                   for f, i in everything.items())

    name_part, kind, bonus_word = split_category(q, _domain_words(everything))
    if kind and q != "gmail" and not exact(q):      # a profile literally named "x personal" wins as is
        pool = {f: i for f, i in everything.items() if _is_institution(i) == (kind == "college")}
        if not name_part:
            if len(pool) == 1:
                return next(iter(pool))
            if pool:
                owner = _owner_profile(pool)
                if owner:
                    return owner
                names = "; ".join(_label(f, i) for f, i in pool.items())
                raise AmbiguousProfile(f"Which {kind} profile? I found: {names}", list(pool))
        elif pool and max(_profile_score(name_part, f, i) for f, i in pool.items()) >= 0.7:
            profiles, q = pool, name_part
        else:
            bonus_word = ""

    def score(f: str, i: dict) -> float:
        base = _profile_score(q, f, i)
        words = _words(i["name"] + " " + i["google_name"])
        return base + (0.1 if base >= 0.7 and bonus_word in words else 0.0)   # "personal" prefers a profile called ... personal

    scored = sorted(((score(f, i), f) for f, i in profiles.items()), reverse=True)
    best_score, best_folder = scored[0]
    if best_score < 0.7:
        raise ToolError(f"No Chrome profile matches '{query}'. Profiles I found: {available}")
    exact_hits = [f for sc, f in scored if sc >= 0.999]
    if len(exact_hits) == 1:
        return exact_hits[0]
    tied = [f for sc, f in scored if sc >= best_score - 0.03]
    if len(tied) > 1:
        names = "; ".join(_label(f, profiles[f]) for f in tied)
        raise AmbiguousProfile(f"'{query}' matches more than one profile: {names}. Be more specific.", tied)
    return best_folder


def find_chrome_exe() -> str:
    candidates = [
        Path(os.environ.get("PROGRAMFILES", "")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
    ]
    for path in candidates:
        if path.is_file():
            return str(path)
    raise ToolError("I could not find chrome.exe.")


@tool("list_chrome_profiles", "List all Chrome profiles (names and emails) on this computer.")
def list_chrome_profiles() -> str:
    require_windows("Reading Chrome profiles")
    profiles = chrome_profiles()
    return "Chrome profiles:\n" + "\n".join(f"  {_label(f, i)}" for f, i in profiles.items())


@tool("open_in_chrome_profile",
      "Open a specific Chrome profile (choose it by profile name or Google email), optionally "
      "opening a website in a new tab there. Example: 'open my study profile'.",
      {"profile": Param(str, False, "profile name, folder or Google email; default from settings"),
       "url": Param(str, False, "website address or a name like 'whatsapp web'")})
def open_in_chrome_profile(profile: str = "", url: str = "") -> str:
    require_windows("Opening a Chrome profile")
    query = (profile or settings.CHROME_ACCOUNT).strip()
    if len(query) > 100:
        raise ToolError("That profile name is too long.")
    if not query:
        raise ToolError("Which profile? Say its name or email, or set JARVIS_CHROME_ACCOUNT in .env")
    folder = find_chrome_profile(query)
    command = [find_chrome_exe(), f"--profile-directory={folder}"]
    final = normalize_url(url) if url.strip() else ""
    if final:
        command.append(final)
    # no shell involved: arguments go straight to chrome.exe, so nothing can be injected
    subprocess.Popen(command)
    log.info("Opened Chrome profile %s (%s) url=%s", folder, query, final or "-")
    return f"Opened Chrome profile '{query}'" + (f" with {final}." if final else ".")


def _site_open_in_chrome() -> str:
    """Which searchable site is in the most recently used Chrome window?"""
    require_windows("Searching in the open tab")
    for _hwnd, title in _chrome_windows():                 # front-most window first
        for name, needle in TAB_TITLES.items():
            if needle in title.lower():
                return name
    raise ToolError("I could not see YouTube, Google or another searchable site open in Chrome.")


@tool("search_site",
      "Search a website (youtube, google, github, maps, amazon, wikipedia...) for something. "
      "If that site is already open in the active Chrome tab, the search runs in that tab. "
      "Optionally do it inside one Chrome profile. Example: 'open youtube and search mrbeast'.",
      {"site": Param(str, True, "youtube, google, github, maps, amazon, wikipedia, drive, gmail..."),
       "query": Param(str, True, "what to search for"),
       "profile": Param(str, False, "Chrome profile name or email; blank = default browser")})
def search_site(site: str, query: str, profile: str = "") -> str:
    if site.strip().lower() in ("current", "here", "that", "this"):
        site = _site_open_in_chrome()
    url = search_url(site, query)
    if profile.strip():
        require_windows("Opening a Chrome profile")
        folder = find_chrome_profile(profile.strip())
        info = chrome_profiles()[folder]
        hint = info["name"] if info["name"] and "." not in info["name"] else ""
        if reuse_open_tab(site, url, hint):
            return f"Searched {site} for '{query}' in your open tab (profile '{profile}')."
        subprocess.Popen([find_chrome_exe(), f"--profile-directory={folder}", url])
        return f"Opened {site} search for '{query}' in profile '{profile}'."
    if reuse_open_tab(site, url):
        return f"Searched {site} for '{query}' in your open tab."
    webbrowser.open(url)
    return f"Searching {site} for '{query}'."


@tool("control_video",
      "Pause, play, mute, or skip the YouTube video that is playing, optionally in one specific Chrome "
      "profile. Example: 'pause the video playing in my personal thirumala profile'.",
      {"action": Param(str, True, "pause, play, stop, mute, next or previous"),
       "profile": Param(str, False, "Chrome profile name or email; blank = any/most recent window"),
       "site": Param(str, False, "defaults to youtube")})
def control_video(action: str, profile: str = "", site: str = "youtube") -> str:
    require_windows("Controlling a video")
    act = {"stop": "pause", "resume": "play", "unpause": "play", "unmute": "mute",
           "skip": "next"}.get(action.strip().lower(), action.strip().lower())
    if act not in YOUTUBE_KEYS:
        raise ToolError("Video action must be pause, play, stop, mute, next or previous.")
    site = (site or "youtube").strip().lower()
    hint = ""
    if profile.strip():
        folder = find_chrome_profile(profile.strip())
        info = chrome_profiles()[folder]
        hint = info["name"] if info["name"] and "." not in info["name"] else ""
    hwnd = pick_chrome_window(_chrome_windows(), site, hint)
    where = f" in your '{profile.strip()}' profile" if profile.strip() else ""
    if hwnd is None:
        if profile.strip():
            raise ToolError(f"I can't see a {site.capitalize()} tab in front in Chrome{where}. I can only "
                            "control the tab that is currently showing in each Chrome window.")
        # no window with YouTube in front: the global play/pause key still reaches background audio
        from tools.system_tools import media
        return media({"pause": "play_pause", "play": "play_pause"}.get(act, act)) + \
            " (no YouTube window in front, so I used the media key)"
    shift, vk = YOUTUBE_KEYS[act]
    _press_in_window(hwnd, shift, vk)
    log.info("Video %s sent to Chrome window %s (profile hint %r)", act, hwnd, hint)
    note = " (YouTube has one play/pause key, so if it was already paused it now plays.)" \
        if act in ("pause", "play") else ""
    return f"Sent '{act}' to YouTube{where}.{note}"
