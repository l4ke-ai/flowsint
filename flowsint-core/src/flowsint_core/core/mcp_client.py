"""Calls tools of MCP servers for enrichers. How to connect one: docs/mcp-servers.md.

The transport and both protocol generations (the `initialize` handshake and
2026-07-28) come from the official SDK. This module adds server addresses from
the configuration, waiting for long tasks, and errors an enricher can tell apart.
"""

import asyncio
import json
import os
from types import TracebackType
from typing import Any, Callable, Literal, Self, Sequence, TypeVar
from urllib.parse import urlsplit

import httpx2
from mcp import Client, MCPError, Method
from mcp.client.extension import ClaimContext, ClientExtension, ResultClaim
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import ConnectionClosedError
from mcp_types import (
    INVALID_PARAMS,
    CallToolResult,
    Result,
    TextContent,
    TextResourceContents,
)
from pydantic import BaseModel, ConfigDict, ValidationError
from pydantic.alias_generators import to_camel

from flowsint_core.core.redaction import MASK

ModelT = TypeVar("ModelT", bound=BaseModel)

CONNECT_TIMEOUT = 15.0
CANCEL_TIMEOUT = 5.0
MIN_POLL_INTERVAL = 0.05
MAX_POLL_INTERVAL = 30.0
# Masking a shorter argument would garble the message
MIN_MASKED_LENGTH = 3


class McpError(Exception):
    """Any failure of a call to an MCP server."""


class McpNotConfiguredError(McpError):
    """MCP_SERVERS has no usable address for the server."""


class McpUnavailableError(McpError):
    """The server does not answer, or answers with an HTTP error."""


class McpAuthError(McpError):
    """The server refused the token."""


class McpToolError(McpError):
    """The server answered that the call failed. `payload` is its structured answer."""

    def __init__(self, message: str, payload: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.payload = payload or {}


class McpInputRequiredError(McpError):
    """The task needs a person, for example to solve a CAPTCHA."""


class McpTimeoutError(McpError):
    """The call took longer than allowed. `task_id` is set if it was a long task."""

    def __init__(self, message: str, task_id: str | None = None) -> None:
        super().__init__(message)
        self.task_id = task_id


class McpBadResponseError(McpError):
    """The answer is empty or does not have the expected shape."""


def server_url(name: str) -> str:
    """Address of a server from MCP_SERVERS="name=url,other=url"."""
    servers: dict[str, str] = {}
    for item in filter(None, map(str.strip, os.getenv("MCP_SERVERS", "").split(","))):
        key, _, url = item.partition("=")
        servers[key.strip()] = url.strip()
    if name not in servers:
        raise McpNotConfiguredError(
            f"MCP server '{name}' is not configured: add {name}=<url> to MCP_SERVERS"
        )
    try:
        parts = urlsplit(servers[name])
        valid = parts.scheme in ("http", "https") and bool(parts.hostname)
        valid = valid and parts.username is None and parts.password is None
    except ValueError:
        valid = False
    if not valid:
        raise McpNotConfiguredError(
            f"MCP server '{name}': the address in MCP_SERVERS must be an http(s) URL "
            "without a user name or password"
        )
    return servers[name]


class _Wire(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class _TaskStarted(Result):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
    result_type: Literal["task"] = "task"
    task_id: str


class _TaskId(_Wire):
    task_id: str


class _TaskState(_Wire):
    status: Literal["working", "input_required", "completed", "failed", "cancelled"]
    status_message: str | None = None
    poll_interval_ms: int = 1000
    result: CallToolResult | None = None


class _Ack(BaseModel):
    pass


_GET_TASK = Method("tasks/get", _TaskId, _TaskState)
_CANCEL_TASK = Method("tasks/cancel", _TaskId, _Ack)


class _Tasks(ClientExtension):
    """Client side of the Tasks extension: waits until the task of a call ends."""

    identifier = "io.modelcontextprotocol/tasks"

    def __init__(self) -> None:
        self.task_id: str | None = None
        self.on_progress: Callable[[str], None] | None = None

    def claims(self) -> Sequence[ResultClaim[Any]]:
        return [ResultClaim(result_type="task", model=_TaskStarted, resolve=self._wait)]

    async def _wait(self, started: _TaskStarted, ctx: ClaimContext) -> CallToolResult:
        self.task_id = started.task_id
        task = _TaskId(task_id=started.task_id)
        shown = None
        try:
            while True:
                state = await ctx.session.request(_GET_TASK, task)
                if state.status == "completed" and state.result is not None:
                    return state.result
                if state.status == "input_required":
                    raise McpInputRequiredError(
                        "the server needs manual input, for example a CAPTCHA"
                    )
                if state.status != "working":
                    raise McpToolError(
                        f"the task ended without a result ({state.status})"
                    )
                if self.on_progress and state.status_message not in (None, shown):
                    shown = state.status_message
                    self.on_progress(str(shown))
                interval = state.poll_interval_ms / 1000
                await asyncio.sleep(
                    min(max(interval, MIN_POLL_INTERVAL), MAX_POLL_INTERVAL)
                )
        except BaseException:
            # Also a timeout or a stopped run: do not leave the server working.
            try:
                async with asyncio.timeout(CANCEL_TIMEOUT):
                    await ctx.session.request(_CANCEL_TASK, task)
            except (MCPError, ValidationError, TimeoutError):
                pass  # The original error matters more
            raise


class McpConnection:
    """A connection to one configured server.

    async with McpConnection("egrul", token=self.get_secret("MCP_EGRUL_TOKEN")) as mcp:
        card = await mcp.call("search_by_inn", {"inn": inn}, Card, timeout=30)
    """

    def __init__(self, server: str, token: str | None = None) -> None:
        self.server = server
        self._url = server_url(server)
        self._token = token
        self._status: int | None = None
        self._tasks = _Tasks()

    async def __aenter__(self) -> Self:
        async def remember_status(response: httpx2.Response) -> None:
            self._status = response.status_code

        self._http = httpx2.AsyncClient(
            headers={"Authorization": f"Bearer {self._token}"} if self._token else None,
            # The answer of a slow tool is limited by the timeout of its call
            timeout=httpx2.Timeout(CONNECT_TIMEOUT, read=None),
            event_hooks={"response": [remember_status]},
        )
        self._client = Client(
            streamable_http_client(
                self._url, http_client=self._http, keep_open_on_network_error=True
            ),
            extensions=[self._tasks],
            # sudrf-mcp declares a string and its task returns an object. The model
            # given to call() checks the answer.
            validate_tool_results=False,
        )
        try:
            async with asyncio.timeout(CONNECT_TIMEOUT):
                await self._client.__aenter__()
        except BaseException as e:
            await self._http.aclose()
            raise self._explain(e, {}) from None
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        try:
            # Told about the error, the SDK would wrap it in an ExceptionGroup
            await self._client.__aexit__(None, None, None)
        finally:
            await self._http.aclose()

    async def call(
        self,
        tool: str,
        arguments: dict[str, Any],
        model: type[ModelT],
        *,
        timeout: float,
        on_progress: Callable[[str], None] | None = None,
    ) -> ModelT:
        """Call a tool, wait for its task if it starts one, and validate the answer.

        `on_progress` gets the server's own status text of a long task.
        """
        self._tasks.task_id = None
        self._tasks.on_progress = on_progress
        try:
            async with asyncio.timeout(timeout):
                result = await self._client.call_tool(tool, arguments)
        except BaseException as e:
            raise self._explain(e, arguments) from None
        data = self._data(result)
        if result.is_error:
            text = " ".join(
                c.text for c in result.content if isinstance(c, TextContent)
            )
            raise McpToolError(
                self._message(_mask(text, arguments) or "the tool failed"),
                data if isinstance(data, dict) else None,
            )
        if data is None:
            raise McpBadResponseError(self._message("the answer has no data"))
        return self._validate(model, data)

    async def read(self, uri: str, model: type[ModelT], *, timeout: float) -> ModelT:
        """Read a JSON resource, for example the full results of a finished task."""
        try:
            async with asyncio.timeout(timeout):
                result = await self._client.read_resource(uri, cache_mode="bypass")
        except BaseException as e:
            raise self._explain(e, {}) from None
        for content in result.contents:
            if isinstance(content, TextResourceContents):
                return self._validate(model, _parse(content.text))
        raise McpBadResponseError(self._message("the resource has no data"))

    @property
    def task_id(self) -> str | None:
        """The long task of the last call, if the server has started one."""
        return self._tasks.task_id

    def _message(self, text: str) -> str:
        return f"MCP server '{self.server}': {text}"

    def _data(self, result: CallToolResult) -> Any:
        if result.structured_content is not None:
            return result.structured_content
        for content in result.content:
            if isinstance(content, TextContent):
                return _parse(content.text)
        return None

    def _validate(self, model: type[ModelT], data: Any) -> ModelT:
        try:
            return model.model_validate(data)
        except ValidationError as e:
            # Without the values: they are personal data
            fields = sorted({".".join(map(str, err["loc"])) for err in e.errors()})
            raise McpBadResponseError(
                self._message(
                    f"unexpected answer, check the fields: {', '.join(fields)}"
                )
            ) from None

    def _explain(
        self, error: BaseException, arguments: dict[str, Any]
    ) -> BaseException:
        """The error to raise instead, without personal data and tokens in its text."""
        while isinstance(error, BaseExceptionGroup) and len(error.exceptions) == 1:
            error = error.exceptions[0]
        if isinstance(error, McpToolError):
            return McpToolError(self._message(str(error)), error.payload)
        if isinstance(error, McpError):
            return type(error)(self._message(str(error)))
        if isinstance(error, TimeoutError):
            return McpTimeoutError(
                self._message("no answer in the allowed time"), self._tasks.task_id
            )
        if self._status in (401, 403):
            return McpAuthError(self._message(f"token refused (HTTP {self._status})"))
        if isinstance(error, (ConnectionClosedError, httpx2.HTTPError)):
            return McpUnavailableError(self._message("no connection"))
        if isinstance(error, MCPError):
            if self._status is not None and self._status >= 500:
                return McpUnavailableError(self._message(f"HTTP {self._status}"))
            if error.code == INVALID_PARAMS:
                # Servers quote the rejected values here
                return McpToolError(self._message("the server rejected the arguments"))
            return McpToolError(self._message(_mask(error.message, arguments)))
        if isinstance(error, (ValidationError, RuntimeError)):
            return McpBadResponseError(self._message("the answer breaks the protocol"))
        return error


def _parse(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return None


def _mask(text: str, arguments: dict[str, Any]) -> str:
    """Servers repeat what was searched for in their errors; it must not get into logs."""
    values = [v for v in arguments.values() if isinstance(v, str)]
    for value in sorted(values, key=len, reverse=True):
        if len(value) >= MIN_MASKED_LENGTH:
            text = text.replace(value, MASK)
    return text
