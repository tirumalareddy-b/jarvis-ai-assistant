"""A fake Ollama service so tests run without a real model."""
from services.ollama_service import OllamaError


class FakeService:
    def __init__(self, replies=None, error=False):
        self.replies = list(replies or [])
        self.calls = []
        self.error = error

    def chat(self, messages, json_mode=False, temperature=0.3):
        self.calls.append({"messages": messages, "json": json_mode})
        if self.error:
            raise OllamaError("Cannot reach Ollama (fake).")
        return self.replies.pop(0)

    def is_running(self):
        return not self.error

    def has_model(self):
        return True
