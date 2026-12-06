"""The assistant's core. Interfaces send text in; text comes back out."""
import re
from config import settings
from core.ai_brain import AIBrain
from core.chat_store import ChatStore, format_recent
from core.command_router import CommandRouter
from core.context import ConversationContext
from core.utterance import clean_utterance
from core.logger import get_logger
from core.permission import PermissionManager
from core import voice_commands
from core.quick_router import quick_route
from core.task_planner import PlanError, TaskPlanner, plan_is_grounded, validate_plan
from services import supabase_service, translate_service, voice_prefs
from services.ollama_service import OllamaError, OllamaService
from tools import load_all
from tools.registry import all_tools, signature

log = get_logger("jarvis.assistant")

HELP_TEXT = """Built-in commands: help, status, tools, clear, history (saved chats), clear history, exit
Say or type things like:
  open spotify / open chrome and vscode / open downloads / close notepad
  send mail to rahul@gmail.com saying hi   (drafts: compose mail to ...)
  save contact rahul as rahul@gmail.com, then: send mail to rahul saying I will be late
  volume up / set volume to 40 / mute / pause / next song / brightness down
  search youtube for lo-fi music / search python tutorials
  in my study profile open whatsapp / show my chrome profiles
  open youtube and search mrbeast / search mrbeast in that (uses the YouTube tab already open)
  open abdul college profile / open abdul personal profile (college = school email, personal = gmail)
  voices / speak telugu / speak english / my mother tongue is telugu / male voice / female voice
  next voice / use voice 2 / speak slower / voice pitch higher / test voice
  pause the video / stop the youtube video / pause the video in my personal thirumala profile
  system stats / take a screenshot / organize my downloads (then: undo organize)
  shut down in 30 minutes / restart / sleep / lock / cancel shutdown (risky ones ask first)
Or just chat: explain quicksort, help me debug code..."""


_ACTION_WORDS = re.compile(
    r"\b(open|close|launch|start|send|mail|email|search|play|find|create|make|write|save|delete|move|copy|"
    r"set|turn|shut|restart|lock|take|show|list|organi[sz]e|undo|volume|brightness|mute|type|run|download|"
    r"rename|go|call|message|whatsapp|profile|youtube|gmail|chrome|folder|file|screenshot|battery)\b", re.I)
_CHAT_START = re.compile(r"^(ok|okay|yes|yeah|no|sure|fine|nice|great|cool|wow|lol|hmm|"
                         r"i\s+(?:didn'?t|did\s+not|don'?t|do\s+not|never|said|told|think|love|like|hate|was|will)|"
                         r"hi|hello|hey|thanks|thank you|good\s+(morning|evening|night|afternoon)|what|why|how|who|"
                         r"when|where|which|explain|tell me|define|describe|is |are |do |does |can you explain|"
                         r"i am|i'm|i feel|help me understand|teach)\b", re.I)


def looks_like_chat(text: str) -> bool:
    """Plain conversation or a question with no action word: no need to plan tool steps."""
    t = text.strip()
    if _ACTION_WORDS.search(t):
        return False
    return bool(_CHAT_START.match(t)) or t.endswith("?")


_TRANSLATE_PATTERNS = tuple(re.compile(p, re.I) for p in (
    r"^(?:say|tell\s+me|write|type)\s+(?P<p>.+?)\s+in\s+(?P<l>[a-z]+)$",
    r"^how\s+(?:do\s+(?:i|you)\s+|to\s+|can\s+i\s+)?say\s+(?P<p>.+?)\s+in\s+(?P<l>[a-z]+)$",
    r"^translate\s+(?P<p>.+?)\s+(?:to|into|in)\s+(?P<l>[a-z]+)$",
    r"^what(?:'s|\s+is|\s+does)\s+(?P<p>.+?)\s+(?:in|mean\s+in)\s+(?P<l>[a-z]+)$",
))
_TRANSLATE_LEAD = re.compile(r"^(?:(?:ok(?:ay)?|please|jarvis|hey|can\s+you|could\s+you|now)\b[,\s]*)+", re.I)


def parse_translation_request(text: str):
    """'ok say i love you in telugu' -> ('i love you', 'telugu'). None if it is not such a request."""
    t = _TRANSLATE_LEAD.sub("", text.strip().strip(" .!?"))
    for pattern in _TRANSLATE_PATTERNS:
        m = pattern.match(t)
        if m:
            key = voice_prefs.language_key(m.group("l"))
            phrase = m.group("p").strip().strip("\"'")
            if key and phrase:
                return phrase, key
    return None


class Assistant:
    def __init__(self, service=None, confirm=None, store: ChatStore | None = None, cloud=None) -> None:
        load_all()
        self.name = settings.ASSISTANT_NAME
        self.user = settings.USER_NAME
        self.running = True
        self.service = service or OllamaService()
        if store is None and settings.PERSIST_CHAT:
            store = ChatStore(settings.CHAT_FILE)
        self.store = store                      # saves the chat so it survives a restart
        self.cloud = cloud if cloud is not None else supabase_service.get_default()   # optional Supabase copy
        self.brain = AIBrain(self.service, store.load_memory(settings.MAX_HISTORY) if store else None)
        self.restored = len(self.brain.history) // 2
        self._is_voice_setting = False
        self._translate_warned = ""
        self.planner = TaskPlanner(self.service)
        self.router = CommandRouter(PermissionManager(confirm))
        self.pending_profile = ""        # an ambiguous profile name waiting for "scds", "college"...
        self.ctx = ConversationContext()  # what we just did / what we are waiting to be told (follow-ups)
        self.dev_mode = False             # "developer mode on": show intent, tool, arguments and result
        self._trace: list[str] = []
        log.info("Assistant started (model %s)", settings.OLLAMA_MODEL)

    def greet(self) -> str:
        memory = f" I remember our last {self.restored} chats." if self.restored else ""
        return f"Hello {self.user}, {self.name} is online.{memory} Type 'help' for commands."

    def status(self) -> str:
        lines = [f"Model: {settings.OLLAMA_MODEL} | Tools: {len(all_tools())}"]
        try:
            if not self.service.is_running():
                lines.append("Ollama: NOT running. Start the Ollama app or run 'ollama serve'.")
            elif self.service.has_model():
                lines.append("Ollama: running, model is installed.")
            else:
                lines.append(f"Ollama: running, but model missing. Run: ollama pull {settings.OLLAMA_MODEL}")
        except OllamaError as exc:
            lines.append(f"Ollama problem: {exc}")
        if self.cloud.enabled:
            ok, detail = self.cloud.ping()
            lines.append(f"Supabase: {'connected, chats are backed up' if ok else 'PROBLEM - ' + detail}")
        return "\n".join(lines)

    def _profile_followup(self, text: str) -> str | None:
        """After 'azeez matches more than one profile', a short answer like 'scds' or 'college'
        is the missing detail, not a new question."""
        pending, self.pending_profile = self.pending_profile, ""
        words = text.strip().split()
        if not pending or not words or len(words) > 4 or quick_route(text) is not None:
            return None
        step = {"tool": "open_in_chrome_profile", "args": {"profile": f"{pending} {text.strip()}"}}
        reply = self._run_plan([step])
        if "more than one profile" in reply or "Which " in reply:
            self.pending_profile = f"{pending} {text.strip()}"
        elif "[X]" in reply:
            return None                                   # not a profile detail after all
        return reply

    def _run_plan(self, steps: list[dict]) -> str:
        results = self.router.run_plan(steps)
        self.ctx.record(steps, results)
        for step, r in zip(steps, results):
            self.cloud.log_command(step["tool"], step.get("args"), r.ok, r.message)
            self._trace.append(f"tool: {step['tool']}  args: {step['args']}  -> {'OK' if r.ok else 'FAILED'}: {r.message[:120]}")
        for step, r in zip(steps, results):               # remember an ambiguous profile for the next message
            if not r.ok and step["tool"] in ("open_in_chrome_profile", "search_site", "compose_email") \
                    and ("more than one profile" in r.message or "Which " in r.message and "profile" in r.message):
                self.pending_profile = step["args"].get("profile", "")
        lines = [f"[{'OK' if r.ok else 'X'}] {r.tool}: {r.message}" for r in results]
        skipped = len(steps) - len(results)
        if skipped:
            lines.append(f"Stopped. {skipped} later step(s) were not run.")
        return "\n".join(lines)

    def handle(self, text: str) -> str:
        """Run one request. Answers come back in the language chosen with 'speak telugu'."""
        self.brain.last_exchange = None
        self._trace = [f"heard: {text.strip()!r}", f"cleaned: {clean_utterance(text)!r}"] if self.dev_mode else []
        reply = self._handle(text)
        if self.dev_mode and self._trace and len(self._trace) > 2:
            reply += "\n[dev] " + "\n[dev] ".join(self._trace)
        shown = self._localize(reply, text)
        skip = text.strip().lower() in ("exit", "quit", "bye", "history", "clear", "clear history")
        if self.store and shown and not skip:
            self.store.add(text.strip(), shown, self.brain.last_exchange)
        if shown and not skip:
            self.cloud.log_chat(text.strip(), shown)      # background copy to Supabase (does nothing if off)
        return shown

    def _localize(self, reply: str, request: str) -> str:
        language = voice_prefs.get().language
        if language == "english" or not reply or self._is_voice_setting:
            return reply
        try:
            return translate_service.translate(reply, voice_prefs.language_code(language))
        except translate_service.TranslateError as exc:
            log.warning("Not translated: %s", exc)
            name = voice_prefs.LANGUAGES[language]["name"]
            if str(exc) != self._translate_warned:        # tell the user once, not on every answer
                self._translate_warned = str(exc)
                return f"{reply}\n({name} answers are off right now: {exc})"
            return reply

    def _ask_brain(self, text: str) -> str:
        """Chat with the AI. In Telugu/Hindi mode, text typed in English letters is understood first."""
        language = voice_prefs.get().language
        asked, note = text, ""
        if language != "english" and translate_service.looks_romanized(text):
            try:
                asked = translate_service.romanized_to_english(text, voice_prefs.language_code(language))
                note = f"I understood: {asked}. "
            except translate_service.TranslateError as exc:
                log.warning("Could not read romanized input: %s", exc)
        return note + self.brain.chat(asked)

    def _handle(self, text: str) -> str:
        self._is_voice_setting = False
        text = text.strip()
        if not text:
            return ""
        log.info("User input: %s", text)
        command = text.lower()

        if command in ("exit", "quit", "bye"):
            self.running = False
            return "Goodbye!"
        if command == "help":
            return HELP_TEXT
        if command == "status":
            return self.status()
        if command == "tools":
            return "\n".join(f"  {signature(t)}  [{t.risk}]" for t in all_tools().values())
        if command in ("developer mode on", "dev mode on", "debug mode on"):
            self.dev_mode = True
            return "Developer mode on. After each command I will show how I understood it."
        if command in ("developer mode off", "dev mode off", "debug mode off"):
            self.dev_mode = False
            return "Developer mode off."
        if command in ("show context", "what do you remember", "short term memory"):
            return "Short-term context:\n" + self.ctx.describe()
        if command == "clear":
            self.ctx.forget()
            self.brain.reset()
            if self.store:
                self.store.mark_cleared()
            return "Conversation memory cleared. (The saved history is kept: say 'history' to read it.)"
        if command in ("history", "chat history", "show history", "show chat history", "my chat history",
                       "show my chat history"):
            self._is_voice_setting = True
            return format_recent(self.store.recent(10)) if self.store else \
                "Chat saving is off. Set JARVIS_PERSIST_CHAT=1 in .env."
        if command in ("clear history", "delete history", "delete chat history", "forget everything"):
            self.brain.reset()
            if self.store:
                self.store.wipe()
            return "Saved conversation deleted."

        wanted = parse_translation_request(text)      # 'say i love you in telugu' is a translation,
        if wanted:                                    # not a request to switch language
            phrase, key = wanted
            self._is_voice_setting = True
            try:
                return translate_service.translate(phrase, voice_prefs.language_code(key))
            except translate_service.TranslateError as exc:
                return f"I could not translate that right now. {exc}"

        voice_reply = voice_commands.handle(text)     # 'speak telugu', 'male voice', 'speak slower'...
        if voice_reply is not None:
            self._is_voice_setting = True             # already in the right language, do not translate
            return voice_reply

        resolution = self.ctx.resolve(text)           # follow-ups, corrections, "it", "again", answers to my questions
        if resolution is not None:
            log.info("Context resolution (%s): %s", resolution.kind, resolution.steps or resolution.reply)
            self._trace.append(f"intent: follow-up ({resolution.kind})")
            if resolution.reply is not None:
                return resolution.reply
            try:
                steps = validate_plan({"steps": resolution.steps})
            except PlanError as exc:
                return f"I could not do that: {exc}"
            reply = self._run_plan(steps)
            return f"{resolution.note}\n{reply}" if resolution.note else reply

        followup = self._profile_followup(text)       # "scds" after "azeez matches more than one profile"
        if followup is not None:
            return followup

        steps = quick_route(text)             # instant path for common commands, no AI needed
        if steps:
            try:
                steps = validate_plan({"steps": steps})
            except PlanError as exc:
                log.warning("Quick route rejected: %s", exc)
                steps = None
        if steps:
            log.info("Quick route: %s", steps)
            self._trace.append("intent: direct command (no AI needed)")
            return self._run_plan(steps)

        try:
            native_mode = voice_prefs.get().language != "english"
            if looks_like_chat(text) or (native_mode and translate_service.looks_romanized(text)):
                # chat (or Telugu typed in English letters): skip the planner, one AI call instead of two
                return self._ask_brain(text)
            plan = self.planner.make_plan(text)
            if plan.steps and not plan_is_grounded(text, plan.steps):
                log.warning("Plan ignored, it does not match what was said: %s", plan.steps)
                return self._ask_brain(text)
            if plan.steps:
                return self._run_plan(plan.steps)
            return self._ask_brain(text)
        except OllamaError as exc:
            log.error("Ollama error: %s", exc)
            return f"I can't reach my AI brain right now. {exc}"
