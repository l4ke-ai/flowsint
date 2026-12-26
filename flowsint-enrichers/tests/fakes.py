"""Stand-ins for the outside world, exposed as fixtures in conftest.py."""

import json as jsonlib
import socket
import threading
import time
from typing import Any
from urllib.parse import urlsplit

import requests
import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from starlette.responses import PlainTextResponse

from flowsint_core.core.graph import GraphSerializer


class FakeHttp:
    """Answers everything sent through `requests`, `safe_get` included."""

    def __init__(self, unexpected: list[str]) -> None:
        self.requests: list[requests.PreparedRequest] = []
        self._routes: list[tuple[str, Any]] = []
        self._unexpected = unexpected

    def reply(
        self,
        url_prefix: str,
        *,
        json: Any = None,
        text: str = "",
        status: int = 200,
        headers: dict[str, str] | None = None,
    ) -> None:
        body = text if json is None else jsonlib.dumps(json)
        self._routes.append((url_prefix, (status, body, headers or {})))

    def fail(self, url_prefix: str, error: type[Exception] = requests.ConnectionError):
        self._routes.append((url_prefix, error))

    def send(self, request: requests.PreparedRequest) -> requests.Response:
        self.requests.append(request)
        url = request.url or ""
        for prefix, answer in self._routes:
            if not url.startswith(prefix):
                continue
            if isinstance(answer, type):
                # Same shape as the real message, which quotes path and query.
                raise answer(
                    f"HTTPSConnectionPool(host='{urlsplit(url).hostname}', port=443): "
                    f"Max retries exceeded with url: {request.path_url}"
                )
            response = requests.Response()
            response.status_code, body, headers = answer
            response.headers.update(headers)
            response._content = body.encode()
            response._content_consumed = True  # type: ignore[attr-defined]
            response.encoding = "utf-8"
            response.url = url
            response.request = request
            return response
        self._unexpected.append(f"HTTP {request.method} {url}")
        raise requests.ConnectionError(f"no fake reply for {url}")


class FakeDocker:
    """Docker client whose containers print prepared output.

    The output is text, an exception to raise, or a function of the command.
    """

    def __init__(self, unexpected: list[str]) -> None:
        self.runs: list[dict[str, Any]] = []
        self._outputs: dict[str, Any] = {}
        self._unexpected = unexpected
        self.images = self.containers = self

    def reply(self, image: str, output: Any) -> None:
        self._outputs[image] = output

    def pull(self, image: str) -> None:
        pass

    def run(self, image: str, **kwargs: Any) -> bytes:
        self.runs.append({"image": image, **kwargs})
        output = self._outputs.get(image.rsplit(":", 1)[0])
        if output is None:
            self._unexpected.append(f"docker run {image}")
            raise RuntimeError(f"no fake output for {image}")
        if isinstance(output, Exception):
            raise output
        text: str = output(kwargs["command"]) if callable(output) else output
        return text.encode()


class FakeMcp:
    """A real MCP server on localhost whose tools give prepared answers."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._mcp = MCPServer("fake")
        self.token: str | None = None  # Any token is accepted if there is none

    def reply(self, tool: str, arguments: str, answer: Any) -> None:
        """`arguments` are the names the tool accepts, separated by spaces."""

        def record(**given: Any) -> dict[str, Any]:
            given = {name: v for name, v in given.items() if v is not None}
            self.calls.append((tool, given))
            if isinstance(answer, Exception):
                raise answer
            return dict(answer)

        # The server derives the arguments of a tool from its signature
        names = arguments.split()
        signature = ", ".join(f"{name}: Any = None" for name in names)
        passed = ", ".join(f"{name}={name}" for name in names)
        scope: dict[str, Any] = {"Any": Any, "record": record}
        exec(f"def f({signature}) -> dict: return record({passed})", scope)
        self._mcp.add_tool(scope["f"], name=tool)

    def fail(self, tool: str, arguments: str, message: str) -> None:
        self.reply(tool, arguments, ToolError(message))

    def resource(self, uri: str, answer: Any) -> None:
        @self._mcp.resource(uri, mime_type="application/json")
        def read() -> str:
            return jsonlib.dumps(answer)

    async def _check_token(self, scope: Any, receive: Any, send: Any) -> None:
        sent = dict(scope.get("headers", ())).get(b"authorization", b"").decode()
        if scope["type"] == "http" and self.token and sent != f"Bearer {self.token}":
            await PlainTextResponse("", status_code=401)(scope, receive, send)
        else:
            await self._app(scope, receive, send)

    def start(self) -> str:
        self._app = self._mcp.streamable_http_app()
        sock = socket.create_server(("127.0.0.1", 0))
        self._server = uvicorn.Server(
            uvicorn.Config(
                self._check_token,
                interface="asgi3",  # uvicorn does not recognise a bound method
                log_level="error",
                timeout_graceful_shutdown=1,
            )
        )
        self._thread = threading.Thread(
            target=self._server.run, kwargs={"sockets": [sock]}
        )
        self._thread.start()
        while not self._server.started:
            time.sleep(0.01)
        return f"http://127.0.0.1:{sock.getsockname()[1]}/mcp"

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(10)


class FakeVault:
    def __init__(self, secrets: dict[str, str]) -> None:
        self._secrets = secrets

    def get_secret(self, vault_ref: str) -> str | None:
        return self._secrets.get(vault_ref)


class FakeGraph:
    """Records what an enricher writes instead of sending it to Neo4j."""

    def __init__(self) -> None:
        self.nodes: list[Any] = []
        self.edges: list[tuple[str, str, str]] = []

    def create_node_from_flowsint_type(
        self, node_obj: Any, keep_label: bool = False
    ) -> None:
        # Raises on anything the real service could not store.
        GraphSerializer.flowsint_type_to_neo4j_dict(node_obj)
        self.nodes.append(node_obj)

    def create_relationship(self, from_obj: Any, to_obj: Any, rel_label: str) -> None:
        self.edges.append((from_obj.nodeLabel, rel_label, to_obj.nodeLabel))

    def log_graph_message(self, message: str) -> None:
        pass

    def flush(self) -> None:
        pass


def failures(log_records: list[tuple[str, str]]) -> list[str]:
    """Messages the user sees as errors in the scan log."""
    return [message for level, message in log_records if level == "FAILED"]


async def run_pipeline(enricher: Any, *values: Any) -> list[Any]:
    """The steps of Enricher.execute() without its catch-all, which turns any
    exception into an empty result."""
    await enricher.async_init()
    data = enricher.preprocess(list(values))
    results: list[Any] = await enricher.process_inputs(data)
    return results
