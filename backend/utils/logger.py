"""
utils/logger.py
Centralised Loguru logger configuration.
"""
import re
import sys

from loguru import logger

from backend.config import get_settings

# Credentials that have reached log lines in the past, or plausibly could:
# Google API keys in URLs, bearer tokens, and generic key=/token= pairs.
_SECRET_PATTERNS = [
    (re.compile(r"AIza[0-9A-Za-z_\-]{20,}"), "AIza<redacted>"),
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-]+"), "Bearer <redacted>"),
    (re.compile(r"(?i)\b(key|api_key|apikey|token|secret|password)=([^&\s'\"]+)"), r"\1=<redacted>"),
    (re.compile(r"\b(gsk|sk|hf)_[A-Za-z0-9]{16,}"), r"\1_<redacted>"),
]


def redact(text: str) -> str:
    for pattern, replacement in _SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def _redact_record(record) -> None:
    record["message"] = redact(record["message"])


def configure_logger() -> None:
    settings = get_settings()
    logger.remove()
    logger.configure(patcher=_redact_record)
    logger.add(
        sys.stderr,
        level=settings.log_level.upper(),
        format=(
            "<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
            "<level>{level: <8}</level> | "
            "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - "
            "<level>{message}</level>"
        ),
        colorize=True,
    )
    # The level follows LOG_LEVEL instead of being pinned to DEBUG: debug lines
    # carry patient queries and model output, and this file stays on disk for
    # a week. Set LOG_LEVEL=DEBUG to opt in while investigating.
    logger.add(
        "logs/app.log",
        rotation="10 MB",
        retention="7 days",
        level=settings.log_level.upper(),
        enqueue=True,
    )
