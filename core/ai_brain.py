"""The conversational brain: normal chat with short-term memory."""
from config import settings
from core import voice_commands
from core.logger import get_logger

log = get_logger("jarvis.brain")

SYSTEM_PROMPT = (
    "You are {name}, a friendly and concise personal AI assistant running locally on "
    "{user}'s Windows laptop. {user} is a student. Answer clearly in plain language. "
    "For code, give short correct examples. Never claim to have done something on the "
    "computer unless a tool result says so. If you do not know, say so. Your answers are read "
    "aloud, so keep them short (two to four sentences) unless {user} asks for detail, "
    "and never use emojis or bullet symbols."
)


class AIBrain:
    def __init__(self, service, history: list[dict] | None = None) -> None:
        self.service = service
        self.history: list[dict] = list(history or [])
        self.last_exchange: tuple[str, str] | None = None   # (asked, English answer) of the latest chat
        self.system = SYSTEM_PROMPT.format(name=settings.ASSISTANT_NAME, user=settings.USER_NAME)

    def chat(self, text: str) -> str:
        messages = [{"role": "system", "content": self.system + voice_commands.reply_language_note()},
                    *self.history,
                    {"role": "user", "content": text}]
        reply = self.service.chat(messages, json_mode=False, temperature=0.4).strip()
        # only remember the exchange if the model call succeeded
        self.history += [{"role": "user", "content": text},
                         {"role": "assistant", "content": reply}]
        self.history = self.history[-settings.MAX_HISTORY:]
        self.last_exchange = (text, reply)
        return reply

    def reset(self) -> None:
        self.history.clear()
