"""Central settings. Every other file imports values from here."""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DATA_DIR = BASE_DIR / "data"
LOGS_DIR = BASE_DIR / "logs"
WORKSPACE_DIR = DATA_DIR / "workspace"      # default place for files JARVIS creates
for _d in (DATA_DIR, LOGS_DIR, WORKSPACE_DIR):
    _d.mkdir(parents=True, exist_ok=True)

ASSISTANT_NAME = os.getenv("ASSISTANT_NAME", "JARVIS")
USER_NAME = os.getenv("USER_NAME", "Boss")
OLLAMA_HOST = os.getenv("JARVIS_OLLAMA_HOST", "http://127.0.0.1:11434")
OLLAMA_MODEL = os.getenv("JARVIS_OLLAMA_MODEL", "llama3.2:3b")
OLLAMA_TIMEOUT = int(os.getenv("JARVIS_OLLAMA_TIMEOUT", "180"))
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
CHROME_ACCOUNT = os.getenv("JARVIS_CHROME_ACCOUNT", "").strip()   # Google account email of your main Chrome profile

EXTRA_ROOTS = [
    Path(p.strip()).expanduser()
    for p in os.getenv("JARVIS_EXTRA_ROOTS", "").split(";")
    if p.strip()
]

MAX_PLAN_STEPS = 6        # a plan longer than this is rejected
PLANNER_RETRIES = 2       # extra attempts when the model returns bad JSON
MAX_HISTORY = 12          # chat messages remembered in a session

# ----- voice (Stage 4) -----
VOICE_REPLIES = os.getenv("JARVIS_VOICE_REPLIES", "1") == "1"      # speak answers aloud
WHISPER_MODEL = os.getenv("JARVIS_WHISPER_MODEL", "base.en")       # tiny.en / base.en / small.en
WHISPER_LANGUAGE = os.getenv("JARVIS_VOICE_LANGUAGE", "en").strip() or None
WHISPER_DIR = DATA_DIR / "models"                                  # speech model is cached here
WAKE_WORD = os.getenv("JARVIS_WAKE_WORD", "jarvis").strip().lower()
TTS_RATE = int(os.getenv("JARVIS_TTS_RATE", "0"))                  # -10 (slow) .. 10 (fast)
TTS_VOICE = os.getenv("JARVIS_TTS_VOICE", "").strip()              # offline Windows voice fallback, e.g. "Zira"
TTS_ENGINE = os.getenv("JARVIS_TTS_ENGINE", "edge").strip().lower()  # edge = neural voices, windows = offline only
MIC_DEVICE = os.getenv("JARVIS_MIC_DEVICE", "").strip()            # blank = Windows default mic

# ----- email sending (optional). Without these, JARVIS opens a ready Gmail draft instead -----
SMTP_USER = os.getenv("JARVIS_SMTP_USER", "").strip() or CHROME_ACCOUNT
SMTP_APP_PASSWORD = os.getenv("JARVIS_SMTP_APP_PASSWORD", "").replace(" ", "").strip()

# ----- saved conversation -----
PERSIST_CHAT = os.getenv("JARVIS_PERSIST_CHAT", "1") == "1"   # remember the chat after JARVIS is closed
CHAT_FILE = DATA_DIR / "chat_history.jsonl"

# ----- ElevenLabs voice (optional; Microsoft Edge voices stay as the fallback) -----
# The key lives ONLY in .env. It is never logged, shown in the HUD or saved anywhere else.
_EL_LANGS = ("english", "hindi", "telugu", "tamil", "kannada", "malayalam", "marathi", "bengali", "gujarati",
             "urdu", "spanish", "french", "german", "japanese", "arabic")
ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY", "").strip()
ELEVENLABS_VOICE_ID = os.getenv("ELEVENLABS_VOICE_ID", "").strip()          # used for every language without its own
ELEVENLABS_VOICE_IDS = {lang: os.getenv(f"ELEVENLABS_VOICE_ID_{lang.upper()}", "").strip() for lang in _EL_LANGS}
# eleven_multilingual_v2 covers English, Hindi, Tamil...; Telugu and the other Indian languages need eleven_v3.
_EL_MODEL_DEFAULT = os.getenv("ELEVENLABS_MODEL", "eleven_multilingual_v2").strip()
_EL_V3_LANGS = ("telugu", "kannada", "malayalam", "marathi", "bengali", "gujarati", "urdu")
ELEVENLABS_MODELS = {lang: os.getenv(f"ELEVENLABS_MODEL_{lang.upper()}",
                                     "eleven_v3" if lang in _EL_V3_LANGS else _EL_MODEL_DEFAULT).strip()
                     for lang in _EL_LANGS}
ELEVENLABS_STABILITY = float(os.getenv("ELEVENLABS_STABILITY", "0.5"))
ELEVENLABS_SIMILARITY = float(os.getenv("ELEVENLABS_SIMILARITY", "0.75"))
ELEVENLABS_STYLE = float(os.getenv("ELEVENLABS_STYLE", "0.0"))
ELEVENLABS_SPEED = float(os.getenv("ELEVENLABS_SPEED", "1.0"))
ELEVENLABS_SPEAKER_BOOST = os.getenv("ELEVENLABS_SPEAKER_BOOST", "1") == "1"
ELEVENLABS_OUTPUT_FORMAT = os.getenv("ELEVENLABS_OUTPUT_FORMAT", "mp3_44100_128").strip()
ELEVENLABS_TIMEOUT = float(os.getenv("ELEVENLABS_TIMEOUT", "15"))
ELEVENLABS_CACHE = os.getenv("ELEVENLABS_CACHE", "1") == "1"                 # reuse audio of short repeated phrases
ELEVENLABS_CACHE_MB = int(os.getenv("ELEVENLABS_CACHE_MB", "100"))
TTS_CACHE_DIR = DATA_DIR / "tts_cache"

# ----- speech recognition tuning -----
VOICE_VOCABULARY = os.getenv("JARVIS_VOICE_VOCABULARY", "1") == "1"        # tell Whisper your profile and app names
MIC_SENSITIVITY = float(os.getenv("JARVIS_MIC_SENSITIVITY", "1.0"))        # 0.5 (needs loud speech) .. 2.0 (very sensitive)
MIN_SPEECH_CONFIDENCE = float(os.getenv("JARVIS_MIN_SPEECH_CONFIDENCE", "-1.2"))   # Whisper avg log-probability floor

# ----- Supabase cloud backend (optional) -----
# Every chat message and tool command is ALSO copied to your Supabase database. If Supabase is not set up
# (or the internet is down) JARVIS keeps working exactly as before using the local files.
# SUPABASE_KEY is a SERVER key (secret): it lives only in .env, never in the repo, the logs or the HUD.
SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_KEY = os.getenv("SUPABASE_KEY", "").strip()
SUPABASE_SWITCH = os.getenv("JARVIS_SUPABASE", "1") != "0"                 # 0 = force off (the tests do this)
SUPABASE_ENABLED = SUPABASE_SWITCH and bool(SUPABASE_URL and SUPABASE_KEY)
SUPABASE_TIMEOUT = float(os.getenv("SUPABASE_TIMEOUT", "8"))
SUPABASE_PENDING_FILE = DATA_DIR / "supabase_pending.jsonl"               # rows waiting for the internet

# ----- REST API (FastAPI) -----
API_HOST = os.getenv("JARVIS_API_HOST", "127.0.0.1")                      # 127.0.0.1 = only this PC can call it
API_PORT = int(os.getenv("JARVIS_API_PORT", "8000"))
API_KEY = os.getenv("JARVIS_API_KEY", "").strip()                         # optional: callers must send X-API-Key
