"""Stage A - ElevenLabs voice. ElevenLabs' servers are replaced by a recorder, so these tests prove
JARVIS's own logic: which voice/model is requested, caching, error handling, fallback, secrecy of the key.
They do NOT prove that your account produces audio: run `python voice_check.py elevenlabs` for that."""
import json
import logging
import tempfile
import threading
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from config import settings
from core import logger as jlog
from core import voice_commands as vc
from services import elevenlabs_service as el
from services import voice_prefs as vp
from services import voice_service as v
from tests.test_voice_languages import TELUGU, ENGLISH, FakeEdge, SpeakerCase

KEY = "sk_test_0123456789abcdefABCDEF"
MP3 = b"ID3" + b"\x00" * 2000                       # looks like an mp3 to the checker


class Resp:
    def __init__(self, data: bytes):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self.data


def http_error(code: int, body: dict | None = None):
    return urllib.error.HTTPError("https://api.elevenlabs.io", code, "err", {}, __import__("io").BytesIO(
        json.dumps(body or {}).encode()))


class FakeHttp:
    """Replaces urlopen. Each queued item is bytes (success) or an exception to raise."""

    def __init__(self, *queue):
        self.queue = list(queue)
        self.requests = []

    def __call__(self, req, timeout=None):
        self.requests.append(req)
        item = self.queue.pop(0) if len(self.queue) > 1 else self.queue[0]
        if isinstance(item, BaseException):
            raise item
        return Resp(item)

    @property
    def bodies(self):
        return [json.loads(r.data) for r in self.requests if r.data]


class ElevenCase(unittest.TestCase):
    """Settings for a fully configured account (English + Telugu voice), a private cache, no real network."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        vids = {k: "" for k in settings.ELEVENLABS_VOICE_IDS}
        vids.update(english="ENGLISH_VOICE_ID", telugu="TELUGU_VOICE_ID")
        for name, value in (("ELEVENLABS_API_KEY", KEY), ("ELEVENLABS_VOICE_ID", ""),
                            ("ELEVENLABS_VOICE_IDS", vids), ("TTS_CACHE_DIR", self.tmp / "cache"),
                            ("ELEVENLABS_CACHE", True), ("ELEVENLABS_CACHE_MB", 100),
                            ("ELEVENLABS_STABILITY", 0.5), ("ELEVENLABS_SIMILARITY", 0.75),
                            ("ELEVENLABS_STYLE", 0.0), ("ELEVENLABS_SPEED", 1.0)):
            p = mock.patch.object(settings, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.http = FakeHttp(MP3)
        p = mock.patch.object(el, "_urlopen", self.http)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(el, "time", mock.Mock(sleep=lambda seconds: None))   # no real waiting between retries
        p.start()
        self.addCleanup(p.stop)

    def out(self, name="a.mp3"):
        return str(self.tmp / name)


class ConfigurationTests(ElevenCase):
    def test_language_voice_beats_the_default_voice(self):
        with mock.patch.object(settings, "ELEVENLABS_VOICE_ID", "DEFAULT_ID"):
            self.assertEqual(el.voice_id_for("telugu"), "TELUGU_VOICE_ID")
            self.assertEqual(el.voice_id_for("tamil"), "DEFAULT_ID")        # no Tamil voice: the default one

    def test_not_configured_without_key_or_voice(self):
        with mock.patch.object(settings, "ELEVENLABS_API_KEY", ""):
            self.assertFalse(el.configured("english"))
            self.assertFalse(el.any_configured())
        self.assertFalse(el.configured("tamil"))                              # key but no voice for Tamil
        self.assertTrue(el.configured("english"))

    def test_telugu_defaults_to_the_v3_model_and_hindi_to_multilingual_v2(self):
        self.assertEqual(settings.ELEVENLABS_MODELS["telugu"], "eleven_v3")
        self.assertEqual(settings.ELEVENLABS_MODELS["tamil"], "eleven_multilingual_v2")
        self.assertEqual(settings.ELEVENLABS_MODELS["english"], "eleven_multilingual_v2")

    def test_voice_settings_follow_your_sample_values_and_speed_commands(self):
        vs = el.voice_settings("eleven_multilingual_v2")
        self.assertEqual((vs["stability"], vs["similarity_boost"], vs["speed"]), (0.5, 0.75, 1.0))
        faster = el.voice_settings("eleven_multilingual_v2", vp.Prefs(rate=15))
        self.assertEqual(faster["speed"], 1.15)
        self.assertEqual(el.voice_settings("eleven_multilingual_v2", vp.Prefs(rate=50))["speed"], 1.2)   # API limit

    def test_v3_only_gets_the_settings_it_accepts(self):
        self.assertEqual(el.voice_settings("eleven_v3", vp.Prefs(el_stability=0.62)), {"stability": 0.5})
        self.assertEqual(el.voice_settings("eleven_v3", vp.Prefs(el_stability=0.9)), {"stability": 1.0})


class RequestTests(ElevenCase):
    def test_the_request_has_the_voice_model_text_and_key_header(self):
        how = el.synthesize("Hello Boss.", "english", self.out())
        self.assertEqual(how, "api")
        req = self.http.requests[0]
        self.assertIn("/text-to-speech/ENGLISH_VOICE_ID?output_format=mp3_44100_128", req.full_url)
        self.assertEqual(req.get_header("Xi-api-key"), KEY)
        body = self.http.bodies[0]
        self.assertEqual((body["text"], body["model_id"]), ("Hello Boss.", "eleven_multilingual_v2"))
        self.assertEqual(Path(self.out()).read_bytes(), MP3)

    def test_telugu_uses_the_telugu_voice_and_the_v3_model(self):
        el.synthesize(TELUGU, "telugu", self.out())
        self.assertIn("TELUGU_VOICE_ID", self.http.requests[0].full_url)
        self.assertEqual(self.http.bodies[0]["model_id"], "eleven_v3")
        self.assertEqual(self.http.bodies[0]["text"], TELUGU)             # Telugu letters arrive intact

    def test_unconfigured_language_raises_a_config_error(self):
        with self.assertRaises(el.ElevenLabsError) as ctx:
            el.synthesize("Vanakkam", "tamil", self.out())
        self.assertEqual(ctx.exception.kind, "config")
        self.assertEqual(self.http.requests, [])


class CacheTests(ElevenCase):
    def test_a_repeated_phrase_is_served_from_the_cache_without_a_new_request(self):
        self.assertEqual(el.synthesize("Good morning, Boss.", "english", self.out("1.mp3")), "api")
        self.assertEqual(el.synthesize("Good morning, Boss.", "english", self.out("2.mp3")), "cache")
        self.assertEqual(len(self.http.requests), 1)
        self.assertEqual(Path(self.out("2.mp3")).read_bytes(), MP3)

    def test_changing_voice_settings_does_not_reuse_old_audio(self):
        el.synthesize("Good morning, Boss.", "english", self.out("1.mp3"))
        el.synthesize("Good morning, Boss.", "english", self.out("2.mp3"), vp.Prefs(rate=15))
        self.assertEqual(len(self.http.requests), 2)

    def test_private_looking_or_long_text_is_never_cached(self):
        for text in ("Mail rahul@gmail.com", "Your code is 123456", "the password is blue", "x " * 200):
            self.assertFalse(el.cacheable(text), text)
        self.assertTrue(el.cacheable("Opening Chrome."))

    def test_cache_can_be_switched_off_and_is_size_limited(self):
        with mock.patch.object(settings, "ELEVENLABS_CACHE", False):
            el.synthesize("Hi there.", "english", self.out())
            self.assertEqual(el.cache_stats()[0], 0)
        with mock.patch.object(settings, "ELEVENLABS_CACHE_MB", 0):
            el.synthesize("Hello again.", "english", self.out())
            self.assertEqual(el.cache_stats()[0], 0)                      # pruned straight away (limit 0 MB)


class ErrorTests(ElevenCase):
    def fail_with(self, *queue):
        self.http.queue = list(queue)
        with self.assertRaises(el.ElevenLabsError) as ctx:
            el.synthesize("Hello.", "english", self.out())
        return ctx.exception

    def test_wrong_key(self):
        exc = self.fail_with(http_error(401, {"detail": {"status": "invalid_api_key", "message": "bad key"}}))
        self.assertEqual(exc.kind, "auth")
        self.assertIn("ELEVENLABS_API_KEY", exc.user_message)
        self.assertTrue(exc.permanent)

    def test_quota_used_up(self):
        self.assertEqual(self.fail_with(http_error(401, {"detail": {"status": "quota_exceeded"}})).kind, "quota")
        self.assertEqual(self.fail_with(http_error(402)).kind, "quota")

    def test_unknown_voice_id_and_bad_settings(self):
        self.assertEqual(self.fail_with(http_error(404)).kind, "voice")
        self.assertEqual(self.fail_with(http_error(422, {"detail": {"message": "stability"}})).kind, "bad_request")

    def test_temporary_problems_are_retried_once(self):
        self.http.queue = [http_error(429), MP3]
        self.assertEqual(el.synthesize("Retry me.", "english", self.out()), "api")
        self.assertEqual(len(self.http.requests), 2)
        self.http.requests.clear()
        exc = self.fail_with(http_error(500), http_error(503))
        self.assertEqual((exc.kind, len(self.http.requests)), ("server", 2))

    def test_permanent_problems_are_not_retried(self):
        self.fail_with(http_error(401))
        self.assertEqual(len(self.http.requests), 1)

    def test_timeout_and_no_internet(self):
        self.assertEqual(self.fail_with(TimeoutError("timed out")).kind, "timeout")
        self.assertEqual(self.fail_with(urllib.error.URLError("no route")).kind, "network")
        self.assertEqual(self.fail_with(urllib.error.URLError(TimeoutError("timed out"))).kind, "timeout")

    def test_an_answer_that_is_not_audio_is_rejected(self):
        self.assertEqual(self.fail_with(b"<html>oops</html>" * 100).kind, "audio")


class SecrecyTests(ElevenCase):
    def test_the_key_never_appears_in_an_error_message_even_if_the_service_echoes_it(self):
        self.http.queue = [http_error(401, {"detail": {"status": "invalid_api_key", "message": f"bad key {KEY}"}})]
        with self.assertRaises(el.ElevenLabsError) as ctx:
            el.synthesize("Hello.", "english", self.out())
        self.assertNotIn(KEY, ctx.exception.user_message)
        self.assertNotIn(KEY, str(ctx.exception))

    def test_the_log_filter_removes_keys_and_passwords(self):
        record = logging.LogRecord("x", logging.ERROR, "f", 1, "request failed with %s", (KEY,), None)
        self.assertTrue(jlog._RedactFilter().filter(record))
        self.assertNotIn(KEY, record.getMessage())
        self.assertNotIn("sk_abcdefghijklmnop1234", jlog.redact("token sk_abcdefghijklmnop1234 here"))
        with mock.patch.object(settings, "SMTP_APP_PASSWORD", "abcdefghijklmnop"):
            self.assertNotIn("abcdefghijklmnop", jlog.redact("password abcdefghijklmnop"))

    def test_the_status_text_hides_the_key_and_shows_only_the_start_of_voice_ids(self):
        text = el.status_text(vp.Prefs())
        self.assertNotIn(KEY, text)
        self.assertIn("set (hidden)", text)
        self.assertNotIn("TELUGU_VOICE_ID", text)
        self.assertIn("TELU…", text)


class SpeakerWithElevenLabsTests(ElevenCase, SpeakerCase):
    def setUp(self):
        ElevenCase.setUp(self)
        SpeakerCase.setUp(self)
        self.addCleanup(self.speaker.close)

    def say(self, text, edge=None):
        edge = edge or FakeEdge()
        self.speak_with(edge, text)
        return edge

    def test_elevenlabs_reads_english_and_telugu_with_their_own_voices(self):
        edge = self.say(f"{ENGLISH} {TELUGU}")
        urls = [r.full_url for r in self.http.requests]
        self.assertTrue(any("ENGLISH_VOICE_ID" in u for u in urls))
        self.assertTrue(any("TELUGU_VOICE_ID" in u for u in urls))
        self.assertEqual(edge.asked, [])                                   # Microsoft was not needed
        self.assertEqual(len(self.played), 2)
        self.assertTrue(all("ElevenLabs" in line for line in self.speaker.last_report), self.speaker.last_report)
        self.assertEqual(self.problems, [])

    def test_when_elevenlabs_fails_the_microsoft_voice_takes_over_and_the_reason_is_shown_once(self):
        self.http.queue = [http_error(401, {"detail": {"status": "invalid_api_key"}})]
        edge = self.say(ENGLISH)
        self.assertEqual(edge.voices_asked, ["en-US-JennyNeural"])
        self.assertEqual(len(self.played), 1)                              # the answer was still spoken
        self.assertEqual(len(self.problems), 1)
        self.assertIn("ElevenLabs voice problem", self.problems[0])
        self.assertIn("ELEVENLABS_API_KEY", self.problems[0])
        self.assertNotIn(KEY, self.problems[0])
        before = len(self.http.requests)
        self.say(ENGLISH, edge)                                            # blocked for a while: no new attempt
        self.assertEqual(len(self.http.requests), before)
        self.assertEqual(len(self.problems), 1)                            # and not reported again

    def test_no_internet_falls_back_to_microsoft_too(self):
        self.http.queue = [urllib.error.URLError("down")]
        edge = self.say(ENGLISH)
        self.assertEqual(len(edge.asked), 1)
        self.assertIn("could not be reached", self.problems[0])

    def test_the_voice_engine_can_be_switched_without_restarting(self):
        vp.get().engine = "edge"
        edge = self.say(ENGLISH)
        self.assertEqual(self.http.requests, [])
        self.assertEqual(len(edge.asked), 1)
        vp.get().engine = "auto"
        self.say(ENGLISH)
        self.assertEqual(len(self.http.requests), 1)

    def test_selected_but_not_set_up_is_reported_and_microsoft_is_used(self):
        vp.get().engine = "elevenlabs"
        with mock.patch.object(settings, "ELEVENLABS_API_KEY", ""):
            edge = self.say(ENGLISH)
        self.assertEqual(len(edge.asked), 1)
        self.assertIn("not set up", self.problems[0])

    def test_a_new_utterance_stops_the_old_one_so_audio_never_overlaps(self):
        events, lock = [], threading.Lock()

        def slow_play(path, keep_going):
            with lock:
                events.append("start")
            while keep_going():
                time.sleep(0.005)
            with lock:
                events.append("end")

        with mock.patch.object(v._Mci, "play", side_effect=slow_play), \
                mock.patch.dict(__import__("sys").modules, {"edge_tts": FakeEdge().module}):
            self.speaker.speak("First sentence.")
            for _ in range(200):
                if events:
                    break
                time.sleep(0.01)
            self.speaker.speak("Second sentence.")
            for _ in range(200):
                if events.count("start") == 2:
                    break
                time.sleep(0.01)
            self.speaker.stop()
            for _ in range(200):
                if events.count("end") == 2:
                    break
                time.sleep(0.01)
        self.assertEqual(events, ["start", "end", "start", "end"])       # never start, start


class VoiceCommandTests(ElevenCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(vp, "PATH", self.tmp / "prefs.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        vp.reset_for_tests(vp.Prefs())
        self.addCleanup(vp.reset_for_tests, None)

    def test_switch_engines_by_voice_command(self):
        self.assertIn("ElevenLabs voice selected", vc.handle("use elevenlabs voice"))
        self.assertEqual(vp.get().engine, "elevenlabs")
        self.assertEqual(vc.handle("switch to the microsoft voice"), "Microsoft voice selected.")
        self.assertEqual(vp.get().engine, "edge")
        self.assertIn("Automatic", vc.handle("use automatic voice engine"))
        self.assertEqual(vp.get().engine, "auto")

    def test_selecting_elevenlabs_without_setup_says_what_is_missing(self):
        with mock.patch.object(settings, "ELEVENLABS_API_KEY", ""):
            self.assertIn("not set up", vc.handle("use elevenlabs"))

    def test_expressiveness_and_stability_can_be_changed_live(self):
        self.assertIn("0.15", vc.handle("make your voice more expressive"))
        self.assertIn("0.30", vc.handle("be more expressive"))
        self.assertIn("0.15", vc.handle("less expressive"))
        self.assertIn("0.65", vc.handle("make the voice more stable"))
        self.assertEqual(vp.get().el_stability, 0.65)

    def test_status_and_connection_check_report_real_results(self):
        self.assertIn("set (hidden)", vc.handle("check voice engine"))
        self.http.queue = [json.dumps({"name": "Janaki - Soft, Natural & Romantic"}).encode()]
        reply = vc.handle("test elevenlabs")
        self.assertTrue(reply.startswith("OK:"), reply)
        self.assertIn("Janaki", reply)
        self.http.queue = [http_error(401)]
        self.assertTrue(vc.handle("check elevenlabs").startswith("PROBLEM:"))

    def test_clear_voice_cache(self):
        el.synthesize("Hello there.", "english", self.out())
        self.assertIn("Deleted 1", vc.handle("clear voice cache"))

    def test_old_saved_preferences_without_the_new_fields_still_load(self):
        (self.tmp / "prefs.json").write_text(json.dumps({"language": "telugu", "rate": 5}), encoding="utf-8")
        vp.reset_for_tests(None)
        prefs = vp.get()
        self.assertEqual((prefs.language, prefs.engine, prefs.el_stability), ("telugu", "auto", None))


if __name__ == "__main__":
    unittest.main()
