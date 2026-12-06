"""Lets a background thread ask the user a yes/no question and wait for the answer.

The assistant runs in a worker thread, but dialog boxes must be shown by the UI thread.
ask() is called by the worker: it asks the UI to show a dialog, then blocks until the UI
calls answer(). If nobody answers in time the action is DENIED (safe default).
"""
import threading


class ConfirmBridge:
    def __init__(self, request, timeout: float = 120.0) -> None:
        self._request = request          # callable(question) that tells the UI to show a dialog
        self._timeout = timeout
        self._event = threading.Event()
        self._answer = False

    def ask(self, question: str) -> bool:
        self._answer = False
        self._event.clear()
        self._request(question)
        if not self._event.wait(self._timeout):
            return False
        return self._answer

    def answer(self, allowed: bool) -> None:
        self._answer = bool(allowed)
        self._event.set()

    def cancel(self) -> None:
        self.answer(False)
