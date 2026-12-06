"""Stage 3 tests: ZIP safety, file operations, VS Code project creation. Nothing here touches real Windows apps."""
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from tools import archive_tools, file_tools, load_all, vscode_tools
from tools.registry import ToolError, get_tool

load_all()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "ws").mkdir()
        self.patches = [
            mock.patch.object(file_tools, "_aliases", return_value={"workspace": self.root / "ws",
                                                                     "downloads": self.root / "dl"}),
            mock.patch.object(file_tools, "_allowed_roots", return_value=[self.root]),
            mock.patch.object(file_tools.settings, "WORKSPACE_DIR", self.root / "ws"),
            mock.patch.object(file_tools, "TRASH_DIR", self.root / "trash"),
        ]
        for p in self.patches:
            p.start()
        (self.root / "dl").mkdir()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def make_zip(self, name, members):
        path = self.root / name
        with zipfile.ZipFile(path, "w") as zf:
            for member, data in members.items():
                zf.writestr(member, data)
        return path


class ZipTests(Base):
    def test_roundtrip_preserves_structure(self):
        proj = self.root / "ws" / "proj"
        (proj / "sub").mkdir(parents=True)
        (proj / "a.txt").write_text("A")
        (proj / "sub" / "b.txt").write_text("B")
        (proj / "empty").mkdir()
        archive, n = archive_tools.create_zip(proj)
        self.assertEqual(n, 2)
        out, count = archive_tools.extract_zip(archive)
        self.assertEqual(count, 2)
        self.assertEqual((out / "proj" / "sub" / "b.txt").read_text(), "B")
        self.assertTrue((out / "proj" / "empty").is_dir())

    def test_zip_never_overwrites_existing_archive(self):
        f = self.root / "ws" / "x.txt"
        f.write_text("x")
        first, _ = archive_tools.create_zip(f)
        second, _ = archive_tools.create_zip(f)
        self.assertNotEqual(first, second)
        self.assertTrue(first.exists() and second.exists())

    def test_zip_slip_is_rejected_and_nothing_written(self):
        z = self.make_zip("evil.zip", {"ok.txt": "ok", "../escaped.txt": "bad"})
        with self.assertRaises(ToolError):
            archive_tools.extract_zip(z)
        self.assertFalse((self.root / "escaped.txt").exists())
        self.assertFalse((self.root / "evil").exists())       # validated before anything was created

    def test_absolute_and_drive_paths_rejected(self):
        for bad in ("/etc/passwd", "C:/Windows/x.txt", "C:\\x.txt", "a/../../b"):
            with self.assertRaises(ToolError, msg=bad):
                archive_tools.safe_member_name(bad)

    def test_extract_never_overwrites_existing_folder(self):
        z = self.make_zip("pack.zip", {"f.txt": "new"})
        (self.root / "pack").mkdir()
        (self.root / "pack" / "f.txt").write_text("original")
        out, _ = archive_tools.extract_zip(z)
        self.assertNotEqual(out, self.root / "pack")
        self.assertEqual((self.root / "pack" / "f.txt").read_text(), "original")

    def test_corrupted_archive(self):
        bad = self.root / "bad.zip"
        bad.write_bytes(b"this is not a zip")
        with self.assertRaises(ToolError) as cm:
            archive_tools.extract_zip(bad)
        self.assertIn("corrupted", str(cm.exception))

    def test_symlink_member_rejected(self):
        path = self.root / "link.zip"
        with zipfile.ZipFile(path, "w") as zf:
            info = zipfile.ZipInfo("link")
            info.external_attr = (0o120777 << 16)
            zf.writestr(info, "/etc/passwd")
        with self.assertRaises(ToolError):
            archive_tools.extract_zip(path)

    def test_zip_bomb_ratio_rejected(self):
        z = self.make_zip("bomb.zip", {"big.bin": "0" * 1000})
        with mock.patch.object(archive_tools, "MAX_TOTAL_BYTES", 10):
            with self.assertRaises(ToolError):
                archive_tools.extract_zip(z)

    def test_progress_callback(self):
        z = self.make_zip("p.zip", {"a": "1", "b": "2", "c": "3"})
        seen = []
        archive_tools.extract_zip(z, progress=lambda i, n: seen.append((i, n)))
        self.assertEqual(seen[-1], (3, 3))

    def test_tools_registered_and_list(self):
        z = self.make_zip("l.zip", {"d/x.txt": "hello"})
        self.assertIn("1 files", get_tool("list_archive").func(str(z)))
        self.assertIn("Extracted 1 files", get_tool("extract_zip").func(str(z)))


class FileOpTests(Base):
    def test_rename_ok_and_refuses_collision_and_paths(self):
        a = self.root / "ws" / "a.txt"; a.write_text("1")
        (self.root / "ws" / "b.txt").write_text("2")
        file_tools.rename_path(str(a), "c.txt")
        self.assertTrue((self.root / "ws" / "c.txt").exists())
        with self.assertRaises(ToolError):
            file_tools.rename_path(str(self.root / "ws" / "c.txt"), "b.txt")
        with self.assertRaises(ToolError):
            file_tools.rename_path(str(self.root / "ws" / "c.txt"), "../escape.txt")
        self.assertEqual((self.root / "ws" / "b.txt").read_text(), "2")

    def test_move_and_copy_never_overwrite(self):
        src = self.root / "ws" / "f.txt"; src.write_text("new")
        (self.root / "dl" / "f.txt").write_text("old")
        file_tools.copy_path(str(src), "downloads")
        self.assertEqual((self.root / "dl" / "f.txt").read_text(), "old")
        self.assertEqual((self.root / "dl" / "f_1.txt").read_text(), "new")
        file_tools.move_path(str(src), "downloads")
        self.assertFalse(src.exists())
        self.assertTrue((self.root / "dl" / "f_2.txt").exists())

    def test_folder_into_itself_refused(self):
        d = self.root / "ws" / "d"; (d / "in").mkdir(parents=True)
        with self.assertRaises(ToolError):
            file_tools.move_path(str(d), str(d / "in"))

    def test_delete_goes_to_recoverable_trash(self):
        f = self.root / "ws" / "gone.txt"; f.write_text("data")
        msg = file_tools.delete_path(str(f))
        self.assertFalse(f.exists())
        trashed = list((self.root / "trash").iterdir())
        self.assertEqual(len(trashed), 1)
        self.assertEqual(trashed[0].read_text(), "data")
        self.assertIn("recovered", msg)

    def test_delete_refuses_root(self):
        with self.assertRaises(ToolError):
            file_tools.delete_path(str(self.root))

    def test_risky_tools_require_confirmation(self):
        for name in ("delete_path", "move_path", "rename_path", "create_project"):
            self.assertEqual(get_tool(name).risk, "confirm", name)

    def test_file_info(self):
        f = self.root / "ws" / "n.txt"; f.write_text("hello")
        self.assertIn("5 B", file_tools.file_info(str(f)))

    def test_find_duplicates(self):
        (self.root / "dl" / "a.txt").write_text("same")
        (self.root / "dl" / "b.txt").write_text("same")
        (self.root / "dl" / "c.txt").write_text("diff")
        out = file_tools.find_duplicates("downloads")
        self.assertIn("1 sets", out)
        self.assertIn("a.txt", out)
        self.assertNotIn("c.txt", out)


class VSCodeTests(Base):
    def test_python_project_structure_and_syntax(self):
        folder, written = vscode_tools.create_project_files("python", "Student Management", self.root / "ws")
        self.assertEqual(folder.name, "Student_Management")
        for rel in ("main.py", "requirements.txt", "README.md", "data", "src", "tests"):
            self.assertTrue((folder / rel).exists(), rel)
        compile((folder / "main.py").read_text(), "main.py", "exec")

    def test_website_has_three_linked_files(self):
        folder, _ = vscode_tools.create_project_files("portfolio", "My Portfolio", self.root / "ws")
        html = (folder / "index.html").read_text()
        self.assertIn('href="style.css"', html)
        self.assertIn('src="script.js"', html)
        self.assertTrue((folder / "style.css").stat().st_size > 0)

    def test_every_kind_builds(self):
        for kind in ("python", "website", "c", "cpp", "java", "sql"):
            folder, written = vscode_tools.create_project_files(kind, f"p_{kind}", self.root / "ws")
            self.assertTrue(written)

    def test_existing_project_is_never_touched(self):
        existing = self.root / "ws" / "Keep"; existing.mkdir()
        (existing / "main.py").write_text("my code")
        with self.assertRaises(ToolError):
            vscode_tools.create_project_files("python", "Keep", self.root / "ws")
        self.assertEqual((existing / "main.py").read_text(), "my code")

    def test_name_sanitised_against_traversal(self):
        folder, _ = vscode_tools.create_project_files("python", "../../evil", self.root / "ws")
        self.assertEqual(folder.parent, self.root / "ws")

    def test_unknown_kind_and_empty_name(self):
        with self.assertRaises(ToolError):
            vscode_tools.create_project_files("cobol", "x", self.root / "ws")
        with self.assertRaises(ToolError):
            vscode_tools.safe_project_name("!!!")

    def test_create_project_tool_reports_missing_vscode_honestly(self):
        with mock.patch.object(vscode_tools, "launch_vscode", side_effect=ToolError("no vscode")):
            msg = get_tool("create_project").func("python", "Demo", str(self.root / "ws"), True)
        self.assertIn("Project is ready, but: no vscode", msg)
        self.assertNotIn("Opened in VS Code", msg)

    def test_open_uses_found_executable(self):
        proj = self.root / "ws" / "P"; proj.mkdir()
        with mock.patch.object(vscode_tools, "require_windows"), \
             mock.patch.object(vscode_tools, "find_vscode", return_value="C:/code.cmd"), \
             mock.patch.object(vscode_tools.subprocess, "Popen") as popen:
            vscode_tools.open_in_vscode(str(proj))
        self.assertEqual(popen.call_args[0][0], ["C:/code.cmd", str(proj)])

    def test_open_missing_folder_refused(self):
        with self.assertRaises(ToolError):
            vscode_tools.open_in_vscode(str(self.root / "ws" / "nope"))

    def test_find_project(self):
        (self.root / "ws" / "Retail_Sales_Explorer").mkdir()
        hits = vscode_tools.find_project_folders("retail sales", [self.root / "ws"])
        self.assertEqual([h.name for h in hits], ["Retail_Sales_Explorer"])


if __name__ == "__main__":
    unittest.main()
