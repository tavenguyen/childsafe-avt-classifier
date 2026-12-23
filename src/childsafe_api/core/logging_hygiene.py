"""Logging configuration with automatic secret redaction (CWE-532)."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable

_REDACTED = "[REDACTED]"
_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"AIza[0-9A-Za-z_-]{20,}"),
    re.compile(r"(?i)Bearer\s+\S+"),
    re.compile(r"(?i)cookies?=\S+"),
    re.compile(r"(?<=://)[^/\s:@]+:[^/\s@]+(?=@)"),
    re.compile(r"(?i)cookie:\s*[^\r\n]+"),
    re.compile(r"(?i)\b(?:sig|lsig|pot|ip)=[^&\s]+"),
)


class SecretRedactionFilter(logging.Filter):
    """Mask configured secret substrings and known token/cookie patterns in log records."""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        super().__init__()
        self._secrets: tuple[str, ...] = tuple(
            sorted(
                {s for s in secrets if isinstance(s, str) and len(s) >= 6},
                key=len,
                reverse=True,
            )
        )

    def redact(self, text: str) -> str:
        result = text
        for secret in self._secrets:
            if secret in result:
                result = result.replace(secret, _REDACTED)
        for pattern in _SECRET_PATTERNS:
            result = pattern.sub(_REDACTED, result)
        return result

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
        except Exception:  # noqa: BLE001
            rendered = str(record.msg)
        redacted = self.redact(rendered)
        if redacted != rendered:
            record.msg = redacted
            record.args = ()
        elif isinstance(record.msg, str):
            record.msg = self.redact(record.msg)
        if record.exc_info and not record.exc_text:
            try:
                record.exc_text = logging.Formatter().formatException(record.exc_info)
            except Exception:  # noqa: BLE001
                record.exc_text = None
            else:
                record.exc_info = None
        if record.exc_text:
            record.exc_text = self.redact(record.exc_text)
        if record.stack_info:
            record.stack_info = self.redact(record.stack_info)
        return True


def configure_logging(level: str = "INFO", secrets: Iterable[str] = ()) -> None:
    """Configure root and uvicorn logging with secret redaction filter installed."""
    numeric_level = getattr(logging, (level or "INFO").upper(), logging.INFO)
    redaction_filter = SecretRedactionFilter(secrets=secrets)

    root_logger = logging.getLogger()
    root_logger.setLevel(numeric_level)

    if not root_logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
        )
        root_logger.addHandler(handler)

    for handler in root_logger.handlers:
        handler.setLevel(numeric_level)

    target_loggers = (
        root_logger,
        logging.getLogger("uvicorn"),
        logging.getLogger("uvicorn.error"),
        logging.getLogger("uvicorn.access"),
    )
    for target_logger in target_loggers:
        for handler in target_logger.handlers:
            # Avoid stacking duplicate filters on repeated configure_logging calls
            handler.filters = [
                existing
                for existing in handler.filters
                if not isinstance(existing, SecretRedactionFilter)
            ]
            handler.addFilter(redaction_filter)
