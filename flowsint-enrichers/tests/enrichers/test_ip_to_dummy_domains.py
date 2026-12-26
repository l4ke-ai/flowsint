import pytest

from flowsint_enrichers.ip.to_dummy_domains import IpToDummyDomainsEnricher
from tests.fakes import run_pipeline


@pytest.mark.asyncio
async def test_generated_domains_are_linked_to_their_address(
    make_enricher, graph, monkeypatch
):
    monkeypatch.setattr("time.sleep", lambda seconds: None)

    results = await run_pipeline(
        make_enricher(IpToDummyDomainsEnricher), "192.0.2.1", "192.0.2.2"
    )

    assert len(results) == 40
    assert graph.edges
    for address, label, domain in graph.edges:
        assert label == "HOSTS"
        assert address.replace(".", "-") in domain
