import pytest
from docker.errors import DockerException

from flowsint_enrichers.domain.to_subdomains import SubdomainEnricher
from tests.fakes import failures, run_pipeline

IMAGE = "projectdiscovery/subfinder"
CRTSH = "https://crt.sh/"


@pytest.fixture
def enricher(make_enricher):
    return make_enricher(SubdomainEnricher)


def names(results):
    return [domain.domain for domain in results]


@pytest.mark.asyncio
async def test_each_subdomain_is_linked_to_its_own_domain(enricher, docker, graph):
    docker.reply(
        IMAGE,
        lambda command: (
            "example.com\nwww.example.com\napi.example.com\n"
            if "example.com" in command
            else "www.example.org\n"
        ),
    )

    results = await run_pipeline(enricher, "example.com", "example.org")

    assert names(results) == ["api.example.com", "www.example.com", "www.example.org"]
    assert graph.edges == [
        ("example.com", "HAS_SUBDOMAIN", "api.example.com"),
        ("example.com", "HAS_SUBDOMAIN", "www.example.com"),
        ("example.org", "HAS_SUBDOMAIN", "www.example.org"),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("output", ["", DockerException("daemon is down")])
async def test_certificates_are_used_when_the_tool_finds_nothing(
    enricher, docker, http, output
):
    docker.reply(IMAGE, output)
    certificates = [
        {"name_value": "*.example.com\nWWW.example.com"},
        {"name_value": "example.com"},
        {"name_value": "www.example.com"},
    ]
    http.reply(CRTSH, json=certificates)

    assert names(await run_pipeline(enricher, "example.com")) == ["www.example.com"]
    assert http.requests[0].url == "https://crt.sh/?q=%25.example.com&output=json"


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["subfinder", "crt.sh"])
async def test_similar_domain_is_not_a_subdomain(enricher, docker, http, source):
    found = "notexample.com"
    docker.reply(IMAGE, found if source == "subfinder" else "")
    http.reply(CRTSH, json=[{"name_value": found}])

    assert await run_pipeline(enricher, "example.com") == []


@pytest.mark.asyncio
async def test_unreadable_reply_is_logged_as_a_failure(
    enricher, docker, http, log_records
):
    docker.reply(IMAGE, "")
    http.reply(CRTSH, text="<html>")

    assert await run_pipeline(enricher, "example.com") == []
    assert failures(log_records)


@pytest.mark.asyncio
async def test_http_error_is_logged_as_a_failure(enricher, docker, http, log_records):
    docker.reply(IMAGE, "")
    http.reply(CRTSH, status=503)

    await run_pipeline(enricher, "example.com")

    assert failures(log_records)


@pytest.mark.asyncio
async def test_nothing_found_is_not_a_failure(enricher, docker, http, log_records):
    docker.reply(IMAGE, "")
    http.reply(CRTSH, json=[])

    await run_pipeline(enricher, "example.com")

    assert not failures(log_records)
