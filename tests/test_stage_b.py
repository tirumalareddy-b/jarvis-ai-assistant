"""Stage B: Chrome command parsing, follow-ups, corrections, pending questions. No AI model is used:
FakeService has no answers, so any accidental AI call would fail the test."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core.assistant import Assistant
from core.browser_intent import intent_steps, parse_browser_request, resolve_site, split_profile
from core.context import ConversationContext
from core.quick_router import quick_route
from core.utterance import clean_utterance, strip_correction
from services import voice_prefs as vp
from tests.fakes import FakeService
from tools import browser_tools

PROFILES = {
    "Profile 1": ("Thirumala personal", "Thirumala reddy", "2605659@gmail.com"),
    "Profile 2": ("scds.saiuniversity.edu.in", "Tirumala Reddy Basi", "tirumalareddy.b-29@scds.saiuniversity.edu.in"),
    "Profile 3": ("Sk Abdul", "Sk Abdul Azeez", "skabdulazeez600@gmail.com"),
    "Profile 4": ("scds.saiuniversity.edu.in", "Abdul Azeez Shaik", "abdulazeez.s-29@scds.saiuniversity.edu.in"),
    "Profile 5": ("scds.saiuniversity.edu.in", "Jayadeep Ram Vanka", "jayadeepram.v-29@scds.saiuniversity.edu.in"),
}


def route(text):
    steps = quick_route(text)
    return None if steps is None else [(s["tool"], s["args"]) for s in steps]


class ChromeCase(unittest.TestCase):
    """A fake Chrome with five profiles; records every launch."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        state = {"profile": {"info_cache": {f: {"name": n, "gaia_name": g, "user_name": e}
                                            for f, (n, g, e) in PROFILES.items()}}}
        (Path(tmp.name) / "Local State").write_text(json.dumps(state), encoding="utf-8")
        patches = [mock.patch.object(browser_tools.settings, "CHROME_ACCOUNT", "2605659@gmail.com"),
                   mock.patch.object(browser_tools.settings, "USER_NAME", "Thirumala Reddy"),
                   mock.patch.object(browser_tools, "chrome_user_data_dir", return_value=Path(tmp.name)),
                   mock.patch.object(browser_tools, "find_chrome_exe", return_value="chrome.exe"),
                   mock.patch.object(browser_tools, "require_windows", return_value=None),
                   mock.patch.object(browser_tools.subprocess, "Popen"),
                   mock.patch.object(browser_tools.webbrowser, "open")]
        self.mocks = [p.start() for p in patches]
        for p in patches:
            self.addCleanup(p.stop)
        self.popen, self.web = self.mocks[5], self.mocks[6]
        vp.reset_for_tests(vp.Prefs())
        self.a = Assistant(service=FakeService(), store=None)      # no replies queued: no AI allowed

    def launched(self):
        """[(profile folder, url or '')] for every Chrome launch so far."""
        out = []
        for call in self.popen.call_args_list:
            cmd = call[0][0]
            profile = next(c.split("=", 1)[1] for c in cmd if c.startswith("--profile-directory="))
            out.append((profile, cmd[-1] if not cmd[-1].startswith("--") else ""))
        return out


class CleaningTests(unittest.TestCase):
    def test_wake_words_and_fillers_are_removed_before_meaning_is_decided(self):
        for said in ("Hey Jarvis, open chrome", "jarvis jarvis open chrome", "Ok Jarvis please open chrome.",
                     "can you please open chrome for me", "Jarvis, could you open chrome please"):
            self.assertEqual(clean_utterance(said), "open chrome", said)

    def test_spelling_variants_of_names_are_normalised(self):
        self.assertEqual(clean_utterance("open you tube"), "open youtube")
        self.assertEqual(clean_utterance("open g mail"), "open gmail")
        self.assertEqual(clean_utterance("open crome"), "open chrome")

    def test_correction_markers(self):
        self.assertEqual(strip_correction("Actually, use my college profile"), (True, "use my college profile"))
        self.assertEqual(strip_correction("no, the personal one"), (True, "the personal one"))
        self.assertEqual(strip_correction("open youtube"), (False, "open youtube"))


class ParsingTests(unittest.TestCase):
    """The three commands from the demo, plus variations. Application, website and profile stay separate."""

    def test_open_chrome_is_the_application(self):
        self.assertEqual(route("Open Chrome"), [("open_app", {"name": "Chrome"})])
        self.assertEqual(route("open google chrome"), [("open_app", {"name": "Chrome"})])

    def test_open_google_chrome_in_my_personal_profile(self):
        self.assertEqual(route("Open Google Chrome in my personal profile"),
                         [("open_in_chrome_profile", {"profile": "personal"})])

    def test_open_youtube_in_my_college_profile_is_not_an_app_or_a_mixed_up_profile_name(self):
        self.assertEqual(route("Open YouTube in my college profile"),
                         [("open_in_chrome_profile", {"profile": "college", "url": "youtube"})])

    def test_wake_words_and_fillers_do_not_change_the_result(self):
        want = [("open_in_chrome_profile", {"profile": "college", "url": "youtube"})]
        for said in ("Hey Jarvis, open youtube in my college profile", "jarvis jarvis please open you tube in college profile",
                     "can you open youtube in my college profile please", "open youtube with my college profile"):
            self.assertEqual(route(said), want, said)

    def test_many_ways_to_say_the_same_thing(self):
        self.assertEqual(route("open chrome and go to youtube in personal profile"),
                         [("open_in_chrome_profile", {"profile": "personal", "url": "youtube"})])
        self.assertEqual(route("in my college profile open github"),
                         [("open_in_chrome_profile", {"profile": "college", "url": "github"})])
        self.assertEqual(route("open chrome profile thirumala"), [("open_in_chrome_profile", {"profile": "thirumala"})])
        self.assertEqual(route("launch google chrome personal"), [("open_in_chrome_profile", {"profile": "personal"})])
        self.assertEqual(route("open abdul college profile"), [("open_in_chrome_profile", {"profile": "abdul college"})])
        self.assertEqual(route("open github in chrome in my personal profile"),
                         [("open_in_chrome_profile", {"profile": "personal", "url": "github"})])

    def test_search_words_stay_separate_from_the_profile(self):
        self.assertEqual(route("open youtube and search mrbeast in my personal profile"),
                         [("search_site", {"site": "youtube", "query": "mrbeast", "profile": "personal"})])

    def test_email_address_as_profile(self):
        self.assertEqual(route("open gmail in 2605659@gmail.com account"),
                         [("open_in_chrome_profile", {"profile": "2605659@gmail.com", "url": "gmail"})])

    def test_plain_requests_keep_their_old_simple_rules(self):
        self.assertEqual(route("open youtube"), [("open_website", {"url": "youtube"})])
        self.assertEqual(route("open notepad and calculator"),
                         [("open_app", {"name": "notepad"}), ("open_app", {"name": "calculator"})])

    def test_site_names_with_typos_or_spaces(self):
        self.assertEqual(resolve_site("you tube"), "youtube")
        self.assertEqual(resolve_site("the github website"), "github")
        self.assertEqual(resolve_site("scds.saiuniversity.edu.in"), "scds.saiuniversity.edu.in")
        self.assertIsNone(resolve_site("my assignments"))

    def test_split_profile_keeps_the_rest_of_the_sentence(self):
        self.assertEqual(split_profile("youtube in my college profile"), ("college", "youtube"))
        self.assertEqual(split_profile("chrome in my personal profile"), ("personal", "chrome"))


class DemoFlowTests(ChromeCase):
    """Real launches (recorded): the profile is always chosen up front, so Chrome's own profile
    chooser never appears, and no AI is involved."""

    def test_open_youtube_in_my_college_profile_means_MY_college_account(self):
        reply = self.a.handle("Open YouTube in my college profile")
        self.assertIn("[OK]", reply)
        self.assertEqual(len(self.launched()), 1)
        profile, url = self.launched()[0]
        self.assertEqual(profile, "Profile 2")                  # Tirumala Reddy Basi: matches your name, not a friend's
        self.assertTrue(url.startswith("https://www.youtube.com"))

    def test_without_knowing_who_you_are_it_asks_which_college_profile(self):
        with mock.patch.object(browser_tools.settings, "USER_NAME", "Boss"):
            reply = self.a.handle("Open YouTube in my college profile")
        self.assertIn("Which college profile", reply)
        self.assertEqual(self.popen.call_args_list, [])

    def test_college_with_a_name_picks_the_right_person(self):
        self.a.handle("open youtube in jayadeep college profile")
        self.assertEqual(self.launched()[0][0], "Profile 5")

    def test_open_google_chrome_in_my_personal_profile_opens_no_chooser(self):
        self.a.handle("Open Google Chrome in my thirumala personal profile")
        self.assertEqual(self.launched(), [("Profile 1", "")])

    def test_ambiguity_is_still_reported_not_guessed(self):
        reply = self.a.handle("open youtube in my abdul profile")
        self.assertIn("more than one profile", reply)
        self.assertEqual(self.popen.call_args_list, [])


class FollowUpTests(ChromeCase):
    def test_each_instruction_modifies_the_previous_request(self):
        """The example from the specification."""
        self.assertIn("[OK]", self.a.handle("Open YouTube."))
        self.assertEqual(self.web.call_args[0][0], "https://www.youtube.com")

        second = self.a.handle("In my personal profile.")
        self.assertIn("personal", second.lower())
        self.assertEqual(self.launched()[-1][0], "Profile 1")
        self.assertTrue(self.launched()[-1][1].startswith("https://www.youtube.com"))

        third = self.a.handle("Actually, use my college profile.")
        self.assertTrue(third.startswith(("Certainly", "Of course", "Understood")), third)
        self.assertEqual(self.launched()[-1][0], "Profile 2")
        self.assertTrue(self.launched()[-1][1].startswith("https://www.youtube.com"))   # still YouTube
        self.assertEqual(len(self.launched()), 2)

    def test_the_acknowledgements_are_not_always_the_same(self):
        self.a.handle("Open YouTube")
        notes = set()
        for profile in ("personal", "college", "personal", "college", "personal"):
            notes.add(self.a.handle(f"in my {profile} profile").splitlines()[0])
        self.assertGreater(len(notes), 1)

    def test_correcting_the_site_keeps_the_profile(self):
        self.a.handle("open youtube in my thirumala personal profile")
        reply = self.a.handle("actually open github")
        self.assertIn("[OK]", reply)
        self.assertEqual(self.launched()[-1], ("Profile 1", "https://github.com"))

    def test_correcting_the_search_words(self):
        self.a.handle("open youtube and search mrbeast in my thirumala personal profile")
        self.a.handle("no, search for lofi music instead")
        profile, url = self.launched()[-1]
        self.assertEqual(profile, "Profile 1")
        self.assertIn("lofi+music", url)

    def test_again_repeats_the_last_command(self):
        self.a.handle("open youtube in my thirumala personal profile")
        self.a.handle("do that again")
        self.assertEqual(len(self.launched()), 2)
        self.assertEqual(self.launched()[0], self.launched()[1])

    def test_it_and_the_same_website_refer_to_the_last_one(self):
        self.a.handle("open youtube")
        self.a.handle("open it in my thirumala personal profile")
        self.assertEqual(self.launched()[-1][0], "Profile 1")
        self.a.handle("open the same website in my college profile")
        self.assertTrue(self.launched()[-1][1].startswith("https://www.youtube.com"))
        self.assertEqual(self.launched()[-1][0], "Profile 2")

    def test_another_profile_without_a_name_asks_which(self):
        self.a.handle("open youtube")
        question = self.a.handle("open the same website in another profile")
        self.assertIn("Which profile", question)
        self.assertEqual(self.popen.call_args_list, [])                      # nothing was guessed
        self.a.handle("thirumala personal")
        self.assertEqual(self.launched()[-1][0], "Profile 1")

    def test_it_with_nothing_to_refer_to_asks_instead_of_guessing(self):
        question = self.a.handle("open it")
        self.assertIn("Open what", question)
        self.a.handle("youtube")
        self.assertEqual(self.web.call_args[0][0], "https://www.youtube.com")

    def test_app_context_and_browser_context_stay_separate(self):
        with mock.patch("tools.application_tools.open_app", return_value="Opened notepad.") if False else mock.patch.object(
                self.a.router, "run_plan", wraps=self.a.router.run_plan):
            self.a.handle("open youtube")
            ctx = self.a.ctx.last
            self.assertEqual((ctx.kind, ctx.site, ctx.app), ("browser", "youtube", ""))

    def test_a_failed_command_does_not_become_context(self):
        self.a.handle("open youtube in my nonexistent profile")
        self.assertIsNone(self.a.ctx.last)
        self.assertIsNone(self.a.ctx.resolve("again"))                       # nothing to repeat

    def test_context_is_forgotten_after_a_quiet_period(self):
        clock = [0.0]
        ctx = ConversationContext(clock=lambda: clock[0])
        a = Assistant(service=FakeService(), store=None)
        a.ctx = ctx
        a.handle("open youtube")
        self.assertIsNotNone(ctx.last)
        clock[0] = 10_000
        self.assertIsNone(ctx.resolve("in my personal profile"))

    def test_clear_forgets_the_context(self):
        self.a.handle("open youtube")
        self.a.handle("clear")
        self.assertIsNone(self.a.ctx.last)


class PendingQuestionTests(ChromeCase):
    def test_choosing_among_offered_profiles_by_words_category_or_number(self):
        for answer, expected in (("the college one", "Profile 4"), ("the second one", "Profile 3"),
                                 ("sk abdul", "Profile 3"), ("personal", "Profile 3"), ("first", "Profile 4")):
            self.popen.reset_mock()
            a = Assistant(service=FakeService(), store=None)
            self.assertIn("more than one profile", a.handle("open youtube in my abdul profile"))
            reply = a.handle(answer)
            self.assertIn("[OK]", reply, answer)
            profile, url = self.launched()[-1]
            self.assertTrue(url.startswith("https://www.youtube.com"), answer)        # the site was not lost
            self.assertEqual(profile, expected, answer)

    def test_an_unclear_answer_is_asked_again_once_then_dropped(self):
        a = Assistant(service=FakeService(["Fine."]), store=None)
        a.handle("open youtube in my abdul profile")
        again = a.handle("hmm blue")
        self.assertIn("still not sure", again)
        self.assertEqual(a.handle("how are you"), "Fine.")
        self.assertIsNone(a.ctx.pending)

    def test_a_new_command_cancels_the_question(self):
        a = Assistant(service=FakeService(), store=None)
        a.handle("open youtube in my abdul profile")
        a.handle("open github in my thirumala personal profile")
        self.assertEqual(self.launched()[-1], ("Profile 1", "https://github.com"))
        self.assertIsNone(a.ctx.pending)

    def test_cancel(self):
        a = Assistant(service=FakeService(), store=None)
        a.handle("open youtube in my abdul profile")
        self.assertIn("Cancelled", a.handle("never mind"))
        self.assertIsNone(a.ctx.pending)

    def test_an_unknown_website_is_asked_about_not_guessed(self):
        question = self.a.handle("open my assignments in my college profile")
        self.assertIn("don't know a website called", question)
        self.assertEqual(self.popen.call_args_list, [])
        reply = self.a.handle("search for it")
        self.assertIn("[OK]", reply)
        self.assertIn("google.com/search?q=my+assignments", self.launched()[-1][1])

    def test_pending_questions_expire(self):
        clock = [0.0]
        a = Assistant(service=FakeService(["Hello."]), store=None)
        a.ctx = ConversationContext(clock=lambda: clock[0])
        a.handle("open youtube in my abdul profile")
        clock[0] = 1000
        self.assertEqual(a.handle("hi"), "Hello.")


class ExistingBehaviourTests(unittest.TestCase):
    def test_profile_only_requests_still_work_without_context(self):
        self.assertEqual(route("open abdul college profile"), [("open_in_chrome_profile", {"profile": "abdul college"})])
        self.assertEqual(route("abdul college"), [("open_in_chrome_profile", {"profile": "abdul college"})])

    def test_in_my_personal_profile_with_no_context_just_opens_the_profile(self):
        a = Assistant(service=FakeService(), store=None)
        self.assertIsNone(a.ctx.resolve("in my personal profile"))


if __name__ == "__main__":
    unittest.main()
