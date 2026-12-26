import json

import pytest
from docker.errors import DockerException

from flowsint_enrichers.domain.to_ssl import DomainToTLS
from tests.fakes import failures, run_pipeline

IMAGE = "projectdiscovery/httpx"


def line(url, **fields):
    return json.dumps({"url": url, "status_code": 200, **fields})


@pytest.fixture
def enricher(make_enricher):
    return make_enricher(DomainToTLS)


@pytest.mark.asyncio
async def test_found_sites_are_linked_to_the_domain(enricher, docker, graph):
    docker.reply(
        IMAGE,
        line("https://example.com", title="Example")
        + "\n"
        + line("https://www.example.com"),
    )

    results = await run_pipeline(enricher, "example.com")

    assert [(str(w.url), w.title, w.status_code) for w in results] == [
        ("https://example.com/", "Example", 200),
        ("https://www.example.com/", None, 200),
    ]
    assert graph.edges == [
        ("example.com", "TLS_INFO", "https://example.com/"),
        ("example.com", "TLS_INFO", "https://www.example.com/"),
    ]
    [run] = docker.runs
    assert run["command"] == "-u example.com -tls-probe -json -silent"


@pytest.mark.asyncio
async def test_no_answer_is_an_empty_result(enricher, docker, graph):
    docker.reply(IMAGE, "")

    assert await run_pipeline(enricher, "example.com") == []
    assert graph.nodes == []


@pytest.mark.asyncio
@pytest.mark.parametrize("output", [DockerException("daemon is down"), "not json"])
async def test_tool_failure_is_logged(enricher, docker, log_records, output):
    docker.reply(IMAGE, output)

    assert await run_pipeline(enricher, "example.com") == []
    assert failures(log_records)


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="#30: every input is linked to every result")
async def test_each_domain_is_linked_only_to_its_own_sites(
    enricher, graph, monkeypatch
):
    class Httpx:
        def launch(self, target, args):
            return [{"url": f"https://{target}"}]

    monkeypatch.setattr("flowsint_enrichers.domain.to_ssl.HttpxTool", Httpx)

    await run_pipeline(enricher, "example.com", "example.org")

    assert graph.edges == [
        ("example.com", "TLS_INFO", "https://example.com/"),
        ("example.org", "TLS_INFO", "https://example.org/"),
    ]
