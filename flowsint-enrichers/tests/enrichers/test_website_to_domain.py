import pytest

from flowsint_enrichers.website.to_domain import WebsiteToDomainEnricher
from tests.fakes import run_pipeline


@pytest.fixture
def enricher(make_enricher):
    return make_enricher(WebsiteToDomainEnricher)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url, domain",
    [
        ("https://example.com/path?q=1", "example.com"),
        ("https://www.example.com/", "example.com"),
        ("http://blog.example.com:8080/", "blog.example.com"),
    ],
)
async def test_website_is_linked_to_its_domain(enricher, graph, url, domain):
    results = await run_pipeline(enricher, url)

    assert [d.domain for d in results] == [domain]
    assert graph.edges == [(url, "HAS_DOMAIN", domain)]


@pytest.mark.asyncio
async def test_ip_host_gives_no_domain(enricher, graph):
    assert await run_pipeline(enricher, "http://192.0.2.1/") == []
    assert graph.edges == []


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="#30: results are paired by position")
async def test_skipped_website_does_not_shift_the_links(enricher, graph):
    await run_pipeline(enricher, "http://192.0.2.1/", "https://example.com/")

    assert graph.edges == [("https://example.com/", "HAS_DOMAIN", "example.com")]
