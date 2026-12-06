"""Activity log: every important event is written to logs/jarvis.log."""
import logging
from logging.handlers import RotatingFileHandler

import re

from config import settings

_KEY_SHAPES = re.compile(r"(sk_[A-Za-z0-9]{16,}|sb_secret_[A-Za-z0-9_\-]{8,}|xi-api-key['\": =]+[A-Za-z0-9_\-]{8,})", re.I)


def redact(text: str) -> str:
    """Remove API keys and passwords from any text before it is logged or shown."""
    for secret in (settings.ELEVENLABS_API_KEY, settings.SMTP_APP_PASSWORD, settings.SUPABASE_KEY, settings.API_KEY):
        if secret and len(secret) >= 6:
            text = text.replace(secret, "***")
    return _KEY_SHAPES.sub("***", text)


class _RedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            record.msg, record.args = redact(record.getMessage()), ()
        except Exception:                       # logging must never crash the program
            pass
        return True


def get_logger(name: str = "jarvis") -> logging.Logger:
    logger = logging.getLogger(name)
    if logger.handlers:          # already configured, don't add twice
        return logger

    logger.setLevel(settings.LOG_LEVEL)
    logger.propagate = False

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
    )
    handler = RotatingFileHandler(
        settings.LOGS_DIR / "jarvis.log",
        maxBytes=1_000_000,      # start a new file after ~1 MB
        backupCount=3,           # keep 3 old files
        encoding="utf-8",
    )
    handler.setFormatter(formatter)
    handler.addFilter(_RedactFilter())
    logger.addHandler(handler)
    return logger
