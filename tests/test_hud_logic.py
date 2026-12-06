import ast
import threading
import time
import unittest
from pathlib import Path

from interfaces import hud_state as h
from services import net_status
from services import voice_service as v

try:
    import numpy as np
except ImportError:
    np = None

ROOT = Path(__file__).resolve().parent.parent


class StateProfileTests(unittest.TestCase):
    def test_every_state_has_a_profile_and_a_colour(self):
        source = (ROOT / "interfaces/hud_widgets.py").read_text(encoding="utf-8")
        colours = ast.literal_eval(source.split("STATE_COLORS = ", 1)[1].split("\n}", 1)[0] + "\n}")
        self.assertEqual(set(h.STATE_PROFILES), set(colours))
        for state in colours:
            self.assertTrue(h.profile_for(state).label)

    def test_unknown_state_falls_back_to_idle(self):
        self.assertIs(h.profile_for("nonsense"), h.STATE_PROFILES["idle"])

    def test_states_look_different(self):
        p = h.STATE_PROFILES
        self.assertGreater(p["thinking"].speed, p["idle"].speed)
        self.assertTrue(p["listening"].ripples and p["speaking"].ripples)
        self.assertGreater(p["error"].jitter, 0)
        self.assertLess(p["offline"].dim, 1.0)
        self.assertEqual(p["offline"].radar, 0.0)

    def test_colour_blend(self):
        self.assertEqual(h.lerp_color((0, 0, 0), (100, 200, 50), 0.5), (50, 100, 25))
        self.assertEqual(h.lerp_color((0, 0, 0), (10, 10, 10), 5), (10, 10, 10))
        self.assertAlmostEqual(h.approach(0.0, 10.0, 0.5), 5.0)


class LevelTests(unittest.TestCase):
    def test_buffer_keeps_newest_and_clamps(self):
        buf = h.LevelBuffer(4)
        for x in (0.1, 0.5, 2.0, -1.0, 0.7):
            buf.push(x)
        self.assertEqual(buf.values(), [0.5, 1.0, 0.0, 0.7])
        self.assertEqual(buf.peak(), 1.0)
        buf.clear()
        self.assertEqual(buf.values(), [0.0] * 4)

    def test_mic_level_scale(self):
        self.assertEqual(h.mic_level(0), 0.0)
        self.assertLess(h.mic_level(0.003), 0.1)
        self.assertGreater(h.mic_level(0.1), 0.6)
        self.assertEqual(h.mic_level(5.0), 1.0)
        self.assertLess(h.mic_level(0.01), h.mic_level(0.05))

    def test_speech_envelope_stays_in_range_and_moves(self):
        values = [h.speech_envelope(i * 0.04) for i in range(200)]
        self.assertTrue(all(0.0 <= x <= 1.0 for x in values))
        self.assertGreater(max(values) - min(values), 0.3)


class StatusWordingTests(unittest.TestCase):
    def test_ai_status(self):
        self.assertEqual(h.ai_status(False, False, False), ("ONLINE", "ok"))
        self.assertEqual(h.ai_status(True, False, False)[1], "bad")
        self.assertEqual(h.ai_status(False, True, False), ("THINKING", "warn"))
        self.assertEqual(h.ai_status(True, True, True)[0], "WAITING FOR PERMISSION")

    def test_microphone(self):
        self.assertEqual(h.mic_status(False, False, False, False), ("OFF", "off"))
        self.assertEqual(h.mic_status(True, True, False, False)[0], "HANDS-FREE LISTENING")
        self.assertEqual(h.mic_status(True, False, False, False)[0], "RECORDING")
        self.assertEqual(h.mic_status(True, True, True, False)[1], "warn")

    def test_recognition(self):
        self.assertEqual(h.recognition_status(False, "idle", False), ("NOT LOADED", "off"))
        self.assertEqual(h.recognition_status(False, "loading", True)[0], "LOADING MODEL")
        self.assertEqual(h.recognition_status(True, "thinking", True)[0], "TRANSCRIBING")
        self.assertEqual(h.recognition_status(True, "listening", True)[0], "WAITING FOR SPEECH")
        self.assertEqual(h.recognition_status(True, "idle", False), ("READY", "ok"))

    def test_task_internet_and_system(self):
        self.assertEqual(h.task_status(""), ("NONE", "off"))
        self.assertEqual(h.task_status("open chrome")[0], "open chrome")
        self.assertTrue(h.task_status("x" * 80)[0].endswith("..."))
        self.assertEqual(h.internet_status(None)[0], "CHECKING...")
        self.assertEqual(h.internet_status(True), ("CONNECTED", "ok"))
        self.assertEqual(h.internet_status(False), ("OFFLINE", "bad"))
        self.assertEqual(h.system_status("idle", True), ("ALL SYSTEMS OPERATIONAL", "ok"))
        self.assertEqual(h.system_status("idle", False)[1], "warn")
        self.assertEqual(h.system_status("offline", True)[1], "bad")
        self.assertEqual(h.system_status("confirm", True)[1], "warn")


class InternetMonitorTests(unittest.TestCase):
    def test_reports_start_state_and_changes_only(self):
        answers, seen, done = iter([True, True, False, False, True]), [], threading.Event()

        def checker():
            try:
                return next(answers)
            except StopIteration:
                done.set()
                return True

        mon = net_status.InternetMonitor(seen.append, interval=0.01, checker=checker)
        mon.start()
        self.assertTrue(done.wait(2))
        mon.stop()
        self.assertEqual(seen, [True, False, True])

    def test_a_crashing_checker_means_offline(self):
        seen = []
        mon = net_status.InternetMonitor(seen.append, interval=0.01, checker=lambda: 1 / 0)
        mon.start()
        time.sleep(0.1)
        mon.stop()
        self.assertEqual(seen, [False])

    def test_real_check_returns_a_bool(self):
        self.assertIsInstance(net_status.check_internet(host="127.0.0.1", port=1, timeout=0.2), bool)


@unittest.skipIf(np is None, "numpy not installed")
class RecorderLevelTests(unittest.TestCase):
    def test_record_reports_microphone_levels(self):
        class FakeStream:
            def __init__(self, *a, **k):
                self.n = 0

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, block):
                self.n += 1
                level = 0.0005 if self.n < 15 else (0.3 if self.n < 40 else 0.0005)
                return np.full((block, 1), level, dtype="float32"), False

        class FakeSd:
            InputStream = FakeStream
            PortAudioError = OSError

        listener = v.Listener()
        listener._imports = lambda: FakeSd
        levels = []
        audio = listener.record(None, 3.0, on_level=levels.append)
        self.assertIsNotNone(audio)
        self.assertGreater(len(levels), 30)
        self.assertGreater(max(levels), 0.2)
        self.assertLess(min(levels), 0.01)

    def test_a_broken_level_callback_does_not_stop_recording(self):
        class FakeStream:
            n = 0

            def __init__(self, *a, **k):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, block):
                FakeStream.n += 1
                level = 0.0005 if FakeStream.n < 15 else (0.3 if FakeStream.n < 40 else 0.0005)
                return np.full((block, 1), level, dtype="float32"), False

        class FakeSd:
            InputStream = FakeStream
            PortAudioError = OSError

        listener = v.Listener()
        listener._imports = lambda: FakeSd
        self.assertIsNotNone(listener.record(None, 3.0, on_level=lambda x: 1 / 0))


if __name__ == "__main__":
    unittest.main()
