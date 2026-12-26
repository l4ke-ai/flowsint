from urllib.parse import parse_qs, urlsplit

import pytest

from flowsint_enrichers.website.to_subdomain import WebsiteToSubdomains
from tests.fakes import failures, run_pipeline

API = "https://api.c99.nl/subdomainfinder"
KEY = "c99-secret"
SITE = "https://example.com/"


def reply(*names):
    return {
        "subdomains": [
            {"subdomain": name, "ip": "192.0.2.1", "cloudflare": name.startswith("cf")}
            for name in names
        ]
    }


@pytest.fixture
def enricher(make_enricher):
    return make_enricher(WebsiteToSubdomains, {"C99_API_KEY": KEY})


@pytest.mark.asyncio
async def test_found_subdomains_are_linked_to_the_website(enricher, http, graph):
    http.reply(API, json=reply("blog.example.com", "cf.example.com"))

    results = await run_pipeline(enricher, SITE)

    assert [(str(w.url), w.description, w.technologies) for w in results] == [
        ("http://blog.example.com/", "IP address: 192.0.2.1", None),
        ("http://cf.example.com/", "IP address: 192.0.2.1", ["Cloudflare"]),
    ]
    assert graph.edges == [
        (SITE, "IS_SUBDOMAIN", "http://blog.example.com/"),
        (SITE, "IS_SUBDOMAIN", "http://cf.example.com/"),
    ]


@pytest.mark.asyncio
async def test_nothing_found_is_an_empty_result(enricher, http, graph, log_records):
    http.reply(API, json=reply())

    assert await run_pipeline(enricher, SITE) == []
    assert graph.nodes == []
    assert not failures(log_records)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "answer", [{"status": 429, "json": reply("a.example.com")}, {"text": "<html>"}]
)
async def test_bad_reply_is_logged_as_a_failure(enricher, http, log_records, answer):
    http.reply(API, **answer)

    assert await run_pipeline(enricher, SITE) == []
    assert failures(log_records)


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="#34: a full URL is sent as the domain")
async def test_the_domain_of_the_website_is_queried(enricher, http):
    http.reply(API, json=reply())

    await run_pipeline(enricher, SITE)

    [request] = http.requests
    assert parse_qs(urlsplit(request.url).query)["domain"] == ["example.com"]


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="#34: a URL object is compared to strings")
async def test_the_website_is_not_its_own_subdomain(enricher, http):
    http.reply(API, json=reply("example.com", "www.example.com"))

    assert await run_pipeline(enricher, SITE) == []


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="#28: the key is in the URL quoted by the error")
async def test_connection_error_does_not_log_the_key(enricher, http, log_records):
    http.fail(API)

    await run_pipeline(enricher, SITE)

    assert KEY not in str(log_records)


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="#30: every input is linked to every result")
async def test_subdomains_are_linked_only_to_their_own_website(enricher, http, graph):
    http.reply(f"{API}?key={KEY}&domain={SITE}", json=reply("blog.example.com"))
    http.reply(API, json=reply())

    await run_pipeline(enricher, SITE, "https://example.org/")

    assert graph.edges == [(SITE, "IS_SUBDOMAIN", "http://blog.example.com/")]
