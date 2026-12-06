"""Stage B2: speech recognition reliability. Real microphones cannot be tested here, so these tests feed
synthetic audio levels and fake Whisper output to the same code the microphone path uses."""
import time
import unittest
from types import SimpleNamespace
from unittest import mock

try:
    import numpy as np
except ImportError:
    np = None

from services import vocabulary
from services import voice_service as v


def frames(levels, size=480, seed=1):
    rng = np.random.default_rng(seed)
    return [rng.normal(0, lv, size).astype("float32") for lv in levels]


def run(det, levels):
    state = "waiting"
    for f in frames(levels):
        state = det.feed(f)
        if state in ("done", "timeout"):
            break
    return state


@unittest.skipIf(np is None, "numpy not installed")
class NoiseHandlingTests(unittest.TestCase):
    def test_steady_background_noise_is_not_speech(self):
        det = v.UtteranceDetector(wait_seconds=3.0)
        self.assertEqual(run(det, [0.01] * 200), "timeout")             # a fan, 6 seconds, never triggers

    def test_speech_above_the_noise_is_found_even_in_a_noisy_room(self):
        det = v.UtteranceDetector()
        self.assertEqual(run(det, [0.01] * 20 + [0.12] * 30 + [0.01] * 40), "done")

    def test_a_loud_click_or_cough_does_not_start_a_recording(self):
        det = v.UtteranceDetector(wait_seconds=2.0)
        self.assertEqual(run(det, [0.005] * 20 + [0.3] * 2 + [0.005] * 100), "timeout")

    def test_the_noise_floor_adapts_when_the_room_gets_louder(self):
        det = v.UtteranceDetector(wait_seconds=60)
        run(det, [0.004] * 20)
        quiet = det.threshold
        state = run(det, list(np.linspace(0.004, 0.02, 600)))             # air conditioning slowly warming up
        self.assertEqual(state, "waiting")                                # still waiting: never mistaken for speech
        self.assertGreater(det.threshold, quiet)

    def test_sensitivity_changes_what_counts_as_speech(self):
        levels = [0.005] * 20 + [0.03] * 30 + [0.005] * 40
        self.assertEqual(run(v.UtteranceDetector(sensitivity=2.0), levels), "done")        # hears quiet speech
        self.assertEqual(run(v.UtteranceDetector(sensitivity=0.5, wait_seconds=2.0), levels), "timeout")


class IncompleteSpeechTests(unittest.TestCase):
    def test_sentences_that_stop_half_way_are_detected(self):
        for text in ("open youtube in", "search for", "send mail to", "open", "open chrome and", "play the", "open it,"):
            self.assertTrue(v.is_incomplete(text), text)

    def test_finished_sentences_are_not(self):
        for text in ("open youtube", "open chrome in my college profile", "what is the time", "volume up", ""):
            self.assertFalse(v.is_incomplete(text), text)


class WakeWordTests(unittest.TestCase):
    def test_repeated_and_mixed_wake_words(self):
        for said in ("Jarvis, Jarvis open chrome", "Hey Jarvis jarvis please open chrome", "ok jarvis, open chrome please"):
            self.assertEqual(v.extract_command(said), "open chrome", said)

    def test_misheard_wake_words_are_accepted(self):
        self.assertEqual(v.extract_command("jervis open chrome"), "open chrome")
        self.assertEqual(v.extract_command("jarvis"), "")

    def test_background_conversation_without_the_wake_word_is_ignored(self):
        for said in ("open chrome", "we should open chrome later", "I was telling him about jarvis the other day"):
            self.assertIsNone(v.extract_command(said), said)

    def test_the_command_keeps_emails_and_dots(self):
        self.assertEqual(v.extract_command("jarvis open gmail in 2605659@gmail.com account"),
                         "open gmail in 2605659@gmail.com account")


class CommandGateTests(unittest.TestCase):
    def setUp(self):
        self.now = [100.0]
        self.gate = v.CommandGate(clock=lambda: self.now[0])

    def test_the_same_command_twice_in_a_row_runs_once(self):
        self.assertEqual(self.gate.accept("open chrome"), "")
        self.now[0] += 1.5
        self.assertEqual(self.gate.accept("Open Chrome."), "duplicate")
        self.now[0] += 10
        self.assertEqual(self.gate.accept("open chrome"), "")                 # much later: allowed again

    def test_a_slightly_different_second_recognition_is_still_a_duplicate(self):
        self.gate.accept("open youtube in my college profile")
        self.now[0] += 1
        self.assertEqual(self.gate.accept("open youtube in my college profile please"), "duplicate")

    def test_whisper_hallucinations_are_dropped(self):
        for text in ("Thank you.", "you", "", "a", "go go go go go go", "open chrome open chrome", "bye"):
            self.assertEqual(self.gate.check(text), "junk", text)

    def test_jarvis_hearing_himself_is_not_a_command(self):
        self.gate.note_spoken("Opening YouTube in your college profile.")
        self.now[0] += 2
        self.assertEqual(self.gate.check("opening youtube in your college profile"), "echo")
        self.assertEqual(self.gate.check("open github"), "")
        self.now[0] += 30
        self.assertEqual(self.gate.check("opening youtube in your college profile"), "")   # long ago: a real request


class FakeModel:
    def __init__(self, *segments):
        self.segments = segments
        self.prompt = None

    def transcribe(self, audio, **kw):
        self.prompt = kw.get("initial_prompt")
        return iter(self.segments), None


def seg(text, logprob=-0.2, no_speech=0.05):
    return SimpleNamespace(text=text, avg_logprob=logprob, no_speech_prob=no_speech)


@unittest.skipIf(np is None, "numpy not installed")
class TranscribeQualityTests(unittest.TestCase):
    def listener(self, *segments):
        listener = v.Listener()
        listener._model = FakeModel(*segments)
        return listener

    def test_clear_speech_passes(self):
        listener = self.listener(seg(" open chrome "))
        self.assertEqual(listener.transcribe(np.zeros(10, dtype="float32")), "open chrome")
        self.assertFalse(listener.last_uncertain)

    def test_background_noise_segments_are_dropped(self):
        listener = self.listener(seg("open the door", logprob=-0.9, no_speech=0.8), seg("open chrome"))
        self.assertEqual(listener.transcribe(np.zeros(10, dtype="float32")), "open chrome")

    def test_guesses_below_the_confidence_floor_are_dropped(self):
        listener = self.listener(seg("blah blah", logprob=-1.8))
        self.assertEqual(listener.transcribe(np.zeros(10, dtype="float32")), "")

    def test_doubtful_speech_is_flagged_so_it_can_be_confirmed_first(self):
        listener = self.listener(seg("open youtube", logprob=-1.0))
        self.assertEqual(listener.transcribe(np.zeros(10, dtype="float32")), "open youtube")
        self.assertTrue(listener.last_uncertain)

    def test_whisper_is_told_your_profile_and_app_names(self):
        listener = self.listener(seg("hi"))
        with mock.patch.object(vocabulary, "vocabulary", return_value=["Jayadeep Ram Vanka", "Spotify"]):
            listener.transcribe(np.zeros(10, dtype="float32"))
        self.assertIn("Jayadeep Ram Vanka", listener._model.prompt)


class VocabularyTests(unittest.TestCase):
    def test_names_come_from_real_sources_and_unavailable_sources_are_skipped(self):
        vocabulary._cache.update(at=0.0, words=[])
        with mock.patch.object(vocabulary.sys, "platform", "win32"), \
                mock.patch.object(vocabulary, "_profile_words", return_value=["Jayadeep Ram Vanka", "scds"]), \
                mock.patch.object(vocabulary, "_app_words", side_effect=OSError("no start menu")):
            words = vocabulary.vocabulary(refresh=True)
        self.assertIn("Jayadeep Ram Vanka", words)
        self.assertIn("Chrome", words)
        self.assertNotIn("Spotify installed", words)

    def test_the_hint_is_short_enough_for_whisper(self):
        vocabulary._cache.update(at=time.monotonic(), words=[f"Name{i}" for i in range(500)])
        self.assertLessEqual(len(vocabulary.speech_hint()), 500)


class DeveloperModeTests(unittest.TestCase):
    def test_developer_mode_shows_how_a_command_was_understood(self):
        from core.assistant import Assistant
        from tests.fakes import FakeService
        a = Assistant(service=FakeService(), store=None)
        self.assertIn("Developer mode on", a.handle("developer mode on"))
        with mock.patch.object(a.router, "run_plan", return_value=[SimpleNamespace(
                tool="open_website", ok=True, message="Opened https://www.youtube.com", options=None)]):
            reply = a.handle("Hey Jarvis, please open youtube")
        self.assertIn("[dev] heard: 'Hey Jarvis, please open youtube'", reply)
        self.assertIn("[dev] cleaned: 'open youtube'", reply)
        self.assertIn("direct command", reply)
        self.assertIn("tool: open_website", reply)
        self.assertNotIn("[dev]", Assistant(service=FakeService(), store=None).handle("developer mode off"))


if __name__ == "__main__":
    unittest.main()
