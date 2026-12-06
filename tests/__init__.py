"""Test isolation: the tests must never touch your real chat history or voice settings
(before this, running the tests left JARVIS speaking Telugu)."""
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("JARVIS_PERSIST_CHAT", "0")
os.environ.setdefault("JARVIS_SUPABASE", "0")        # tests never write to your real Supabase
os.environ.setdefault("JARVIS_API_KEY", "")

from services import voice_prefs  # noqa: E402

from services import translate_service  # noqa: E402

translate_service.FALLBACKS_ENABLED = False      # tests never call the real translators
voice_prefs.PATH = Path(tempfile.mkdtemp(prefix="jarvis_test_")) / "voice_prefs.json"

_original_run = unittest.TestCase.run


def _run_with_clean_voice_prefs(self, result=None):
    voice_prefs.reset_for_tests(voice_prefs.Prefs())      # every test starts with default English
    return _original_run(self, result)


unittest.TestCase.run = _run_with_clean_voice_prefs
