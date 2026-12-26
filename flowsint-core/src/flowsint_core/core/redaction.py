"""Keeps API keys out of scan logs.

Many APIs take the key in the URL, and `requests` quotes the URL in its error
messages. Enrichers log those messages, so the Logger masks every secret the
current run has read.
"""

from contextvars import ContextVar
from typing import Any
from urllib.parse import quote, quote_plus

MASK = "***"
# Masking a shorter value would garble ordinary words and is not a real key.
MIN_SECRET_LENGTH = 6

# Per run: asyncio tasks and threads they start see it, other runs do not.
_secrets: ContextVar[frozenset[str]] = ContextVar("secrets", default=frozenset())


def remember_secret(value: Any) -> None:
    """Mask `value` in everything the current run logs from now on."""
    if isinstance(value, str) and len(value) >= MIN_SECRET_LENGTH:
        _secrets.set(_secrets.get() | {value, quote(value, safe=""), quote_plus(value)})


def redact(content: Any) -> Any:
    """Copy of a log message, a string or nested dicts and lists, without secrets."""
    if isinstance(content, str):
        # Longest first: one secret can be a part of another.
        for secret in sorted(_secrets.get(), key=len, reverse=True):
            content = content.replace(secret, MASK)
        return content
    if isinstance(content, dict):
        return {key: redact(value) for key, value in content.items()}
    if isinstance(content, (list, tuple)):
        return [redact(value) for value in content]
    return content
