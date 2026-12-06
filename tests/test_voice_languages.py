"""Priority 1: the voice must follow the LETTERS of what is spoken (Telugu text -> Telugu voice),
never the saved language alone, and must never silently read non-English text with an English voice.

Microsoft's speech service is replaced by a recorder, so these tests prove JARVIS's own logic
(which voice is requested, what happens when it fails). They do NOT prove that Microsoft's servers
produce audio - that needs the real internet and a Windows speaker (see voice_check.py)."""
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from services import voice_prefs as vp
from services import voice_service as v
from tests.qt_stub import fake_pyqt6

TELUGU = "నేను మీకు సహాయం చేయడానికి సిద్ధంగా ఉన్నాను."
HINDI = "मैं आपकी सहायता के लिए तैयार हूँ।"
TAMIL = "நான் உங்களுக்கு உதவ தயாராக இருக்கிறேன்."
ENGLISH = "I am ready to help you."

ALL_VOICES = [{"ShortName": n, "Locale": n.rsplit("-", 1)[0], "Gender": g.capitalize()}
              for lang in vp.LANGUAGES.values() for n, g in lang["voices"]]


class FakeEdge:
    """A stand-in for the edge_tts package that records every request."""

    def __init__(self, voices=None, fail_with=None):
        self.asked: list[tuple[str, str]] = []           # (voice, text) in request order
        self.voices = ALL_VOICES if voices is None else voices
        self.fail_with = fail_with
        outer = self

        class Communicate:
            def __init__(self, text, voice, rate="+0%", pitch="+0Hz"):
                outer.asked.append((voice, text))

            async def save(self, path):
                if outer.fail_with is not None:
                    raise outer.fail_with
                Path(path).write_bytes(b"mp3")

        async def list_voices():
            if outer.fail_with is not None:
                raise outer.fail_with
            return outer.voices

        self.module = types.ModuleType("edge_tts")
        self.module.Communicate, self.module.list_voices = Communicate, list_voices

    @property
    def voices_asked(self):
        return [voice for voice, _ in self.asked]


class SpeakerCase(unittest.TestCase):
    """Common set-up: isolated preferences, a Speaker that 'can speak', no real audio."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = mock.patch.object(vp, "PATH", Path(tmp.name) / "prefs.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        vp.reset_for_tests(vp.Prefs())                   # language english, no mother tongue
        self.addCleanup(vp.reset_for_tests, None)
        self.problems: list[str] = []
        self.speaker = v.Speaker(on_problem=self.problems.append)
        self.windows_calls: list[tuple] = []
        self.played: list[str] = []
        for target, kwargs in (
                (v.Speaker, dict(attribute="available", new_callable=mock.PropertyMock, return_value=True)),
                (v._Mci, dict(attribute="play", side_effect=lambda path, keep: self.played.append(path))),
                (self.speaker, dict(attribute="_speak_windows",
                                    side_effect=lambda text, gen, voice_name=None:
                                    self.windows_calls.append((voice_name, text)))),
                (v, dict(attribute="installed_windows_voices", return_value=[])),
                (v, dict(attribute="_online", return_value=True))):
            p = mock.patch.object(target, **kwargs)
            p.start()
            self.addCleanup(p.stop)

    def speak_with(self, edge: FakeEdge, text: str, **kwargs):
        with mock.patch.dict(sys.modules, {"edge_tts": edge.module}):
            self.speaker.speak(text, wait=True, **kwargs)


class VoiceSelectionTests(SpeakerCase):
    def test_telugu_text_gets_a_telugu_voice_even_when_saved_language_is_english(self):
        """The exact state from the bug report: saved language english, no mother tongue."""
        edge = FakeEdge()
        self.speak_with(edge, TELUGU)
        self.assertEqual(edge.voices_asked, ["te-IN-ShrutiNeural"])
        self.assertEqual(self.problems, [])
        self.assertEqual(self.windows_calls, [])

    def test_hindi_text_gets_a_hindi_voice(self):
        edge = FakeEdge()
        self.speak_with(edge, HINDI)
        self.assertEqual(edge.voices_asked, ["hi-IN-SwaraNeural"])

    def test_tamil_text_gets_a_tamil_voice(self):
        edge = FakeEdge()
        self.speak_with(edge, TAMIL)
        self.assertEqual(edge.voices_asked, ["ta-IN-PallaviNeural"])

    def test_english_text_gets_the_selected_english_voice(self):
        edge = FakeEdge()
        self.speak_with(edge, ENGLISH)
        self.assertEqual(edge.voices_asked, ["en-US-JennyNeural"])
        vp.get().voices["english"] = "en-IN-NeerjaNeural"
        edge2 = FakeEdge()
        self.speak_with(edge2, ENGLISH)
        self.assertEqual(edge2.voices_asked, ["en-IN-NeerjaNeural"])

    def test_the_saved_language_never_overrides_the_script(self):
        for saved in ("english", "telugu", "hindi", "tamil"):
            vp.get().language = saved
            edge = FakeEdge()
            self.speak_with(edge, f"{TELUGU} {HINDI} {TAMIL}")
            self.assertEqual(edge.voices_asked, ["te-IN-ShrutiNeural", "hi-IN-SwaraNeural", "ta-IN-PallaviNeural"], saved)

    def test_male_voice_choice_is_used_for_that_language(self):
        vp.get().voices["telugu"] = "te-IN-MohanNeural"
        edge = FakeEdge()
        self.speak_with(edge, TELUGU)
        self.assertEqual(edge.voices_asked, ["te-IN-MohanNeural"])

    def test_mixed_sentences_each_part_gets_its_own_voice_in_reading_order(self):
        edge = FakeEdge()
        self.speak_with(edge, f"Opened YouTube. {TELUGU} Done.")
        self.assertEqual(edge.voices_asked, ["en-US-JennyNeural", "te-IN-ShrutiNeural", "en-US-JennyNeural"])
        self.assertEqual([t for _, t in edge.asked], ["Opened YouTube.", TELUGU, "Done."])
        self.assertEqual(len(self.played), 3)

    def test_english_brand_name_inside_a_telugu_sentence_is_not_cut_out(self):
        edge = FakeEdge()
        sentence = "నేను Chrome తెరిచాను."
        self.speak_with(edge, sentence)
        self.assertEqual(edge.asked, [("te-IN-ShrutiNeural", sentence)])       # one voice, nothing lost

    def test_one_telugu_word_in_an_english_sentence_gets_the_telugu_voice(self):
        edge = FakeEdge()
        self.speak_with(edge, "He said నమస్కారం to me")
        self.assertEqual(edge.voices_asked, ["en-US-JennyNeural", "te-IN-ShrutiNeural", "en-US-JennyNeural"])

    def test_a_telugu_voice_that_microsoft_renamed_is_replaced_by_another_telugu_voice(self):
        only_mohan = [v_ for v_ in ALL_VOICES if v_["ShortName"] != "te-IN-ShrutiNeural"]
        edge = FakeEdge(voices=only_mohan)
        self.speak_with(edge, TELUGU)
        self.assertEqual(edge.voices_asked, ["te-IN-MohanNeural"])             # never an English voice

    def test_voice_report_says_which_voice_read_what(self):
        self.speak_with(FakeEdge(), TELUGU)
        self.assertEqual(self.speaker.last_report, ["telugu: te-IN-ShrutiNeural (neural)"])


class ScriptDetectionTests(unittest.TestCase):
    def setUp(self):
        vp.reset_for_tests(vp.Prefs())
        self.addCleanup(vp.reset_for_tests, None)

    def plan(self, text, **kw):
        return [(s.language, s.text) for s in vp.plan_segments(text, **kw)]

    def test_each_script_maps_to_its_language(self):
        samples = {"telugu": TELUGU, "hindi": HINDI, "tamil": TAMIL, "english": ENGLISH,
                   "kannada": "ನಾನು ಸಿದ್ಧ", "malayalam": "ഞാൻ തയ്യാറാണ്", "bengali": "আমি প্রস্তুত",
                   "gujarati": "હું તૈયાર છું", "japanese": "準備ができました"}
        for language, text in samples.items():
            self.assertEqual(self.plan(text), [(language, text)], language)

    def test_devanagari_is_marathi_only_when_the_user_chose_marathi(self):
        self.assertEqual(self.plan(HINDI)[0][0], "hindi")
        vp.get().language = "marathi"
        self.assertEqual(self.plan(HINDI)[0][0], "marathi")

    def test_arabic_script_is_arabic_unless_it_has_urdu_letters(self):
        self.assertEqual(self.plan("مرحبا بك")[0][0], "arabic")
        self.assertEqual(self.plan("آپ کیسے ہیں ٹھیک")[0][0], "urdu")

    def test_numbers_and_punctuation_follow_the_surrounding_language(self):
        self.assertEqual(self.plan("నేను 5 పనులు చేశాను.")[0][0], "telugu")
        self.assertEqual(self.plan("10.")[0][0], "english")

    def test_latin_text_is_english_unless_spanish_french_german_is_chosen_and_present(self):
        self.assertEqual(self.plan("Hola, soy Jarvis.")[0][0], "english")      # saved language english
        vp.get().language = "spanish"
        self.assertEqual(self.plan("Hola, soy Jarvis. ¿Cómo estás?")[0][0], "spanish")
        self.assertEqual(self.plan("Opened YouTube.")[0][0], "english")        # English stays English
        self.assertEqual(self.plan("Hola", language_hint="spanish")[0][0], "spanish")   # voice-test button

    def test_hint_settles_languages_that_share_a_script(self):
        self.assertEqual(self.plan(HINDI, language_hint="marathi")[0][0], "marathi")
        self.assertEqual(self.plan(HINDI, language_hint="hindi")[0][0], "hindi")
        self.assertEqual(self.plan("مرحبا بك", language_hint="urdu")[0][0], "urdu")
        self.assertEqual(self.plan(TELUGU, language_hint="hindi")[0][0], "telugu")   # a hint never changes the script

    def test_empty_text_makes_no_segments(self):
        self.assertEqual(vp.plan_segments("   "), [])

    def test_long_text_is_cut_into_sentence_sized_pieces_without_losing_words(self):
        text = " ".join(f"Sentence number {i} is here." for i in range(40))
        pieces = vp.plan_segments(text, max_chars=100)
        self.assertGreater(len(pieces), 5)
        self.assertEqual(" ".join(s.text for s in pieces).split(), text.split())


class FailureHandlingTests(SpeakerCase):
    def test_missing_edge_tts_package_is_reported_for_telugu_never_spoken_in_english(self):
        with mock.patch.dict(sys.modules, {"edge_tts": None}):           # `import edge_tts` raises ImportError
            self.speaker.speak(TELUGU, wait=True)
        self.assertEqual(self.windows_calls, [])                           # no English voice for Telugu
        self.assertEqual(len(self.problems), 1)
        self.assertIn("Telugu voice is unavailable", self.problems[0])
        self.assertIn("edge-tts package is not installed", self.problems[0])
        self.assertIn("pip install", self.problems[0])
        self.assertEqual(self.speaker.last_problem, self.problems[0])

    def test_missing_edge_tts_package_still_reads_english_with_the_windows_voice(self):
        with mock.patch.dict(sys.modules, {"edge_tts": None}):
            self.speaker.speak(ENGLISH, wait=True)
        self.assertEqual(self.windows_calls, [(None, ENGLISH)])
        self.assertEqual(self.problems, [])

    def test_internet_unavailable_is_reported_for_telugu(self):
        edge = FakeEdge(fail_with=ConnectionError("Cannot connect to host speech.platform.bing.com:443"))
        with mock.patch.object(v, "_online", return_value=False):
            self.speak_with(edge, TELUGU)
        self.assertEqual(self.windows_calls, [])
        self.assertEqual(len(self.problems), 1)
        self.assertIn("no internet connection", self.problems[0])
        self.assertIn("Telugu", self.problems[0])
        self.assertIn("instead of reading Telugu in an English voice", self.problems[0])
        self.assertEqual(self.played, [])

    def test_internet_unavailable_english_falls_back_to_the_offline_windows_voice(self):
        edge = FakeEdge(fail_with=ConnectionError("offline"))
        with mock.patch.object(v, "_online", return_value=False):
            self.speak_with(edge, ENGLISH)
        self.assertEqual(self.windows_calls, [(None, ENGLISH)])
        self.assertEqual(self.problems, [])
        self.assertIn("offline Windows voice", self.speaker.last_report[0])

    def test_service_reachable_but_failing_gives_a_different_reason(self):
        edge = FakeEdge(fail_with=ConnectionError("reset"))
        with mock.patch.object(v, "_online", return_value=True):
            self.speak_with(edge, TELUGU)
        self.assertNotIn("no internet", self.problems[0])
        self.assertIn("could not be reached", self.problems[0])

    def test_no_audio_from_the_service_is_reported(self):
        class NoAudioReceived(Exception):
            pass
        self.speak_with(FakeEdge(fail_with=NoAudioReceived("x")), TAMIL)
        self.assertIn("returned no audio", self.problems[0])
        self.assertIn("Tamil", self.problems[0])

    def test_neural_voices_switched_off_reports_the_reason(self):
        self.speaker.engine = "windows"
        self.speaker.speak(HINDI, wait=True)
        self.assertEqual(self.windows_calls, [])
        self.assertIn("switched off", self.problems[0])

    def test_offline_windows_voice_of_the_SAME_language_is_used_when_installed(self):
        installed = [("Microsoft Zira Desktop", "en-US"), ("Microsoft Heera Desktop", "hi-IN")]
        edge = FakeEdge(fail_with=ConnectionError("offline"))
        with mock.patch.object(v, "installed_windows_voices", return_value=installed):
            self.speak_with(edge, HINDI)
        self.assertEqual(self.windows_calls, [("Microsoft Heera Desktop", HINDI)])
        self.assertEqual(self.problems, [])
        self.assertIn("Heera", self.speaker.last_report[0])

    def test_an_installed_english_voice_is_never_used_for_telugu(self):
        installed = [("Microsoft Zira Desktop", "en-US"), ("Microsoft David Desktop", "en-US")]
        with mock.patch.object(v, "installed_windows_voices", return_value=installed):
            self.speak_with(FakeEdge(fail_with=ConnectionError("offline")), TELUGU)
        self.assertEqual(self.windows_calls, [])
        self.assertEqual(len(self.problems), 1)

    def test_windows_voice_lookup_matches_by_language_code_only(self):
        installed = [("Microsoft Zira Desktop", "en-US"), ("Microsoft Heera Desktop", "hi-IN"),
                     ("Microsoft Valluvar", "ta-IN")]
        with mock.patch.object(v, "installed_windows_voices", return_value=installed):
            self.assertEqual(v.windows_voice_for("hindi"), "Microsoft Heera Desktop")
            self.assertEqual(v.windows_voice_for("tamil"), "Microsoft Valluvar")
            self.assertIsNone(v.windows_voice_for("telugu"))
            self.assertIsNone(v.windows_voice_for("marathi"))

    def test_a_telugu_failure_is_reported_once_per_message_not_per_sentence(self):
        text = f"{TELUGU} {TELUGU.replace('నేను', 'నాకు')} " + "ఇది మూడవ వాక్యం. " * 3
        self.speak_with(FakeEdge(fail_with=ConnectionError("offline")), text)
        self.assertEqual(len(self.problems), 1)

    def test_mixed_message_speaks_the_english_part_and_reports_the_telugu_part(self):
        self.speak_with(FakeEdge(fail_with=ConnectionError("offline")), f"Opened YouTube. {TELUGU}")
        self.assertEqual(self.windows_calls, [(None, "Opened YouTube.")])
        self.assertEqual(len(self.problems), 1)
        self.assertEqual(self.speaker.last_report[-1].split(":")[0], "telugu")

    def test_a_broken_problem_callback_does_not_stop_the_voice(self):
        self.speaker.on_problem = mock.Mock(side_effect=RuntimeError("ui gone"))
        self.speak_with(FakeEdge(fail_with=ConnectionError("offline")), TELUGU)
        self.assertIn("Telugu voice is unavailable", self.speaker.last_problem)

    def test_problem_is_cleared_by_the_next_successful_message(self):
        self.speak_with(FakeEdge(fail_with=ConnectionError("offline")), TELUGU)
        self.assertTrue(self.speaker.last_problem)
        self.speak_with(FakeEdge(), TELUGU)
        self.assertEqual(self.speaker.last_problem, "")

    def test_playback_failure_falls_back_like_any_other_failure(self):
        with mock.patch.object(v._Mci, "play", side_effect=OSError("no audio device")):
            self.speak_with(FakeEdge(), TELUGU)
        self.assertEqual(self.windows_calls, [])
        self.assertIn("audio playback failed", self.problems[0])


class VoiceTestSentenceTests(SpeakerCase):
    def test_every_supported_language_has_a_sample_that_is_read_by_that_languages_voice(self):
        for language, info in vp.LANGUAGES.items():
            edge = FakeEdge()
            self.speak_with(edge, info["sample"], language=language)
            expected = vp.get().voice_for(language)
            self.assertTrue(edge.voices_asked, language)
            self.assertEqual(set(edge.voices_asked), {expected}, language)

    def test_every_language_has_a_native_name_and_voices_with_a_female_first(self):
        for language, info in vp.LANGUAGES.items():
            self.assertIn(language, vp.NATIVE_NAMES)
            self.assertEqual(info["voices"][0][1], "female")
            self.assertEqual(vp.language_code(language), info["voices"][0][0].split("-")[0])

    def test_the_telugu_voice_names_match_what_the_bug_report_asked_for(self):
        names = [n for n, _ in vp.LANGUAGES["telugu"]["voices"]]
        self.assertEqual(names, ["te-IN-ShrutiNeural", "te-IN-MohanNeural"])
        self.assertEqual([n for n, _ in vp.LANGUAGES["hindi"]["voices"]], ["hi-IN-SwaraNeural", "hi-IN-MadhurNeural"])
        self.assertEqual([n for n, _ in vp.LANGUAGES["tamil"]["voices"]][0], "ta-IN-PallaviNeural")


class VoiceTestButtonTests(unittest.TestCase):
    def test_dashboard_has_one_test_button_per_supported_language(self):
        with fake_pyqt6("interfaces.dashboard") as (mod,):
            dash = mod.Dashboard()
            self.assertEqual(list(dash.language_buttons), list(vp.LANGUAGES))
            self.assertTrue(hasattr(dash, "voice_test_btn"))
            self.assertTrue(hasattr(dash, "voice_test_strip"))

    def test_pressing_a_test_button_speaks_that_languages_sample(self):
        with fake_pyqt6("interfaces.desktop_ui") as (ui,):
            window = ui.MainWindow()
            try:
                with mock.patch.object(window, "say") as say, \
                        mock.patch.object(type(window.speaker), "available", new_callable=mock.PropertyMock,
                                          return_value=True), \
                        mock.patch.object(window.speaker, "speak") as speak:
                    window.test_voice("telugu")
                speak.assert_called_once_with(vp.LANGUAGES["telugu"]["sample"], language="telugu")
                self.assertIn(vp.LANGUAGES["telugu"]["sample"], say.call_args[0][1])
                self.assertEqual(window.pending_voice_test, "telugu")
            finally:
                window.close()

    def test_a_voice_problem_is_shown_in_the_chat_not_hidden(self):
        with fake_pyqt6("interfaces.desktop_ui") as (ui,):
            window = ui.MainWindow()
            try:
                with mock.patch.object(window, "say") as say:
                    window.on_voice_problem("The Telugu voice is unavailable: no internet.")
                self.assertIn("Voice problem", say.call_args[0][1])
                self.assertIn("Telugu", say.call_args[0][1])
            finally:
                window.close()

    def test_test_button_on_a_computer_without_windows_voices_says_so(self):
        with fake_pyqt6("interfaces.desktop_ui") as (ui,):
            window = ui.MainWindow()
            try:
                with mock.patch.object(window, "say"), \
                        mock.patch.object(type(window.speaker), "available", new_callable=mock.PropertyMock,
                                          return_value=False), \
                        mock.patch.object(window, "on_voice_problem") as problem, \
                        mock.patch.object(window.speaker, "speak") as speak:
                    window.test_voice("hindi")
                problem.assert_called_once()
                speak.assert_not_called()
            finally:
                window.close()


if __name__ == "__main__":
    unittest.main()
