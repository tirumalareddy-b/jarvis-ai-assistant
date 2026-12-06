import tempfile
import unittest
from pathlib import Path

from services import supabase_service
from services.supabase_service import SupabaseError, SupabaseService
from tests.fake_supabase import FakeSupabase


def make(fake, **kw):
    pending = Path(tempfile.mkdtemp(prefix="jarvis_sb_")) / "pending.jsonl"
    return SupabaseService(url=fake.url, key=fake.key, enabled=True, timeout=3, pending_path=pending, **kw)


class SupabaseServiceTests(unittest.TestCase):
    def test_not_configured_does_nothing(self):
        svc = SupabaseService(url="", key="", enabled=True)
        self.assertFalse(svc.enabled)
        svc.log_chat("hi", "hello")                      # must not raise or start threads
        svc.log_command("open_app", {"name": "x"}, True, "ok")
        self.assertEqual(svc.ping()[0], False)
        self.assertIsNone(svc._queue)

    def test_chat_is_saved_as_two_rows_in_order(self):
        with FakeSupabase() as fake:
            svc = make(fake)
            svc.log_chat("what is a stack", "A stack is LIFO.")
            self.assertTrue(svc.flush())
            rows = fake.tables["chat_history"]
            self.assertEqual([r["role"] for r in rows], ["user", "assistant"])
            self.assertEqual(rows[0]["content"], "what is a stack")
            self.assertEqual(rows[0]["session_id"], svc.session_id)
            self.assertEqual(rows[0]["source"], "desktop")
            self.assertIn("created_at", rows[0])

    def test_command_is_saved(self):
        with FakeSupabase() as fake:
            svc = make(fake)
            svc.log_command("open_app", {"name": "spotify"}, True, "Opened spotify")
            svc.flush()
            row = fake.tables["command_log"][0]
            self.assertEqual((row["tool"], row["args"], row["success"]), ("open_app", {"name": "spotify"}, True))

    def test_new_style_key_goes_only_in_apikey_header(self):
        with FakeSupabase() as fake:
            svc = make(fake)
            svc.log_message("user", "x")
            svc.flush()
            headers = fake.requests[0][2]
            self.assertEqual(headers.get("apikey"), fake.key)
            self.assertNotIn("authorization", headers)   # sb_secret_ keys are not JWTs

    def test_old_style_jwt_key_also_sent_as_bearer(self):
        with FakeSupabase(key="eyJhbGciOi.fake.jwt") as fake:
            svc = make(fake)
            svc.log_message("user", "x")
            svc.flush()
            self.assertEqual(fake.requests[0][2].get("authorization"), "Bearer eyJhbGciOi.fake.jwt")

    def test_secrets_are_removed_before_upload(self):
        with FakeSupabase() as fake:
            svc = make(fake)
            svc.log_message("user", "my key is sb_secret_abcdefghijklmnop ok")
            svc.flush()
            self.assertNotIn("sb_secret_abcdefghijklmnop", fake.tables["chat_history"][0]["content"])

    def test_history_reads_newest_first(self):
        with FakeSupabase() as fake:
            svc = make(fake)
            for i in range(3):
                svc.log_message("user", f"m{i}")
            svc.flush()
            self.assertEqual([r["content"] for r in svc.history(2)], ["m2", "m1"])

    def test_wrong_key_gives_clear_message(self):
        with FakeSupabase() as fake:
            svc = SupabaseService(url=fake.url, key="sb_secret_wrong", enabled=True, timeout=3,
                                  pending_path=Path(tempfile.mkdtemp()) / "p.jsonl")
            with self.assertRaises(SupabaseError) as ctx:
                svc.history()
            self.assertIn("SECRET key", str(ctx.exception))
            ok, detail = svc.ping()
            self.assertFalse(ok)

    def test_missing_table_tells_you_to_run_schema(self):
        with FakeSupabase(tables=("chat_history",)) as fake:
            svc = make(fake)
            ok, detail = svc.ping()
            self.assertFalse(ok)
            self.assertIn("schema.sql", detail)

    def test_ping_ok(self):
        with FakeSupabase() as fake:
            self.assertEqual(make(fake).ping(), (True, "connected"))

    def test_offline_rows_wait_then_are_sent_later(self):
        with FakeSupabase() as fake:
            svc = make(fake)
            fake.fail = True
            svc.log_chat("one", "reply one")
            svc.flush()
            self.assertEqual(fake.tables["chat_history"], [])
            self.assertEqual(svc.pending_count(), 1)
            self.assertFalse(svc.online)
            fake.fail = False
            svc._retry_at = 0                               # skip the 30 s wait
            svc.log_chat("two", "reply two")
            svc.flush()
            self.assertEqual([r["content"] for r in fake.tables["chat_history"]],
                             ["two", "reply two", "one", "reply one"])
            self.assertEqual(svc.pending_count(), 0)
            self.assertTrue(svc.online)

    def test_server_down_does_not_raise_or_block(self):
        svc = SupabaseService(url="http://127.0.0.1:9", key="sb_secret_x", enabled=True, timeout=1,
                              pending_path=Path(tempfile.mkdtemp()) / "p.jsonl", background=False)
        svc.log_chat("hi", "hello")                         # connection refused -> parked, no exception
        self.assertEqual(svc.pending_count(), 1)

    def test_default_is_off_in_tests(self):
        supabase_service._default = None
        self.assertFalse(supabase_service.get_default().enabled)


class AssistantCloudTests(unittest.TestCase):
    """The assistant copies chats and tool commands to the cloud object it is given."""

    def test_assistant_logs_chat_and_commands(self):
        import json
        from core.assistant import Assistant
        from tests.fakes import FakeService

        class Cloud:
            enabled = False
            def __init__(self): self.chats, self.cmds = [], []
            def log_chat(self, u, r): self.chats.append((u, r))
            def log_command(self, tool, args, ok, msg): self.cmds.append((tool, ok))

        cloud = Cloud()
        plan = json.dumps({"steps": [{"tool": "get_time", "args": {}}]})
        a = Assistant(service=FakeService([plan]), cloud=cloud)
        a.handle("what time is it")
        self.assertEqual(cloud.cmds, [("get_time", True)])
        self.assertEqual(cloud.chats[0][0], "what time is it")
        a.handle("history")                                   # built-in commands are not copied
        self.assertEqual(len(cloud.chats), 1)


if __name__ == "__main__":
    unittest.main()
