import pytest

from flowsint_enrichers.domain.to_dummy_individuals import ToDummyEnricher
from tests.fakes import run_pipeline


@pytest.mark.asyncio
async def test_generated_nodes_are_linked_to_the_domain(make_enricher, graph):
    await run_pipeline(make_enricher(ToDummyEnricher), "example.com")

    assert [(start, end) for start, _, end in graph.edges] == [
        ("example.com", "sub.example.com"),
        ("example.com", "example.com@domain.com"),
    ]
