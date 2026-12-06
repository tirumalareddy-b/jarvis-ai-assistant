import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import assistant as A
from core.assistant import Assistant, looks_like_chat
from core.task_planner import plan_is_grounded
from services import translate_service as ts
from services import voice_prefs as vp
from services import voice_service as v
from tests.fakes import FakeService
from tools import browser_tools
from tools.registry import ToolError


def steps(*items):
    return json.dumps({"steps": list(items)})


class PlannerGuardTests(unittest.TestCase):
    def test_invented_search_is_rejected(self):
        plan = [{"tool": "search_site", "args": {"site": "youtube", "query": "linked list"}}]
        self.assertFalse(plan_is_grounded("no scds profile of azeez", plan))

    def test_invented_website_is_rejected(self):
        plan = [{"tool": "open_website", "args": {"url": "gmail"}}]
        self.assertFalse(plan_is_grounded("ok for now talk in only teluge", plan))

    def test_real_requests_pass(self):
        self.assertTrue(plan_is_grounded("open you tube please",
                                         [{"tool": "open_website", "args": {"url": "youtube"}}]))
        self.assertTrue(plan_is_grounded("organize my downloads", [{"tool": "organize_downloads", "args": {}}]))
        self.assertTrue(plan_is_grounded("shut down in 30", [{"tool": "shutdown_pc", "args": {"minutes": 30}}]))

    def test_chat_detection_skips_the_planner(self):
        self.assertTrue(looks_like_chat("hi"))
        self.assertTrue(looks_like_chat("explain recursion"))
        self.assertFalse(looks_like_chat("open notepad"))
        self.assertFalse(looks_like_chat("what is on my downloads folder"))

    def test_chat_needs_only_one_ai_call(self):
        svc = FakeService(["Hello there!"])
        self.assertEqual(Assistant(service=svc).handle("hi"), "Hello there!")

    def test_hallucinated_plan_falls_back_to_chat(self):
        svc = FakeService([steps({"tool": "open_website", "args": {"url": "gmail"}}), "Sure."])
        reply = Assistant(service=svc).handle("for now be quiet")
        self.assertEqual(reply, "Sure.")


class ProfileFollowUpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        state = {"profile": {"info_cache": {
            "Profile 4": {"user_name": "abdulazeez.s-29@scds.saiuniversity.edu.in",
                          "name": "scds.saiuniversity.edu.in", "gaia_name": "Abdul Azeez Shaik"},
            "Profile 5": {"user_name": "skabdulazeez600@gmail.com", "name": "Sk Abdul",
                          "gaia_name": "Sk Abdul Azeez"}}}}
        (Path(self.tmp.name) / "Local State").write_text(json.dumps(state), encoding="utf-8")
        self.addCleanup(self.tmp.cleanup)
        real = browser_tools.chrome_profiles
        patcher = mock.patch.object(browser_tools, "chrome_user_data_dir", return_value=Path(self.tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        launch = mock.patch.object(browser_tools.subprocess, "Popen")
        self.popen = launch.start()
        self.addCleanup(launch.stop)
        for name, value in (("find_chrome_exe", "chrome.exe"), ("require_windows", None)):
            m = mock.patch.object(browser_tools, name, return_value=value)
            m.start()
            self.addCleanup(m.stop)
        vp.reset_for_tests(vp.Prefs())

    def test_scds_after_ambiguous_azeez_opens_the_college_profile(self):
        a = Assistant(service=FakeService())
        first = a.handle("open azeez profile")
        self.assertIn("more than one profile", first)
        second = a.handle("scds")
        self.assertIn("[OK]", second)
        self.assertIn("--profile-directory=Profile 4", self.popen.call_args[0][0])

    def test_phrase_forms_are_understood(self):
        a = Assistant(service=FakeService())
        for text in ("azeez profile of scds", "no scds profile of azeez", "i said azeez profile of scds"):
            self.popen.reset_mock()
            self.assertIn("[OK]", a.handle(text), text)
            self.assertIn("--profile-directory=Profile 4", self.popen.call_args[0][0], text)

    def test_unrelated_message_after_ambiguity_is_a_normal_message(self):
        svc = FakeService(["Fine, thanks."])
        a = Assistant(service=svc)
        a.handle("open azeez profile")
        self.assertEqual(a.handle("how are you"), "Fine, thanks.")


class MailFromProfileTests(unittest.TestCase):
    def test_router_builds_a_draft_in_that_profile(self):
        from core.quick_router import quick_route
        got = quick_route("from my personal college profile send mail to my personal mail 2605659@gmail.com message hi")
        self.assertEqual(got, [{"tool": "compose_email", "args": {
            "to": "2605659@gmail.com", "body": "Hi", "profile": "personal college"}}])

    def test_recipient_can_be_a_profile_not_an_invented_address(self):
        from core.quick_router import quick_route
        got = quick_route("send hi from thiru profile to personal thirumala profile")
        self.assertEqual(got[0]["args"]["to"], "personal thirumala profile")
        self.assertEqual(got[0]["args"]["profile"], "thiru")

    def test_mailto_links_are_refused(self):
        with self.assertRaises(ToolError):
            browser_tools.normalize_url("mailto:me@x.com?body=hi")


class TranslationTests(unittest.TestCase):
    def setUp(self):
        vp.reset_for_tests(vp.Prefs())

    def test_code_links_and_tool_names_are_not_translated(self):
        calls = []

        class Engine:
            def translate(self, text):
                calls.append(text)
                return "<" + text + ">"

        with mock.patch.object(ts, "_backend", return_value=Engine()):
            out = ts.translate("[OK] open_website: Opened https://x.com now\n```py\nprint(1)\n```\nDone", "te")
        self.assertIn("[OK] open_website: <Opened> https://x.com <now>", out)
        self.assertIn("```py\nprint(1)\n```", out)
        self.assertNotIn("print(1)", " ".join(calls))

    def test_assistant_translates_replies_when_a_language_is_chosen(self):
        a = Assistant(service=FakeService(["I am fine."]))
        self.assertIn("తెలుగు", a.handle("speak telugu"))           # confirmation is already Telugu
        with mock.patch.object(ts, "translate", return_value="నేను బాగున్నాను.") as tr:
            self.assertEqual(a.handle("how are you"), "నేను బాగున్నాను.")
        tr.assert_called_once_with("I am fine.", "te")
        self.assertEqual(a.brain.history[-1]["content"], "I am fine.")    # memory stays English

    def test_offline_keeps_the_english_answer(self):
        a = Assistant(service=FakeService(["I am fine."]))
        a.handle("speak telugu")
        with mock.patch.object(ts, "translate", side_effect=ts.TranslateError("offline")):
            reply = a.handle("how are you")
            self.assertTrue(reply.startswith("I am fine."))
            self.assertIn("offline", reply)                      # the user is told why, once

    def test_english_mode_never_translates(self):
        a = Assistant(service=FakeService(["I am fine."]))
        with mock.patch.object(ts, "translate") as tr:
            a.handle("how are you")
        tr.assert_not_called()


class VoiceChunkTests(unittest.TestCase):
    def test_english_and_telugu_sentences_get_separate_voices(self):
        chunks = v.voice_chunks("Opened YouTube. నమస్కారం, మీరు ఎలా ఉన్నారు? Done now.")
        self.assertEqual([latin for _, latin in chunks], [True, False, True])

    def test_follow_up_window_constant_exists(self):
        try:
            from interfaces import desktop_ui
        except ImportError:                  # PyQt6 not installed here
            self.skipTest("PyQt6 not installed")
        self.assertGreater(desktop_ui.FOLLOW_UP_SECONDS, 3)


if __name__ == "__main__":
    unittest.main()
