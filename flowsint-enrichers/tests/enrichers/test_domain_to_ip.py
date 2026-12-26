import socket

import pytest

from flowsint_enrichers.domain.to_ip import ResolveEnricher
from tests.fakes import failures, run_pipeline

RECORDS = {"example.com": "192.0.2.1", "example.org": "192.0.2.2"}


@pytest.fixture
def enricher(make_enricher, monkeypatch):
    def gethostbyname(host):
        if host not in RECORDS:
            raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
        return RECORDS[host]

    monkeypatch.setattr(socket, "gethostbyname", gethostbyname)
    return make_enricher(ResolveEnricher)


@pytest.mark.asyncio
async def test_domains_are_linked_to_their_addresses(enricher, graph):
    results = await run_pipeline(
        enricher, "example.com", "missing.example.net", "example.org"
    )

    assert [ip.address for ip in results] == ["192.0.2.1", "192.0.2.2"]
    assert graph.edges == [
        ("example.com", "RESOLVES_TO", "192.0.2.1"),
        ("example.org", "RESOLVES_TO", "192.0.2.2"),
    ]


@pytest.mark.asyncio
async def test_unknown_domain_is_an_empty_result(enricher, graph, log_records):
    assert await run_pipeline(enricher, "missing.example.net") == []
    assert graph.nodes == []
    assert any("missing.example.net" in message for _, message in log_records)
    assert not failures(log_records)


@pytest.mark.asyncio
async def test_resolver_failure_is_logged(enricher, monkeypatch, log_records):
    def fail(host):
        raise socket.gaierror(socket.EAI_AGAIN, "Temporary failure")

    monkeypatch.setattr(socket, "gethostbyname", fail)

    assert await run_pipeline(enricher, "example.com") == []
    assert failures(log_records)
