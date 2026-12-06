import tempfile
import unittest
import webbrowser
from pathlib import Path
from unittest import mock

from core.command_router import CommandRouter
from core.permission import PermissionManager
from tools import application_tools, browser_tools, file_tools, load_all
from tools.registry import ToolError, get_tool, tool

load_all()


class FileToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "Downloads").mkdir()
        aliases = {"downloads": self.root / "Downloads", "workspace": self.root / "ws"}
        (self.root / "ws").mkdir()
        self.patches = [
            mock.patch.object(file_tools, "_aliases", return_value=aliases),
            mock.patch.object(file_tools, "_allowed_roots", return_value=[self.root]),
            mock.patch.object(file_tools.settings, "WORKSPACE_DIR", self.root / "ws"),
            mock.patch.object(file_tools, "ORGANIZE_LOG", self.root / "log.json"),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_outside_roots_is_blocked(self):
        outside = self.root.parent / "elsewhere" / "x.txt"
        with self.assertRaises(ToolError):
            file_tools.resolve_path(str(outside))

    def test_dotdot_escape_is_blocked(self):
        with self.assertRaises(ToolError):
            file_tools.resolve_path("downloads/../../etc")

    def test_write_never_overwrites(self):
        a = file_tools.write_text_file("note.txt", "one")
        b = file_tools.write_text_file("note.txt", "two")
        self.assertNotEqual(a, b)
        self.assertEqual((self.root / "ws" / "note.txt").read_text(), "one")
        self.assertTrue((self.root / "ws" / "note_1.txt").exists())

    def test_organize_and_undo(self):
        d = self.root / "Downloads"
        (d / "a.pdf").write_text("x")
        (d / "b.png").write_text("x")
        (d / "c.crdownload").write_text("x")
        msg = file_tools.organize_downloads()
        self.assertIn("Moved 2 files", msg)
        self.assertTrue((d / "Documents" / "a.pdf").exists())
        self.assertTrue((d / "Images" / "b.png").exists())
        self.assertTrue((d / "c.crdownload").exists())      # partial download untouched
        file_tools.undo_organize()
        self.assertTrue((d / "a.pdf").exists())
        self.assertTrue((d / "b.png").exists())

    def test_find_files(self):
        (self.root / "Downloads" / "DSA notes week1.pdf").write_text("x")
        (self.root / "Downloads" / "photo.jpg").write_text("x")
        out = file_tools.find_files("dsa notes")
        self.assertIn("DSA notes week1.pdf", out)
        self.assertNotIn("photo.jpg", out)

    def test_list_and_read(self):
        file_tools.write_text_file("hello.txt", "hi there")
        self.assertIn("hello.txt", file_tools.list_folder("workspace"))
        self.assertEqual(file_tools.read_text_file("hello.txt"), "hi there")


class BrowserAndAppTests(unittest.TestCase):
    def test_website_normalised_and_opened(self):
        with mock.patch.object(webbrowser, "open") as op:
            browser_tools.open_website("github.com")
            op.assert_called_once_with("https://github.com")

    def test_dangerous_schemes_blocked(self):
        for bad in ("javascript:alert(1)", "file:///C:/Windows", "notawebsite"):
            with self.assertRaises(ToolError):
                browser_tools.normalize_url(bad)

    def test_search_is_url_encoded(self):
        with mock.patch.object(webbrowser, "open") as op:
            browser_tools.search_web("c++ tutorial & more")
            self.assertIn("c%2B%2B+tutorial+%26+more", op.call_args[0][0])

    def test_app_aliases_and_allowlist(self):
        self.assertEqual(application_tools.resolve_app("VS Code")[0], "vscode")
        self.assertEqual(application_tools.resolve_app("Google Chrome")[0], "chrome")
        with self.assertRaises(ToolError):
            application_tools.resolve_app("powershell")


class PermissionAndRouterTests(unittest.TestCase):
    def setUp(self):
        self.ran = []

        @tool("test_risky", "risky test tool", risk="confirm")
        def risky():
            self.ran.append("risky")
            return "done"

    def test_denied_confirmation_blocks_tool(self):
        router = CommandRouter(PermissionManager(confirm=lambda q: False))
        res = router.run_step({"tool": "test_risky", "args": {}})
        self.assertFalse(res.ok)
        self.assertEqual(self.ran, [])

    def test_no_confirm_handler_means_denied(self):
        router = CommandRouter(PermissionManager(confirm=None))
        self.assertFalse(router.run_step({"tool": "test_risky", "args": {}}).ok)

    def test_allowed_confirmation_runs_tool(self):
        router = CommandRouter(PermissionManager(confirm=lambda q: True))
        self.assertTrue(router.run_step({"tool": "test_risky", "args": {}}).ok)
        self.assertEqual(self.ran, ["risky"])

    def test_plan_stops_after_failure(self):
        router = CommandRouter(PermissionManager(confirm=lambda q: False))
        results = router.run_plan([{"tool": "test_risky", "args": {}},
                                   {"tool": "get_time", "args": {}}])
        self.assertEqual(len(results), 1)

    def test_risk_levels_of_real_tools(self):
        for name in ("shutdown_pc", "lock_pc", "close_app", "organize_downloads",
                     "write_text_file", "undo_organize"):
            self.assertEqual(get_tool(name).risk, "confirm", name)
        for name in ("get_time", "open_website", "list_folder"):
            self.assertEqual(get_tool(name).risk, "safe", name)


if __name__ == "__main__":
    unittest.main()
