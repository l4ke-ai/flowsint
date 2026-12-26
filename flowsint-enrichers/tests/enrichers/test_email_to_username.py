import pytest

from flowsint_enrichers.email.to_username import EmailToUsernameEnricher
from tests.fakes import run_pipeline


@pytest.mark.asyncio
async def test_each_email_is_linked_to_its_local_part(make_enricher, graph):
    enricher = make_enricher(EmailToUsernameEnricher)

    results = await run_pipeline(enricher, "ann.lee@example.com", "b+x@example.org")

    assert [u.value for u in results] == ["ann.lee", "b+x"]
    assert graph.edges == [
        ("ann.lee@example.com", "HAS_USERNAME", "ann.lee"),
        ("b+x@example.org", "HAS_USERNAME", "b+x"),
    ]
    assert len(graph.nodes) == 4
