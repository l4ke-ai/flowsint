from typing import AsyncIterator, List, Optional

from ..types import ChatMessage


class OpenAIProvider:
    def __init__(
        self,
        api_key: str,
        model: str = "gpt-4o-mini",
        base_url: Optional[str] = None,
        trust_env: bool = True,
    ):
        from openai import AsyncOpenAI, DefaultAsyncHttpxClient

        self._client = AsyncOpenAI(
            api_key=api_key,
            base_url=base_url,
            http_client=None if trust_env else DefaultAsyncHttpxClient(trust_env=False),
        )
        self._model = model

    def _build_messages(self, messages: List[ChatMessage]):
        return [{"role": m.role.value, "content": m.content} for m in messages]

    async def stream(self, messages: List[ChatMessage]) -> AsyncIterator[str]:
        sdk_messages = self._build_messages(messages)

        response = await self._client.chat.completions.create(
            model=self._model, messages=sdk_messages, stream=True
        )

        async for chunk in response:
            if chunk.choices and chunk.choices[0].delta.content is not None:
                yield chunk.choices[0].delta.content

    async def complete(self, messages: List[ChatMessage]) -> str:
        sdk_messages = self._build_messages(messages)

        response = await self._client.chat.completions.create(
            model=self._model, messages=sdk_messages
        )

        return response.choices[0].message.content
