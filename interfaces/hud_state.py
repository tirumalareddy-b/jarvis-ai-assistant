"""Pure logic behind the HUD (no PyQt6 here, so it can be unit-tested anywhere).

Holds the animation profile of every assistant state, colour blending, the audio-level buffer
for the waveform, and the wording of the status rows.
"""
import math
from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class Profile:
    """How the reactor behaves in one state."""
    speed: float        # rotation speed multiplier
    pulse: float        # size of the breathing pulse (fraction of the radius)
    radar: float        # radar sweep speed (0 = hidden)
    ripples: bool       # expanding rings that follow the audio level
    jitter: float       # shaking, used for errors
    flicker: float      # random brightness flicker, used for errors
    dim: float          # overall brightness (1 = full)
    label: str          # text shown under the reactor


STATE_PROFILES = {
    "idle": Profile(1.0, 0.025, 0.6, False, 0.0, 0.0, 1.0, "ONLINE  -  AWAITING COMMAND"),
    "listening": Profile(1.6, 0.04, 1.0, True, 0.0, 0.0, 1.0, "LISTENING..."),
    "thinking": Profile(4.5, 0.06, 2.6, False, 0.0, 0.0, 1.0, "PROCESSING..."),
    "speaking": Profile(2.2, 0.05, 0.8, True, 0.0, 0.0, 1.0, "SPEAKING..."),
    "error": Profile(2.5, 0.07, 0.0, False, 3.5, 0.5, 1.0, "ACTION FAILED"),
    "confirm": Profile(1.2, 0.09, 0.0, False, 0.0, 0.0, 1.0, "PERMISSION REQUIRED"),
    "offline": Profile(0.35, 0.015, 0.0, False, 0.0, 0.0, 0.55, "AI CORE OFFLINE"),
}


def profile_for(state: str) -> Profile:
    return STATE_PROFILES.get(state, STATE_PROFILES["idle"])


def approach(current: float, target: float, rate: float = 0.1) -> float:
    """Move a value a fraction of the way to its target (smooth, frame-rate friendly)."""
    return current + (target - current) * rate


def lerp_color(a, b, t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return tuple(int(round(x + (y - x) * t)) for x, y in zip(a, b))


class LevelBuffer:
    """The last N audio levels (0..1), newest last. Drives the waveform."""

    def __init__(self, size: int = 64) -> None:
        self.size = size
        self._values: deque = deque([0.0] * size, maxlen=size)

    def push(self, level: float) -> None:
        self._values.append(max(0.0, min(1.0, float(level))))

    def values(self) -> list[float]:
        return list(self._values)

    def peak(self) -> float:
        return max(self._values)

    def clear(self) -> None:
        for _ in range(self.size):
            self._values.append(0.0)


def mic_level(rms: float) -> float:
    """Turn a raw microphone RMS (about 0.005 quiet .. 0.3 loud) into a 0..1 level."""
    if rms <= 0:
        return 0.0
    return max(0.0, min(1.0, (math.log10(rms) + 2.6) / 2.0))       # -52 dB .. -12 dB


def speech_envelope(t: float) -> float:
    """A speech-like loudness curve (0..1) used to animate the waveform while JARVIS talks.

    The speech is played by Windows' media player, which gives us no audio samples, so this is a
    synthetic animation tied to the 'speaking' state, not a measurement.
    """
    syllables = 0.5 + 0.5 * math.sin(t * 11.0)
    phrasing = 0.5 + 0.5 * math.sin(t * 2.3 + 1.0)
    detail = 0.5 + 0.5 * math.sin(t * 27.0 + 0.5)
    return max(0.0, min(1.0, 0.15 + 0.55 * syllables * (0.4 + 0.6 * phrasing) + 0.25 * detail * syllables))


# ----------------------------------------------------------------------------- status wording
OK, WARN, BAD, OFF = "ok", "warn", "bad", "off"          # dot colours of a status row


def ai_status(offline: bool, busy: bool, confirming: bool) -> tuple[str, str]:
    if confirming:
        return "WAITING FOR PERMISSION", WARN
    if offline:
        return "OFFLINE", BAD
    if busy:
        return "THINKING", WARN
    return "ONLINE", OK


def mic_status(voice_active: bool, hands_free: bool, talking: bool, busy: bool) -> tuple[str, str]:
    if not voice_active:
        return "OFF", OFF
    if talking or busy:
        return "PAUSED (JARVIS BUSY)", WARN
    return ("HANDS-FREE LISTENING" if hands_free else "RECORDING"), OK


def recognition_status(model_loaded: bool, voice_status: str, voice_active: bool) -> tuple[str, str]:
    if voice_status == "loading":
        return "LOADING MODEL", WARN
    if voice_active and voice_status == "thinking":
        return "TRANSCRIBING", WARN
    if voice_active and voice_status == "listening":
        return "WAITING FOR SPEECH", OK
    if model_loaded:
        return "READY", OK
    return "NOT LOADED", OFF


def model_status(model: str, offline: bool) -> tuple[str, str]:
    return (model, BAD if offline else OK)


def task_status(task: str) -> tuple[str, str]:
    task = " ".join(task.split())
    if not task:
        return "NONE", OFF
    return (task[:34] + "...") if len(task) > 34 else task, WARN


def internet_status(online) -> tuple[str, str]:
    if online is None:
        return "CHECKING...", OFF
    return ("CONNECTED", OK) if online else ("OFFLINE", BAD)


def system_status(state: str, internet) -> tuple[str, str]:
    """The line in the top bar: overall health of JARVIS."""
    if state == "offline":
        return "AI CORE OFFLINE", BAD
    if state == "error":
        return "ATTENTION REQUIRED", BAD
    if state == "confirm":
        return "AWAITING YOUR APPROVAL", WARN
    if internet is False:
        return "SYSTEMS ONLINE - NO INTERNET", WARN
    return "ALL SYSTEMS OPERATIONAL", OK
