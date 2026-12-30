from typing import AsyncIterator, List, Protocol

from .types import ChatMessage


class LLMProvider(Protocol):
    # Not async: the call itself gives the iterator
    def stream(self, messages: List[ChatMessage]) -> AsyncIterator[str]: ...
    async def complete(self, messages: List[ChatMessage]) -> str: ...
