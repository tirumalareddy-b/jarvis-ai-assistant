"""Is the internet reachable? A tiny background check, no API key, no data sent."""
import socket
import threading
import time


def check_internet(host: str = "1.1.1.1", port: int = 53, timeout: float = 2.0) -> bool:
    """Open (and immediately close) a TCP connection to a public DNS server."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


class InternetMonitor:
    """Calls callback(online: bool) at start and every time the state changes."""

    def __init__(self, callback, interval: float = 10.0, checker=check_internet) -> None:
        self.callback = callback
        self.interval = interval
        self.checker = checker
        self._stop = threading.Event()
        self._thread = None
        self.online = None

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, daemon=True, name="jarvis-net")
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                online = bool(self.checker())
            except Exception:
                online = False
            if online != self.online:
                self.online = online
                self.callback(online)
            self._stop.wait(self.interval)

    def stop(self) -> None:
        self._stop.set()
