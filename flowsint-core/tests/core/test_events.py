"""Live events: every listener gets every message, with an unambiguous time."""

import asyncio
from collections import deque
from datetime import timedelta

import pytest

from flowsint_core.core.enums import EventLevel
from flowsint_core.core.events import EventEmitter
from flowsint_core.core.types import Event


class FakePubSub:
    def __init__(self, server):
        self.server = server
        self.channels = set()
        self.queue = deque()

    async def subscribe(self, channel):
        self.channels.add(channel)
        self.server.pubsubs.append(self)

    async def unsubscribe(self, *channels):
        self.channels -= set(channels) or set(self.channels)

    async def aclose(self):
        self.server.pubsubs.remove(self)

    async def get_message(self, ignore_subscribe_messages):
        return {"data": self.queue.popleft()} if self.queue else None


class FakeRedis:
    def __init__(self):
        self.pubsubs = []

    def pubsub(self):
        return FakePubSub(self)

    async def publish(self, channel, data):
        for pubsub in self.pubsubs:
            if channel in pubsub.channels:
                pubsub.queue.append(data.encode())


@pytest.fixture
def emitter(monkeypatch):
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    emitter = EventEmitter()
    emitter.redis = FakeRedis()
    return emitter


def test_two_listeners_of_a_channel_both_get_every_message(emitter):
    async def scenario():
        first = await emitter.subscribe("sketch")
        second = await emitter.subscribe("sketch")
        other = await emitter.subscribe("another sketch")
        await emitter.emit("sketch", "one")
        await emitter.emit("sketch", "two")
        for listener in (first, second):
            assert await emitter.get_message(listener) == '"one"'
            assert await emitter.get_message(listener) == '"two"'
        assert await emitter.get_message(other) is None

    asyncio.run(scenario())


def test_a_listener_that_left_does_not_cut_off_the_other(emitter):
    async def scenario():
        first = await emitter.subscribe("sketch")
        second = await emitter.subscribe("sketch")
        await emitter.unsubscribe(second)
        assert emitter.redis.pubsubs == [first]
        await emitter.emit("sketch", "one")
        assert await emitter.get_message(first) == '"one"'

    asyncio.run(scenario())


def test_event_time_carries_the_time_zone():
    event = Event(id="1", sketch_id="2", type=EventLevel.INFO, payload={})
    assert event.created_at.utcoffset() == timedelta(0)
    assert '"created_at":"' in event.model_dump_json()
    assert event.model_dump_json().split('"created_at":"')[1].split('"')[0][-1] == "Z"
