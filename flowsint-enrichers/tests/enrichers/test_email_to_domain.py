import pytest

from flowsint_enrichers.email.to_domain import EmailToDomainEnricher
from tests.fakes import run_pipeline


@pytest.mark.asyncio
async def test_each_email_is_linked_to_its_domain(make_enricher, graph):
    enricher = make_enricher(EmailToDomainEnricher)

    results = await run_pipeline(enricher, "ann@example.com", "bob@example.org")

    assert [d.domain for d in results] == ["example.com", "example.org"]
    assert graph.edges == [
        ("ann@example.com", "HAS_DOMAIN", "example.com"),
        ("bob@example.org", "HAS_DOMAIN", "example.org"),
    ]
    assert {n.nodeLabel for n in graph.nodes} == {
        "ann@example.com",
        "example.com",
        "bob@example.org",
        "example.org",
    }


@pytest.mark.asyncio
async def test_invalid_email_next_to_a_valid_one_is_skipped(make_enricher, graph):
    enricher = make_enricher(EmailToDomainEnricher)

    results = await run_pipeline(enricher, "not-an-email", "ann@example.com")

    assert [d.domain for d in results] == ["example.com"]
    assert len(graph.edges) == 1
