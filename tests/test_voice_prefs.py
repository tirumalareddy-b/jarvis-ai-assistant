import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import voice_commands as vc
from services import voice_prefs as vp
from services import voice_service as v


class VoiceCommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patcher = mock.patch.object(vp, "PATH", Path(self.tmp.name) / "prefs.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        vp.reset_for_tests(vp.Prefs())

    def test_default_voice_is_a_female_neural_voice(self):
        p = vp.get()
        self.assertEqual(p.voice_for(), "en-US-JennyNeural")
        self.assertEqual(p.gender_of(p.voice_for()), "female")

    def test_speak_telugu_switches_language_and_answers_in_telugu(self):
        reply = vc.handle("speak telugu")
        self.assertEqual(vp.get().language, "telugu")
        self.assertIn("తెలుగు", reply)
        self.assertIn("Telugu", vc.reply_language_note())
        self.assertEqual(vp.get().voice_for(), "te-IN-ShrutiNeural")

    def test_other_ways_to_ask_and_misspellings(self):
        for phrase in ("talk in hindi", "reply in hindi", "change language to hindi", "hindi voice"):
            vp.get().language = "english"
            self.assertIsNotNone(vc.handle(phrase), phrase)
            self.assertEqual(vp.get().language, "hindi", phrase)
        vc.handle("speak telegu")
        self.assertEqual(vp.get().language, "telugu")

    def test_back_to_english_clears_the_language_note(self):
        vc.handle("speak tamil")
        vc.handle("speak english")
        self.assertEqual(vc.reply_language_note(), "")

    def test_mother_tongue_is_remembered(self):
        self.assertIn("Telugu", vc.handle("my mother tongue is telugu"))
        self.assertEqual(vp.get().language, "english")
        vc.handle("speak in my mother tongue")
        self.assertEqual(vp.get().language, "telugu")

    def test_mother_tongue_must_be_set_first(self):
        self.assertIn("mother tongue", vc.handle("speak in my mother tongue"))

    def test_male_female_and_numbered_voices(self):
        vc.handle("male voice")
        self.assertEqual(vp.get().voice_for(), "en-US-GuyNeural")
        vc.handle("female voice")
        self.assertEqual(vp.get().voice_for(), "en-US-JennyNeural")
        vc.handle("use voice 3")
        self.assertEqual(vp.get().voice_for(), "en-IN-NeerjaNeural")
        self.assertIn("1 to 6", vc.handle("voice 9"))
        vc.handle("next voice")
        self.assertEqual(vp.get().voice_for(), "en-GB-SoniaNeural")

    def test_speed_and_pitch_are_clamped(self):
        for _ in range(20):
            vc.handle("speak faster")
            vc.handle("pitch higher")
        self.assertEqual((vp.get().rate, vp.get().pitch), (50, 30))
        vc.handle("reset voice")
        self.assertEqual((vp.get().rate, vp.get().pitch), (0, 0))

    def test_unrelated_text_is_not_a_voice_command(self):
        for text in ("open youtube", "speak to me about python", "what is a linked list", "hello"):
            self.assertIsNone(vc.handle(text), text)

    def test_settings_survive_a_restart(self):
        vc.handle("speak telugu")
        vp.reset_for_tests(None)
        self.assertEqual(vp.get().language, "telugu")


class SpeakerTests(unittest.TestCase):
    def setUp(self):
        vp.reset_for_tests(vp.Prefs())

    def test_english_words_use_the_english_voice_even_in_telugu_mode(self):
        vp.get().language = "telugu"
        sp = v.Speaker()
        self.assertEqual(sp._pick_voice("Opened YouTube")[0], "en-US-JennyNeural")
        self.assertEqual(sp._pick_voice("నమస్కారం, ఎలా ఉన్నారు")[0], "te-IN-ShrutiNeural")

    def test_script_detection(self):
        self.assertTrue(vp.is_latin("hello 123"))
        self.assertFalse(vp.is_latin("నమస్కారం"))

    def test_text_is_split_into_sentences(self):
        chunks = v.split_chunks("One. Two. " + "Three is a much longer sentence. " * 12, size=60)
        self.assertGreater(len(chunks), 3)
        self.assertTrue(all(len(c) < 120 for c in chunks))

    def test_windows_fallback_prefers_a_female_voice(self):
        self.assertIn("Zira", v.Speaker()._command()[-1])

    def test_falls_back_to_windows_voice_when_neural_fails(self):
        sp = v.Speaker()
        with mock.patch.object(v.sys, "platform", "win32"), \
                mock.patch.object(sp, "_neural_ready", return_value=True), \
                mock.patch.object(sp, "_start_synthesis", side_effect=RuntimeError("no internet")), \
                mock.patch.object(sp, "_speak_windows") as fallback:
            sp.speak("Hello there", wait=True)
        fallback.assert_called_once()

    def test_neural_voice_is_used_when_it_works(self):
        sp = v.Speaker()
        with mock.patch.object(v.sys, "platform", "win32"), \
                mock.patch.object(sp, "_neural_ready", return_value=True), \
                mock.patch.object(sp, "_start_synthesis") as synth, \
                mock.patch.object(v._Mci, "play") as play, \
                mock.patch.object(sp, "_speak_windows") as fallback:
            sp.speak("Hello there. How are you?", wait=True)
        synth.assert_called()
        play.assert_called()
        fallback.assert_not_called()


if __name__ == "__main__":
    unittest.main()
