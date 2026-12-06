"""Conversation context: what JARVIS just did and what it is waiting to be told.

Without this every sentence is a separate command. With it:
  'Open YouTube'  ->  'In my personal profile'  ->  'Actually, use my college profile'
are three steps of ONE request, each changing the previous one.

It keeps the application, the website and the Chrome profile as separate memories, so changing one
never corrupts another, and when something is unclear JARVIS asks instead of guessing.
"""
import copy
import re
import time
from collections import deque
from dataclasses import dataclass, field

from core.browser_intent import BrowserIntent, intent_steps, parse_browser_request, resolve_site, split_profile
from core.utterance import clean_utterance, strip_correction
from tools.browser_tools import SEARCH_URLS, pick_among

CONTEXT_SECONDS = 600        # a topic is forgotten after 10 quiet minutes
PENDING_SECONDS = 120        # JARVIS waits 2 minutes for the answer to its own question
_CATEGORY = r"personal|college|university|school|work|office|study"
_ACTION_VERB = re.compile(r"\b(?:open|search|send|play|go|find|close|launch|start|show|mail|email|type)\b", re.I)


@dataclass
class Action:
    kind: str                         # browser | app | other
    app: str = ""
    site: str = ""
    profile: str = ""
    query: str = ""
    steps: list = field(default_factory=list)
    at: float = 0.0


@dataclass
class Pending:
    kind: str                         # choose_profile | need_profile | need_target | need_site | unknown_site
    question: str
    step: dict | None = None
    options: list | None = None
    slot: str = ""
    at: float = 0.0
    tries: int = 0


@dataclass
class Resolution:
    steps: list | None = None
    reply: str | None = None
    note: str = ""
    kind: str = ""                    # why: pending_answer | correction | modifier | again | reference | clarify


_ACK_NEW = ("Understood. Opening {what} in your {p} Chrome profile.", "On it. {what} in your {p} profile.",
            "Right away. Using your {p} profile for {what}.")
_ACK_FIX = ("Certainly. Switching to your {p} profile.", "Of course. Using your {p} profile instead.",
            "Understood. Moving it to your {p} profile.")


def profile_reference(text: str) -> str:
    """'in my personal profile' / 'use my college profile' / 'the personal one' -> 'personal'. '' if not one."""
    t = clean_utterance(text)
    for pattern in (
            r"^(?:(?:in|on|with|using|use|switch\s+to|change\s+to|go\s+with|try)\s+)?(?:my\s+|the\s+)?"
            r"(?P<p>[\w.@\- ]+?)\s+(?:chrome\s+)?(?:profile|account)$",
            rf"^(?:in|use|with|using|switch\s+to|try)\s+(?:my\s+|the\s+)?(?P<p>{_CATEGORY})(?:\s+(?:one|account|profile))?$",
            rf"^(?:the\s+)?(?P<p>{_CATEGORY})\s+one$"):
        m = re.match(pattern, t, re.I)
        if m and not _ACTION_VERB.search(m.group("p")):
            return " ".join(w for w in m.group("p").split() if w.lower() not in ("chrome", "google", "my", "the"))
    return ""


_NEW_MESSAGE = re.compile(r"^(?:hi|hello|hey|thanks|thank\s+you|how|what|why|who|when|where|which|can|could|do|does|"
                          r"is|are|tell|explain|good|i\s+(?:am|have|think|want|need)|my)\b", re.I)


def _new_message(text: str) -> bool:
    """A question or a long sentence is not a one-word answer to 'which profile?'."""
    return text.strip().endswith("?") or len(text.split()) > 5 or bool(_NEW_MESSAGE.match(text.strip()))


class ConversationContext:
    def __init__(self, clock=time.monotonic) -> None:
        self.clock = clock
        self.last: Action | None = None
        self.pending: Pending | None = None
        self.history: deque[Action] = deque(maxlen=10)
        self._n = 0

    # ------------------------------------------------------------------ remembering
    def record(self, steps: list[dict], results: list) -> None:
        """Called after a plan ran. Only steps that really succeeded become context."""
        now = self.clock()
        for step, result in zip(steps, results):
            tool, args = step["tool"], step["args"]
            if not result.ok:
                if getattr(result, "options", None):
                    self.pending = Pending("choose_profile", result.message, step, list(result.options), at=now)
                continue
            action = None
            if tool == "open_app":
                action = Action("app", app=args.get("name", ""))
            elif tool == "open_website":
                action = Action("browser", site=args.get("url", ""))
            elif tool == "open_in_chrome_profile":
                action = Action("browser", profile=args.get("profile", ""), site=args.get("url", ""))
            elif tool == "search_site":
                action = Action("browser", site=args.get("site", ""), query=args.get("query", ""),
                                profile=args.get("profile", ""))
            elif tool == "search_web":
                action = Action("browser", site="google", query=args.get("query", ""))
            if action:
                action.steps, action.at = copy.deepcopy(steps), now
                self.last = action
                self.history.append(action)
                self.pending = None

    def forget(self) -> None:
        self.last, self.pending = None, None
        self.history.clear()

    def describe(self) -> str:
        """For the diagnostics / memory panel: exactly what is remembered, nothing invented."""
        self._expire()
        lines = []
        if self.last:
            a = self.last
            lines.append(f"last action: {a.kind} app={a.app or '-'} site={a.site or '-'} "
                         f"profile={a.profile or '-'} query={a.query or '-'}")
        if self.pending:
            lines.append(f"waiting for your answer: {self.pending.question}")
        return "\n".join(lines) or "nothing in short-term context"

    def _expire(self) -> None:
        now = self.clock()
        if self.last and now - self.last.at > CONTEXT_SECONDS:
            self.last = None
        if self.pending and now - self.pending.at > PENDING_SECONDS:
            self.pending = None

    def _ack(self, templates, **fmt) -> str:
        self._n += 1
        return templates[self._n % len(templates)].format(**fmt)

    # ------------------------------------------------------------------ understanding
    def resolve(self, text: str) -> Resolution | None:
        """A resolution if this sentence depends on context; None if it is a fresh, independent command."""
        self._expire()
        if not text.strip():
            return None
        if self.pending:
            answered = self._answer_pending(text)
            if answered is not None:
                return answered
        corrected, rest = strip_correction(text)
        last = self.last

        if re.fullmatch(r"(?:do\s+)?(?:that|it|this)?\s*again|repeat(?:\s+(?:that|it|the\s+last\s+(?:command|one)))?|"
                        r"one\s+more\s+time|same\s+again", rest, re.I) and last and last.steps:
            return Resolution(steps=copy.deepcopy(last.steps), note="Once more.", kind="again")

        if re.fullmatch(r"(?:close|quit)\s+(?:it|that|this)", rest, re.I) and last and last.kind == "app" and last.app:
            return Resolution(steps=[{"tool": "close_app", "args": {"name": last.app}}], kind="reference")

        if last and last.kind == "browser":
            profile = profile_reference(rest)
            if not profile and corrected and len(rest.split()) <= 4 and not _ACTION_VERB.search(rest) \
                    and re.search(rf"\b(?:{_CATEGORY})\b|\bone\b", rest, re.I):
                profile = " ".join(w for w in rest.split() if w.lower() not in ("the", "one", "my", "use"))
            if profile:
                steps = intent_steps(BrowserIntent(site=last.site, query=last.query, profile=profile)) or \
                    [{"tool": "open_in_chrome_profile", "args": {"profile": profile}}]
                templates = _ACK_FIX if corrected or last.profile else _ACK_NEW
                return Resolution(steps=steps, kind="correction" if corrected else "modifier",
                                  note=self._ack(templates, p=profile, what=last.site or "Chrome"))
            if corrected:
                fixed = self._correct_target(rest, last)
                if fixed:
                    return fixed

        reference = re.match(r"^(?:open|launch|go\s+to|show|use)\s+(?:it|that|that\s+one|there|the\s+same"
                             r"(?:\s+(?:website|site|page|one|app))?)(?:\s+again)?(?P<tail>.*)$", rest, re.I)
        if reference or re.fullmatch(r"go\s+there", rest, re.I):
            return self._reference(reference.group("tail").strip() if reference else "", last)
        # a browser request that names something JARVIS does not know: ask, do not guess
        intent = parse_browser_request(text)
        if intent and intent.unknown and (intent.profile or intent.app):
            what = intent.unknown[0]
            self.pending = Pending("unknown_site", intent.question, slot=intent.profile, options=[what],
                                   at=self.clock())
            return Resolution(reply=intent.question, kind="clarify")

        return None

    def _correct_target(self, rest: str, last: Action) -> Resolution | None:
        """'actually open github' / 'no, google' / 'search for cats instead' keep the profile."""
        search = re.match(r"^(?:search|find|look\s+up)(?:\s+for)?\s+(?P<q>.+)$", rest, re.I)
        if search and last.site in SEARCH_URLS:
            steps = intent_steps(BrowserIntent(site=last.site, query=search.group("q"), profile=last.profile))
            return Resolution(steps=steps, note="Of course.", kind="correction") if steps else None
        target = re.sub(r"^(?:open|go\s+to|use|try)\s+", "", rest, flags=re.I)
        site = resolve_site(target)
        if site:
            steps = [{"tool": "open_in_chrome_profile", "args": {"profile": last.profile, "url": site}}] \
                if last.profile else [{"tool": "open_website", "args": {"url": site}}]
            return Resolution(steps=steps, note=f"Certainly. {site.capitalize()} instead.", kind="correction")
        return None

    def _reference(self, tail: str, last: Action | None) -> Resolution:
        if last is None or not (last.site or last.app):
            self.pending = Pending("need_target", "Open what, Boss? Tell me the app or website.", at=self.clock())
            return Resolution(reply=self.pending.question, kind="clarify")
        if last.kind == "app" and not tail:
            return Resolution(steps=[{"tool": "open_app", "args": {"name": last.app}}], kind="reference")
        profile, _rest = split_profile(tail) if tail else ("", "")
        another = profile.lower() in ("another", "different", "other", "a different", "some other", "the other") \
            or bool(re.search(r"\b(?:another|different|other)\s+profile\b", tail, re.I))
        if another:
            profile = ""
        if another and not profile:
            step = {"tool": "open_in_chrome_profile", "args": {"url": last.site}}
            self.pending = Pending("need_profile", "Which profile should I use?", step, at=self.clock())
            return Resolution(reply=self.pending.question, kind="clarify")
        if last.kind == "browser" and (profile or not tail):
            steps = intent_steps(BrowserIntent(site=last.site, query=last.query, profile=profile or last.profile))
            if steps:
                return Resolution(steps=steps, kind="reference",
                                  note=f"Opening {last.site or 'it'}" + (f" in your {profile} profile." if profile else "."))
        return Resolution(reply=f"Do you mean {last.site or last.app}? Say it again with where to open it.", kind="clarify")

    def _answer_pending(self, text: str) -> Resolution | None:
        from core.quick_router import quick_route          # local import: quick_router does not know about context
        p = self.pending
        _c, rest = strip_correction(text)
        if re.fullmatch(r"(?:cancel|never\s*mind|forget\s+it|stop|leave\s+it)", clean_utterance(text), re.I):
            self.pending = None
            return Resolution(reply="Cancelled, Boss.", kind="pending_answer")
        if p.kind == "choose_profile":
            try:
                folder = pick_among(p.options or [], rest)
            except Exception:                                 # Chrome profile list unreadable: ask again below
                folder = None
            if folder:
                step = copy.deepcopy(p.step)
                step["args"]["profile"] = folder
                self.pending = None
                return Resolution(steps=[step], note="Got it.", kind="pending_answer")
        elif p.kind == "need_profile" and rest:
            step = copy.deepcopy(p.step)
            step["args"]["profile"] = profile_reference(rest) or rest
            self.pending = None
            return Resolution(steps=[step], kind="pending_answer")
        elif p.kind == "need_target" and rest:
            self.pending = None
            steps = quick_route(f"open {rest}")
            return Resolution(steps=steps, kind="pending_answer") if steps else None
        elif p.kind == "unknown_site":
            unknown = (p.options or [""])[0]
            if re.match(r"^(?:search|google|look\s+up|yes|yeah|yep|sure)\b", rest, re.I):
                from urllib.parse import quote_plus
                url = "https://www.google.com/search?q=" + quote_plus(unknown)
                step = {"tool": "open_in_chrome_profile", "args": {"profile": p.slot, "url": url}} if p.slot \
                    else {"tool": "search_web", "args": {"query": unknown}}
                self.pending = None
                return Resolution(steps=[step], note=f"Searching for {unknown}.", kind="pending_answer")
            site = resolve_site(rest)
            if site:
                step = {"tool": "open_in_chrome_profile", "args": {"profile": p.slot, "url": site}} if p.slot \
                    else {"tool": "open_website", "args": {"url": site}}
                self.pending = None
                return Resolution(steps=[step], kind="pending_answer")
        # not an answer: a new command or an ordinary message ends the question; otherwise ask once more
        if quick_route(text) is not None or p.tries >= 1 or _new_message(rest):
            self.pending = None
            return None
        p.tries += 1
        return Resolution(reply="I'm still not sure which one you mean. " + p.question, kind="clarify")
