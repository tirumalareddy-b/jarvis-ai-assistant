"""Saves the conversation to disk so JARVIS still remembers it after you close and reopen him.

One line of JSON per request in data/chat_history.jsonl. Nothing leaves your PC.
Entries that went through the AI chat brain (not tool commands) also rebuild the AI's memory.
"""
import json
import threading
from datetime import datetime
from pathlib import Path

from core.logger import get_logger

log = get_logger("jarvis.chatstore")
_MAX_LINES = 2000          # when the file grows beyond this, only the newest lines are kept


class ChatStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def _lines(self) -> list[dict]:
        try:
            raw = self.path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        rows = []
        for line in raw:
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue                      # skip a damaged line instead of losing everything
        return rows

    def _append(self, row: dict) -> None:
        with self._lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
                rows = self._lines() if self.path.stat().st_size > 1_500_000 else None
                if rows is not None and len(rows) > _MAX_LINES:
                    self.path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n"
                                                 for r in rows[-_MAX_LINES // 2:]), encoding="utf-8")
            except OSError as exc:
                log.error("Could not save the chat: %s", exc)

    def add(self, user: str, reply: str, brain: tuple[str, str] | None = None) -> None:
        """Save one request/answer. `brain` is (what the AI was asked, its English answer)."""
        row = {"t": datetime.now().isoformat(timespec="seconds"), "user": user, "reply": reply}
        if brain:
            row["brain_user"], row["brain_reply"] = brain
        self._append(row)

    def mark_cleared(self) -> None:
        """'clear' forgets the AI's memory but keeps the history file for reading."""
        self._append({"t": datetime.now().isoformat(timespec="seconds"), "cleared": True})

    def wipe(self) -> None:
        with self._lock:
            try:
                self.path.unlink()
            except OSError:
                pass

    def load_memory(self, max_messages: int) -> list[dict]:
        """The AI's short-term memory as it was when JARVIS was last closed."""
        exchanges: list[tuple[str, str]] = []
        for row in self._lines():
            if row.get("cleared"):
                exchanges.clear()
            elif "brain_user" in row:
                exchanges.append((row["brain_user"], row["brain_reply"]))
        messages: list[dict] = []
        for user, reply in exchanges:
            messages += [{"role": "user", "content": user}, {"role": "assistant", "content": reply}]
        return messages[-max_messages:]

    def recent(self, count: int = 10) -> list[dict]:
        return [r for r in self._lines() if "user" in r][-count:]

    def count(self) -> int:
        return sum(1 for r in self._lines() if "user" in r)


def format_recent(rows: list[dict]) -> str:
    if not rows:
        return "There is no saved conversation yet."
    out = [f"Last {len(rows)} saved exchanges:"]
    for r in rows:
        out.append(f"  [{r['t'].replace('T', ' ')}] You: {r['user']}")
        first = r["reply"].strip().splitlines()[0] if r["reply"].strip() else "(no reply)"
        out.append(f"      JARVIS: {first[:110]}")
    return "\n".join(out)
