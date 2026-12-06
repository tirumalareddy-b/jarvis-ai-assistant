"""JARVIS desktop interface (PyQt6): starfield HUD, animated core, system and activity panels."""
import html
import re
import sys
import threading
import time
from datetime import datetime

from PyQt6.QtCore import QObject, QThread, Qt, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import QApplication, QMainWindow, QMessageBox, QVBoxLayout

from config import settings
from services.voice_service import CommandGate, is_incomplete, Listener, Speaker, VoiceError, extract_command
from core.assistant import Assistant
from core.confirm_bridge import ConfirmBridge
from core.logger import get_logger
from interfaces.dashboard import Dashboard
from interfaces.hud_state import (ai_status, internet_status, mic_level, mic_status, model_status,
                                  recognition_status, speech_envelope, system_status, task_status)
from interfaces.hud_widgets import STATE_COLORS, HudBackground
from services.net_status import InternetMonitor

log = get_logger("jarvis.ui")

STYLE = """
QWidget { color: #bfeaff; font-family: Consolas, 'Cascadia Mono', monospace; font-size: 13px; }
QMainWindow { background: #02060f; }
QLineEdit { background: rgba(0, 30, 60, 170); border: 1px solid rgba(0, 190, 255, 140);
            padding: 10px 12px; font-size: 15px; selection-background-color: #0a6a99; }
QLineEdit:disabled { color: #5d7a8c; }
QPushButton { background: rgba(0, 60, 100, 170); border: 1px solid rgba(0, 190, 255, 160);
              padding: 10px 18px; font-weight: bold; letter-spacing: 2px; }
QPushButton:hover { background: rgba(0, 110, 170, 200); }
QPushButton:disabled { color: #4d6a7c; border-color: rgba(0, 190, 255, 50); }
QTextBrowser, QPlainTextEdit { background: rgba(0, 12, 26, 120); border: 1px solid rgba(0, 190, 255, 70);
                               padding: 6px; }
QPushButton:checked { background: rgba(0, 170, 110, 200); border-color: rgba(80, 255, 150, 220); }
QMessageBox { background: #07121f; }
"""


class AssistantWorker(QObject):
    """Lives in its own thread so the interface never freezes while the AI is thinking."""

    ready = pyqtSignal(str)
    busy = pyqtSignal(bool)
    replied = pyqtSignal(str, str)
    confirm_requested = pyqtSignal(str)
    task = pyqtSignal(str)          # the command being worked on ('' when finished)

    def __init__(self) -> None:
        super().__init__()
        self.assistant = None
        self.bridge = ConfirmBridge(self.confirm_requested.emit)

    @pyqtSlot()
    def start(self) -> None:
        self.assistant = Assistant(confirm=self.bridge.ask)
        self.ready.emit(self.assistant.status())

    @pyqtSlot(str)
    def process(self, text: str) -> None:
        self.task.emit(text)
        self.busy.emit(True)
        try:
            reply = self.assistant.handle(text)
        except Exception as exc:  # never let the UI thread die because of a tool bug
            log.exception("handle() crashed")
            reply = f"[X] Something went wrong: {exc}"
        self.busy.emit(False)
        self.task.emit("")
        self.replied.emit(text, reply)


FOLLOW_UP_SECONDS = 10.0        # after an answer, speech is taken as a command without the wake word


class VoiceWorker(QObject):
    """Lives in its own thread: records the microphone and turns speech into text."""

    status = pyqtSignal(str)        # 'loading' | 'listening' | 'thinking' | 'idle'
    heard = pyqtSignal(str)         # a command to run
    message = pyqtSignal(str)       # something to tell the user (errors, hints)
    level = pyqtSignal(float)       # raw microphone loudness, for the waveform
    finished = pyqtSignal()

    def __init__(self, hold) -> None:
        super().__init__()
        self.listener = Listener()
        self.hold = hold                    # callable: True while JARVIS is busy or speaking
        self.stop_event = threading.Event()
        self.gate = CommandGate()           # rejects duplicates, hallucinations and JARVIS's own echo

    def _complete(self, text: str) -> str:
        """'open youtube in' stopped half way: listen a little longer for the rest (up to twice)."""
        for _ in range(2):
            if self.stop_event.is_set() or not is_incomplete(text):
                break
            more = self._hear_once(wait_seconds=3.5)
            if not more:
                break
            text = f"{text.rstrip(' ,.-')} {extract_command(more) or more}".strip()
        return text

    def _confirm(self, command: str) -> str | None:
        """Whisper was not sure: show what was heard and let the user confirm before anything runs."""
        self.message.emit(f'I heard: "{command}". Say yes to run it, or say it again.')
        reply = self._hear_once(wait_seconds=6.0)
        if not reply:
            return None
        if re.match(r"^(?:yes|yeah|yep|yup|correct|right|do it|go ahead|sure|ok|okay)\b", reply.strip(), re.I):
            return command
        if re.match(r"^(?:no|nope|cancel|stop|never\s*mind|wrong)\b", reply.strip(), re.I):
            return None
        return extract_command(reply) or reply.strip()       # they said it again, differently

    def _finalize(self, command: str, allow_repeat: bool = False) -> str | None:
        """The last checks before a spoken command runs. None = do not run it."""
        command = self._complete(command)
        reason = self.gate.check(command) if allow_repeat else self.gate.accept(command)
        if allow_repeat and reason == "duplicate":
            reason = ""
        if reason:
            log.info("Ignored speech (%s): %s", reason, command)
            return None
        if allow_repeat:
            self.gate.accept(command)
        if self.listener.last_uncertain:
            command = self._confirm(command)
            self.listener.last_uncertain = False
        return command

    def _hear_once(self, wait_seconds: float) -> str:
        """Record one sentence and return its text ('' if nothing was understood)."""
        self.status.emit("listening")
        audio = self.listener.record(self.stop_event, wait_seconds, on_level=self.level.emit)
        if audio is None or self.stop_event.is_set():
            return ""
        self.status.emit("thinking")
        return self.listener.transcribe(audio)

    def _load(self) -> bool:
        if self.listener._model is not None:
            return True
        self.status.emit("loading")
        self.message.emit("Loading the speech model. The first time this downloads ~140 MB, please wait...")
        try:
            self.listener.load_model()
        except VoiceError as exc:
            self.message.emit(str(exc))
            return False
        return True

    @pyqtSlot()
    def listen_once(self) -> None:
        self.stop_event.clear()
        try:
            if self._load():
                text = self._hear_once(wait_seconds=7.0)
                final = self._finalize(text, allow_repeat=True) if text else None
                if final:
                    self.heard.emit(final)
                elif not text and not self.stop_event.is_set():
                    self.message.emit("I did not hear anything. Click VOICE and try again.")
        except VoiceError as exc:
            self.message.emit(str(exc))
        except Exception as exc:
            log.exception("Voice crashed")
            self.message.emit(f"Voice problem: {exc}")
        self.status.emit("idle")
        self.finished.emit()

    @pyqtSlot()
    def listen_forever(self) -> None:
        """Hands-free: wait for 'Jarvis ...' and run what follows."""
        self.stop_event.clear()
        try:
            if not self._load():
                self.status.emit("idle")
                self.finished.emit()
                return
            self.message.emit(f"Hands-free is on. Say '{settings.WAKE_WORD.capitalize()}, ...' once; "
                              f"after each answer I keep listening for {int(FOLLOW_UP_SECONDS)} seconds, "
                              "so you can just continue talking.")
            was_busy, follow_until = False, 0.0
            while not self.stop_event.is_set():
                if self.hold():                      # do not listen to JARVIS's own voice
                    was_busy = True
                    self.stop_event.wait(0.1)
                    continue
                if was_busy:                         # JARVIS just finished: open the follow-up window
                    was_busy, follow_until = False, time.monotonic() + FOLLOW_UP_SECONDS
                text = self._hear_once(wait_seconds=3600.0)
                if not text:
                    continue
                command = extract_command(text)
                if command is None and time.monotonic() < follow_until:
                    command = text                   # a follow-up, no wake word needed
                if command is None:
                    continue                         # wake word not said: ignore the speech
                if command:
                    final = self._finalize(command)
                    if final:
                        self.heard.emit(final)
                else:
                    self.message.emit("Yes?")        # only the wake word was said
        except VoiceError as exc:
            self.message.emit(str(exc))
        except Exception as exc:
            log.exception("Hands-free crashed")
            self.message.emit(f"Voice problem: {exc}")
        self.status.emit("idle")
        self.finished.emit()


class MainWindow(QMainWindow):
    send_requested = pyqtSignal(str)
    voice_once_requested = pyqtSignal()
    voice_forever_requested = pyqtSignal()
    net_changed = pyqtSignal(bool)
    voice_problem = pyqtSignal(str)              # the speaker thread reports voice trouble through this

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"{settings.ASSISTANT_NAME} - Personal AI Assistant")
        self.setMinimumSize(1050, 680)
        self.state = "idle"
        self.offline = False
        self.confirming = False
        self.assistant_busy = False
        self.voice_active = False
        self.speaker = Speaker(on_problem=self.voice_problem.emit)
        self.pending_voice_test = ""                 # language being tested, reported when speech ends
        self.speaker.warm_up()                       # connect to the neural voice in the background

        self.bg = HudBackground()
        self.setCentralWidget(self.bg)
        root = QVBoxLayout(self.bg)
        root.setContentsMargins(34, 22, 34, 16)
        self.dash = Dashboard()
        root.addWidget(self.dash)
        d = self.dash
        self.orb, self.chat, self.activity, self.input = d.reactor, d.chat, d.activity, d.input
        self.send_btn, self.mic_btn, self.hands_btn = d.send_btn, d.mic_btn, d.hands_btn
        self.speak_btn, self.stop_btn, self.bars = d.speak_btn, d.stop_btn, d.bars
        self.speak_btn.setChecked(settings.VOICE_REPLIES and self.speaker.available)
        self.speak_btn.setEnabled(self.speaker.available)
        self.stop_btn.setEnabled(self.speaker.available)
        self.voice_status = "idle"
        self.internet_ok = None
        self.current_task = ""

        self.input.returnPressed.connect(self.on_send)
        self.send_btn.clicked.connect(self.on_send)
        self.mic_btn.clicked.connect(self.on_mic)
        self.hands_btn.toggled.connect(self.on_hands_free)
        self.speak_btn.toggled.connect(lambda on: None if on else self.speaker.stop())
        QShortcut(QKeySequence("F11"), self, activated=self.toggle_fullscreen)
        self.stop_btn.clicked.connect(self.stop_speaking)
        self.voice_problem.connect(self.on_voice_problem)
        for language, button in self.dash.language_buttons.items():
            button.clicked.connect(lambda _checked=False, lang=language: self.test_voice(lang))
        QShortcut(QKeySequence("Esc"), self, activated=self.on_escape)

        # worker thread
        self.worker_thread = QThread(self)
        self.worker = AssistantWorker()
        self.worker.moveToThread(self.worker_thread)
        self.worker_thread.started.connect(self.worker.start)
        self.send_requested.connect(self.worker.process)
        self.worker.ready.connect(self.on_ready)
        self.worker.busy.connect(self.on_busy)
        self.worker.replied.connect(self.on_reply)
        self.worker.confirm_requested.connect(self.on_confirm)
        self.worker.task.connect(self.on_task)
        self.worker_thread.start()

        # voice thread
        self.voice_thread = QThread(self)
        self.voice = VoiceWorker(hold=lambda: self.assistant_busy or self.speaker.speaking)
        self.voice.moveToThread(self.voice_thread)
        self.voice_once_requested.connect(self.voice.listen_once)
        self.voice_forever_requested.connect(self.voice.listen_forever)
        self.voice.status.connect(self.on_voice_status)
        self.voice.heard.connect(self.on_voice_heard)
        self.voice.message.connect(self.on_voice_message)
        self.voice.level.connect(self.on_level)
        self.voice.finished.connect(self.on_voice_finished)
        self.voice_thread.start()
        self.speak_timer = QTimer(self)               # purple orb while JARVIS talks
        self.speak_timer.timeout.connect(self.check_speaking)
        self.speak_timer.start(250)

        # clock and system stats
        self.clock_timer = QTimer(self)
        self.clock_timer.timeout.connect(self.update_clock)
        self.clock_timer.start(1000)
        self.stats_timer = QTimer(self)
        self.stats_timer.timeout.connect(self.update_stats)
        self.stats_timer.start(2000)
        self.anim_timer = QTimer(self)                # waveform + reactor follow the audio
        self.anim_timer.timeout.connect(self.animate_audio)
        self.anim_timer.start(40)
        self.status_timer = QTimer(self)              # keep the status rows fresh
        self.status_timer.timeout.connect(self.refresh_status)
        self.status_timer.start(1000)
        self.net_changed.connect(self.on_net)
        self.net = InternetMonitor(self.net_changed.emit)
        self.net.start()
        self.update_clock()
        self.update_stats()
        self.apply_state("idle")
        self.input.setEnabled(False)       # enabled once the assistant is ready
        self.log_activity("Starting up...")

    # ----- appearance -----
    def apply_state(self, state: str) -> None:
        self.state = state
        rgb = STATE_COLORS[state]
        self.orb.set_state(state)
        self.bg.accent = rgb
        self.dash.set_accent(rgb)
        self.refresh_status()

    def refresh_status(self) -> None:
        """Fill the AI STATUS rows and the top-bar status from the real state of the program."""
        d = self.dash
        hands = self.hands_btn.isChecked()
        loaded = getattr(self.voice.listener, "_model", None) is not None
        d.rows["AI CORE"].set(*ai_status(self.offline, self.assistant_busy, self.confirming))
        d.rows["MICROPHONE"].set(*mic_status(self.voice_active, hands, self.speaker.speaking,
                                             self.assistant_busy))
        d.rows["VOICE RECOGNITION"].set(*recognition_status(loaded, self.voice_status, self.voice_active))
        d.rows["AI MODEL"].set(*model_status(settings.OLLAMA_MODEL, self.offline))
        d.rows["ACTIVE TASK"].set(*task_status(self.current_task))
        d.rows["INTERNET"].set(*internet_status(self.internet_ok))
        d.set_system_status(*system_status(self.state, self.internet_ok))

    def rest_state(self) -> str:
        if self.voice_active and self.hands_btn.isChecked():
            return "listening"
        return "offline" if self.offline else "idle"

    def toggle_fullscreen(self) -> None:
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def leave_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()

    def update_clock(self) -> None:
        now = datetime.now()
        self.dash.set_clock(now.strftime("%A, %d %B %Y").upper(), now.strftime("%I:%M:%S %p"))

    def update_stats(self) -> None:
        try:
            import psutil
        except ImportError:
            for bar in self.bars.values():
                bar.set_value(None)
            return
        self.bars["CPU"].set_value(psutil.cpu_percent(interval=None))
        self.bars["RAM"].set_value(psutil.virtual_memory().percent)
        self.bars["DISK"].set_value(psutil.disk_usage(settings.BASE_DIR.anchor or "/").percent)
        battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
        if battery is None:
            self.bars["BATTERY"].set_value(None)
        else:
            plug = " (charging)" if battery.power_plugged else ""
            self.bars["BATTERY"].set_value(battery.percent, f"{battery.percent:.0f}%{plug}")

    # ----- conversation -----
    def say(self, who: str, text: str, rgb) -> None:
        body = html.escape(text).replace("\n", "<br>")
        r, g, b = rgb
        self.chat.append(f'<span style="color:rgb({r},{g},{b})"><b>{who}</b></span>'
                         f'<span style="color:#d8f3ff">  {body}</span><br>')

    def log_activity(self, text: str) -> None:
        self.activity.appendPlainText(f"[{datetime.now():%H:%M:%S}] {text}")

    def on_send(self) -> None:
        text = self.input.text().strip()
        if not text or not self.input.isEnabled():
            return
        self.input.clear()
        self.speaker.stop()                          # a new command cuts off whatever JARVIS is saying
        self.say("YOU", text, (120, 255, 190))
        self.log_activity(f"> {text}")
        self.send_requested.emit(text)

    # ----- voice -----
    def on_mic(self) -> None:
        if self.voice_active:                      # click again = cancel
            self.voice.stop_event.set()
            return
        if not self.input.isEnabled():
            return
        self.speaker.stop()
        self.voice_active = True
        self.mic_btn.setText("STOP")
        self.hands_btn.setEnabled(False)
        self.voice_once_requested.emit()

    def on_hands_free(self, on: bool) -> None:
        if on:
            self.speaker.stop()
            self.voice_active = True
            self.mic_btn.setEnabled(False)
            self.voice_forever_requested.emit()
        else:
            self.voice.stop_event.set()

    def on_voice_finished(self) -> None:
        self.voice_active = False
        self.mic_btn.setText("VOICE")
        self.mic_btn.setEnabled(True)
        self.hands_btn.setEnabled(True)
        if self.hands_btn.isChecked():             # ended by an error, so switch the button off
            self.hands_btn.blockSignals(True)
            self.hands_btn.setChecked(False)
            self.hands_btn.blockSignals(False)
        self.apply_state(self.rest_state())

    @pyqtSlot(str)
    def on_voice_status(self, status: str) -> None:
        self.voice_status = status
        if self.assistant_busy or self.speaker.speaking:
            return
        if status == "listening":
            self.apply_state("listening")
        elif status in ("loading", "thinking"):
            self.apply_state("thinking")
        else:
            self.apply_state(self.rest_state())

    @pyqtSlot(str)
    def on_voice_message(self, text: str) -> None:
        self.say(settings.ASSISTANT_NAME, text, STATE_COLORS["idle"])
        self.log_activity(text.splitlines()[0][:70])
        if text == "Yes?" or text.startswith("I heard:"):
            self.speak(text)

    @pyqtSlot(str)
    def on_voice_heard(self, text: str) -> None:
        if self.assistant_busy:
            return
        self.say("YOU (voice)", text, (120, 255, 190))
        self.log_activity(f"> {text}")
        self.send_requested.emit(text)

    @pyqtSlot(str)
    def on_task(self, text: str) -> None:
        self.current_task = text
        self.refresh_status()

    @pyqtSlot(float)
    def on_level(self, rms: float) -> None:
        if self.speaker.speaking:
            return                                   # do not draw our own voice as the user's
        level = mic_level(rms)
        self.dash.waveform.set_level(level)
        self.orb.set_level(level)

    @pyqtSlot(bool)
    def on_net(self, online: bool) -> None:
        self.internet_ok = online
        self.log_activity("Internet connected." if online else "Internet connection lost.")
        self.refresh_status()

    def animate_audio(self) -> None:
        wave = self.dash.waveform
        if self.speaker.speaking:
            level = speech_envelope(time.monotonic())
            wave.set_level(level)
            self.orb.set_level(level)
            wave.set_caption("VOICE OUTPUT")
        elif self.voice_active:
            wave.set_caption("MICROPHONE INPUT")
        else:
            wave.set_caption("STANDBY")

    def stop_speaking(self) -> None:
        if self.speaker.speaking:
            self.log_activity("Speech stopped.")
        self.speaker.stop()

    def on_escape(self) -> None:
        if self.speaker.speaking:
            self.stop_speaking()
        else:
            self.leave_fullscreen()

    def speak(self, text: str) -> None:
        if self.speak_btn.isChecked():
            self.voice.gate.note_spoken(text)            # so his own voice is not mistaken for a command
            self.speaker.speak(text)

    def check_speaking(self) -> None:
        if self.speaker.speaking and self.state != "speaking":
            self.apply_state("speaking")
        elif not self.speaker.speaking and self.state == "speaking":
            self.apply_state(self.rest_state())
        if self.pending_voice_test and not self.speaker.speaking:
            self.report_voice_test()

    @pyqtSlot(str)
    def on_voice_problem(self, message: str) -> None:
        """A voice could not be used: say so on screen, never fail silently."""
        self.say(settings.ASSISTANT_NAME, "Voice problem: " + message, STATE_COLORS["error"])
        self.log_activity("Voice problem: " + message[:70])

    def test_voice(self, language: str) -> None:
        """A voice-test button was pressed: say that language's sample sentence with that language's voice."""
        from services.voice_prefs import LANGUAGES
        info = LANGUAGES[language]
        self.say("Voice test", f"{info['name']}: {info['sample']}", STATE_COLORS["idle"])
        if not self.speaker.available:
            self.on_voice_problem("voice output only works on Windows.")
            return
        self.pending_voice_test = language
        self.speaker.speak(info["sample"], language=language)

    def report_voice_test(self) -> None:
        language, self.pending_voice_test = self.pending_voice_test, ""
        if self.speaker.last_problem:
            return                                    # already shown by on_voice_problem
        used = "; ".join(self.speaker.last_report) or "no voice was used"
        self.say("Voice test", f"Done. {used}", STATE_COLORS["idle"])

    @pyqtSlot(str)
    def on_ready(self, status: str) -> None:
        self.offline = "NOT running" in status or "problem" in status
        self.log_activity("Ready." if not self.offline else "Ollama is not reachable.")
        self.input.setEnabled(True)
        self.input.setFocus()
        self.apply_state(self.rest_state())
        restored = getattr(self.worker.assistant, "restored", 0)
        memory = f" I remember our last {restored} chats." if restored else ""
        self.say(settings.ASSISTANT_NAME, f"Hello {settings.USER_NAME}, I am online.{memory} "
                 "Type 'help' to see what I can do.", STATE_COLORS["idle"])

    @pyqtSlot(bool)
    def on_busy(self, busy: bool) -> None:
        self.assistant_busy = busy
        self.input.setEnabled(not busy)
        self.send_btn.setEnabled(not busy)
        if busy:
            self.apply_state("thinking")

    @pyqtSlot(str, str)
    def on_reply(self, _text: str, reply: str) -> None:
        failed = "[X]" in reply
        self.offline = reply.startswith("I can't reach my AI brain")
        self.say(settings.ASSISTANT_NAME, reply, STATE_COLORS["error" if failed else "idle"])
        if not self.offline:
            self.speak(reply)
        elif reply:
            self.speak("I can't reach my AI brain right now.")
        self.log_activity(reply.splitlines()[0][:70] if reply else "(no reply)")
        self.input.setEnabled(True)
        self.send_btn.setEnabled(True)
        self.input.setFocus()
        if failed:
            self.apply_state("error")
            QTimer.singleShot(2000, lambda: self.apply_state(self.rest_state()))
        else:
            self.apply_state(self.rest_state())
        if self.worker.assistant is not None and not self.worker.assistant.running:
            QTimer.singleShot(900, self.close)

    @pyqtSlot(str)
    def on_confirm(self, question: str) -> None:
        self.confirming = True
        self.apply_state("confirm")
        self.log_activity("Waiting for your permission...")
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Permission required")
        box.setText(f"{settings.ASSISTANT_NAME} wants to do this:")
        box.setInformativeText(question)
        allow = box.addButton("ALLOW", QMessageBox.ButtonRole.YesRole)
        deny = box.addButton("DENY", QMessageBox.ButtonRole.NoRole)
        box.setDefaultButton(deny)          # pressing Enter means NO
        box.setEscapeButton(deny)
        box.exec()
        allowed = box.clickedButton() is allow
        self.log_activity("Permission granted." if allowed else "Permission denied.")
        self.confirming = False
        self.worker.bridge.answer(allowed)
        self.apply_state("thinking" if allowed else self.rest_state())

    def closeEvent(self, event) -> None:
        self.net.stop()
        self.voice.stop_event.set()
        self.speaker.close()
        self.voice_thread.quit()
        self.voice_thread.wait(1500)
        self.worker.bridge.cancel()         # unblock the worker if it is waiting for a click
        self.worker_thread.quit()
        self.worker_thread.wait(2000)
        event.accept()


def run() -> None:
    app = QApplication(sys.argv)
    app.setStyleSheet(STYLE)
    window = MainWindow()
    window.showMaximized()
    sys.exit(app.exec())
