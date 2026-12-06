"""REST API for JARVIS.

  GET  /health    is the AI (Ollama) up? is Supabase reachable?
  POST /chat      send a message, get the AI's reply (the exchange is saved to Supabase)
  GET  /history   saved chat messages (from Supabase, or the local file if Supabase is off)
  GET  /commands  tool commands JARVIS ran (from Supabase)

Safety: /chat talks to the AI brain only. It cannot open apps, send mail or shut the PC down; those stay
in the desktop app where risky actions ask for permission. By default the API listens on 127.0.0.1, so only
this PC can call it. Set JARVIS_API_KEY in .env to also require an X-API-Key header.
"""
import secrets
import threading

from fastapi import Depends, FastAPI, HTTPException, Query, Security
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, Field

from config import settings
from core.ai_brain import AIBrain
from core.chat_store import ChatStore
from core.logger import get_logger
from services.ollama_service import OllamaError, OllamaService
from services.supabase_service import SupabaseError, SupabaseService, get_default

log = get_logger("jarvis.api")


class _State:
    """The API's shared objects. Tests replace them with fakes."""

    def __init__(self) -> None:
        self.lock = threading.Lock()      # one conversation at a time: the model and its memory are shared
        self.service = None               # OllamaService, built on first use
        self.brain: AIBrain | None = None
        self.cloud: SupabaseService | None = None

    def get_service(self):
        if self.service is None:
            self.service = OllamaService()
        return self.service

    def get_brain(self) -> AIBrain:
        if self.brain is None:
            self.brain = AIBrain(self.get_service())
        return self.brain

    def get_cloud(self) -> SupabaseService:
        if self.cloud is None:
            self.cloud = get_default()
            self.cloud.source = "api"
        return self.cloud


state = _State()

_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False, description="Only needed if JARVIS_API_KEY is set")


def require_key(provided: str | None = Security(_api_key_header)) -> None:
    wanted = settings.API_KEY
    if wanted and not (provided and secrets.compare_digest(provided, wanted)):
        raise HTTPException(status_code=401, detail="Missing or wrong X-API-Key header.")


app = FastAPI(
    title="JARVIS API",
    version="6.1",
    description="Backend for the JARVIS personal AI assistant: local LLM (Ollama) + Supabase storage.",
    dependencies=[Depends(require_key)],
)


class ChatIn(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000, examples=["Explain quicksort in two sentences."])


class ChatOut(BaseModel):
    reply: str
    model: str
    session_id: str
    saved_to_supabase: bool


@app.get("/health", summary="Is everything up?")
def health() -> dict:
    ollama_ok, model_ok = False, False
    try:
        service = state.get_service()
        ollama_ok = service.is_running()
        model_ok = ollama_ok and service.has_model()
    except OllamaError:
        pass
    cloud = state.get_cloud()
    cloud_ok, cloud_msg = cloud.ping() if cloud.enabled else (False, "not configured")
    return {
        "status": "ok" if ollama_ok and model_ok else "degraded",
        "ollama": {"running": ollama_ok, "model": settings.OLLAMA_MODEL, "model_installed": model_ok},
        "supabase": {"enabled": cloud.enabled, "reachable": cloud_ok, "detail": cloud_msg},
    }


@app.post("/chat", response_model=ChatOut, summary="Talk to the AI")
def chat(body: ChatIn) -> ChatOut:
    text = body.message.strip()
    if not text:
        raise HTTPException(status_code=422, detail="message must not be empty.")
    cloud = state.get_cloud()
    with state.lock:
        try:
            reply = state.get_brain().chat(text)
        except OllamaError as exc:
            log.error("API chat failed: %s", exc)
            raise HTTPException(status_code=503, detail=f"The AI brain is not reachable: {exc}") from exc
    cloud.log_chat(text, reply)
    return ChatOut(reply=reply, model=settings.OLLAMA_MODEL, session_id=cloud.session_id,
                   saved_to_supabase=cloud.enabled)


@app.get("/history", summary="Saved chat messages, newest first")
def history(limit: int = Query(20, ge=1, le=200)) -> dict:
    cloud = state.get_cloud()
    if cloud.enabled:
        try:
            items = cloud.history(limit)
            return {"source": "supabase", "count": len(items), "items": items}
        except SupabaseError as exc:
            log.warning("History from Supabase failed, using the local file: %s", exc)
    rows = ChatStore(settings.CHAT_FILE).recent(limit)[::-1]
    items = [{"created_at": r.get("t"), "user": r.get("user"), "reply": r.get("reply")} for r in rows]
    return {"source": "local", "count": len(items), "items": items}


@app.get("/commands", summary="Tool commands JARVIS ran, newest first")
def commands(limit: int = Query(20, ge=1, le=200)) -> dict:
    cloud = state.get_cloud()
    if not cloud.enabled:
        raise HTTPException(status_code=503, detail="Supabase is not configured. Fill SUPABASE_URL and SUPABASE_KEY in .env.")
    try:
        items = cloud.commands(limit)
    except SupabaseError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"source": "supabase", "count": len(items), "items": items}


def run() -> None:
    import uvicorn
    print(f"JARVIS API: http://{settings.API_HOST}:{settings.API_PORT}/docs   (Ctrl+C to stop)")
    uvicorn.run(app, host=settings.API_HOST, port=settings.API_PORT, log_level="info")
