"""Stand-ins for the outside world, exposed as fixtures in conftest.py."""

import json as jsonlib
from typing import Any
from urllib.parse import urlsplit

import requests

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
