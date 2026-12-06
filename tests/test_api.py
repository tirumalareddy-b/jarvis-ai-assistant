import unittest
from unittest import mock

try:
    from fastapi.testclient import TestClient
    from api import server
    HAVE_API = True
except ImportError:                                           # fastapi/httpx not installed
    HAVE_API = False

from tests.fakes import FakeService


class FakeCloud:
    enabled = True
    session_id = "abc123"
    source = "api"

    def __init__(self):
        self.chats, self.rows, self.cmds = [], [], []

    def log_chat(self, user, reply):
        self.chats.append((user, reply))

    def history(self, limit=20):
        return self.rows[:limit]

    def commands(self, limit=20):
        return self.cmds[:limit]

    def ping(self):
        return True, "connected"


@unittest.skipUnless(HAVE_API, "pip install fastapi uvicorn httpx")
class ApiTests(unittest.TestCase):
    def setUp(self):
        server.state.service = FakeService(["Hello from the AI."])
        server.state.brain = None
        server.state.cloud = FakeCloud()
        self.client = TestClient(server.app)

    def test_health(self):
        data = self.client.get("/health").json()
        self.assertEqual(data["status"], "ok")
        self.assertTrue(data["supabase"]["reachable"])

    def test_chat_returns_reply_and_saves_to_supabase(self):
        res = self.client.post("/chat", json={"message": "hello"})
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["reply"], "Hello from the AI.")
        self.assertTrue(body["saved_to_supabase"])
        self.assertEqual(server.state.cloud.chats, [("hello", "Hello from the AI.")])

    def test_chat_remembers_earlier_messages(self):
        server.state.service = FakeService(["one", "two"])
        self.client.post("/chat", json={"message": "first"})
        self.client.post("/chat", json={"message": "second"})
        sent = server.state.service.calls[1]["messages"]
        self.assertIn("first", [m["content"] for m in sent])

    def test_chat_validation(self):
        self.assertEqual(self.client.post("/chat", json={}).status_code, 422)
        self.assertEqual(self.client.post("/chat", json={"message": ""}).status_code, 422)
        self.assertEqual(self.client.post("/chat", json={"message": "   "}).status_code, 422)
        self.assertEqual(self.client.post("/chat", json={"message": "x" * 2001}).status_code, 422)

    def test_chat_when_ollama_is_down(self):
        server.state.service = FakeService(error=True)
        res = self.client.post("/chat", json={"message": "hi"})
        self.assertEqual(res.status_code, 503)
        self.assertEqual(server.state.cloud.chats, [])          # nothing saved for a failed answer

    def test_history_from_supabase(self):
        server.state.cloud.rows = [{"id": 2, "role": "assistant", "content": "b"}, {"id": 1, "role": "user", "content": "a"}]
        data = self.client.get("/history?limit=1").json()
        self.assertEqual((data["source"], data["count"]), ("supabase", 1))
        self.assertEqual(self.client.get("/history?limit=0").status_code, 422)

    def test_history_falls_back_to_local_when_supabase_off(self):
        server.state.cloud.enabled = False
        data = self.client.get("/history").json()
        self.assertEqual(data["source"], "local")

    def test_commands(self):
        server.state.cloud.cmds = [{"id": 1, "tool": "open_app", "success": True}]
        self.assertEqual(self.client.get("/commands").json()["items"][0]["tool"], "open_app")
        server.state.cloud.enabled = False
        self.assertEqual(self.client.get("/commands").status_code, 503)

    def test_api_key_is_enforced_when_set(self):
        with mock.patch.object(server.settings, "API_KEY", "secret-123"):
            self.assertEqual(self.client.get("/history").status_code, 401)
            self.assertEqual(self.client.get("/history", headers={"X-API-Key": "nope"}).status_code, 401)
            self.assertEqual(self.client.get("/history", headers={"X-API-Key": "secret-123"}).status_code, 200)

    def tearDown(self):
        server.state.service = server.state.brain = server.state.cloud = None


if __name__ == "__main__":
    unittest.main()
