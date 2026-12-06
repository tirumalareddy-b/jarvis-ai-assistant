"""Voice: speech-to-text (faster-whisper, offline) and text-to-speech (Windows built-in voices).

Listening is offline (faster-whisper). Speaking uses free Microsoft Edge neural voices when
the internet is on, and the offline Windows voices otherwise.
"""
import re
import subprocess
import sys
import threading
import time
from collections import deque
from concurrent.futures import TimeoutError as FutureTimeout

from config import settings
from core.logger import get_logger
from services import elevenlabs_service as el

log = get_logger("jarvis.voice")


class VoiceError(Exception):
    """Raised for microphone / speech model problems, with a message fit for the user."""


# --------------------------------------------------------------------------- text helpers
_CODE_BLOCK = re.compile(r"```.*?```", re.S)
_URL = re.compile(r"https?://\S+")
_STEP_TAG = re.compile(r"^\[(?:OK|X)\]\s*(?:\w+:\s*)?", re.M)
_MARKDOWN = re.compile(r"[*#`>|]+")


def speakable(text: str, limit: int = 450) -> str:
    """Turn a reply into something pleasant to hear: no code, links or markdown symbols."""
    text = _CODE_BLOCK.sub(" (code is shown on screen) ", text)
    text = _URL.sub(" link ", text)
    text = _STEP_TAG.sub("", text)
    text = _MARKDOWN.sub("", text).replace("_", " ")
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        cut = text[:limit]
        end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
        text = cut[:end + 1] if end > 80 else cut.rsplit(" ", 1)[0]
    return text


_JUNK = {"", "you", "thank you", "thanks", "thanks for watching", "bye", "the end", "okay", "uh", "um"}
_WAKE_ALIASES = ("jarvis", "jarvice", "jarves", "jarvus", "jarviss")


_WAKE_RE = None


def extract_command(text: str, wake: str | None = None) -> str | None:
    """Hands-free mode: return the command after the wake word, '' if only the wake word was said,
    or None if the wake word was not heard (so the speech is ignored).

    Handles 'Hey Jarvis, Jarvis, open chrome' (repeated wake word) and common mis-hearings.
    The wake word has to be at the start: 'I told my friend about jarvis' is not a command."""
    from core.utterance import WAKE_NAMES, clean_utterance
    wake = (wake or settings.WAKE_WORD).lower()
    names = {wake, *_WAKE_ALIASES, *WAKE_NAMES} if wake == "jarvis" else {wake}
    words = re.findall(r"[a-z0-9']+", text.lower())
    for i, w in enumerate(words[:4]):                  # the wake word must be at the start ("hey jarvis ...")
        if w in names:
            after = re.split(rf"\b{re.escape(w)}\b", text, maxsplit=1, flags=re.I)[-1]
            command = clean_utterance(after)           # drops a second 'jarvis', 'please', fillers
            return re.sub(r"[^\w\s@.'\-]", "", command.lower()).strip() if command else ""
    return None


def is_junk(text: str) -> bool:
    """Whisper invents phrases like 'Thank you.' from silence; ignore those."""
    return re.sub(r"[^a-z ]", "", text.lower()).strip() in _JUNK


_DANGLING = {"and", "or", "to", "in", "on", "at", "with", "the", "a", "an", "my", "of", "for", "then", "from",
             "into", "by", "open", "launch", "start", "search", "play", "send", "go", "show", "close", "use",
             "type", "find", "but", "so", "that", "is", "are"}


def is_incomplete(text: str) -> bool:
    """'open youtube in' / 'search for' / 'send mail to ...' : the sentence stopped half way."""
    t = text.strip()
    if not t:
        return False
    if t.endswith((",", "-", "\u2026", "...")):
        return True
    words = re.findall(r"[a-z0-9']+", t.lower())
    return bool(words) and words[-1] in _DANGLING


class CommandGate:
    """Decides whether recognised speech should run: not a duplicate, not a hallucination, not JARVIS's own
    voice coming back through the microphone."""

    def __init__(self, window: float = 4.0, clock=time.monotonic) -> None:
        self.window, self.clock = window, clock
        self._last = ("", -1e9)
        self._spoken = ("", -1e9)

    @staticmethod
    def _norm(text: str) -> str:
        from core.utterance import clean_utterance           # "...please" / "hey jarvis ..." compare as equal
        return " ".join(re.findall(r"[a-z0-9]+", clean_utterance(text).lower()))

    def note_spoken(self, text: str) -> None:
        """Tell the gate what JARVIS just said, so his own voice is not taken as a command."""
        self._spoken = (self._norm(text), self.clock())

    def check(self, text: str) -> str:
        """'' = fine, otherwise why it is rejected: junk | duplicate | echo."""
        import difflib
        now, norm = self.clock(), self._norm(text)
        if len(norm) < 2 or is_junk(text):
            return "junk"
        words = norm.split()
        if len(words) >= 4 and len(set(words)) <= max(1, len(words) // 4):       # "go go go go go"
            return "junk"
        if re.fullmatch(r"(.{3,60}?)(?:\s+\1){1,}", norm):                      # a phrase repeated: Whisper loop
            return "junk"
        last, at = self._last
        if now - at <= self.window and difflib.SequenceMatcher(None, last, norm).ratio() >= 0.92:
            return "duplicate"
        spoken, spoke_at = self._spoken
        if spoken and now - spoke_at <= 12 and len(norm) >= 8 and (
                norm in spoken or difflib.SequenceMatcher(None, spoken, norm).ratio() >= 0.8):
            return "echo"
        return ""

    def accept(self, text: str) -> str:
        reason = self.check(text)
        if not reason:
            self._last = (self._norm(text), self.clock())
        return reason


# --------------------------------------------------------------------------- speaking
_PS_SCRIPT = (
    "[Console]::InputEncoding=[Text.Encoding]::UTF8;"
    "Add-Type -AssemblyName System.Speech;"
    "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
    "$s.Rate={rate};$s.Volume=100;"
    "{voice}"
    "$s.Speak([Console]::In.ReadToEnd())"
)


def split_chunks(text: str, size: int = 220) -> list[str]:
    """Cut text into sentence-sized pieces so the first words are heard quickly."""
    sentences = re.split(r"(?<=[.!?\u0964\u0965])\s+", text.strip())
    chunks: list[str] = []
    for sentence in sentences:
        if chunks and len(chunks[-1]) + len(sentence) + 1 <= size:
            chunks[-1] += " " + sentence
        else:
            chunks.append(sentence)
    return [c for c in chunks if c.strip()]


def voice_chunks(text: str, size: int = 220) -> list[tuple[str, bool]]:
    """Older helper (the Speaker now uses voice_prefs.plan_segments). [(text, is_latin)] - consecutive sentences in the same script are grouped, so English words
    use the English voice and Telugu sentences use the Telugu voice."""
    from services.voice_prefs import is_latin
    out: list[tuple[str, bool]] = []
    for sentence in re.split(r"(?<=[.!?\u0964\u0965])\s+", text.strip()):
        if not sentence.strip():
            continue
        latin = is_latin(sentence)
        if out and out[-1][1] == latin and len(out[-1][0]) + len(sentence) + 1 <= size:
            out[-1] = (out[-1][0] + " " + sentence, latin)
        else:
            out.append((sentence, latin))
    return out


class _EdgeLoop:
    """One background event loop reused for every sentence (no new connection set-up each time)."""
    _loop = None
    _lock = threading.Lock()

    @classmethod
    def run(cls, coro, timeout: float = 25.0):
        import asyncio
        with cls._lock:
            if cls._loop is None:
                cls._loop = asyncio.new_event_loop()
                threading.Thread(target=cls._loop.run_forever, daemon=True).start()
        return asyncio.run_coroutine_threadsafe(coro, cls._loop).result(timeout)

    @classmethod
    def submit(cls, coro):
        import asyncio
        with cls._lock:
            if cls._loop is None:
                cls._loop = asyncio.new_event_loop()
                threading.Thread(target=cls._loop.run_forever, daemon=True).start()
        return asyncio.run_coroutine_threadsafe(coro, cls._loop)


class _Mci:
    """Plays an mp3 through Windows' built-in MCI player (no extra libraries)."""
    _count = 0

    @classmethod
    def play(cls, path: str, keep_going) -> None:
        import ctypes
        import time
        mci = ctypes.windll.winmm.mciSendStringW
        cls._count += 1
        alias = f"jarvis{cls._count}"
        buf = ctypes.create_unicode_buffer(64)
        if mci(f'open "{path}" type mpegvideo alias {alias}', None, 0, 0):
            raise OSError("Windows could not open the audio")
        try:
            mci(f"play {alias}", None, 0, 0)
            time.sleep(0.03)
            while keep_going():
                mci(f"status {alias} mode", buf, 63, 0)
                if buf.value != "playing":
                    break
                time.sleep(0.05)
        finally:
            mci(f"stop {alias}", None, 0, 0)
            mci(f"close {alias}", None, 0, 0)


def _online() -> bool:
    from services.net_status import check_internet
    return check_internet(timeout=1.5)


def describe_failure(exc: BaseException) -> str:
    """A short, plain reason why the neural voice could not be used (for logs and for the user)."""
    name = type(exc).__name__
    if isinstance(exc, el.ElevenLabsError):
        return "ElevenLabs: " + exc.user_message
    if isinstance(exc, ImportError):
        return "the edge-tts package is not installed (run: pip install -r requirements.txt)"
    if isinstance(exc, (FutureTimeout, TimeoutError)) or "Timeout" in name:
        return "Microsoft's speech service timed out"
    if isinstance(exc, OSError) or "ClientConnector" in name or "ClientOSError" in name or "WebSocket" in name:
        if not _online():
            return "there is no internet connection to Microsoft's speech service"
        return f"Microsoft's speech service could not be reached ({name})"
    if name == "NoAudioReceived":
        return "Microsoft's speech service returned no audio for this voice"
    return f"{name}: {exc}"[:160]


_windows_voices: list[tuple[str, str]] | None = None


def installed_windows_voices() -> list[tuple[str, str]]:
    """[(voice name, culture)] of the offline Windows voices, e.g. ('Microsoft Zira Desktop', 'en-US')."""
    global _windows_voices
    if _windows_voices is not None:
        return _windows_voices
    found: list[tuple[str, str]] = []
    if sys.platform == "win32":
        script = ("Add-Type -AssemblyName System.Speech;"
                  "(New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices()|"
                  "%{$_.VoiceInfo.Name+'|'+$_.VoiceInfo.Culture.Name}")
        try:
            out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                                 capture_output=True, text=True, timeout=20,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            found = [tuple(line.strip().split("|", 1)) for line in out.splitlines() if "|" in line]
        except (OSError, subprocess.SubprocessError) as exc:
            log.warning("Could not list the Windows voices: %s", exc)
    _windows_voices = found
    return found


def windows_voice_for(language: str) -> str | None:
    """An installed offline Windows voice that really speaks this language, or None.
    Compared by language code ('te' for Telugu), never by guessing from the name."""
    from services.voice_prefs import language_code
    code = language_code(language)
    for name, culture in installed_windows_voices():
        if culture.lower().split("-")[0] == code:
            return name
    return None


def unavailable_message(language: str, reason: str) -> str:
    from services.voice_prefs import LANGUAGES
    name = LANGUAGES[language]["name"]
    return (f"The {name} voice is unavailable: {reason}, and no offline {name} voice is installed in Windows. "
            f"I will show the text only instead of reading {name} in an English voice.")


class Speaker:
    """Reads text aloud. Best quality: Microsoft Edge neural voices (free, needs internet).

    The voice is chosen from the LETTERS of every sentence (Telugu letters -> a Telugu voice, Hindi ->
    Hindi, Tamil -> Tamil, English -> the selected English voice), never from the saved language alone.
    If the correct-language neural voice fails, an installed offline Windows voice for the SAME language
    is used when there is one; otherwise the problem is reported and that text is not read aloud.
    A non-English text is never read with an English voice.
    One utterance at a time; call stop() to cut it off."""

    def __init__(self, rate: int | None = None, voice: str | None = None, on_problem=None) -> None:
        self.rate = max(-10, min(10, settings.TTS_RATE if rate is None else rate))
        self.voice = settings.TTS_VOICE if voice is None else voice      # Windows English fallback voice
        self.engine = settings.TTS_ENGINE                                # "edge" or "windows"
        self.on_problem = on_problem                                     # called with a message for the user
        self.last_problem = ""                                           # newest problem, "" if none
        self.last_report: list[str] = []                                 # which voice read each piece
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self._generation = 0
        self._voice_cache: dict[str, str] = {}
        self._lock = threading.Lock()
        self._pool = None                       # 2 parallel ElevenLabs requests (free plans allow few)
        self._eleven_blocked_until = 0.0        # after a failure ElevenLabs is skipped for a while
        self._eleven_last_problem = ""

    # ----- state
    @property
    def available(self) -> bool:
        return sys.platform == "win32"

    @property
    def speaking(self) -> bool:
        thread = self._thread
        return thread is not None and thread.is_alive()

    # ----- Windows voices (offline fallback)
    def _command(self, voice_name: str | None = None) -> list[str]:
        name = (voice_name or self.voice or "Zira").replace("'", "")    # Zira = the female English voice
        voice = (f"$v=$s.GetInstalledVoices()|%{{$_.VoiceInfo.Name}}|"
                 f"?{{$_ -like '*{name}*'}}|select -First 1;if($v){{$s.SelectVoice($v)}};")
        script = _PS_SCRIPT.format(rate=self.rate, voice=voice)
        return ["powershell", "-NoProfile", "-NonInteractive", "-Command", script]

    def _speak_windows(self, text: str, generation: int, voice_name: str | None = None) -> None:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self._proc = subprocess.Popen(
                self._command(voice_name), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, creationflags=flags)
            self._proc.stdin.write(text.encode("utf-8"))
            self._proc.stdin.close()
        except OSError as exc:
            log.error("Speech failed to start: %s", exc)
            self._proc = None
            return
        while self._proc is not None and self._proc.poll() is None and generation == self._generation:
            threading.Event().wait(0.05)

    # ----- neural voices
    def _pick_voice(self, text: str) -> tuple[str, int, int]:
        """Voice, speed and pitch for the FIRST piece of `text` (kept for older callers)."""
        from services import voice_prefs as vp
        p = vp.get()
        segments = vp.plan_segments(text, p)
        return (segments[0].voice if segments else p.voice_for("english")), p.rate, p.pitch

    def _resolve_voice(self, wanted: str) -> str:
        """Use the preferred voice if Microsoft still offers it, else a same-language/gender one."""
        if wanted in self._voice_cache:
            return self._voice_cache[wanted]
        import edge_tts
        from services import voice_prefs as vp
        resolved = wanted
        try:
            names = {v["ShortName"]: v for v in _EdgeLoop.run(edge_tts.list_voices(), 15)}
            if wanted not in names:
                locale, gender = wanted.rsplit("-", 1)[0], vp.get().gender_of(wanted).capitalize()
                same = [n for n, v in names.items() if v["Locale"] == locale and v["Gender"] == gender]
                same = same or [n for n, v in names.items() if v["Locale"].split("-")[0] == locale.split("-")[0]]
                resolved = same[0] if same else wanted     # never a different language
            self._voice_cache[wanted] = resolved
        except Exception as exc:                    # offline: just try the name we have
            log.warning("Could not list voices: %s", exc)
        return resolved

    def warm_up(self) -> None:
        """Call once at start-up: connects and checks the voices in the background, so the first
        answer is spoken without the usual delay."""
        if not self._neural_ready():
            return

        def work():
            try:
                from services import voice_prefs as vp
                p = vp.get()
                self._resolve_voice(p.voice_for("english"))
                if p.language != "english":
                    self._resolve_voice(p.voice_for(p.language))
            except Exception as exc:
                log.info("Voice warm-up skipped: %s", exc)
        threading.Thread(target=work, daemon=True).start()

    def _start_synthesis(self, text: str, voice: str, rate: int, pitch: int, path: str):
        import edge_tts
        communicate = edge_tts.Communicate(text, self._resolve_voice(voice),
                                           rate=f"{rate:+d}%", pitch=f"{pitch:+d}Hz")
        return _EdgeLoop.submit(communicate.save(path))

    def _neural_ready(self) -> bool:
        if self.engine != "edge":
            return False
        try:
            import edge_tts  # noqa: F401
        except ImportError:
            return False
        return True

    def _neural_off_reason(self) -> str:
        if self.engine != "edge":
            return "neural voices are switched off (JARVIS_TTS_ENGINE is not 'edge')"
        return describe_failure(ImportError())

    @staticmethod
    def _await(item, generation_ok, deadline: float = 25.0) -> tuple[str, str]:
        """Wait for one synthesised sentence: ('ok'|'failed'|'stopped', reason)."""
        if isinstance(item, BaseException):
            return "failed", describe_failure(item)
        waited = 0.0
        while True:
            if not generation_ok():
                return "stopped", ""
            try:
                item.result(0.05)
                return "ok", ""
            except FutureTimeout:
                if item.done():                          # the request itself timed out
                    return "failed", describe_failure(item.exception() or TimeoutError())
                waited += 0.05
                if waited >= deadline:
                    return "failed", describe_failure(TimeoutError())
            except Exception as exc:
                return "failed", describe_failure(exc)

    def _report(self, message: str) -> None:
        log.error(message)
        self.last_problem = message
        if self.on_problem is not None:
            try:
                self.on_problem(message)
            except Exception as exc:                     # a broken UI callback must not stop the voice
                log.warning("Problem callback failed: %s", exc)

    def _fallback(self, seg, reason: str, generation: int, reported: set) -> None:
        """The neural voice failed for this piece. Use an offline voice of the SAME language, or say so."""
        log.warning("Neural %s voice failed: %s", seg.language, reason)
        if seg.language == "english":
            self._speak_windows(seg.text, generation)
            self.last_report.append(f"english: offline Windows voice (neural voice failed: {reason})")
            return
        name = windows_voice_for(seg.language)
        if name:
            self._speak_windows(seg.text, generation, name)
            self.last_report.append(f"{seg.language}: offline Windows voice '{name}' (neural voice failed: {reason})")
        elif seg.language not in reported:
            reported.add(seg.language)
            self.last_report.append(f"{seg.language}: NOT SPOKEN ({reason})")
            self._report(unavailable_message(seg.language, reason))

    # ----- ElevenLabs (the main voice when it is set up; Microsoft voices are the fallback)
    def _get_pool(self):
        from concurrent.futures import ThreadPoolExecutor
        if self._pool is None:
            self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="jarvis-tts")
        return self._pool

    def _eleven_wanted(self, prefs) -> bool:
        if self.engine == "windows" or prefs.engine == "edge":
            return False
        return el.any_configured() and time.monotonic() >= self._eleven_blocked_until

    def _eleven_failed(self, exc: "el.ElevenLabsError") -> None:
        self._eleven_blocked_until = time.monotonic() + (600 if exc.permanent else 60)
        if exc.user_message != self._eleven_last_problem:             # tell the user once, not every sentence
            self._eleven_last_problem = exc.user_message
            self._report(f"ElevenLabs voice problem: {exc.user_message}. Using the Microsoft voice instead.")

    def _synth_job(self, seg, prefs, path: str) -> str:
        """Runs in a worker thread. ElevenLabs first; on any failure the Microsoft voice makes this piece."""
        if el.configured(seg.language) and time.monotonic() >= self._eleven_blocked_until:
            try:
                how = el.synthesize(seg.text, seg.language, path, prefs)
                self._eleven_last_problem = ""
                return f"elevenlabs:{how}"
            except el.ElevenLabsError as exc:
                self._eleven_failed(exc)
                if not self._neural_ready():
                    raise
        if not self._neural_ready():
            raise ImportError("edge-tts")
        self._start_synthesis(seg.text, seg.voice, prefs.rate, prefs.pitch, path).result(30)
        return "edge"

    def _pause(self, seconds: float, keep_going) -> None:
        end = time.monotonic() + seconds
        while keep_going() and time.monotonic() < end:
            time.sleep(0.02)

    def _run(self, text: str, generation: int, language: str | None = None) -> None:
        import os
        import tempfile
        from services import voice_prefs as vp
        p = vp.get()
        segments = vp.plan_segments(text, p, language_hint=language)
        self.last_problem, self.last_report = "", []
        ok_now = lambda: generation == self._generation              # noqa: E731
        use_el = self._eleven_wanted(p)
        if p.engine == "elevenlabs" and not el.any_configured() and self._eleven_last_problem != "not set up":
            self._eleven_last_problem = "not set up"
            self._report("ElevenLabs is selected but not set up: add ELEVENLABS_API_KEY and ELEVENLABS_VOICE_ID "
                         "to .env. Using the Microsoft voice instead.")
        ready = self._neural_ready() or use_el
        reason = "" if ready else self._neural_off_reason()
        folder = tempfile.mkdtemp(prefix="jarvis_tts_")
        paths = [os.path.join(folder, f"{i}.mp3") for i in range(len(segments))]
        futures: list = []
        reported: set[str] = set()
        try:
            if ready:                                    # every piece is prepared at once, so the next
                for seg, path in zip(segments, paths):   # one is ready when the current one ends
                    try:
                        if use_el:
                            futures.append(self._get_pool().submit(self._synth_job, seg, p, path))
                        else:
                            futures.append(self._start_synthesis(seg.text, seg.voice, p.rate, p.pitch, path))
                    except Exception as exc:
                        futures.append(exc)
            for i, seg in enumerate(segments):
                if not ok_now():
                    return
                state, why = ("failed", reason) if not ready else self._await(
                    futures[i], ok_now, 45.0 if use_el else 25.0)
                if state == "stopped":
                    return
                if state == "ok":
                    label = futures[i].result() if hasattr(futures[i], "result") else None
                    try:
                        _Mci.play(paths[i], ok_now)
                        if isinstance(label, str) and label.startswith("elevenlabs"):
                            how = "cached" if label.endswith("cache") else "live"
                            self.last_report.append(f"{seg.language}: ElevenLabs {el.model_for(seg.language)} "
                                                    f"voice {el.mask(el.voice_id_for(seg.language))} ({how})")
                            if i < len(segments) - 1:
                                self._pause(0.12, ok_now)            # a natural breath between sentences
                        else:
                            self.last_report.append(f"{seg.language}: {self._voice_cache.get(seg.voice, seg.voice)} (neural)")
                        continue
                    except Exception as exc:
                        why = f"audio playback failed ({exc})"
                self._fallback(seg, why, generation, reported)
        finally:
            for f in futures:
                if hasattr(f, "cancel"):
                    f.cancel()
            for path in paths:
                try:
                    os.remove(path)
                except OSError:
                    pass
            try:
                os.rmdir(folder)
            except OSError:
                pass

    # ----- public
    def speak(self, text: str, wait: bool = False, language: str | None = None) -> None:
        """Read `text` aloud. `language` is only used by the voice-test buttons, to settle languages that
        share a script (Marathi/Hindi, Urdu/Arabic) or use Latin letters (Spanish, French, German);
        everything else is detected from the letters of each sentence."""
        text = speakable(text)
        if not text or not self.available:
            return
        with self._lock:
            self.stop()
            old = self._thread
            if old is not None and old.is_alive() and old is not threading.current_thread():
                old.join(0.8)                       # let the previous sentence stop, so audio never overlaps
            generation = self._generation
            self._thread = threading.Thread(target=self._run, args=(text, generation, language), daemon=True)
            self._thread.start()
        if wait:
            self._thread.join()

    def close(self) -> None:
        """Called when JARVIS shuts down: stop speaking and release the worker threads."""
        self.stop()
        if self._pool is not None:
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = None

    def stop(self) -> None:
        self._generation += 1                       # tells any running playback to stop
        proc = self._proc
        if proc is not None and proc.poll() is None:
            proc.kill()
        self._proc = None


class UtteranceDetector:
    """Decides, frame by frame, when someone starts and stops talking.

    Noise handling: the background level is measured first and then keeps adapting while nobody speaks
    (fans, air conditioning, a TV in the next room); speech has to rise clearly above it for ~90 ms, so
    a click, a cough or a door does not start a recording. `sensitivity` > 1 hears quieter speech.

    feed() returns 'waiting', 'speech', 'done' (finished a sentence) or 'timeout' (nobody spoke).
    """

    CALIBRATION_FRAMES = 13          # ~0.4 s of room noise to learn the background level
    ONSET_FRAMES = 3                 # this many loud frames in a row = someone is talking

    def __init__(self, sample_rate: int = 16000, frame_ms: int = 30, silence_end: float = 0.9,
                 max_seconds: float = 15.0, wait_seconds: float = 6.0, min_speech: float = 0.25,
                 sensitivity: float = 1.0):
        self.frame_s = frame_ms / 1000
        self.silence_end, self.max_seconds = silence_end, max_seconds
        self.wait_seconds, self.min_speech = wait_seconds, min_speech
        self.sensitivity = max(0.25, min(4.0, sensitivity))
        self._noise_samples: list[float] = []
        self.noise_floor = 0.004
        self._preroll: deque = deque(maxlen=10)
        self._buf: list = []
        self._speaking = False
        self._loud_run = 0
        self._waited = 0.0
        self._silence = 0.0
        self._speech_s = 0.0

    @property
    def threshold(self) -> float:
        return min(0.05, max(0.010, self.noise_floor * 3.0 + 0.004)) / self.sensitivity

    def feed(self, frame) -> str:
        import numpy as np
        rms = float(np.sqrt(np.mean(np.square(frame)))) if len(frame) else 0.0

        if len(self._noise_samples) < self.CALIBRATION_FRAMES:
            self._noise_samples.append(rms)
            self._preroll.append(frame)
            if len(self._noise_samples) == self.CALIBRATION_FRAMES:
                self.noise_floor = sum(self._noise_samples) / len(self._noise_samples)
            return "waiting"

        loud = rms > self.threshold
        if not self._speaking:
            self._preroll.append(frame)
            if not loud:                                                       # keep learning the room noise
                self.noise_floor = 0.97 * self.noise_floor + 0.03 * rms
                self._loud_run = 0
            else:
                self._loud_run += 1
                if self._loud_run >= self.ONSET_FRAMES:
                    self._speaking = True
                    self._buf = list(self._preroll)
                    self._speech_s = self._loud_run * self.frame_s
                    self._silence = 0.0
                    return "speech"
            self._waited += self.frame_s
            return "timeout" if self._waited >= self.wait_seconds else "waiting"

        self._buf.append(frame)
        if loud:
            self._silence = 0.0
            self._speech_s += self.frame_s
        else:
            self._silence += self.frame_s
        if len(self._buf) * self.frame_s >= self.max_seconds:
            return "done"
        if self._silence >= self.silence_end:
            if self._speech_s >= self.min_speech:
                return "done"
            self._speaking, self._buf, self._loud_run = False, [], 0           # just a click or cough
        return "speech" if self._speaking else "waiting"

    def audio(self):
        import numpy as np
        return np.concatenate(self._buf) if self._buf else np.zeros(0, dtype="float32")


class Listener:
    """Records one spoken sentence from the microphone and turns it into text."""

    SAMPLE_RATE = 16000

    def __init__(self) -> None:
        self._model = None
        self.last_uncertain = False

    def _imports(self):
        try:
            import numpy  # noqa: F401
            import sounddevice as sd
        except ImportError as exc:
            raise VoiceError("Voice needs extra libraries. Run: pip install -r requirements.txt") from exc
        return sd

    def load_model(self) -> None:
        if self._model is not None:
            return
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise VoiceError("Voice needs faster-whisper. Run: pip install -r requirements.txt") from exc
        settings.WHISPER_DIR.mkdir(parents=True, exist_ok=True)
        try:
            log.info("Loading speech model %s", settings.WHISPER_MODEL)
            # CPU on purpose: the GPU's memory is needed for the Ollama language model.
            self._model = WhisperModel(settings.WHISPER_MODEL, device="cpu", compute_type="int8",
                                       download_root=str(settings.WHISPER_DIR))
        except Exception as exc:
            raise VoiceError(
                f"Could not load the speech model '{settings.WHISPER_MODEL}'. The first run needs "
                f"internet to download it once. Details: {exc}") from exc

    def record(self, stop_event: threading.Event | None = None, wait_seconds: float = 6.0,
               on_level=None):
        """Return recorded audio (float32, 16 kHz) or None if nobody spoke / stop was requested.

        on_level(rms) is called for every 30 ms block (the HUD waveform shows the real mic level).
        """
        sd = self._imports()
        device = settings.MIC_DEVICE or None
        if device is not None and device.isdigit():
            device = int(device)
        from services import voice_prefs as vp
        sensitivity = vp.get().mic_sensitivity
        detector = UtteranceDetector(wait_seconds=wait_seconds,
                                     sensitivity=settings.MIC_SENSITIVITY if sensitivity is None else sensitivity)
        block = int(self.SAMPLE_RATE * 0.03)
        try:
            with sd.InputStream(samplerate=self.SAMPLE_RATE, channels=1, dtype="float32",
                                blocksize=block, device=device) as stream:
                while not (stop_event and stop_event.is_set()):
                    data, _overflow = stream.read(block)
                    if on_level is not None:
                        try:
                            on_level(float((data[:, 0] ** 2).mean() ** 0.5))
                        except Exception:
                            on_level = None            # a broken display must never stop listening
                    state = detector.feed(data[:, 0].copy())
                    if state == "done":
                        return detector.audio()
                    if state == "timeout":
                        return None
        except sd.PortAudioError as exc:
            raise VoiceError(
                f"I cannot open the microphone ({exc}). Check Windows Settings > Privacy > "
                "Microphone, and that a mic is plugged in.") from exc
        return None

    def transcribe(self, audio) -> str:
        """Text of the recording. Sets self.last_uncertain when Whisper itself was not sure."""
        from services import vocabulary
        self.load_model()
        self.last_uncertain = False
        segments, _info = self._model.transcribe(
            audio, language=settings.WHISPER_LANGUAGE, beam_size=1, vad_filter=True,
            condition_on_previous_text=False, initial_prompt=vocabulary.speech_hint())
        kept, logprobs = [], []
        for seg in segments:
            no_speech = getattr(seg, "no_speech_prob", 0.0) or 0.0
            logprob = getattr(seg, "avg_logprob", 0.0) or 0.0
            if no_speech > 0.6 and logprob < -0.5:            # background noise or someone else's TV
                continue
            if logprob < settings.MIN_SPEECH_CONFIDENCE:       # Whisper is guessing: do not act on it
                continue
            kept.append(seg.text.strip())
            logprobs.append(logprob)
        text = " ".join(kept).strip()
        self.last_uncertain = bool(logprobs) and (sum(logprobs) / len(logprobs)) < -0.8
        log.info("Heard: %s%s", text, " (uncertain)" if self.last_uncertain else "")
        return "" if is_junk(text) else text
