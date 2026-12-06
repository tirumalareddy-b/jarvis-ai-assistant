import json
import smtplib
import tempfile
import unittest
import webbrowser
from pathlib import Path
from unittest import mock

from tools import application_tools as apps
from tools import email_tools, load_all
from tools.registry import ToolError, get_tool

load_all()

START_APPS_JSON = json.dumps([
    {"Name": "Spotify", "AppID": "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify"},
    {"Name": "WhatsApp", "AppID": "5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"},
    {"Name": "Google Chrome", "AppID": "Chrome"},
    {"Name": "Visual Studio Code", "AppID": "Code"},
    {"Name": "Uninstall Spotify", "AppID": "x"},
    {"Name": "Microsoft Word", "AppID": "Word"},
    {"Name": "WordPad", "AppID": "WordPad"},
    {"Name": "VLC media player", "AppID": "VLC"},
    {"Name": "Adobe Photoshop 2024", "AppID": "PS"},
])


class AppDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.apps = apps.parse_start_apps(START_APPS_JSON)

    def best(self, query):
        ranked = apps.rank_apps(query, self.apps)
        return ranked[0][1].name if ranked else None

    def test_parse_handles_single_item_and_empty(self):
        self.assertEqual(len(apps.parse_start_apps('{"Name":"A","AppID":"b"}')), 1)
        self.assertEqual(apps.parse_start_apps("  "), [])

    def test_exact_partial_and_typo_matches(self):
        self.assertEqual(self.best("spotify"), "Spotify")            # not "Uninstall Spotify"
        self.assertEqual(self.best("whatsapp"), "WhatsApp")
        self.assertEqual(self.best("chrome"), "Google Chrome")
        self.assertEqual(self.best("vlc"), "VLC media player")
        self.assertEqual(self.best("photoshop"), "Adobe Photoshop 2024")
        self.assertEqual(self.best("spotfy"), "Spotify")             # typo
        self.assertEqual(self.best("visual studio"), "Visual Studio Code")
        self.assertEqual(self.best("word"), "Microsoft Word")          # whole word beats WordPad

    def test_unknown_app_gives_no_match(self):
        self.assertIsNone(self.best("xyzzy"))

    def test_open_launches_best_match(self):
        with mock.patch.object(apps, "require_windows"), \
             mock.patch.object(apps, "installed_apps", return_value=self.apps), \
             mock.patch.object(apps.subprocess, "Popen") as popen:
            msg = apps.open_app("whatsapp")
        popen.assert_called_once_with(["explorer.exe", "shell:AppsFolder\\5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"])
        self.assertIn("WhatsApp", msg)

    def test_builtin_apps_use_fast_path(self):
        with mock.patch.object(apps, "require_windows"), \
             mock.patch.object(apps, "installed_apps") as scan, \
             mock.patch.object(apps.subprocess, "Popen") as popen:
            apps.open_app("VS Code")
        scan.assert_not_called()
        self.assertEqual(popen.call_args[0][0][-1], "code")

    def test_website_fallback_when_not_installed(self):
        with mock.patch.object(apps, "require_windows"), \
             mock.patch.object(apps, "installed_apps", return_value=[]), \
             mock.patch.object(webbrowser, "open") as op:
            msg = apps.open_app("whatsapp")
        op.assert_called_once_with("https://web.whatsapp.com")
        self.assertIn("browser", msg)

    def test_not_found_suggests_names(self):
        with mock.patch.object(apps, "require_windows"), \
             mock.patch.object(apps, "installed_apps", return_value=self.apps):
            with self.assertRaises(ToolError) as ctx:
                apps.open_app("spotifai music")
        self.assertIn("could not find", str(ctx.exception))

    def test_close_never_touches_protected_or_own_processes(self):
        names = ["explorer.exe", "python.exe", "ollama.exe", "svchost.exe", "spotify.exe",
                 "Spotify.exe", "notepad.exe", "chrome.exe"]
        self.assertEqual(apps.matching_processes("spotify", names), ["Spotify.exe"])
        self.assertEqual(apps.matching_processes("python", names), [])
        self.assertEqual(apps.matching_processes("explorer", names), [])
        self.assertEqual(apps.matching_processes("notepad", names), ["notepad.exe"])

    def test_risk_levels(self):
        self.assertEqual(get_tool("open_app").risk, "safe")
        self.assertEqual(get_tool("close_app").risk, "confirm")
        for name in ("send_email", "restart_pc", "sleep_pc", "save_contact"):
            self.assertEqual(get_tool(name).risk, "confirm", name)
        for name in ("volume", "media", "brightness", "compose_email", "open_folder"):
            self.assertEqual(get_tool(name).risk, "safe", name)


class EmailTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [
            mock.patch.object(email_tools, "CONTACTS_FILE", Path(self.tmp.name) / "contacts.json"),
            mock.patch.object(email_tools.settings, "SMTP_USER", "me@gmail.com"),
            mock.patch.object(email_tools.settings, "SMTP_APP_PASSWORD", "abcdabcdabcdabcd"),
            mock.patch.object(email_tools.settings, "CHROME_ACCOUNT", ""),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_recipient_must_be_valid(self):
        self.assertEqual(email_tools.resolve_recipient(" <a@b.com>, "), "a@b.com")
        with self.assertRaises(ToolError):
            email_tools.resolve_recipient("nobody")
        with self.assertRaises(ToolError):
            email_tools.resolve_recipient("a@b.com, c@d.com")

    def test_contacts_by_name_and_partial_name(self):
        email_tools.save_contact("Rahul Reddy", "rahul@gmail.com")
        self.assertEqual(email_tools.resolve_recipient("rahul reddy"), "rahul@gmail.com")
        self.assertEqual(email_tools.resolve_recipient("rahul"), "rahul@gmail.com")

    def test_send_email_uses_gmail_smtp_over_ssl(self):
        with mock.patch.object(email_tools.smtplib, "SMTP_SSL") as ssl_cls:
            server = ssl_cls.return_value.__enter__.return_value
            msg = email_tools.send_email("a@b.com", "Hi", "")
        server.login.assert_called_once_with("me@gmail.com", "abcdabcdabcdabcd")
        sent = server.send_message.call_args[0][0]
        self.assertEqual(sent["To"], "a@b.com")
        self.assertEqual(sent["From"], "me@gmail.com")
        self.assertEqual(sent.get_content().strip(), "Hi")
        self.assertIn("a@b.com", msg)
        self.assertEqual(ssl_cls.call_args[0][:2], ("smtp.gmail.com", 465))

    def test_subject_cannot_inject_headers(self):
        with mock.patch.object(email_tools.smtplib, "SMTP_SSL") as ssl_cls:
            server = ssl_cls.return_value.__enter__.return_value
            email_tools.send_email("a@b.com", "Hi", "Hello\nBcc: evil@x.com")
        sent = server.send_message.call_args[0][0]
        self.assertIsNone(sent["Bcc"])
        self.assertNotIn("\n", sent["Subject"])

    def test_wrong_password_gives_helpful_error_without_leaking_it(self):
        with mock.patch.object(email_tools.smtplib, "SMTP_SSL") as ssl_cls:
            ssl_cls.return_value.__enter__.return_value.login.side_effect = \
                smtplib.SMTPAuthenticationError(535, b"bad")
            with self.assertRaises(ToolError) as ctx:
                email_tools.send_email("a@b.com", "Hi")
        self.assertIn("App Password", str(ctx.exception))
        self.assertNotIn("abcdabcd", str(ctx.exception))

    def test_without_password_it_opens_a_draft_instead(self):
        with mock.patch.object(email_tools.settings, "SMTP_APP_PASSWORD", ""), \
             mock.patch.object(webbrowser, "open") as op, \
             mock.patch.object(email_tools.smtplib, "SMTP_SSL") as ssl_cls:
            msg = email_tools.send_email("a@b.com", "Hello & welcome")
        ssl_cls.assert_not_called()
        url = op.call_args[0][0]
        self.assertIn("view=cm", url)
        self.assertIn("to=a%40b.com", url)
        self.assertIn("Hello%20%26%20welcome", url)
        self.assertIn("draft", msg)

    def test_compose_email_never_sends(self):
        with mock.patch.object(webbrowser, "open") as op, \
             mock.patch.object(email_tools.smtplib, "SMTP_SSL") as ssl_cls:
            email_tools.compose_email("a@b.com", "Hi")
        op.assert_called_once()
        ssl_cls.assert_not_called()


if __name__ == "__main__":
    unittest.main()
