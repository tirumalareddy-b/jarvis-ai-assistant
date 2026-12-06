import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import browser_tools, load_all
from tools.registry import ToolError

load_all()

STATE = {"profile": {"info_cache": {
    "Default": {"user_name": "work@example.com", "name": "Work", "gaia_name": "Tom Work"},
    "Profile 1": {"user_name": "Me@Gmail.com", "name": "Personal", "gaia_name": "Tom Reddy"},
    "Profile 2": {"user_name": "study@gmail.com", "name": "Study", "gaia_name": ""},
    "Profile 3": {"user_name": "", "name": "Guest-ish", "gaia_name": ""},
}}}


REAL = {"profile": {"info_cache": {
    "Default": {"user_name": "2605659@gmail.com", "name": "Thirumala personal", "gaia_name": "Thirumala Reddy"},
    "Profile 1": {"user_name": "2605659thiru@gmail.com", "name": "Thirumala", "gaia_name": "Thirumala"},
    "Profile 2": {"user_name": "tirumalareddy.b-29@scds.saiuniversity.edu.in",
                  "name": "scds.saiuniversity.edu.in", "gaia_name": "Tirumala Reddy Basi"},
    "Profile 3": {"user_name": "jayadeepram.v-29@scds.saiuniversity.edu.in",
                  "name": "scds.saiuniversity.edu.in", "gaia_name": "Jayadeep Ram Vanka"},
    "Profile 4": {"user_name": "abdulazeez.s-29@scds.saiuniversity.edu.in",
                  "name": "scds.saiuniversity.edu.in", "gaia_name": "Abdul Azeez Shaik"},
    "Profile 5": {"user_name": "skabdulazeez600@gmail.com", "name": "Sk Abdul", "gaia_name": ""},
    "Profile 6": {"user_name": "lakshmisaiteja.g-29@scds.saiuniversity.edu.in",
                  "name": "scds.saiuniversity.edu.in", "gaia_name": "Lakshmi Sai Teja Gunji"},
}}}


class FuzzyProfileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        (self.dir / "Local State").write_text(json.dumps(REAL), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def find(self, q):
        return browser_tools.find_chrome_profile(q, self.dir)

    def test_misspelt_first_name_finds_full_name(self):
        self.assertEqual(self.find("jaydeep"), "Profile 3")          # Jayadeep Ram Vanka
        self.assertEqual(self.find("jayadeep ram"), "Profile 3")
        self.assertEqual(self.find("lakshmi"), "Profile 6")
        self.assertEqual(self.find("lakshme sai"), "Profile 6")      # typo in a two-word name

    def test_exact_profile_name_wins_over_similar_ones(self):
        self.assertEqual(self.find("thirumala"), "Profile 1")
        self.assertEqual(self.find("thirumala personal"), "Default")

    def test_other_spelling_of_the_name(self):
        self.assertEqual(self.find("tirumala"), "Profile 2")

    def test_shared_name_is_ambiguous_and_lists_only_the_tied_ones(self):
        with self.assertRaises(ToolError) as ctx:
            self.find("abdul")
        text = str(ctx.exception)
        self.assertIn("Abdul Azeez Shaik", text)
        self.assertIn("Sk Abdul", text)
        self.assertNotIn("Lakshmi", text)

    def test_labels_show_the_persons_name(self):
        self.assertIn("Jayadeep Ram Vanka", browser_tools._label("Profile 3", {
            "name": "scds.saiuniversity.edu.in", "google_name": "Jayadeep Ram Vanka", "email": "x@y.in"}))


class ChromeProfileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        (self.dir / "Local State").write_text(json.dumps(STATE), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def find(self, q):
        return browser_tools.find_chrome_profile(q, self.dir)

    def test_match_by_email_name_folder_and_google_name(self):
        self.assertEqual(self.find("me@gmail.com"), "Profile 1")
        self.assertEqual(self.find("study"), "Profile 2")
        self.assertEqual(self.find("PROFILE 2"), "Profile 2")
        self.assertEqual(self.find("tom reddy"), "Profile 1")

    def test_partial_match_when_unique(self):
        self.assertEqual(self.find("pers"), "Profile 1")

    def test_ambiguous_match_is_refused(self):
        with self.assertRaises(ToolError) as ctx:
            self.find("gmail")          # matches two emails
        self.assertIn("more than one", str(ctx.exception))

    def test_unknown_profile_lists_available(self):
        with self.assertRaises(ToolError) as ctx:
            self.find("nothing")
        self.assertIn("Study", str(ctx.exception))

    def test_site_names_resolve(self):
        self.assertEqual(browser_tools.normalize_url("whatsapp web"), "https://web.whatsapp.com")

    def _launch(self, **kwargs):
        with mock.patch.object(browser_tools, "require_windows"), \
             mock.patch.object(browser_tools, "chrome_user_data_dir", return_value=self.dir), \
             mock.patch.object(browser_tools, "find_chrome_exe", return_value="chrome.exe"), \
             mock.patch.object(browser_tools.subprocess, "Popen") as popen:
            browser_tools.open_in_chrome_profile(**kwargs)
        return popen.call_args[0][0]

    def test_launch_profile_with_site(self):
        self.assertEqual(self._launch(profile="personal", url="whatsapp web"),
                         ["chrome.exe", "--profile-directory=Profile 1", "https://web.whatsapp.com"])

    def test_launch_profile_only(self):
        self.assertEqual(self._launch(profile="study"),
                         ["chrome.exe", "--profile-directory=Profile 2"])

    def test_default_profile_from_settings(self):
        with mock.patch.object(browser_tools.settings, "CHROME_ACCOUNT", "work@example.com"):
            self.assertEqual(self._launch(url="github"),
                             ["chrome.exe", "--profile-directory=Default", "https://github.com"])

    def test_no_profile_and_no_default_asks_user(self):
        with mock.patch.object(browser_tools, "require_windows"), \
             mock.patch.object(browser_tools.settings, "CHROME_ACCOUNT", ""):
            with self.assertRaises(ToolError):
                browser_tools.open_in_chrome_profile()

    def test_dangerous_url_still_blocked(self):
        with mock.patch.object(browser_tools, "require_windows"), \
             mock.patch.object(browser_tools, "chrome_user_data_dir", return_value=self.dir):
            with self.assertRaises(ToolError):
                browser_tools.open_in_chrome_profile(profile="study", url="javascript:alert(1)")


if __name__ == "__main__":
    unittest.main()


class CollegeVsPersonalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        (self.dir / "Local State").write_text(json.dumps(REAL), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def find(self, q):
        return browser_tools.find_chrome_profile(q, self.dir)

    def test_college_word_picks_the_institution_account(self):
        self.assertEqual(self.find("abdul college"), "Profile 4")
        self.assertEqual(self.find("abdul university"), "Profile 4")
        self.assertEqual(self.find("abdul sai university"), "Profile 4")

    def test_personal_word_picks_the_gmail_account(self):
        self.assertEqual(self.find("abdul personal"), "Profile 5")
        self.assertEqual(self.find("abdul gmail"), "Profile 5")

    def test_plain_abdul_is_still_ambiguous(self):
        with self.assertRaises(ToolError):
            self.find("abdul")

    def test_category_alone_lists_the_choices(self):
        with self.assertRaises(ToolError) as ctx:
            self.find("college")
        self.assertIn("Which college profile", str(ctx.exception))


class SearchInTabTests(unittest.TestCase):
    def test_search_urls_are_encoded(self):
        self.assertEqual(browser_tools.search_url("youtube", "mr beast"),
                         "https://www.youtube.com/results?search_query=mr+beast")
        with self.assertRaises(ToolError):
            browser_tools.search_url("nowhere", "x")

    def test_picks_the_window_whose_active_tab_is_the_site(self):
        wins = [(1, "Inbox - Gmail - Google Chrome"), (2, "MrBeast - YouTube - Google Chrome")]
        self.assertEqual(browser_tools.pick_chrome_window(wins, "youtube"), 2)
        self.assertIsNone(browser_tools.pick_chrome_window(wins, "github"))

    def test_profile_hint_narrows_between_two_youtube_windows(self):
        wins = [(1, "YouTube - Google Chrome - Work"), (2, "YouTube - Google Chrome - Personal")]
        self.assertEqual(browser_tools.pick_chrome_window(wins, "youtube", "personal"), 2)
        self.assertIsNone(browser_tools.pick_chrome_window(wins, "youtube", "study"))

    def test_existing_tab_is_reused_otherwise_new_tab_opens(self):
        with mock.patch.object(browser_tools, "reuse_open_tab", return_value=True) as reuse, \
                mock.patch.object(browser_tools.webbrowser, "open") as opened:
            out = browser_tools.search_site("youtube", "mrbeast")
        reuse.assert_called_once()
        opened.assert_not_called()
        self.assertIn("open tab", out)
        with mock.patch.object(browser_tools, "reuse_open_tab", return_value=False), \
                mock.patch.object(browser_tools.webbrowser, "open") as opened:
            browser_tools.search_site("youtube", "mrbeast")
        opened.assert_called_once_with("https://www.youtube.com/results?search_query=mrbeast")
