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


@pytest.mark.asyncio
async def test_log_does_not_grow_with_the_result(
    enricher, docker, graph, log_records, monkeypatch
):
    said = []
    monkeypatch.setattr(graph, "log_graph_message", said.append)
    docker.reply(IMAGE, "\n".join(f"n{i}.example.com" for i in range(1000)))

    assert len(await run_pipeline(enricher, "example.com")) == 1000

    assert len(graph.edges) == 1000
    assert len(log_records) < 10
    [message] = said
    assert "1000 subdomain(s) found: n0.example.com, " in message
    assert len(message) < 200


@pytest.mark.asyncio
@pytest.mark.parametrize("limit, count", [(None, 2000), ("500", 500), ("all", 2100)])
async def test_limit_keeps_the_names_closest_to_the_domain(
    make_enricher, docker, log_records, limit, count
):
    enricher = make_enricher(
        SubdomainEnricher, params={"max_subdomains": limit} if limit else {}
    )
    deep = [f"a{i}.b.example.com" for i in range(2099)]
    docker.reply(IMAGE, "\n".join([*deep, "z.example.com"]))

    results = names(await run_pipeline(enricher, "example.com"))

    assert (len(results), results[0]) == (count, "z.example.com")
    warned = [r for r in log_records if f"Only {count} of 2100" in str(r)]
    assert len(warned) == (0 if limit == "all" else 1)
    assert not failures(log_records)
