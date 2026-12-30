"""Nothing may stop the event loop or keep a connection without need.

A route declared with "async def" runs in the event loop, and every query it makes
stops all other requests of the process. FastAPI runs a "def" route in a thread.
"""

import asyncio
import threading
import time
from inspect import iscoroutinefunction
from unittest.mock import MagicMock
from uuid import UUID

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import QueuePool

from app.api.routes import chat as chat_route
from app.api.routes import enrichers as enrichers_route
from app.api.routes import events as events_route
from app.main import app
from flowsint_core.core.models import Base, Chat, Profile
from flowsint_core.core.types import Role
from tests.test_enrichers import _seed_user

# They wait for Redis or for nothing, and make no queries
MAY_BE_ASYNC = {"health", "stream_events", "stream_sketch_status"}


def test_only_routes_without_queries_run_in_the_event_loop():
    in_the_loop = {
        route.endpoint.__name__
        for route in app.routes
        if getattr(route, "endpoint", None)
        and route.endpoint.__module__.startswith("app.")
        and iscoroutinefunction(route.endpoint)
    }
    assert in_the_loop == MAY_BE_ASYNC


def test_slow_graph_does_not_delay_other_requests(client, db_session, monkeypatch):
    headers, sketch_id = _seed_user(db_session, (Role.OWNER,))
    asked, answer = threading.Event(), threading.Event()

    def slow_graph(**kwargs):
        asked.set()
        answer.wait(10)
        raise RuntimeError("no graph")

    monkeypatch.setattr(enrichers_route, "create_graph_service", slow_graph)

    async def launch_and_ask_for_health():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
            launch = asyncio.create_task(
                http.post(
                    "/api/enrichers/domain_to_ip/launch",
                    json={"node_ids": ["1"], "sketch_id": sketch_id},
                    headers=headers,
                )
            )
            while not asked.is_set():
                await asyncio.sleep(0.01)
            health = await http.get("/health")
            still_waits = not launch.done()
            answer.set()
            await launch
            return health.status_code, still_waits

    started = time.monotonic()
    assert asyncio.run(launch_and_ask_for_health()) == (200, True)
    assert time.monotonic() - started < 5


@pytest.fixture
def pool(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path}/db",
        poolclass=QueuePool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session, engine.pool
    session.close()


def test_open_stream_of_events_keeps_no_connection(pool):
    session, connections = pool
    _, sketch_id = _seed_user(session, (Role.OWNER,))
    user = session.query(Profile).one()

    assert events_route.readable_sketch(UUID(sketch_id), session, user) == sketch_id

    assert connections.checkedout() == 0


def test_answer_of_the_chat_keeps_no_connection_until_it_is_saved(pool, monkeypatch):
    session, connections = pool
    _seed_user(session, (Role.OWNER,))
    user = session.query(Profile).one()
    chat = Chat(title="c", owner_id=user.id)
    session.add(chat)
    session.commit()
    chat_id, during = chat.id, []

    class Llm:
        async def stream(self, messages):
            during.append(connections.checkedout())
            yield "answer"

    monkeypatch.setattr(
        "flowsint_core.core.services.chat_service.create_llm_provider",
        MagicMock(return_value=Llm()),
    )
    monkeypatch.setattr(
        "flowsint_core.core.services.chat_service.provider_needs_vault_key",
        lambda name: False,
    )

    response = chat_route.stream_chat(
        chat_id, chat_route.ChatRequest(prompt="question"), session, user
    )

    async def read():
        return [part async for part in response.body_iterator]

    assert any("answer" in part for part in asyncio.run(read()))
    assert during == [0]
    session.expire_all()
    saved = session.get(Chat, chat_id).messages
    assert sorted(message.content for message in saved) == ["answer", "question"]
