"""Opt-in integration tests against a real local huihui model served by Ollama.

Run (from the repository root), with the Ollama server up and the model pulled:

    OLLAMA_LIVE_TEST=1 LLM_MODEL=huihui-12k \
      uv run --package flowsint-core pytest flowsint-core/tests/integration -q

The model is heavily quantised and non-deterministic, so assertions are about
structure and key substrings, and the YAML scenario allows a few attempts.
Prompts are synthetic. Without OLLAMA_LIVE_TEST=1 everything is skipped.
"""

import json
import os
import re
from unittest.mock import MagicMock
from uuid import uuid4

import httpx
import pytest

from flowsint_core.core.llm import ChatMessage, MessageRole
from flowsint_core.core.services.chat_service import ChatService
from flowsint_core.core.services.exceptions import ValidationError
from flowsint_core.core.services.template_generator_service import (
    TemplateGeneratorService,
)

DEFAULT_MODEL = "huihui-12k"
TEMPLATE_ATTEMPTS = 3


def _ollama_root() -> str:
    base = os.environ.get("OLLAMA_BASE_URL") or "http://127.0.0.1:11434/v1"
    return base.removesuffix("/").removesuffix("/v1")


def _skip_reason() -> str | None:
    if os.environ.get("OLLAMA_LIVE_TEST") != "1":
        return "set OLLAMA_LIVE_TEST=1 to run tests against a local Ollama model"
    model = os.environ.get("LLM_MODEL") or DEFAULT_MODEL
    try:
        # trust_env=False: never route a local call through a system proxy.
        with httpx.Client(trust_env=False, timeout=3) as client:
            names = {
                m["name"]
                for m in client.get(_ollama_root() + "/api/tags").json()["models"]
            }
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        return f"Ollama is not reachable at {_ollama_root()}: {exc}"
    if model not in names and f"{model}:latest" not in names:
        return f"model {model!r} is not installed in Ollama"
    return None


_SKIP = _skip_reason()

pytestmark = [
    pytest.mark.skipif(_SKIP is not None, reason=_SKIP or ""),
    pytest.mark.asyncio,
]


@pytest.fixture(autouse=True)
def huihui_env(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("LLM_MODEL", os.environ.get("LLM_MODEL") or DEFAULT_MODEL)


def _answer(text: str) -> str:
    """Drop reasoning blocks some quantised reasoning models emit."""
    return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()


def _chat_service() -> tuple[ChatService, MagicMock]:
    vault = MagicMock()
    return ChatService(MagicMock(), MagicMock(), vault), vault


async def test_chat_service_streams_without_vault_key():
    service, vault = _chat_service()
    owner = uuid4()
    provider = service.get_llm_provider(owner)
    saved: list[str] = []
    service.add_bot_message = lambda chat_id, content: saved.append(content)

    messages = [
        ChatMessage(MessageRole.USER, "Return the sum of 19 and 23 as digits only.")
    ]
    events = [
        event async for event in service.stream_response(uuid4(), messages, provider)
    ]

    payloads = [json.loads(e[6:]) for e in events if e != "data: [DONE]\n\n"]
    kinds = [p["type"] for p in payloads]
    assert kinds[:2] == ["start", "text-start"]
    assert kinds[-2:] == ["text-end", "finish"]
    assert events[-1] == "data: [DONE]\n\n"
    deltas = "".join(p["delta"] for p in payloads if p["type"] == "text-delta")
    assert saved == [deltas]
    assert "42" in _answer(deltas)
    vault.get_secret.assert_not_called()


async def test_template_generator_produces_valid_template():
    vault = MagicMock()
    service = TemplateGeneratorService(MagicMock(), vault)
    prompt = (
        "Look up an IP address on the public service https://ipinfo.example.com/{address}/json "
        "and return the country."
    )
    last_error: Exception | None = None
    for _ in range(TEMPLATE_ATTEMPTS):
        try:
            yaml_str = await service.generate(prompt, uuid4())
        except ValidationError as exc:
            last_error = exc
            continue
        assert "ipinfo.example.com" in yaml_str
        vault.get_secret.assert_not_called()
        return
    pytest.fail(f"no valid template in {TEMPLATE_ATTEMPTS} attempts: {last_error}")


async def test_russian_prompt_is_answered_in_russian():
    service, _ = _chat_service()
    provider = service.get_llm_provider(uuid4())
    answer = _answer(
        await provider.complete(
            [
                ChatMessage(
                    MessageRole.USER, "Ответь одним словом по-русски: столица Франции?"
                )
            ]
        )
    )
    assert "париж" in answer.lower()


async def test_needle_in_long_context():
    service, _ = _chat_service()
    provider = service.get_llm_provider(uuid4())
    filler = "The warehouse log records routine deliveries without incidents. " * 120
    document = f"{filler}\nLot: A17\n{filler}"
    prompt = f"{document}\n\nReturn only the lot identifier from the log, without explanation."
    answer = _answer(await provider.complete([ChatMessage(MessageRole.USER, prompt)]))
    assert "A17" in answer
