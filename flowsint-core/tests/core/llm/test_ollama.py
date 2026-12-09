"""OpenAI-compatible transport checks and opt-in live Ollama smoke tests."""

import json
import os
import re

import pytest

from flowsint_core.core.llm import ChatMessage, MessageRole, create_llm_provider

MODEL = "test-model"
MESSAGES = [
    ChatMessage(MessageRole.USER, "Return the sum of 19 and 23 as digits only.")
]


_COMPLETION = {
    "id": "test",
    "object": "chat.completion",
    "created": 0,
    "model": MODEL,
    "choices": [
        {
            "index": 0,
            "message": {"role": "assistant", "content": "42"},
            "finish_reason": "stop",
        }
    ],
}


@pytest.fixture
def local_provider(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("LLM_MODEL", MODEL)
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)
    return create_llm_provider()


@pytest.mark.asyncio
async def test_ollama_default_endpoint_and_model(local_provider, httpx_mock):
    httpx_mock.add_response(
        url="http://127.0.0.1:11434/v1/chat/completions", json=_COMPLETION
    )
    await local_provider.complete(MESSAGES)
    assert json.loads(httpx_mock.get_request().content)["model"] == MODEL


def test_ollama_client_ignores_proxy_env(monkeypatch):
    import openai

    seen = {}
    real = openai.DefaultAsyncHttpxClient

    def spy(**kwargs):
        seen.update(kwargs)
        return real(**kwargs)

    monkeypatch.setattr(openai, "DefaultAsyncHttpxClient", spy)
    create_llm_provider(provider="ollama", model=MODEL)
    assert seen.get("trust_env") is False


def test_cloud_provider_keeps_default_http_client(monkeypatch):
    import openai

    calls = []
    monkeypatch.setattr(
        openai, "DefaultAsyncHttpxClient", lambda **kw: calls.append(kw)
    )
    create_llm_provider(provider="openai", api_key="dummy", model=MODEL)
    assert calls == []


def test_ollama_requires_model(monkeypatch):
    monkeypatch.delenv("LLM_MODEL", raising=False)
    with pytest.raises(ValueError, match="LLM_MODEL"):
        create_llm_provider(provider="ollama")


@pytest.mark.asyncio
async def test_configured_endpoint(monkeypatch, httpx_mock):
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://ollama:11434/v1")
    provider = create_llm_provider(provider="ollama", model=MODEL)
    httpx_mock.add_response(
        url="http://ollama:11434/v1/chat/completions", json=_COMPLETION
    )
    assert await provider.complete(MESSAGES) == "42"


@pytest.mark.asyncio
async def test_model_is_stripped(monkeypatch, httpx_mock):
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)
    provider = create_llm_provider(provider="ollama", model="  test-model \n")
    httpx_mock.add_response(
        url="http://127.0.0.1:11434/v1/chat/completions", json=_COMPLETION
    )
    await provider.complete(MESSAGES)
    assert json.loads(httpx_mock.get_request().content)["model"] == MODEL


def test_blank_model_rejected(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "   ")
    with pytest.raises(ValueError, match="LLM_MODEL"):
        create_llm_provider(provider="ollama")


@pytest.mark.asyncio
async def test_completion(local_provider, httpx_mock):
    httpx_mock.add_response(
        url="http://127.0.0.1:11434/v1/chat/completions",
        json=_COMPLETION,
    )
    assert await local_provider.complete(MESSAGES) == "42"
    payload = json.loads(httpx_mock.get_request().content)
    assert payload["model"] == MODEL
    assert payload["messages"] == [{"role": "user", "content": MESSAGES[0].content}]


@pytest.mark.asyncio
async def test_stream(local_provider, httpx_mock):
    chunks = [
        {
            "id": "test",
            "object": "chat.completion.chunk",
            "created": 0,
            "model": MODEL,
            "choices": [{"index": 0, "delta": {"content": token}}],
        }
        for token in ("4", "2")
    ]
    content = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks)
    content += "data: [DONE]\n\n"
    httpx_mock.add_response(
        url="http://127.0.0.1:11434/v1/chat/completions",
        headers={"content-type": "text/event-stream"},
        content=content.encode(),
    )
    assert [token async for token in local_provider.stream(MESSAGES)] == ["4", "2"]
    assert json.loads(httpx_mock.get_request().content)["stream"] is True


@pytest.mark.skipif(
    os.environ.get("OLLAMA_LIVE_TEST") != "1", reason="requires a local Ollama server"
)
@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    "prompt,expected",
    [
        (MESSAGES[0].content, "42"),
        (
            "Synthetic inventory document:\nItem: resistor\nLot: A17\n"
            "Quantity: 36\nReturn only the lot identifier, without explanation.",
            "A17",
        ),
    ],
)
async def test_live_ollama(stream, prompt, expected):
    provider = create_llm_provider(provider="ollama")
    messages = [ChatMessage(MessageRole.USER, prompt)]
    if stream:
        answer = "".join([token async for token in provider.stream(messages)])
    else:
        answer = await provider.complete(messages)
    answer = re.sub(r"<think>.*?</think>", "", answer, flags=re.DOTALL)
    assert answer.strip() == expected


def test_local_chat_needs_no_vault_key(monkeypatch):
    from unittest.mock import MagicMock
    from uuid import uuid4

    from flowsint_core.core.llm.providers.openai import OpenAIProvider
    from flowsint_core.core.services.chat_service import ChatService
    from flowsint_core.core.services.key_service import keyService

    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("LLM_MODEL", MODEL)
    vault = MagicMock()
    repo = MagicMock()
    owner = uuid4()
    service = ChatService(MagicMock(), repo, vault)
    assert isinstance(service.get_llm_provider(owner), OpenAIProvider)
    assert keyService(MagicMock(), repo, vault).chat_key_exist(owner) is True
    vault.get_secret.assert_not_called()
    repo.chat_key_exist.assert_not_called()


def test_chat_disabled_without_model(monkeypatch, caplog):
    from unittest.mock import MagicMock
    from uuid import uuid4

    from flowsint_core.core.services.key_service import keyService

    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.delenv("LLM_MODEL", raising=False)
    with caplog.at_level("WARNING"):
        assert (
            keyService(MagicMock(), MagicMock(), MagicMock()).chat_key_exist(uuid4())
            is False
        )
    assert "LLM_MODEL" in caplog.text
