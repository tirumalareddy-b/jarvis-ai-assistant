"""Talks to the local Ollama server over HTTP using only the standard library."""
import json
import socket
import urllib.error
import urllib.request

from config import settings
from core.logger import get_logger

log = get_logger("jarvis.ollama")

# Ollama runs on this same PC, so never route it through a Windows/system proxy.
# (A proxy setting makes localhost calls fail with a misleading "cannot reach" error.)
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class OllamaError(Exception):
    """Raised for any problem talking to Ollama (server off, model missing...)."""


class OllamaService:
    def __init__(self, host: str | None = None, model: str | None = None,
                 timeout: int | None = None) -> None:
        self.host = (host or settings.OLLAMA_HOST).rstrip("/")
        self.model = model or settings.OLLAMA_MODEL
        self.timeout = timeout or settings.OLLAMA_TIMEOUT

    def _request(self, path: str, payload: dict | None = None, timeout: int | None = None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(
            self.host + path,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST" if data is not None else "GET",
        )
        try:
            with _OPENER.open(req, timeout=timeout or self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:       # must come before URLError
            detail = exc.read().decode("utf-8", errors="ignore")[:200]
            raise OllamaError(f"Ollama returned HTTP {exc.code}: {detail}") from exc
        except (TimeoutError, socket.timeout) as exc:
            raise OllamaError(
                "Ollama is running but took too long to answer (the model may still be loading). "
                "Try again in a moment, or raise JARVIS_OLLAMA_TIMEOUT in .env."
            ) from exc
        except (urllib.error.URLError, ConnectionError) as exc:
            reason = getattr(exc, "reason", exc)
            log.error("Ollama connection failed: %r", reason)
            raise OllamaError(
                f"Cannot reach Ollama at {self.host} ({reason}). "
                "Is the Ollama app / 'ollama serve' running?"
            ) from exc
        except json.JSONDecodeError as exc:
            raise OllamaError("Ollama sent a reply I could not read.") from exc

    def is_running(self) -> bool:
        try:
            self._request("/api/version", timeout=3)
            return True
        except OllamaError:
            return False

    def list_models(self) -> list[str]:
        data = self._request("/api/tags", timeout=5)
        return [m.get("name", "") for m in data.get("models", [])]

    def has_model(self) -> bool:
        names = self.list_models()
        return self.model in names or f"{self.model}:latest" in names

    def chat(self, messages: list[dict], json_mode: bool = False,
             temperature: float = 0.3) -> str:
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "keep_alive": "10m",
            "options": {"temperature": temperature, "num_ctx": 4096},
        }
        if json_mode:
            payload["format"] = "json"
        log.info("Ollama chat (json=%s, %d messages)", json_mode, len(messages))
        data = self._request("/api/chat", payload)
        try:
            return data["message"]["content"]
        except (KeyError, TypeError) as exc:
            raise OllamaError("Unexpected reply format from Ollama.") from exc
