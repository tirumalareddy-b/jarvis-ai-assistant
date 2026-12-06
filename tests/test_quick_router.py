import unittest

from core.quick_router import quick_route
from core.task_planner import validate_plan
from tools import load_all

load_all()


def route(text):
    steps = quick_route(text)
    return None if steps is None else [(s["tool"], s["args"]) for s in steps]


class QuickRouterTests(unittest.TestCase):
    def test_open_apps_sites_and_folders(self):
        self.assertEqual(route("open spotify"), [("open_app", {"name": "spotify"})])
        self.assertEqual(route("Jarvis, open the Calculator please."), [("open_app", {"name": "Calculator"})])
        self.assertEqual(route("open chrome and vscode"),
                         [("open_app", {"name": "chrome"}), ("open_app", {"name": "vscode"})])
        self.assertEqual(route("open gmail"), [("open_website", {"url": "gmail"})])
        self.assertEqual(route("open github.com"), [("open_website", {"url": "github.com"})])
        self.assertEqual(route("open my downloads folder"), [("open_folder", {"path": "downloads"})])

    def test_complex_requests_go_to_the_ai(self):
        self.assertEqual(route("open chrome and search for python"), [("search_web", {"query": "python"})])
        self.assertIsNone(route("open youtube and play something"))
        self.assertIsNone(route("search the latest AI news and summarize it"))
        self.assertIsNone(route("what is a linked list"))
        self.assertIsNone(route("hello how are you"))

    def test_close(self):
        self.assertEqual(route("close notepad"), [("close_app", {"name": "notepad"})])
        self.assertEqual(route("quit the spotify app"), [("close_app", {"name": "spotify"})])

    def test_email_variants(self):
        self.assertEqual(route("send mail to 2605659@gmail.com and say hi"),
                         [("send_email", {"to": "2605659@gmail.com", "body": "Hi"})])
        self.assertEqual(route("send an email to rahul saying I will be late"),
                         [("send_email", {"to": "rahul", "body": "I will be late"})])
        self.assertEqual(route("mail a@b.com hello there"),
                         [("send_email", {"to": "a@b.com", "body": "Hello there"})])
        self.assertEqual(route("draft email to rahul saying hi"),
                         [("compose_email", {"to": "rahul", "body": "Hi"})])
        self.assertEqual(route("send mail to rahul"), [("compose_email", {"to": "rahul"})])

    def test_email_steps_pass_validation(self):
        steps = quick_route("send mail to a@b.com and say hi")
        self.assertEqual(validate_plan({"steps": steps})[0]["tool"], "send_email")

    def test_volume_media_brightness(self):
        self.assertEqual(route("volume up"), [("volume", {"action": "up"})])
        self.assertEqual(route("increase the volume by 20"), [("volume", {"action": "up", "amount": 20})])
        self.assertEqual(route("lower volume"), [("volume", {"action": "down"})])
        self.assertEqual(route("set volume to 40"), [("volume", {"action": "set", "amount": 40})])
        self.assertEqual(route("mute"), [("volume", {"action": "mute"})])
        self.assertEqual(route("pause"), [("media", {"action": "play_pause"})])
        self.assertEqual(route("next song"), [("media", {"action": "next"})])
        self.assertEqual(route("brightness down"), [("brightness", {"action": "down"})])
        self.assertEqual(route("set brightness to 70"), [("brightness", {"action": "set", "amount": 70})])
        self.assertEqual(route("decrease brightness by 10"), [("brightness", {"action": "down", "amount": 10})])

    def test_search_and_play(self):
        self.assertEqual(route("search youtube for lo-fi music"), [("search_site", {"site": "youtube", "query": "lo-fi music"})])
        self.assertEqual(route("play some lo-fi music"), [("search_site", {"site": "youtube", "query": "lo-fi music"})])
        self.assertEqual(route("search python tutorials"), [("search_web", {"query": "python tutorials"})])

    def test_power(self):
        self.assertEqual(route("shut down my pc in 30 minutes"), [("shutdown_pc", {"minutes": 30})])
        self.assertEqual(route("shutdown in 2 hours"), [("shutdown_pc", {"minutes": 120})])
        self.assertEqual(route("shut down"), [("shutdown_pc", {})])
        self.assertEqual(route("restart the laptop"), [("restart_pc", {})])
        self.assertEqual(route("cancel shutdown"), [("cancel_shutdown", {})])
        self.assertEqual(route("lock my pc"), [("lock_pc", {})])
        self.assertEqual(route("put my laptop to sleep"), [("sleep_pc", {})])

    def test_profiles(self):
        self.assertEqual(route("open my study profile"), [("open_in_chrome_profile", {"profile": "study"})])
        self.assertEqual(route("open personal profile and open whatsapp"),
                         [("open_in_chrome_profile", {"profile": "personal", "url": "whatsapp"})])
        self.assertEqual(route("in my study profile open youtube in a new tab"),
                         [("open_in_chrome_profile", {"profile": "study", "url": "youtube"})])
        self.assertEqual(route("in my personal mail 2605659@gmail.com open whatsapp in a new tab"),
                         [("open_in_chrome_profile", {"profile": "2605659@gmail.com", "url": "whatsapp"})])

    def test_chrome_word_is_not_part_of_the_profile_name(self):
        for text in ("open chrome and thirumala profile", "open chrome with thirumala profile",
                     "open google chrome thirumala profile", "open thirumala profile"):
            self.assertEqual(route(text), [("open_in_chrome_profile", {"profile": "thirumala"})], text)
        self.assertEqual(route("open jaydeep profile"), [("open_in_chrome_profile", {"profile": "jaydeep"})])

    def test_one_liners(self):
        self.assertEqual(route("what is the time"), [("get_time", {})])
        self.assertEqual(route("show system stats"), [("get_system_stats", {})])
        self.assertEqual(route("take a screenshot"), [("take_screenshot", {})])
        self.assertEqual(route("organize my downloads"), [("organize_downloads", {})])
        self.assertEqual(route("save contact rahul as rahul@gmail.com"),
                         [("save_contact", {"name": "rahul", "email": "rahul@gmail.com"})])

    def test_every_routed_step_validates(self):
        for text in ("open spotify", "volume up", "set volume to 30", "shut down in 5 minutes",
                     "send mail to a@b.com saying hi", "open my study profile", "brightness down",
                     "close notepad", "next song", "restart in 10 minutes", "open downloads"):
            steps = quick_route(text)
            self.assertIsNotNone(steps, text)
            validate_plan({"steps": steps})


if __name__ == "__main__":
    unittest.main()


class SiteSearchRouterTests(unittest.TestCase):
    def test_open_site_and_search(self):
        self.assertEqual(route("open youtube and search mrbeast"),
                         [("search_site", {"site": "youtube", "query": "mrbeast"})])
        self.assertEqual(route("open youtupe and search for mrbeast"),      # mis-heard name
                         [("search_site", {"site": "youtube", "query": "mrbeast"})])

    def test_profile_then_site_then_search(self):
        self.assertEqual(route("open thiruamala personal and open youtupe and search mrbeast"),
                         [("search_site", {"site": "youtube", "query": "mrbeast",
                                           "profile": "thiruamala personal"})])
        self.assertEqual(route("open my study profile and open youtube and search lofi"),
                         [("search_site", {"site": "youtube", "query": "lofi", "profile": "study"})])

    def test_search_in_the_open_tab(self):
        self.assertEqual(route("search mrbeast in that"),
                         [("search_site", {"site": "current", "query": "mrbeast"})])
        self.assertEqual(route("search mrbeast in the open tab"),
                         [("search_site", {"site": "current", "query": "mrbeast"})])

    def test_plain_google_search_is_unchanged(self):
        self.assertEqual(route("search python tutorials"), [("search_web", {"query": "python tutorials"})])


class ProfileShortcutTests(unittest.TestCase):
    def test_bare_name_plus_category_is_a_profile(self):
        self.assertEqual(route("abdul college"), [("open_in_chrome_profile", {"profile": "abdul college"})])
        self.assertEqual(route("azeez personal profile"), [("open_in_chrome_profile", {"profile": "azeez personal"})])
        self.assertIsNone(route("my college"))
