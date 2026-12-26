"""The MCP client against a fake server that really speaks the protocol over HTTP."""

import asyncio
import socket
import threading
import time

import pytest
import uvicorn
from mcp import MCPError
from mcp.server.extension import Extension, MethodBinding
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import INVALID_PARAMS, RequestParams
from pydantic import BaseModel
from starlette.responses import JSONResponse, PlainTextResponse

from flowsint_core.core.mcp_client import (
    McpAuthError,
    McpBadResponseError,
    McpConnection,
    McpInputRequiredError,
    McpNotConfiguredError,
    McpTimeoutError,
    McpToolError,
    McpUnavailableError,
    server_url,
)

TOKEN = "invented-token-0001"
PERSON = "Выдуманная Персона"


class Card(BaseModel):
    title: str


class TaskId(RequestParams):
    task_id: str


class FakeTasks(Extension):
    """`slow_search` is a task that goes through `states`, one per poll."""

    identifier = "io.modelcontextprotocol/tasks"

    def __init__(self):
        self.states = []
        self.polls = 0
        self.cancelled = []

    def methods(self):
        versions = frozenset({"2026-07-28"})
        return (
            MethodBinding("tasks/get", TaskId, self._get, versions),
            MethodBinding("tasks/cancel", TaskId, self._cancel, versions),
        )

    async def intercept_tool_call(self, params, ctx, call_next):
        if params.name != "slow_search":
            return await call_next(ctx)
        return {"resultType": "task", "taskId": "t1", "status": "working"}

    async def _get(self, ctx, params):
        state = self.states[min(self.polls, len(self.states) - 1)]
        self.polls += 1
        return {"taskId": params.task_id, "pollIntervalMs": 1, **state}

    async def _cancel(self, ctx, params):
        self.cancelled.append(params.task_id)
        return {}


class FakeServer:
    def __init__(self):
        self.tasks = FakeTasks()
        self.legacy = False
        self.http_status = None
        self.methods = []
        mcp = MCPServer("fake", extensions=[self.tasks])

        @mcp.tool()
        def card(name: str) -> dict:
            return {"title": "Карточка"}

        @mcp.tool()
        def other_shape(name: str) -> dict:
            return {"title": [name]}

        @mcp.tool()
        def nothing(name: str) -> None:
            return None

        @mcp.tool()
        def broken(name: str) -> dict:
            raise ToolError(f"источник отказал для {name}")

        @mcp.tool()
        def strict(name: str) -> dict:
            raise MCPError(INVALID_PARAMS, f"bad value {name.upper()}")

        @mcp.tool()
        async def hangs(name: str) -> dict:
            await asyncio.sleep(3)
            return {}

        @mcp.tool()
        def slow_search(name: str) -> str:
            raise RuntimeError("only as a task")

        @mcp.resource("fake://results", mime_type="application/json")
        def results() -> str:
            return '{"title": "Все результаты"}'

        self._app = mcp.streamable_http_app()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope["headers"])
            method = headers.get(b"mcp-method", b"").decode()
            self.methods.append(method)
            if headers.get(b"authorization") != f"Bearer {TOKEN}".encode():
                reply = JSONResponse({"error": "unauthorized"}, status_code=401)
                return await reply(scope, receive, send)
            if self.http_status:
                reply = PlainTextResponse("proxy", status_code=self.http_status)
                return await reply(scope, receive, send)
            if self.legacy and method == "server/discover":
                reply = PlainTextResponse("unknown", status_code=400)
                return await reply(scope, receive, send)
        await self._app(scope, receive, send)


@pytest.fixture
def fake(monkeypatch):
    app = FakeServer()
    sock = socket.create_server(("127.0.0.1", 0))
    server = uvicorn.Server(
        uvicorn.Config(app, log_level="error", timeout_graceful_shutdown=1)
    )
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]})
    thread.start()
    while not server.started:
        time.sleep(0.01)
    port = sock.getsockname()[1]
    monkeypatch.setenv("MCP_SERVERS", f"fake=http://127.0.0.1:{port}/mcp")

    def stop():
        server.should_exit = True
        thread.join(10)

    app.stop = stop
    yield app
    stop()


def call(tool, model=Card, *, timeout=5, token=TOKEN, on_progress=None, name=PERSON):
    async def run():
        async with McpConnection("fake", token=token) as mcp:
            return await mcp.call(
                tool, {"name": name}, model, timeout=timeout, on_progress=on_progress
            )

    return asyncio.run(run())


@pytest.mark.parametrize("legacy", [False, True])
def test_a_tool_answers_over_both_protocol_generations(fake, legacy):
    fake.legacy = legacy
    assert call("card") == Card(title="Карточка")


def test_a_json_resource_is_read(fake):
    async def run():
        async with McpConnection("fake", token=TOKEN) as mcp:
            return await mcp.read("fake://results", Card, timeout=5)

    assert asyncio.run(run()) == Card(title="Все результаты")


def test_a_long_task_is_awaited_and_reports_progress(fake):
    done = {"content": [], "structuredContent": {"title": "Готово"}}
    fake.tasks.states = [
        {"status": "working", "statusMessage": "1/2"},
        {"status": "working", "statusMessage": "1/2"},
        {"status": "working", "statusMessage": "2/2"},
        {"status": "completed", "result": done},
    ]
    seen = []
    assert call("slow_search", on_progress=seen.append) == Card(title="Готово")
    assert seen == ["1/2", "2/2"]
    assert fake.tasks.cancelled == []


def test_a_task_that_takes_too_long_is_cancelled(fake):
    fake.tasks.states = [{"status": "working"}]
    with pytest.raises(McpTimeoutError) as error:
        call("slow_search", timeout=0.5)
    assert error.value.task_id == "t1"
    assert fake.tasks.cancelled == ["t1"]


def test_a_stopped_run_cancels_its_task(fake):
    fake.tasks.states = [{"status": "working"}]

    async def run():
        async with McpConnection("fake", token=TOKEN) as mcp:
            job = asyncio.create_task(
                mcp.call("slow_search", {"name": PERSON}, Card, timeout=30)
            )
            while fake.tasks.polls == 0:
                await asyncio.sleep(0.01)
            job.cancel()
            with pytest.raises(asyncio.CancelledError):
                await job

    asyncio.run(run())
    assert fake.tasks.cancelled == ["t1"]


def test_a_captcha_ends_the_task(fake):
    request = {"method": "elicitation/create", "params": {"message": "CAPTCHA"}}
    fake.tasks.states = [{"status": "input_required", "inputRequests": {"c": request}}]
    with pytest.raises(McpInputRequiredError):
        call("slow_search")
    assert fake.tasks.cancelled == ["t1"]


def test_a_failed_task_is_a_tool_error(fake):
    fake.tasks.states = [
        {"status": "failed", "error": {"code": -32603, "message": PERSON}}
    ]
    with pytest.raises(McpToolError) as error:
        call("slow_search")
    assert "failed" in str(error.value)
    assert PERSON not in str(error.value)


def test_a_tool_error_keeps_the_reason_without_the_searched_value(fake):
    with pytest.raises(McpToolError) as error:
        call("broken")
    assert "источник отказал для ***" in str(error.value)
    assert PERSON not in str(error.value)


def test_rejected_arguments_are_not_quoted(fake):
    with pytest.raises(McpToolError) as error:
        call("strict")
    assert "rejected the arguments" in str(error.value)
    assert PERSON.upper() not in str(error.value)


def test_a_server_that_goes_down_during_a_run_is_unavailable(fake):
    async def run():
        async with McpConnection("fake", token=TOKEN) as mcp:
            await mcp.call("card", {"name": PERSON}, Card, timeout=5)
            await asyncio.to_thread(fake.stop)
            await mcp.call("card", {"name": PERSON}, Card, timeout=5)

    with pytest.raises(McpUnavailableError):
        asyncio.run(run())


def test_an_unknown_tool_is_a_tool_error(fake):
    with pytest.raises(McpToolError):
        call("no_such_tool")


def test_a_slow_tool_is_a_timeout(fake):
    started = time.monotonic()
    with pytest.raises(McpTimeoutError) as error:
        call("hangs", timeout=0.3)
    assert time.monotonic() - started < 2
    assert error.value.task_id is None


@pytest.mark.parametrize("token", [None, "wrong-token-0002"])
def test_a_refused_token_is_an_auth_error(fake, token):
    with pytest.raises(McpAuthError) as error:
        call("card", token=token)
    assert "401" in str(error.value)
    assert str(token) not in str(error.value)


def test_a_server_behind_a_broken_proxy_is_unavailable(fake):
    fake.http_status = 502
    with pytest.raises(McpUnavailableError):
        call("card")


def test_a_server_that_is_down_is_unavailable(monkeypatch):
    with socket.create_server(("127.0.0.1", 0)) as sock:
        port = sock.getsockname()[1]
    monkeypatch.setenv("MCP_SERVERS", f"fake=http://127.0.0.1:{port}/mcp")
    with pytest.raises(McpUnavailableError):
        call("card")


def test_an_answer_without_data_is_not_an_empty_result(fake):
    with pytest.raises(McpBadResponseError):
        call("nothing")


def test_an_answer_of_another_shape_names_the_field_not_the_value(fake):
    with pytest.raises(McpBadResponseError) as error:
        call("other_shape")
    assert "title" in str(error.value)
    assert PERSON not in str(error.value)


def test_tokens_and_searched_values_are_not_logged(fake, caplog):
    caplog.set_level("DEBUG")
    call("card")
    with pytest.raises(McpToolError):
        call("broken")
    ours = [r for r in caplog.records if r.name.startswith("flowsint")]
    info = [r for r in caplog.records if r.levelname != "DEBUG"]
    text = "\n".join(r.getMessage() for r in ours + info if "mcp.server" not in r.name)
    assert TOKEN not in text
    assert PERSON not in text


def test_the_address_is_found_by_name(monkeypatch):
    monkeypatch.setenv("MCP_SERVERS", " a=http://a:1/mcp , b=https://b/mcp?x=1 ")
    assert server_url("a") == "http://a:1/mcp"
    assert server_url("b") == "https://b/mcp?x=1"


@pytest.mark.parametrize(
    "value",
    [
        "",
        "other=http://a/mcp",
        "fake=",
        "fake=file:///etc/passwd",
        "fake=ftp://a/mcp",
        "fake=http://",
        "fake=http://[",
        "fake=http://user:secret@a/mcp",
    ],
)
def test_a_missing_or_unusable_address_is_explained(monkeypatch, value):
    monkeypatch.setenv("MCP_SERVERS", value)
    with pytest.raises(McpNotConfiguredError) as error:
        server_url("fake")
    assert "MCP_SERVERS" in str(error.value)
    assert "secret" not in str(error.value)
