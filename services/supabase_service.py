"""Supabase cloud backup for JARVIS (talks to Supabase's REST API with only the standard library).

What it does
  * every chat message  -> table  chat_history
  * every tool command  -> table  command_log
  * reads them back for the REST API (GET /history, GET /commands)

Rules it follows
  * Never slows or breaks JARVIS: writes happen on a background thread. If Supabase or the internet is down,
    rows wait in data/supabase_pending.jsonl and are sent later. The local chat_history.jsonl is untouched.
  * Secrets (API keys, passwords) are removed from the text before it leaves the PC.
  * Not configured (no SUPABASE_URL / SUPABASE_KEY in .env)? Every method quietly does nothing.
"""
import atexit
import json
import queue
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

from config import settings
from core.logger import get_logger, redact

log = get_logger("jarvis.supabase")

MAX_TEXT = 4000            # longest message copied to the cloud
RETRY_AFTER = 30.0         # seconds to wait before trying again after a failure
PENDING_BATCH = 25         # waiting rows sent per round


class SupabaseError(Exception):
    """Any problem talking to Supabase, with a message a person can act on."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class SupabaseService:
    def __init__(self, url: str | None = None, key: str | None = None, enabled: bool | None = None,
                 timeout: float | None = None, pending_path: Path | None = None,
                 source: str = "desktop", background: bool = True) -> None:
        self.url = (settings.SUPABASE_URL if url is None else url).strip().rstrip("/")
        self.key = (settings.SUPABASE_KEY if key is None else key).strip()
        if enabled is None:
            enabled = settings.SUPABASE_SWITCH
        self.enabled = bool(enabled and self.url and self.key)
        self.timeout = timeout or settings.SUPABASE_TIMEOUT
        self.pending_path = Path(pending_path or settings.SUPABASE_PENDING_FILE)
        self.source = source
        self.session_id = uuid.uuid4().hex[:12]        # one id per JARVIS run: groups its rows together
        self.online: bool | None = None                # None = not tried yet
        self.last_error = ""
        self._background = background
        self._queue: queue.Queue | None = None
        self._thread: threading.Thread | None = None
        self._file_lock = threading.Lock()
        self._retry_at = 0.0

    # ------------------------------------------------------------------ low level HTTP
    def _headers(self, prefer: str | None = None) -> dict:
        # New-style keys (sb_secret_...) are not JWTs and must only go in the apikey header.
        headers = {"apikey": self.key, "Content-Type": "application/json",
                   "Accept": "application/json", "User-Agent": "jarvis-assistant/6.1"}
        if self.key.startswith("eyJ"):                 # old-style service_role key (a JWT)
            headers["Authorization"] = f"Bearer {self.key}"
        if prefer:
            headers["Prefer"] = prefer
        return headers

    def _request(self, method: str, table: str, payload=None, params: dict | None = None):
        url = f"{self.url}/rest/v1/{table}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        prefer = "return=minimal" if method == "POST" else None
        req = urllib.request.Request(url, data=data, headers=self._headers(prefer), method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = resp.read().decode("utf-8")
                return json.loads(body) if body.strip() else None
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="ignore")[:300]
            raise SupabaseError(self._explain(exc.code, detail)) from exc
        except (TimeoutError, OSError) as exc:          # URLError is an OSError
            reason = getattr(exc, "reason", exc)
            raise SupabaseError(f"Cannot reach Supabase ({reason}). Check the internet and SUPABASE_URL.") from exc
        except json.JSONDecodeError as exc:
            raise SupabaseError("Supabase sent a reply I could not read.") from exc

    @staticmethod
    def _explain(code: int, detail: str) -> str:
        if code in (401, 403):
            return ("Supabase rejected the key (HTTP %d). Use the SECRET key from Project Settings > API Keys "
                    "in SUPABASE_KEY, not the publishable/anon one." % code)
        if code == 404 or "PGRST205" in detail or "does not exist" in detail:
            return ("Supabase table not found. Run database/schema.sql in the Supabase SQL Editor first. "
                    f"({detail[:120]})")
        return f"Supabase returned HTTP {code}: {detail[:200]}"

    def _insert(self, table: str, rows: list[dict]) -> None:
        self._request("POST", table, rows)

    def _select(self, table: str, limit: int) -> list[dict]:
        limit = max(1, min(int(limit), 200))
        params = {"select": "*", "order": "id.desc", "limit": str(limit)}
        return self._request("GET", table, params=params) or []

    # ------------------------------------------------------------------ public: writing
    def log_message(self, role: str, content: str) -> None:
        self._enqueue("chat_history", [self._message_row(role, content)])

    def log_chat(self, user_text: str, reply: str) -> None:
        """One request and its answer, saved together (the user row first)."""
        self._enqueue("chat_history", [self._message_row("user", user_text),
                                       self._message_row("assistant", reply)])

    def log_command(self, tool: str, args: dict | None, ok: bool, result: str) -> None:
        row = {"session_id": self.session_id, "tool": str(tool)[:100],
               "args": json.loads(redact(json.dumps(args or {}, ensure_ascii=False, default=str))),
               "success": bool(ok), "result": redact(str(result))[:MAX_TEXT], "created_at": _now()}
        self._enqueue("command_log", [row])

    def _message_row(self, role: str, content: str) -> dict:
        return {"session_id": self.session_id, "source": self.source, "role": role,
                "content": redact(str(content))[:MAX_TEXT], "created_at": _now()}

    # ------------------------------------------------------------------ public: reading
    def history(self, limit: int = 20) -> list[dict]:
        return self._select("chat_history", limit)

    def commands(self, limit: int = 20) -> list[dict]:
        return self._select("command_log", limit)

    def ping(self) -> tuple[bool, str]:
        """Is Supabase reachable and are both tables there? Used by `status` and GET /health."""
        if not self.enabled:
            return False, "not configured (SUPABASE_URL / SUPABASE_KEY are empty in .env)"
        try:
            for table in ("chat_history", "command_log"):
                self._request("GET", table, params={"select": "id", "limit": "1"})
        except SupabaseError as exc:
            self.last_error = str(exc)
            return False, str(exc)
        self.online = True
        return True, "connected"

    # ------------------------------------------------------------------ sending, offline queue
    def _enqueue(self, table: str, rows: list[dict]) -> None:
        if not self.enabled:
            return
        if not self._background:
            self._send(table, rows)
            return
        if self._queue is None:
            self._queue = queue.Queue()
            self._thread = threading.Thread(target=self._worker, daemon=True, name="jarvis-supabase")
            self._thread.start()
        self._queue.put((table, rows))

    def _worker(self) -> None:
        while True:
            table, rows = self._queue.get()
            try:
                self._send(table, rows)
            except Exception as exc:                    # the worker must never die
                log.error("Supabase worker error: %s", exc)
            finally:
                self._queue.task_done()

    def _send(self, table: str, rows: list[dict]) -> None:
        if time.monotonic() < self._retry_at:           # recently failed: do not hammer a dead connection
            self._park(table, rows)
            return
        try:
            self._insert(table, rows)
        except SupabaseError as exc:
            self._fail(exc)
            self._park(table, rows)
            return
        if self.online is not True:
            log.info("Supabase connected.")
        self.online, self.last_error = True, ""
        self._drain_pending()

    def _fail(self, exc: SupabaseError) -> None:
        self.online = False
        self._retry_at = time.monotonic() + RETRY_AFTER
        if str(exc) != self.last_error:                 # log each new problem once, not every message
            log.warning("Supabase unavailable, saving rows locally for later: %s", exc)
        self.last_error = str(exc)

    def _park(self, table: str, rows: list[dict]) -> None:
        with self._file_lock:
            try:
                self.pending_path.parent.mkdir(parents=True, exist_ok=True)
                with self.pending_path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps({"table": table, "rows": rows}, ensure_ascii=False) + "\n")
            except OSError as exc:
                log.error("Could not save the waiting rows: %s", exc)

    def pending_count(self) -> int:
        with self._file_lock:
            try:
                return sum(1 for line in self.pending_path.read_text(encoding="utf-8").splitlines() if line.strip())
            except OSError:
                return 0

    def _drain_pending(self) -> None:
        """Supabase just answered: send what piled up while we were offline."""
        with self._file_lock:
            try:
                lines = [ln for ln in self.pending_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
            except OSError:
                return
        if not lines:
            return
        batch, rest = lines[:PENDING_BATCH], lines[PENDING_BATCH:]
        kept: list[str] = []
        for i, line in enumerate(batch):
            try:
                item = json.loads(line)
                self._insert(item["table"], item["rows"])
            except (ValueError, KeyError):
                continue                                # damaged line: drop it
            except SupabaseError as exc:
                self._fail(exc)
                kept = batch[i:]                        # keep this and every later row for next time
                break
        with self._file_lock:
            try:
                remaining = kept + rest
                if remaining:
                    self.pending_path.write_text("\n".join(remaining) + "\n", encoding="utf-8")
                else:
                    self.pending_path.unlink(missing_ok=True)
            except OSError as exc:
                log.error("Could not update the waiting rows: %s", exc)
        if rest and not kept:
            self._drain_pending()

    def flush(self, timeout: float = 5.0) -> bool:
        """Wait (a little) until everything queued has been sent. True if the queue is empty."""
        if self._queue is None:
            return True
        end = time.monotonic() + timeout
        while self._queue.unfinished_tasks and time.monotonic() < end:
            time.sleep(0.02)
        return not self._queue.unfinished_tasks


# One shared service for the whole program, built from .env the first time it is needed.
_default: SupabaseService | None = None


def get_default() -> SupabaseService:
    global _default
    if _default is None:
        _default = SupabaseService()
        if _default.enabled:
            atexit.register(_default.flush, 3.0)        # do not lose the last message when JARVIS closes
            log.info("Supabase backup is ON (%s)", _default.url)
    return _default
