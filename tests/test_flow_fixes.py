"""Regression tests for the problems found in a real session:
stop/pause video, a video in one profile, Telugu typed in English letters, and saving the chat."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core.chat_store import ChatStore, format_recent
from core.quick_router import quick_route
from core.assistant import Assistant
from services import translate_service as ts
from services import voice_prefs as vp
from tests.fakes import FakeService
from tools import browser_tools as bt
from tools import load_all
from tools.registry import ToolError

load_all()


def route(text):
    steps = quick_route(text)
    return None if steps is None else [(s["tool"], s["args"]) for s in steps]


class VideoCommandTests(unittest.TestCase):
    def test_stop_the_playing_youtube_video_is_not_a_youtube_search(self):
        self.assertEqual(route("stop the youtube vedio , that is playing now"),
                         [("control_video", {"action": "stop"})])

    def test_pause_in_one_profile_with_typos(self):
        self.assertEqual(route("no puse the vedio playing in my personal thirumala profile"),
                         [("control_video", {"action": "pause", "profile": "personal thirumala"})])
        self.assertEqual(route("resume the video in my abdul college profile"),
                         [("control_video", {"action": "play", "profile": "abdul college"})])

    def test_plain_media_commands_keep_using_media_keys(self):
        self.assertEqual(route("pause the video"), [("media", {"action": "play_pause"})])
        self.assertEqual(route("stop the music"), [("media", {"action": "stop"})])

    def test_playing_something_is_still_a_search(self):
        self.assertEqual(route("play despacito"), [("search_site", {"site": "youtube", "query": "despacito"})])

    def test_control_video_presses_k_in_the_matching_profile_window(self):
        windows = [(1, "Lofi - YouTube - Google Chrome - Abdul"), (2, "Mix - YouTube - Google Chrome - Thirumala personal")]
        profiles = {"Profile 1": {"email": "a@gmail.com", "name": "Thirumala personal", "google_name": "Thirumala reddy"}}
        with mock.patch.object(bt, "require_windows"), \
                mock.patch.object(bt, "find_chrome_profile", return_value="Profile 1"), \
                mock.patch.object(bt, "chrome_profiles", return_value=profiles), \
                mock.patch.object(bt, "_chrome_windows", return_value=windows), \
                mock.patch.object(bt, "_press_in_window") as press:
            msg = bt.control_video("pause", "personal thirumala")
        press.assert_called_once_with(2, False, 0x4B)           # window 2, plain 'k'
        self.assertIn("personal thirumala", msg)

    def test_control_video_says_so_when_the_profile_has_no_youtube_in_front(self):
        profiles = {"Profile 1": {"email": "a@gmail.com", "name": "Thirumala personal", "google_name": ""}}
        with mock.patch.object(bt, "require_windows"), \
                mock.patch.object(bt, "find_chrome_profile", return_value="Profile 1"), \
                mock.patch.object(bt, "chrome_profiles", return_value=profiles), \
                mock.patch.object(bt, "_chrome_windows",
                                  return_value=[(1, "Inbox - Gmail - Google Chrome - Thirumala personal")]):
            with self.assertRaises(ToolError) as ctx:
                bt.control_video("pause", "thirumala personal")
        self.assertIn("can't see", str(ctx.exception))


class SavedChatTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "chat.jsonl"

    def test_the_conversation_survives_a_restart(self):
        first = Assistant(service=FakeService(["Nice to meet you."]), store=ChatStore(self.path))
        first.handle("hello there, I am Thiru")
        second_service = FakeService(["Your name is Thiru."])
        second = Assistant(service=second_service, store=ChatStore(self.path))      # new session
        self.assertEqual(second.restored, 1)
        second.handle("what is my name?")
        sent = second_service.calls[0]["messages"]
        self.assertTrue(any("I am Thiru" in m["content"] for m in sent))             # AI remembers
        self.assertIn("remember our last 1", second.greet())

    def test_commands_are_saved_for_reading_but_do_not_become_ai_memory(self):
        a = Assistant(service=FakeService(), store=ChatStore(self.path))
        with mock.patch.object(Assistant, "_run_plan", return_value="[OK] open_app: Opened chrome."):
            a.handle("open chrome")
        self.assertEqual(ChatStore(self.path).count(), 1)
        self.assertEqual(ChatStore(self.path).load_memory(12), [])
        self.assertIn("open chrome", a.handle("history"))

    def test_clear_forgets_memory_but_keeps_history_and_clear_history_deletes_it(self):
        a = Assistant(service=FakeService(["Hi!"]), store=ChatStore(self.path))
        a.handle("hello")
        a.handle("clear")
        self.assertEqual(Assistant(service=FakeService(), store=ChatStore(self.path)).restored, 0)
        self.assertEqual(ChatStore(self.path).count(), 1)
        a.handle("clear history")
        self.assertFalse(self.path.exists())

    def test_a_damaged_line_does_not_lose_the_rest(self):
        store = ChatStore(self.path)
        store.add("one", "1", ("one", "1"))
        with self.path.open("a", encoding="utf-8") as f:
            f.write("{broken\n")
        store.add("two", "2", ("two", "2"))
        self.assertEqual(len(store.load_memory(12)), 4)

    def test_format_recent_is_readable(self):
        self.assertIn("no saved conversation", format_recent([]))


class TeluguFlowTests(unittest.TestCase):
    def _assistant(self, replies):
        a = Assistant(service=FakeService(replies), store=None)
        a.handle("speak telugu")
        return a

    def test_switching_language_gives_only_the_telugu_sentence_no_announcement(self):
        reply = Assistant(service=FakeService(), store=None).handle("speak in telugu untill i say speak in english")
        self.assertEqual(reply, vp.LANGUAGES["telugu"]["sample"])
        self.assertNotIn("until", reply.lower())
        self.assertEqual(vp.get().language, "telugu")

    def test_the_ai_is_taught_the_language_rule_on_every_message(self):
        svc = FakeService(["One.", "Two."])
        a = Assistant(service=svc, store=None)
        a.handle("speak telugu")
        with mock.patch.object(ts, "translate", side_effect=lambda t, c: t):
            a.handle("hello")
            a.handle("how are you")
        for call in svc.calls:
            system = call["messages"][0]["content"]
            self.assertIn("LANGUAGE RULE", system)
            self.assertIn("Telugu", system)
            self.assertIn("until they ask for another language", system)

    def test_the_rule_disappears_when_you_go_back_to_english(self):
        svc = FakeService(["Hi."])
        a = Assistant(service=svc, store=None)
        a.handle("speak telugu")
        a.handle("speak english")
        a.handle("hello")
        self.assertNotIn("LANGUAGE RULE", svc.calls[0]["messages"][0]["content"])

    def test_without_a_translator_the_ai_is_told_to_write_native_script(self):
        a = Assistant(service=FakeService(), store=None)
        a.handle("speak telugu")
        from core import voice_commands as vc
        self.assertIn("native script", vc.reply_language_note())

    def test_romanized_telugu_is_understood_before_asking_the_ai(self):
        svc = FakeService(["That is kind of you."])
        a = Assistant(service=svc, store=None)
        a.handle("speak telugu")
        fetch = lambda url: ["SUCCESS", [["x", ["నేను నిన్ను ప్రేమిస్తున్నాను"], [], {}]]]
        with mock.patch.object(ts, "_http_get_json", fetch), \
                mock.patch.object(ts, "_backend") as backend:
            backend.return_value.translate.side_effect = lambda t: "I love you" if "ప్రేమ" in t else "అది దయ"
            reply = a.handle("nenu ninnu premistunnanu")
        asked = svc.calls[0]["messages"][-1]["content"]
        self.assertEqual(asked, "I love you")                 # the AI got English, not gibberish
        self.assertIn("అది దయ", reply)                          # and the answer came back in Telugu

    def test_normal_english_in_telugu_mode_is_left_alone(self):
        self.assertFalse(ts.looks_romanized("no it means i am loving you"))
        self.assertFalse(ts.looks_romanized("hello"))
        self.assertTrue(ts.looks_romanized("nanu nene pramesthunanu"))

    def test_translation_problem_is_explained_once(self):
        a = self._assistant(["A.", "B."])
        with mock.patch.object(ts, "translate", side_effect=ts.TranslateError("no internet")):
            first = a.handle("how are you")
            second = a.handle("how are you")
        self.assertIn("no internet", first)
        self.assertEqual(second, "B.")

    def test_transliteration_failure_falls_back_to_plain_chat(self):
        svc = FakeService(["Sorry?"])
        a = Assistant(service=svc, store=None)
        a.handle("speak telugu")
        with mock.patch.object(ts, "_http_get_json", side_effect=OSError("offline")), \
                mock.patch.object(ts, "translate", side_effect=lambda t, c: t):
            a.handle("nanu nene pramesthunanu")
        self.assertEqual(svc.calls[0]["messages"][-1]["content"], "nanu nene pramesthunanu")


class TestIsolationTests(unittest.TestCase):
    def test_tests_do_not_use_the_real_voice_settings_file(self):
        self.assertNotIn("Jarvis", str(vp.PATH.parent).replace("jarvis_test_", ""))
        self.assertEqual(vp.get().language, "english")


if __name__ == "__main__":
    unittest.main()


class LanguageSwitchRegressionTests(unittest.TestCase):
    """Bugs from a real session: complaints and translations were treated as 'switch language'."""

    def test_a_complaint_does_not_switch_back_to_english(self):
        a = Assistant(service=FakeService(["Sorry about that."]), store=None)
        a.handle("speak telugu")
        with mock.patch.object(ts, "translate", side_effect=lambda t, c: t):
            a.handle("i didnt said to speak in english")
        self.assertEqual(vp.get().language, "telugu")

    def test_say_x_in_telugu_translates_and_keeps_the_current_language(self):
        a = Assistant(service=FakeService(), store=None)
        with mock.patch.object(ts, "translate", return_value="నేను నిన్ను ప్రేమిస్తున్నాను") as tr:
            reply = a.handle("ok say i love you in telugu")
        tr.assert_called_once_with("i love you", "te")
        self.assertEqual(reply, "నేను నిన్ను ప్రేమిస్తున్నాను")
        self.assertEqual(vp.get().language, "english")          # still English mode

    def test_other_ways_to_ask_for_a_translation(self):
        from core.assistant import parse_translation_request as parse
        self.assertEqual(parse("how do you say good morning in hindi"), ("good morning", "hindi"))
        self.assertEqual(parse("translate where is the station to tamil"), ("where is the station", "tamil"))
        self.assertEqual(parse("what is thank you in telugu"), ("thank you", "telugu"))
        self.assertIsNone(parse("what is a list in python"))
        self.assertIsNone(parse("say hello"))

    def test_no_hint_is_ever_added_to_a_language_reply(self):
        a = Assistant(service=FakeService(), store=None)
        for _ in range(3):
            self.assertNotIn("(", a.handle("speak telugu"))

    def test_polite_and_natural_switch_requests_still_work(self):
        for phrase in ("can you speak hindi", "ok for now talk in only teluge", "speak me in telugu"):
            vp.get().language = "english"
            Assistant(service=FakeService(), store=None).handle(phrase)
            self.assertNotEqual(vp.get().language, "english", phrase)


class TranslatorFallbackTests(unittest.TestCase):
    def setUp(self):
        ts._cooldown.clear()
        ts._cache.clear()
        patcher = mock.patch.object(ts, "FALLBACKS_ENABLED", True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(ts._cooldown.clear)
        self.addCleanup(ts._cache.clear)

    def test_when_google_is_rate_limited_the_next_service_answers(self):
        class TooManyRequests(Exception):
            pass

        def edge(text, target):
            raise OSError("edge offline")

        def google(text, target):
            raise TooManyRequests("429")

        with mock.patch.object(ts, "_edge", edge), mock.patch.object(ts, "_google", google), \
                mock.patch.object(ts, "_mymemory", lambda t, c: "తెలుగు"):
            self.assertEqual(ts.translate("hello", "te"), "తెలుగు")
        self.assertIn("google", ts._cooldown)                  # not hammered again straight away

    def test_all_services_failing_raises_one_clear_error(self):
        boom = mock.Mock(side_effect=OSError("down"))
        with mock.patch.object(ts, "_edge", boom), mock.patch.object(ts, "_google", boom), \
                mock.patch.object(ts, "_mymemory", boom):
            with self.assertRaises(ts.TranslateError) as ctx:
                ts.translate("hello", "te")
        self.assertIn("Could not translate", str(ctx.exception))

    def test_a_service_in_cooldown_is_skipped(self):
        ts._cooldown["edge"] = 10 ** 12
        calls = []
        with mock.patch.object(ts, "_edge", lambda t, c: calls.append("edge") or "x"), \
                mock.patch.object(ts, "_google", lambda t, c: "గూగుల్"):
            self.assertEqual(ts.translate("hello", "te"), "గూగుల్")
        self.assertEqual(calls, [])


class VoiceFollowsScriptTests(unittest.TestCase):
    def test_telugu_text_uses_the_telugu_voice_even_in_english_mode(self):
        from services.voice_service import Speaker
        sp = Speaker()
        voice, _rate, _pitch = sp._pick_voice("నేను నిన్ను ప్రేమిస్తున్నాను")
        self.assertEqual(voice, "te-IN-ShrutiNeural")
        self.assertEqual(sp._pick_voice("Hello there")[0], "en-US-JennyNeural")
        self.assertEqual(vp.language_for_script("नमस्ते"), "hindi")
