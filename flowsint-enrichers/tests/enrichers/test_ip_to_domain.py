import socket

import pytest

from flowsint_enrichers.ip.to_domain import ReverseResolveEnricher
from tests.fakes import failures, run_pipeline

CRT_SH = "https://crt.sh/"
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
async def test_certificate_logs_are_used_without_a_ptr_record(enricher, graph, http):
    http.reply(
        CRT_SH, json=[{"name_value": "192.0.2.9"}, {"name_value": "example.org"}]
    )

    results = await run_pipeline(enricher, "192.0.2.9")

    assert [d.domain for d in results] == ["example.org"]
    assert graph.edges == [("192.0.2.9", "REVERSE_RESOLVES_TO", "example.org")]


@pytest.mark.asyncio
async def test_no_certificates_is_an_empty_result(enricher, graph, http, log_records):
    http.reply(CRT_SH, json=[])

    assert await run_pipeline(enricher, "192.0.2.9") == []
    assert graph.edges == []
    assert not failures(log_records)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "names, expected",
    [
        (["*.example.org"], ["example.org"]),
        (["example.org\nwww.example.org"], ["example.org", "www.example.org"]),
        (["*.example.org\nexample.org"], ["example.org"]),
        (["192.0.2.9\nexample.org"], ["example.org"]),
        (["Example Org", "ann@example.net", None, "example.org"], ["example.org"]),
        (["example.org", "example.com"], ["example.org"]),
    ],
)
async def test_certificate_names(enricher, http, graph, names, expected):
    http.reply(CRT_SH, json=[{"name_value": name} for name in names])

    results = await run_pipeline(enricher, "192.0.2.9")

    assert [d.domain for d in results] == expected
    assert [to for _, _, to in graph.edges] == expected


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="#19: the failure is not reported")
async def test_certificate_service_failure_is_reported(enricher, http, log_records):
    http.reply(CRT_SH, status=503)

    await run_pipeline(enricher, "192.0.2.9")

    assert failures(log_records)


@pytest.mark.asyncio
async def test_each_address_is_linked_only_to_its_own_name(enricher, graph):
    await run_pipeline(enricher, "192.0.2.1", "192.0.2.2")

    assert graph.edges == [
        ("192.0.2.1", "REVERSE_RESOLVES_TO", "one.example.com"),
        ("192.0.2.2", "REVERSE_RESOLVES_TO", "two.example.com"),
    ]
