"""Static checks on the interface source. PyQt6 cannot run in every environment, so these catch
mistyped attribute names and missing widgets by reading the code."""
import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Names that come from Qt itself (the base classes), not from our code.
QT_NAMES = {"close", "isFullScreen", "setCentralWidget", "setMinimumSize", "setWindowTitle",
            "showFullScreen", "showNormal", "height", "width", "update", "setFixedHeight"}


def parse(path: str):
    return ast.parse((ROOT / path).read_text(encoding="utf-8"))


def find_class(tree, name):
    return next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == name)


def undefined_self_attributes(path: str, cls: str) -> set[str]:
    node = find_class(parse(path), cls)
    defined, used = set(), set()
    for item in node.body:
        if isinstance(item, ast.FunctionDef):
            defined.add(item.name)
        elif isinstance(item, ast.Assign):
            defined.update(t.id for t in item.targets if isinstance(t, ast.Name))
    for n in ast.walk(node):
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "self":
            (defined if isinstance(n.ctx, ast.Store) else used).add(n.attr)
    return used - defined - QT_NAMES


def stored_attributes(path: str, cls: str) -> set[str]:
    node = find_class(parse(path), cls)
    return {n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute)
            and isinstance(n.value, ast.Name) and n.value.id == "self" and isinstance(n.ctx, ast.Store)}


class WiringTests(unittest.TestCase):
    def test_no_undefined_attributes_in_ui_classes(self):
        for path, cls in (("interfaces/desktop_ui.py", "MainWindow"),
                          ("interfaces/desktop_ui.py", "VoiceWorker"),
                          ("interfaces/desktop_ui.py", "AssistantWorker"),
                          ("interfaces/dashboard.py", "Dashboard"),
                          ("interfaces/reactor_widget.py", "ReactorWidget"),
                          ("interfaces/waveform_widget.py", "WaveformWidget"),
                          ("interfaces/system_panel.py", "StatusRow")):
            self.assertEqual(undefined_self_attributes(path, cls), set(), f"{cls} uses unknown names")

    def test_main_window_only_uses_dashboard_parts_that_exist(self):
        dash = stored_attributes("interfaces/dashboard.py", "Dashboard") | {
            "set_accent", "set_system_status", "set_clock"}
        source = parse("interfaces/desktop_ui.py")
        used = set()
        for n in ast.walk(source):
            if isinstance(n, ast.Attribute):
                if isinstance(n.value, ast.Name) and n.value.id == "d":
                    used.add(n.attr)
                if (isinstance(n.value, ast.Attribute) and n.value.attr == "dash"
                        and isinstance(n.value.value, ast.Name) and n.value.value.id == "self"):
                    used.add(n.attr)
        self.assertTrue(used, "no dashboard usage found")
        self.assertEqual(used - dash, set())

    def test_status_rows_used_by_the_window_exist(self):
        names = ast.literal_eval(next(
            n.value for n in parse("interfaces/dashboard.py").body
            if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "ROW_NAMES"))
        text = (ROOT / "interfaces/desktop_ui.py").read_text(encoding="utf-8")
        for key in names:
            self.assertIn(f'rows["{key}"]', text, key)

    def test_every_button_is_connected_to_a_method(self):
        text = (ROOT / "interfaces/desktop_ui.py").read_text(encoding="utf-8")
        for button, handler in (("send_btn.clicked", "on_send"), ("mic_btn.clicked", "on_mic"),
                                ("hands_btn.toggled", "on_hands_free"),
                                ("stop_btn.clicked", "stop_speaking")):
            self.assertIn(button, text)
            self.assertIn(f"def {handler}", text)
        self.assertIn("speak_btn.toggled", text)
        self.assertIn("returnPressed.connect(self.on_send)", text)

    def test_signals_are_connected_to_existing_slots(self):
        node = find_class(parse("interfaces/desktop_ui.py"), "MainWindow")
        methods = {n.name for n in node.body if isinstance(n, ast.FunctionDef)}
        text = (ROOT / "interfaces/desktop_ui.py").read_text(encoding="utf-8")
        import re
        for slot in re.findall(r"\.connect\(self\.(on_\w+|toggle_\w+|stop_\w+|animate_\w+|refresh_\w+|update_\w+|check_\w+)\)", text):
            self.assertIn(slot, methods, slot)


if __name__ == "__main__":
    unittest.main()
