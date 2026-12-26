import pytest

from flowsint_enrichers.domain.to_root_domain import DomainToRootDomain
from tests.fakes import run_pipeline


@pytest.fixture
def enricher(make_enricher):
    return make_enricher(DomainToRootDomain)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "domain, root",
    [
        ("www.example.com", "example.com"),
        ("a.b.example.com", "example.com"),
        ("www.example.co.uk", "example.co.uk"),
        pytest.param(
            "www.example.com.ua",
            "example.com.ua",
            marks=pytest.mark.xfail(strict=True, reason="#31: unknown public suffix"),
        ),
    ],
)
async def test_subdomain_is_linked_to_its_root(enricher, graph, domain, root):
    results = await run_pipeline(enricher, domain)

    assert [(d.domain, d.root) for d in results] == [(root, True)]
    assert graph.edges == [(root, "HAS_SUBDOMAIN", domain)]


@pytest.mark.asyncio
@pytest.mark.parametrize("domain", ["example.com", "example.co.uk"])
async def test_root_domain_is_not_linked_to_itself(enricher, graph, domain):
    assert await run_pipeline(enricher, domain) == []
    assert graph.nodes == []
    assert graph.edges == []


@pytest.mark.asyncio
async def test_links_stay_paired_when_some_inputs_are_roots(enricher, graph):
    await run_pipeline(enricher, "example.com", "www.example.org", "www.example.net")

    assert graph.edges == [
        ("example.org", "HAS_SUBDOMAIN", "www.example.org"),
        ("example.net", "HAS_SUBDOMAIN", "www.example.net"),
    ]
