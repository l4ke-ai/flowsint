import socket

import pytest

from flowsint_enrichers.ip.to_domain import ReverseResolveEnricher
from tests.fakes import failures, run_pipeline

PTR = {"192.0.2.1": "one.example.com", "192.0.2.2": "two.example.com"}


@pytest.fixture
def enricher(make_enricher, monkeypatch):
    def gethostbyaddr(address):
        if address not in PTR:
            raise socket.herror(1, "Unknown host")
        return PTR[address], [], [address]

    monkeypatch.setattr(socket, "gethostbyaddr", gethostbyaddr)
    return make_enricher(ReverseResolveEnricher)


@pytest.mark.asyncio
async def test_reverse_dns_name_is_linked(enricher, graph, http):
    results = await run_pipeline(enricher, "192.0.2.1")

    assert [d.domain for d in results] == ["one.example.com"]
    assert graph.edges == [("192.0.2.1", "REVERSE_RESOLVES_TO", "one.example.com")]
    assert http.requests == []


@pytest.mark.asyncio
async def test_no_ptr_record_is_an_empty_result(enricher, graph, http, log_records):
    assert await run_pipeline(enricher, "192.0.2.9") == []
    assert graph.edges == []
    assert not failures(log_records)
    # crt.sh finds an address as text: "192.0.2.9.example.org" for 192.0.2.9
    assert http.requests == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error", [socket.gaierror("resolver is down"), socket.herror(2, "Try again")]
)
async def test_resolver_failure_is_logged(enricher, monkeypatch, log_records, error):
    def fail(address):
        raise error

    monkeypatch.setattr(socket, "gethostbyaddr", fail)

    assert await run_pipeline(enricher, "192.0.2.1") == []
    assert failures(log_records)


@pytest.mark.asyncio
async def test_each_address_is_linked_only_to_its_own_name(enricher, graph):
    await run_pipeline(enricher, "192.0.2.1", "192.0.2.2")

    assert graph.edges == [
        ("192.0.2.1", "REVERSE_RESOLVES_TO", "one.example.com"),
        ("192.0.2.2", "REVERSE_RESOLVES_TO", "two.example.com"),
    ]
