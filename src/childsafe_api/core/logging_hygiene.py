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
        return True


def configure_logging(level: str = "INFO", secrets: Iterable[str] = ()) -> None:
    """Configure root logging with secret redaction filter installed."""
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
        # Avoid stacking duplicate filters on repeated configure_logging calls
        handler.filters = [
            existing for existing in handler.filters if not isinstance(existing, SecretRedactionFilter)
        ]
        handler.addFilter(redaction_filter)
