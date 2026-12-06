import unittest

from services import voice_service as v
from services.ollama_service import OllamaError, OllamaService

try:
    import numpy as np
except ImportError:           # numpy is optional for the other tests
    np = None


class TextHelperTests(unittest.TestCase):
    def test_speakable_drops_code_links_and_tags(self):
        out = v.speakable("[OK] open_app: opened Chrome\n```py\nprint(1)\n```\nSee https://x.com")
        self.assertNotIn("print", out)
        self.assertNotIn("https", out)
        self.assertNotIn("[OK]", out)
        self.assertIn("opened Chrome", out)
        self.assertNotIn("open_app", out)

    def test_speakable_shortens_long_text_at_a_sentence(self):
        out = v.speakable("This is a sentence. " * 60, limit=100)
        self.assertLessEqual(len(out), 100)
        self.assertTrue(out.endswith("."))

    def test_wake_word(self):
        self.assertEqual(v.extract_command("Hey Jarvis, open Chrome!", "jarvis"), "open chrome")
        self.assertEqual(v.extract_command("Jarvis", "jarvis"), "")
        self.assertIsNone(v.extract_command("open chrome please", "jarvis"))
        self.assertIsNone(v.extract_command("I told my friend about jarvis yesterday", "jarvis"))

    def test_junk_filter(self):
        self.assertTrue(v.is_junk("Thank you."))
        self.assertFalse(v.is_junk("open chrome"))

    def test_speaker_builds_a_powershell_command(self):
        cmd = v.Speaker(rate=99, voice="David")._command()
        self.assertEqual(cmd[0], "powershell")
        self.assertIn("$s.Rate=10", cmd[-1])        # rate is clamped
        self.assertIn("David", cmd[-1])


@unittest.skipIf(np is None, "numpy not installed")
class DetectorTests(unittest.TestCase):
    def run_detector(self, loudness_by_frame):
        det = v.UtteranceDetector(wait_seconds=2.0)
        state = "waiting"
        for level in loudness_by_frame:
            state = det.feed(np.full(480, level, dtype="float32"))
            if state in ("done", "timeout"):
                break
        return state, det

    def test_speech_then_silence_finishes(self):
        frames = [0.001] * 15 + [0.2] * 30 + [0.001] * 40
        state, det = self.run_detector(frames)
        self.assertEqual(state, "done")
        self.assertGreater(len(det.audio()), 480 * 30)

    def test_silence_times_out(self):
        state, _ = self.run_detector([0.001] * 200)
        self.assertEqual(state, "timeout")

    def test_short_click_is_ignored(self):
        frames = [0.001] * 15 + [0.2] * 2 + [0.001] * 40
        state, _ = self.run_detector(frames)
        self.assertNotEqual(state, "done")


class OllamaErrorTests(unittest.TestCase):
    def test_unreachable_server_gives_clear_error(self):
        svc = OllamaService(host="http://127.0.0.1:9", timeout=2)   # port 9 is closed
        with self.assertRaises(OllamaError) as ctx:
            svc.chat([{"role": "user", "content": "hi"}])
        self.assertIn("Cannot reach Ollama", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
