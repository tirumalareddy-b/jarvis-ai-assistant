import json
import unittest

from core.assistant import Assistant
from tests.fakes import FakeService


def steps(*items):
    return json.dumps({"steps": list(items)})


class AssistantTests(unittest.TestCase):
    def test_help_status_tools_and_exit(self):
        a = Assistant(service=FakeService())
        self.assertIn("exit", a.handle("help"))
        self.assertIn("Tools:", a.handle("status"))
        self.assertIn("open_app", a.handle("tools"))
        self.assertEqual(a.handle("   "), "")
        a.handle("exit")
        self.assertFalse(a.running)

    def test_action_request_runs_tool(self):
        svc = FakeService([steps({"tool": "get_time", "args": {}})])
        reply = Assistant(service=svc).handle("what time is it")
        self.assertIn("[OK] get_time", reply)

    def test_question_goes_to_chat_brain(self):
        svc = FakeService([steps(), "A linked list is a chain of nodes."])
        a = Assistant(service=svc)
        self.assertEqual(a.handle("what is a linked list"), "A linked list is a chain of nodes.")
        self.assertEqual(len(a.brain.history), 2)

    def test_risky_action_cancelled_when_user_says_no(self):
        svc = FakeService([steps({"tool": "shutdown_pc", "args": {"minutes": 30}})])
        reply = Assistant(service=svc, confirm=lambda q: False).handle("shutdown in 30")
        self.assertIn("Cancelled", reply)

    def test_confirmation_text_shows_action_and_arguments(self):
        asked = []
        svc = FakeService([steps({"tool": "shutdown_pc", "args": {"minutes": 30}})])
        Assistant(service=svc, confirm=lambda q: asked.append(q) or False).handle("x")
        self.assertIn("shutdown_pc", asked[0])
        self.assertIn("30", asked[0])

    def test_ollama_down_gives_friendly_message(self):
        reply = Assistant(service=FakeService(error=True)).handle("hello")
        self.assertIn("can't reach my AI brain", reply)

    def test_clear_resets_memory(self):
        svc = FakeService([steps(), "hi"])
        a = Assistant(service=svc)
        a.handle("hello")
        a.handle("clear")
        self.assertEqual(a.brain.history, [])


if __name__ == "__main__":
    unittest.main()
