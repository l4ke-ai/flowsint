import asyncio
import json
import os
import uuid
from typing import Any
from uuid import UUID

import redis.asyncio as redis
from fastapi import FastAPI


class EventEmitter:
    def __init__(self) -> None:
        self.id = uuid.uuid4()
        self.redis = redis.from_url(os.environ["REDIS_URL"])

    async def subscribe(self, channel: str) -> redis.client.PubSub:
        """A subscription of its own for every listener: a message read from a
        shared one would reach only one of them."""
        pubsub: redis.client.PubSub = self.redis.pubsub()
        await pubsub.subscribe(channel)
        return pubsub

    async def unsubscribe(self, pubsub: redis.client.PubSub) -> None:
        await pubsub.unsubscribe()
        await pubsub.aclose()  # type: ignore[no-untyped-call]

    async def get_message(self, pubsub: redis.client.PubSub) -> str | None:
        """Get the next message of the subscription"""
        message = await pubsub.get_message(ignore_subscribe_messages=True)
        if message is None:
            await asyncio.sleep(0.1)
            return None

        if message:
            data = message["data"]
            if isinstance(data, bytes):
                decoded = data.decode("utf-8")
                return decoded
            return str(data)
        return None

    async def emit(self, channel: str, data: Any) -> None:
        """Emit an event to a Redis channel"""
        await self.redis.publish(channel, json.dumps(data))

    def _is_valid_uuid(self, uuid_str: str) -> bool:
        """Validate if the string is a valid UUID"""
        try:
            UUID(uuid_str)
            return True
        except ValueError:
            return False


event_emitter = EventEmitter()


def init_events(app: FastAPI) -> None:
    """Initialize the event system in the FastAPI app"""
    print("[EventEmitter] Events initialized in FastAPI app")
