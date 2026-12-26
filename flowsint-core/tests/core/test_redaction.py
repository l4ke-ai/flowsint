"""Secrets read by a run must not reach its log."""

import asyncio
from contextvars import copy_context
from unittest.mock import patch

import pytest

from flowsint_core.core.logger import LoggerSingleton
from flowsint_core.core.redaction import redact, remember_secret
from tests.core.test_enricher_base_simplified_api import MockEnricher

KEY = "s3cret+key/1"


@pytest.fixture(autouse=True)
def separate_run():
    """Undo what a synchronous test remembers."""
    from flowsint_core.core import redaction

    token = redaction._secrets.set(frozenset())
    yield
    redaction._secrets.reset(token)


@pytest.mark.parametrize("form", [KEY, "s3cret%2Bkey%2F1"], ids=["plain", "in a URL"])
def test_secret_is_masked_and_the_rest_stays_readable(form):
    remember_secret(KEY)

    message = redact({"message": f"403 for url: /v2?key={form}&ip=1", "tags": [form]})

    assert message == {"message": "403 for url: /v2?key=***&ip=1", "tags": ["***"]}


def test_longer_secret_containing_another_is_fully_masked():
    remember_secret("abcdef")
    remember_secret("abcdef-ghijkl")

    assert redact("key=abcdef-ghijkl") == "key=***"


@pytest.mark.parametrize("value", [None, "", "short", 123456])
def test_unusable_secret_leaves_messages_alone(value):
    remember_secret(value)

    assert redact("a short message 123456") == "a short message 123456"


def test_runs_do_not_see_secrets_of_each_other():
    copy_context().run(remember_secret, KEY)

    assert redact(KEY) == KEY


@pytest.fixture
def logger():
    previous = LoggerSingleton._instance
    LoggerSingleton._instance = None
    logger = LoggerSingleton(auto_start=False)
    with (
        patch("flowsint_core.core.logger.emit_event_task") as event,
        patch("flowsint_core.tasks.event.emit_status_event_task") as status,
    ):
        logger.sent = lambda: str(
            [event.mock_calls, status.mock_calls, list(logger._log_queue.queue)]
        )
        yield logger
        logger._log_queue.queue.clear()
    LoggerSingleton._instance = previous


@pytest.mark.parametrize("method", ["info", "error", "completed"])
def test_logger_masks_what_it_sends_and_stores(logger, method):
    remember_secret(KEY)

    getattr(logger, method)("sketch", {"message": f"key={KEY}"})

    assert KEY not in logger.sent()
    assert "key=***" in logger.sent()


class Vault:
    def get_secret(self, vault_ref):
        return KEY if vault_ref == "API_KEY" else None


class EnricherWithKey(MockEnricher):
    def __init__(self, **kwargs):
        schema = [{"name": "API_KEY", "type": "vaultSecret", "required": False}]
        super().__init__(params_schema=schema, **kwargs)


def test_key_from_the_vault_is_remembered():
    async def run():
        await EnricherWithKey(vault=Vault()).async_init()
        # Enrichers move blocking calls to threads.
        return await asyncio.to_thread(redact, KEY)

    assert asyncio.run(run()) == "***"


def test_key_from_the_environment_is_remembered():
    # Enrichers pass os.getenv(...) as the default.
    EnricherWithKey().get_secret("API_KEY", KEY)

    assert redact(KEY) == "***"
